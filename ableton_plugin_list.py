#!/usr/bin/env python3
"""List third-party plugins (and optionally native Ableton devices) in .als projects.

By default, the script reads only the .als project files and prints each
plugin's name, saved version (if present), format(s), instance count (when > 1),
and enabled state. Passing --show-local also scans macOS plugin folders to report
the latest installed version and CPU architecture (ARM, Intel, or ARM/Intel)
per format. Passing --show-devices appends native Ableton devices after a blank
line.
"""

from __future__ import annotations

import argparse
import gzip
import os
from pathlib import Path
import plistlib
import re
import struct
import sys
import xml.etree.ElementTree as ET


# XML tag names used by Ableton Live across versions to store plugin metadata.
VERSION_TAGS = ("Version", "PluginVersion", "Revision", "SubVersion", "Build", "ProductVersion")
INFO_TAGS = ("Vst3PluginInfo", "VstPluginInfo", "AuPluginInfo", "PluginDesc")
DEVICE_FORMATS = {"PluginDevice": "VST2", "Vst3PluginDevice": "VST3", "AuPluginDevice": "AU"}
INFO_TAG_FORMATS = {"Vst3PluginInfo": "VST3", "VstPluginInfo": "VST2", "AuPluginInfo": "AU"}
BUNDLE_SUFFIX_FORMATS = {".vst3": "VST3", ".vst": "VST2", ".component": "AU"}
FORMAT_ORDER = ("AU", "VST2", "VST3")

# Friendly display names for common Ableton Live XML device tags.
NATIVE_DEVICE_LABELS = {
    "AlignDelay": "Align Delay",
    "Amp": "Amp",
    "Arpeggiator": "Arpeggiator",
    "AutoFilter": "Auto Filter",
    "AutoPan": "Auto Pan",
    "AutoShift": "Auto Shift",
    "BeatRepeat": "Beat Repeat",
    "BussCompressor": "Glue Compressor",
    "Cabinet": "Cabinet",
    "ChannelEq": "Channel EQ",
    "Chord": "Chord",
    "Chorus": "Chorus",
    "Chorus2": "Chorus-Ensemble",
    "Collision": "Collision",
    "Compressor": "Compressor",
    "Compressor2": "Compressor",
    "Corpus": "Corpus",
    "Delay": "Delay",
    "DrumBuss": "Drum Buss",
    "DrumGroupDevice": "Drum Rack",
    "DynamicTube": "Dynamic Tube",
    "Echo": "Echo",
    "Eq3": "EQ Three",
    "Eq8": "EQ Eight",
    "FilterDelay": "Filter Delay",
    "Flanger": "Flanger",
    "FrequencyShifter": "Frequency Shifter",
    "Gate": "Gate",
    "GlueCompressor": "Glue Compressor",
    "GrainDelay": "Grain Delay",
    "GroupTrackDevice": "Audio Effect Rack",
    "HybridReverb": "Hybrid Reverb",
    "Impulse": "Impulse",
    "InstrumentGroupDevice": "Instrument Rack",
    "Limiter": "Limiter",
    "Looper": "Looper",
    "MidiEffectGroupDevice": "MIDI Effect Rack",
    "MultibandDynamics": "Multiband Dynamics",
    "NoteLength": "Note Length",
    "Operator": "Operator",
    "Overdrive": "Overdrive",
    "Pedal": "Pedal",
    "Phaser": "Phaser",
    "PhaserNew": "Phaser-Flanger",
    "Pitch": "Pitch",
    "Random": "Random",
    "Redux": "Redux",
    "Resonator": "Resonators",
    "Reverb": "Reverb",
    "Roar": "Roar",
    "Rumble": "Rumble",
    "Saturator": "Saturator",
    "Scale": "Scale",
    "Shifter": "Shifter",
    "Simpler": "Simpler",
    "Skewer": "Skewer",
    "Slice": "Slice",
    "SpectralBlur": "Spectral Blur",
    "SpectralResonator": "Spectral Resonator",
    "Spectrum": "Spectrum",
    "Tension": "Tension",
    "Tuner": "Tuner",
    "Utility": "Utility",
    "VectorFilter": "Auto Filter",
    "Vocoder": "Vocoder",
    "Wavetable": "Wavetable",
}

# Standard macOS plugin locations (system-wide and per-user).
PLUGIN_DIRS_BY_FORMAT: dict[str, tuple[Path, ...]] = {
    "VST3": (Path("/Library/Audio/Plug-Ins/VST3"), Path.home() / "Library/Audio/Plug-Ins/VST3"),
    "VST2": (Path("/Library/Audio/Plug-Ins/VST"), Path.home() / "Library/Audio/Plug-Ins/VST"),
    "AU": (Path("/Library/Audio/Plug-Ins/Components"), Path.home() / "Library/Audio/Plug-Ins/Components"),
}

# Mach-O CPU type constants for 64-bit Intel and Apple Silicon binaries.
CPU_TYPE_NAMES = {0x01000007: "x86_64", 0x0100000C: "arm64"}


# ---------------------------------------------------------------------------
# Text & version formatting helpers
# ---------------------------------------------------------------------------

def normalize_name(text: str) -> str:
    """Return a lowercase alphanumeric key for fuzzy matching plugin names."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def format_version_tag(version: str) -> str:
    """Prefix a version string with 'v' unless it already starts with one."""
    cleaned = version.strip()
    if not cleaned:
        return ""
    return cleaned if cleaned.lower().startswith("v") else f"v{cleaned}"


def version_sort_key(version_str: str) -> tuple[tuple[int, ...], str]:
    """Sort dotted version numbers numerically (e.g., 10.2.0 > 2.9.1)."""
    numbers = tuple(int(part) for part in re.findall(r"\d+", version_str))
    return (numbers, version_str.strip())


def format_display_name(raw_name: str, vendor: str) -> str:
    """Combine vendor and plugin name without repeating the vendor prefix."""
    name = raw_name.strip() or "(unknown)"
    company = vendor.strip()
    if company and name != "(unknown)" and not name.lower().startswith(company.lower()):
        return f"{company} {name}"
    return name


def format_formats_tag(formats: list[str]) -> str:
    """Format used plugin formats in canonical order, e.g. '[AU, VST3]'."""
    ordered = [fmt for fmt in FORMAT_ORDER if fmt in formats]
    extras = sorted({fmt for fmt in formats if fmt not in FORMAT_ORDER})
    combined = ordered + extras
    return f"[{', '.join(combined)}]" if combined else ""


def format_project_plugin_title(
    name: str,
    xml_version: str,
    formats: list[str],
    any_enabled: bool,
    instance_count: int = 1,
) -> str:
    """Build the project-level label for a plugin entry."""
    ver = format_version_tag(xml_version)
    title = f"{name} {ver}" if ver else name
    fmt_tag = format_formats_tag(formats)
    if fmt_tag:
        title = f"{title} {fmt_tag}"
    if instance_count > 1:
        title = f"{title} ({instance_count})"
    return title if any_enabled else f"{title} [disabled]"


def humanize_native_device_tag(tag_name: str) -> str:
    """Turn an Ableton XML device tag (e.g. 'Compressor2') into its default name."""
    if tag_name in NATIVE_DEVICE_LABELS:
        return NATIVE_DEVICE_LABELS[tag_name]
    without_device_suffix = re.sub(r"Device$", "", tag_name)
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", without_device_suffix)
    return spaced.strip() or tag_name


def format_native_device_line(name: str, any_enabled: bool, instance_count: int) -> str:
    """Format a single native Ableton device entry."""
    label = f"{name} ({instance_count})" if instance_count > 1 else name
    return label if any_enabled else f"{label} [disabled]"


# ---------------------------------------------------------------------------
# Ableton (.als) XML parsing
# ---------------------------------------------------------------------------

def load_als_xml_root(als_path: Path) -> ET.Element:
    """Read an .als file (gzip-compressed XML in normal saves, or plain XML)."""
    raw_bytes = als_path.read_bytes()
    try:
        xml_bytes = gzip.decompress(raw_bytes)
    except gzip.BadGzipFile:
        xml_bytes = raw_bytes
    return ET.fromstring(xml_bytes)


def find_first_xml_value(parent: ET.Element, tags: tuple[str, ...]) -> str:
    """Return the first non-empty Value attribute or text content matching any tag."""
    for tag in tags:
        for el in parent.iter(tag):
            value = el.attrib.get("Value", "").strip() or (el.text or "").strip()
            if value:
                return value
    return ""


def is_device_enabled(device_elem: ET.Element) -> bool:
    """Check Ableton's On/IsOn parameter; default to True if omitted."""
    for tag in ("On", "IsOn"):
        param = device_elem.find(f"./{tag}")
        if param is None:
            continue
        manual = param.find("./Manual")
        raw_state = (
            (manual.attrib.get("Value", "") if manual is not None else "")
            or param.attrib.get("Value", "")
            or (param.text or "")
        ).strip().lower()
        if raw_state in ("false", "0", "off", "no"):
            return False
        if raw_state in ("true", "1", "on", "yes"):
            return True
    return True


def extract_live_version(root: ET.Element) -> str:
    """Extract the Ableton Live version string from the document root."""
    creator = root.attrib.get("Creator", "").strip()
    if creator:
        return creator

    tag_value = find_first_xml_value(root, ("LiveVersion", "Creator"))
    if tag_value:
        return tag_value

    attrs = root.attrib
    version_parts = [attrs.get(k, "").strip() for k in ("MajorVersion", "MinorVersion", "PatchVersion")]
    return (
        ".".join(part for part in version_parts if part)
        or attrs.get("Version", "").strip()
        or find_first_xml_value(root, ("Version",))
        or "version unknown"
    )


def extract_plugin_from_device(device_elem: ET.Element, base_format: str) -> dict | None:
    """Extract normalized plugin details from a VST2, VST3, or AU device element."""
    fmt = next(
        (f for tag, f in INFO_TAG_FORMATS.items() if device_elem.find(f".//{tag}") is not None),
        base_format,
    )
    info_elem = next(
        (device_elem.find(f".//{t}") for t in INFO_TAGS if device_elem.find(f".//{t}") is not None),
        device_elem,
    )

    raw_name = find_first_xml_value(info_elem, ("PlugName", "Name")) or find_first_xml_value(
        device_elem, ("UserName",)
    )
    vendor = find_first_xml_value(info_elem, ("Vendor", "Manufacturer"))
    display_name = format_display_name(raw_name, vendor)

    detail_tags = ("Path", "FilePath") if fmt == "VST2" else ("Vendor", "Manufacturer")
    detail = find_first_xml_value(info_elem, detail_tags)

    if display_name == "(unknown)" and not detail:
        return None

    return {
        "format": fmt,
        "name": display_name,
        "raw_name": raw_name.strip() or display_name,
        "xml_version": find_first_xml_value(info_elem, VERSION_TAGS),
        "detail": detail,
        "enabled": is_device_enabled(device_elem),
    }


def _looks_like_native_device(elem: ET.Element) -> bool:
    """Heuristic check for built-in Ableton device XML elements."""
    if elem.tag in DEVICE_FORMATS:
        return False
    if not elem.tag.endswith("Device") and elem.tag not in NATIVE_DEVICE_LABELS:
        return False
    # Real devices in Ableton XML typically expose an On/IsOn toggle or parameter block.
    has_toggle = elem.find("./On") is not None or elem.find("./IsOn") is not None
    has_params = elem.find("./Parameters") is not None or elem.find("./BranchPresets") is not None
    return has_toggle or has_params or elem.tag in NATIVE_DEVICE_LABELS


def extract_native_device(elem: ET.Element) -> dict | None:
    """Extract a normalized entry for a built-in Ableton device using its default name."""
    if not _looks_like_native_device(elem):
        return None

    return {
        "name": humanize_native_device_tag(elem.tag),
        "enabled": is_device_enabled(elem),
    }


def format_native_device_lines(raw_devices: list[dict]) -> list[str]:
    """Deduplicate native devices by name, counting instances and tracking enabled state."""
    grouped: dict[str, dict] = {}
    ordered_names: list[str] = []

    for dev in raw_devices:
        name = dev["name"]
        if name not in grouped:
            grouped[name] = {
                "name": name,
                "any_enabled": False,
                "instance_count": 0,
            }
            ordered_names.append(name)

        entry = grouped[name]
        entry["instance_count"] += 1
        if dev["enabled"]:
            entry["any_enabled"] = True

    return [
        format_native_device_line(
            entry["name"],
            entry["any_enabled"],
            entry["instance_count"],
        )
        for name in ordered_names
        for entry in (grouped[name],)
    ]


def _collect_elements_skipping_drum_racks(root: ET.Element) -> list[ET.Element]:
    """Yield XML elements in document order without descending inside DrumGroupDevice racks."""
    collected: list[ET.Element] = []
    stack: list[ET.Element] = [root]

    while stack:
        elem = stack.pop()
        collected.append(elem)
        if elem.tag == "DrumGroupDevice":
            # Do not inspect child pad chains or devices nested inside a Drum Rack.
            continue
        children = list(elem)
        stack.extend(reversed(children))

    return collected


def parse_als_project(als_path: Path) -> tuple[str, list[dict], list[dict]]:
    """Return (ableton_live_version, plugin_entries, native_device_entries) for one .als file."""
    root = load_als_xml_root(als_path)
    live_version = extract_live_version(root)

    plugins: list[dict] = []
    native_devices: list[dict] = []

    for elem in _collect_elements_skipping_drum_racks(root):
        base_fmt = DEVICE_FORMATS.get(elem.tag)
        if base_fmt is not None:
            plugin = extract_plugin_from_device(elem, base_fmt)
            if plugin is not None:
                plugins.append(plugin)
            continue

        native = extract_native_device(elem)
        if native is not None:
            native_devices.append(native)

    return live_version, plugins, native_devices


# ---------------------------------------------------------------------------
# macOS bundle inspection (Info.plist & Mach-O headers)
# ---------------------------------------------------------------------------

def read_plist_dict(plist_path: Path) -> dict:
    """Safely load a binary or XML Info.plist as a dictionary."""
    try:
        with plist_path.open("rb") as handle:
            data = plistlib.load(handle)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def find_bundle_executables(bundle_path: Path, plist_data: dict | None = None) -> list[Path]:
    """Locate the main binary inside a macOS plugin bundle."""
    if not bundle_path.exists():
        return []
    if bundle_path.is_file():
        return [bundle_path]

    # Walk up if given a path inside a plugin bundle (e.g., from a VST2 file path).
    for candidate in (bundle_path, *bundle_path.parents):
        if candidate.suffix in BUNDLE_SUFFIX_FORMATS and candidate.is_dir():
            bundle_path = candidate
            break

    info = plist_data if plist_data is not None else read_plist_dict(bundle_path / "Contents" / "Info.plist")
    macos_dir = bundle_path / "Contents" / "MacOS"
    exec_name = str(info.get("CFBundleExecutable", "")).strip()

    if exec_name and (macos_dir / exec_name).is_file():
        return [macos_dir / exec_name]
    if macos_dir.is_dir():
        return sorted(p for p in macos_dir.iterdir() if p.is_file() and not p.name.startswith("."))
    return []


def _read_fat_binary_archs(handle, magic_be: int) -> list[str]:
    """Read architectures from a multi-architecture (Universal/Fat) Mach-O header."""
    endian = ">" if magic_be == 0xCAFEBABE else "<"
    header_tail = handle.read(4)
    if len(header_tail) < 4:
        return []

    arch_count = struct.unpack(f"{endian}I", header_tail)[0]
    if not 0 < arch_count <= 16:
        return []

    # Each fat_arch entry is 20 bytes on disk, starting with a 4-byte cputype.
    table = handle.read(arch_count * 20)
    if len(table) < arch_count * 20:
        return []

    archs: list[str] = []
    for idx in range(arch_count):
        cputype = struct.unpack_from(f"{endian}I", table, idx * 20)[0]
        arch_name = CPU_TYPE_NAMES.get(cputype)
        if arch_name and arch_name not in archs:
            archs.append(arch_name)
    return archs


def parse_macho_architectures(executable: Path) -> list[str]:
    """Inspect a Mach-O executable header directly to list its CPU architectures."""
    try:
        with executable.open("rb") as handle:
            magic_bytes = handle.read(4)
            if len(magic_bytes) < 4:
                return []

            magic_be = struct.unpack(">I", magic_bytes)[0]
            magic_le = struct.unpack("<I", magic_bytes)[0]

            if magic_be == 0xFEEDFACF or magic_le == 0xFEEDFACF:
                endian = ">" if magic_be == 0xFEEDFACF else "<"
                cputype_bytes = handle.read(4)
                if len(cputype_bytes) < 4:
                    return []
                cputype = struct.unpack(f"{endian}I", cputype_bytes)[0]
                return [CPU_TYPE_NAMES[cputype]] if cputype in CPU_TYPE_NAMES else []

            if magic_be in (0xCAFEBABE, 0xBEBAFECA):
                return _read_fat_binary_archs(handle, magic_be)
    except Exception:
        return []
    return []


def detect_bundle_architecture(bundle_path: Path, plist_data: dict | None = None) -> str:
    """Summarize a plugin bundle's CPU support as 'ARM', 'Intel', or 'ARM/Intel'."""
    archs: list[str] = []
    for exe in find_bundle_executables(bundle_path, plist_data=plist_data):
        for arch in parse_macho_architectures(exe):
            if arch not in archs:
                archs.append(arch)

    if not archs:
        return "arch unknown"

    has_arm = "arm64" in archs
    has_intel = "x86_64" in archs
    if has_arm and has_intel:
        return "ARM/Intel"
    if has_arm:
        return "ARM"
    if has_intel:
        return "Intel"
    return "+".join(archs)


def decode_packed_au_version(raw_int: object) -> str:
    """Decode an Audio Unit 32-bit packed version integer into 'major.minor.patch'."""
    if not isinstance(raw_int, int) or isinstance(raw_int, bool):
        return ""
    if not 0 <= raw_int <= 0xFFFFFFFF:
        return ""
    major = raw_int >> 16
    minor = (raw_int >> 8) & 0xFF
    patch = raw_int & 0xFF
    return f"{major}.{minor}.{patch}"


def extract_plist_version(bundle_path: Path, plist_data: dict) -> str:
    """Read the version string from a bundle's Info.plist, decoding packed AU versions."""
    short_v = str(plist_data.get("CFBundleShortVersionString", "")).strip()
    build_v = str(plist_data.get("CFBundleVersion", "")).strip()

    if bundle_path.suffix == ".component":
        for component in plist_data.get("AudioComponents", []):
            if not isinstance(component, dict):
                continue
            decoded = decode_packed_au_version(component.get("version"))
            raw_version_str = str(component.get("version", ""))
            if decoded:
                if short_v == raw_version_str:
                    short_v = decoded
                if build_v == raw_version_str:
                    build_v = decoded

    if short_v and build_v and short_v != build_v:
        return f"{short_v} ({build_v})"
    return short_v or build_v


def scan_plugin_bundles_by_format() -> dict[str, dict[str, list[Path]]]:
    """Scan standard macOS plugin folders and index bundles by format and normalized stem."""
    indexed: dict[str, dict[str, list[Path]]] = {fmt: {} for fmt in PLUGIN_DIRS_BY_FORMAT}

    for fmt, dirs in PLUGIN_DIRS_BY_FORMAT.items():
        for base_dir in dirs:
            if not base_dir.is_dir():
                continue
            for root_dir, dirnames, _ in os.walk(base_dir):
                subfolders_to_keep: list[str] = []
                for dirname in dirnames:
                    bundle_path = Path(root_dir) / dirname
                    if bundle_path.suffix in BUNDLE_SUFFIX_FORMATS:
                        key = normalize_name(bundle_path.stem)
                        if key:
                            bucket = indexed[fmt].setdefault(key, [])
                            if bundle_path not in bucket:
                                bucket.append(bundle_path)
                        # Do not walk inside a matched plugin bundle's internal directories.
                    else:
                        subfolders_to_keep.append(dirname)
                dirnames[:] = subfolders_to_keep

    return indexed


class PluginInspector:
    """Resolves project plugins against locally installed macOS bundles with caching."""

    def __init__(self) -> None:
        self._scanned_local = False
        self.bundles_by_format: dict[str, dict[str, list[Path]]] = {}
        self.plist_cache: dict[Path, dict] = {}
        self.version_cache: dict[Path, str] = {}
        self.arch_cache: dict[Path, str] = {}

    def _ensure_local_scan(self) -> None:
        if not self._scanned_local:
            self.bundles_by_format = scan_plugin_bundles_by_format()
            self._scanned_local = True

    def _get_plist(self, bundle: Path) -> dict:
        if bundle not in self.plist_cache:
            self.plist_cache[bundle] = read_plist_dict(bundle / "Contents" / "Info.plist")
        return self.plist_cache[bundle]

    def _get_bundle_version(self, bundle: Path) -> str:
        if bundle not in self.version_cache:
            self.version_cache[bundle] = extract_plist_version(bundle, self._get_plist(bundle))
        return self.version_cache[bundle]

    def _get_bundle_arch(self, bundle: Path) -> str:
        if bundle not in self.arch_cache:
            self.arch_cache[bundle] = detect_bundle_architecture(bundle, plist_data=self._get_plist(bundle))
        return self.arch_cache[bundle]

    def _find_matching_bundles(self, raw_names: list[str], details: list[str]) -> dict[str, list[Path]]:
        """Collect matching local bundles across AU, VST2, and VST3 from paths and name scan."""
        matched: dict[str, list[Path]] = {fmt: [] for fmt in FORMAT_ORDER}

        def record(fmt: str, path: Path) -> None:
            bucket = matched.setdefault(fmt, [])
            if path not in bucket:
                bucket.append(path)

        # First check any explicit bundle paths recorded in the project file.
        for detail in details:
            if not detail:
                continue
            detail_path = Path(detail)
            if detail_path.exists():
                for candidate in (detail_path, *detail_path.parents):
                    fmt = BUNDLE_SUFFIX_FORMATS.get(candidate.suffix)
                    if fmt and candidate.is_dir():
                        record(fmt, candidate)
                        break

        # Also search standard plugin folders so all installed formats are reported consistently.
        self._ensure_local_scan()
        lookup_keys = [key for raw_name in raw_names if (key := normalize_name(raw_name))]
        for key in lookup_keys:
            for fmt in FORMAT_ORDER:
                for bundle in self.bundles_by_format.get(fmt, {}).get(key, ()):
                    record(fmt, bundle)

        return matched

    def _best_format_summary(self, fmt: str, bundles: list[Path]) -> str:
        """Pick the highest-version bundle for a format and return '[FMT: vX.Y - Arch]'."""
        best_ver = ""
        best_arch = "arch unknown"
        for bundle in bundles:
            ver = self._get_bundle_version(bundle)
            arch = self._get_bundle_arch(bundle)
            if not best_ver or version_sort_key(ver) > version_sort_key(best_ver):
                best_ver = ver
                best_arch = arch

        ver_label = format_version_tag(best_ver) if best_ver else "version unknown"
        return f"[{fmt}: {ver_label} - {best_arch}]"

    def _format_with_local_info(self, title: str, raw_names: list[str], details: list[str]) -> str:
        bundles_by_fmt = self._find_matching_bundles(raw_names, details)
        format_summaries = [
            self._best_format_summary(fmt, bundles_by_fmt.get(fmt, ()))
            for fmt in FORMAT_ORDER
            if bundles_by_fmt.get(fmt)
        ]
        if not format_summaries:
            return f"{title} | no local match found"
        return f"{title} | local: {' '.join(format_summaries)}"

    def _group_project_plugins(self, raw_plugins: list[dict]) -> list[dict]:
        """Deduplicate plugin occurrences sharing the same display name and project version."""
        grouped: dict[tuple[str, str], dict] = {}
        ordered_keys: list[tuple[str, str]] = []

        for raw in raw_plugins:
            key = (raw["name"], raw["xml_version"])
            if key not in grouped:
                grouped[key] = {
                    "name": raw["name"],
                    "xml_version": raw["xml_version"],
                    "formats": [],
                    "any_enabled": False,
                    "instance_count": 0,
                    "raw_names": [],
                    "details": [],
                }
                ordered_keys.append(key)

            entry = grouped[key]
            entry["instance_count"] += 1
            if raw["format"] and raw["format"] not in entry["formats"]:
                entry["formats"].append(raw["format"])
            if raw["enabled"]:
                entry["any_enabled"] = True
            if raw["raw_name"] and raw["raw_name"] not in entry["raw_names"]:
                entry["raw_names"].append(raw["raw_name"])
            if raw["detail"] and raw["detail"] not in entry["details"]:
                entry["details"].append(raw["detail"])

        return [grouped[key] for key in ordered_keys]

    def format_plugin_lines(self, raw_plugins: list[dict], show_local: bool = False) -> list[str]:
        """Group matching project plugins and format one line per unique plugin entry."""
        plugin_lines: list[str] = []
        for entry in self._group_project_plugins(raw_plugins):
            title = format_project_plugin_title(
                entry["name"],
                entry["xml_version"],
                entry["formats"],
                entry["any_enabled"],
                entry["instance_count"],
            )
            if show_local:
                plugin_lines.append(self._format_with_local_info(title, entry["raw_names"], entry["details"]))
            else:
                plugin_lines.append(title)
        return plugin_lines


# ---------------------------------------------------------------------------
# Folder discovery & CLI entry point
# ---------------------------------------------------------------------------

def parse_cli_args() -> argparse.Namespace:
    """Parse command-line arguments for the CLI."""
    parser = argparse.ArgumentParser(description="List plugins used in Ableton .als files.")
    parser.add_argument("target", type=Path, help="Path to an .als file or a root folder containing Ableton projects")
    parser.add_argument(
        "--show-local",
        action="store_true",
        help="Inspect and display locally installed plugin version, format, and architecture",
    )
    parser.add_argument(
        "--show-devices",
        action="store_true",
        help="Also list native Ableton devices used in each project after a blank line",
    )
    return parser.parse_args()


def pick_most_recent_file(files: list[Path]) -> Path:
    """Return the file with the most recent modification time (st_mtime)."""
    return max(files, key=lambda path: path.stat().st_mtime)


def group_als_by_folder(root_dir: Path) -> list[tuple[str, list[Path]]]:
    """Find .als files recursively (excluding Backup folders and AppleDouble '._' files)."""
    by_folder: dict[Path, list[Path]] = {}
    for als_path in root_dir.rglob("*.als"):
        if als_path.name.startswith("._"):
            continue
        if any(part.lower() == "backup" for part in als_path.relative_to(root_dir).parts):
            continue
        by_folder.setdefault(als_path.parent, []).append(als_path)

    return [(folder.name, files) for folder, files in sorted(by_folder.items())]


def build_scan_candidates(target: Path) -> list[tuple[str, Path | None, list[Path] | None]]:
    """Build (label, single_file, folder_files) items from a single .als file or project folder."""
    if target.is_file():
        return [(target.name, target, None)]
    folder_groups = group_als_by_folder(target)
    return [(folder_name, None, files) for folder_name, files in folder_groups]


def select_als_for_candidate(
    single_file: Path | None,
    folder_files: list[Path] | None,
) -> tuple[Path, int]:
    """Choose the .als file to inspect and return (als_path, als_count_in_folder)."""
    if single_file is not None:
        return single_file, 1
    assert folder_files is not None
    return pick_most_recent_file(folder_files), len(folder_files)


def _print_project_report(
    als_path: Path,
    count: int,
    live_ver: str,
    plugin_lines: list[str],
    device_lines: list[str],
    show_devices: bool,
) -> None:
    """Print the project summary header, indented plugin lines, and optional native devices."""
    latest_note = f" (latest of {count} .als in folder)" if count > 1 else ""
    noun = "plugin" if len(plugin_lines) == 1 else "plugins"
    print(f"{als_path.name}{latest_note} | {live_ver} | {len(plugin_lines)} {noun}")
    for line in plugin_lines:
        print(f"  {line}")
    if show_devices and device_lines:
        print()
        for line in device_lines:
            print(f"  {line}")
    print(flush=True)


def inspect_and_print_candidate(
    inspector: PluginInspector,
    label: str,
    single_file: Path | None,
    folder_files: list[Path] | None,
    show_local: bool,
    show_devices: bool,
) -> None:
    """Inspect one project candidate and print its report, warning on unreadable files."""
    try:
        als_path, count = select_als_for_candidate(single_file, folder_files)
        live_ver, raw_plugins, raw_devices = parse_als_project(als_path)
        plugin_lines = inspector.format_plugin_lines(raw_plugins, show_local=show_local)
        device_lines = format_native_device_lines(raw_devices) if show_devices else []
    except Exception as exc:
        print(f"Warning: Could not read {label} ({exc})", file=sys.stderr)
        return

    _print_project_report(als_path, count, live_ver, plugin_lines, device_lines, show_devices)


def main() -> None:
    args = parse_cli_args()
    target = args.target.expanduser().resolve()
    if not target.exists():
        sys.exit(f"Path not found: {target}")

    candidates = build_scan_candidates(target)
    if not candidates:
        print(f"No .als files found under: {target}")
        return

    inspector = PluginInspector()
    for label, single_file, folder_files in candidates:
        inspect_and_print_candidate(
            inspector=inspector,
            label=label,
            single_file=single_file,
            folder_files=folder_files,
            show_local=args.show_local,
            show_devices=args.show_devices,
        )


if __name__ == "__main__":
    main()