#!/usr/bin/env python3
"""List plugins used in Ableton Live (.als) projects, with optional local bundle inspection."""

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


VERSION_TAGS = ("Version", "PluginVersion", "Revision", "SubVersion", "Build", "ProductVersion")
INFO_TAGS = ("Vst3PluginInfo", "VstPluginInfo", "AuPluginInfo", "PluginDesc")
DEVICE_FORMATS = {"PluginDevice": "VST2", "Vst3PluginDevice": "VST3", "AuPluginDevice": "AU"}
INFO_TAG_FORMATS = {"Vst3PluginInfo": "VST3", "VstPluginInfo": "VST2", "AuPluginInfo": "AU"}
BUNDLE_SUFFIX_FORMATS = {".vst3": "VST3", ".vst": "VST2", ".component": "AU"}
FORMAT_ORDER = ("AU", "VST2", "VST3")

PLUGIN_DIRS_BY_FORMAT: dict[str, tuple[Path, ...]] = {
    "VST3": (Path("/Library/Audio/Plug-Ins/VST3"), Path.home() / "Library/Audio/Plug-Ins/VST3"),
    "VST2": (Path("/Library/Audio/Plug-Ins/VST"), Path.home() / "Library/Audio/Plug-Ins/VST"),
    "AU": (Path("/Library/Audio/Plug-Ins/Components"), Path.home() / "Library/Audio/Plug-Ins/Components"),
}
CPU_TYPE_NAMES = {0x01000007: "x86_64", 0x0100000C: "arm64"}


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def format_version(ver: str) -> str:
    cleaned = ver.strip()
    if not cleaned:
        return ""
    return cleaned if cleaned.lower().startswith("v") else f"v{cleaned}"


def version_sort_key(ver_str: str) -> tuple[tuple[int, ...], str]:
    nums = tuple(int(n) for n in re.findall(r"\d+", ver_str))
    return (nums, ver_str.strip())


def find_xml_value(parent: ET.Element, tags: tuple[str, ...]) -> str:
    for tag in tags:
        for el in parent.iter(tag):
            val = el.attrib.get("Value", "").strip() or (el.text or "").strip()
            if val:
                return val
    return ""


def is_device_enabled(elem: ET.Element) -> bool:
    for tag in ("On", "IsOn"):
        on_el = elem.find(f"./{tag}")
        if on_el is None:
            continue
        manual = on_el.find("./Manual")
        raw_val = (
            (manual.attrib.get("Value", "") if manual is not None else "")
            or on_el.attrib.get("Value", "")
            or (on_el.text or "")
        ).strip().lower()
        if raw_val in ("false", "0", "off", "no"):
            return False
        if raw_val in ("true", "1", "on", "yes"):
            return True
    return True


def extract_live_version(root: ET.Element) -> str:
    creator = root.attrib.get("Creator", "").strip()
    if creator:
        return creator
    live_tag_val = find_xml_value(root, ("LiveVersion", "Creator"))
    if live_tag_val:
        return live_tag_val

    attrs = root.attrib
    parts = [attrs.get(k, "").strip() for k in ("MajorVersion", "MinorVersion", "PatchVersion")]
    return (
        ".".join(p for p in parts if p)
        or attrs.get("Version", "").strip()
        or find_xml_value(root, ("Version",))
        or "version unknown"
    )


def format_display_name(raw_name: str, vendor: str) -> str:
    name = raw_name.strip() or "(unknown)"
    company = vendor.strip()
    if company and name != "(unknown)" and not name.lower().startswith(company.lower()):
        return f"{company} {name}"
    return name


def format_formats_tag(formats: list[str]) -> str:
    ordered = [fmt for fmt in FORMAT_ORDER if fmt in formats]
    extras = sorted({fmt for fmt in formats if fmt not in FORMAT_ORDER})
    return f"[{', '.join(ordered + extras)}]" if (ordered or extras) else ""


def format_project_title(name: str, xml_version: str, formats: list[str], any_enabled: bool) -> str:
    ver = format_version(xml_version)
    base = f"{name} {ver}" if ver else name
    fmt_tag = format_formats_tag(formats)
    if fmt_tag:
        base = f"{base} {fmt_tag}"
    return base if any_enabled else f"{base} [disabled]"


def _extract_plugin_info(elem: ET.Element, base_fmt: str) -> dict | None:
    fmt = next((f for tag, f in INFO_TAG_FORMATS.items() if elem.find(f".//{tag}") is not None), base_fmt)
    info = next((elem.find(f".//{t}") for t in INFO_TAGS if elem.find(f".//{t}") is not None), elem)

    raw_name = find_xml_value(info, ("PlugName", "Name")) or find_xml_value(elem, ("UserName",))
    vendor = find_xml_value(info, ("Vendor", "Manufacturer"))
    name = format_display_name(raw_name, vendor)
    detail = find_xml_value(info, ("Path", "FilePath") if fmt == "VST2" else ("Vendor", "Manufacturer"))

    if name == "(unknown)" and not detail:
        return None
    return {
        "format": fmt,
        "name": name,
        "raw_name": raw_name.strip() or name,
        "xml_version": find_xml_value(info, VERSION_TAGS),
        "detail": detail,
        "enabled": is_device_enabled(elem),
    }


def parse_als(als_path: Path) -> tuple[str, list[dict]]:
    raw = als_path.read_bytes()
    try:
        xml_bytes = gzip.decompress(raw)
    except gzip.BadGzipFile:
        xml_bytes = raw

    root = ET.fromstring(xml_bytes)
    live_version = extract_live_version(root)
    plugins = [
        plugin
        for elem in root.iter()
        if (base_fmt := DEVICE_FORMATS.get(elem.tag))
        and (plugin := _extract_plugin_info(elem, base_fmt)) is not None
    ]
    return live_version, plugins


def read_plist(plist_path: Path) -> dict:
    try:
        with plist_path.open("rb") as f:
            data = plistlib.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_bundle_executables(bundle_path: Path, plist_data: dict | None = None) -> list[Path]:
    if not bundle_path.exists():
        return []
    if bundle_path.is_file():
        return [bundle_path]

    for candidate in (bundle_path, *bundle_path.parents):
        if candidate.suffix in BUNDLE_SUFFIX_FORMATS and candidate.is_dir():
            bundle_path = candidate
            break

    info = plist_data if plist_data is not None else read_plist(bundle_path / "Contents" / "Info.plist")
    macos_dir = bundle_path / "Contents" / "MacOS"
    exec_name = str(info.get("CFBundleExecutable", "")).strip()
    if exec_name and (macos_dir / exec_name).is_file():
        return [macos_dir / exec_name]
    if macos_dir.is_dir():
        return sorted(p for p in macos_dir.iterdir() if p.is_file() and not p.name.startswith("."))
    return []


def _parse_macho_archs(exe: Path) -> list[str]:
    try:
        with exe.open("rb") as f:
            header = f.read(8)
            if len(header) < 8:
                return []

            magic_be = struct.unpack(">I", header[:4])[0]
            magic_le = struct.unpack("<I", header[:4])[0]

            if magic_be == 0xFEEDFACF or magic_le == 0xFEEDFACF:
                endian = ">" if magic_be == 0xFEEDFACF else "<"
                cputype = struct.unpack(f"{endian}I", header[4:8])[0]
                return [CPU_TYPE_NAMES[cputype]] if cputype in CPU_TYPE_NAMES else []

            if magic_be in (0xCAFEBABE, 0xBEBAFECA):
                endian = ">" if magic_be == 0xCAFEBABE else "<"
                count = struct.unpack(f"{endian}I", header[4:8])[0]
                if not 0 < count <= 16:
                    return []
                table_bytes = f.read(count * 20)
                if len(table_bytes) < count * 20:
                    return []
                archs: list[str] = []
                for i in range(count):
                    cputype = struct.unpack_from(f"{endian}I", table_bytes, i * 20)[0]
                    name = CPU_TYPE_NAMES.get(cputype)
                    if name and name not in archs:
                        archs.append(name)
                return archs
    except Exception:
        return []
    return []


def detect_bundle_arch(bundle_path: Path, plist_data: dict | None = None) -> str:
    archs: list[str] = []
    for exe in get_bundle_executables(bundle_path, plist_data=plist_data):
        for arch in _parse_macho_archs(exe):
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


def extract_plist_version(bundle_path: Path, data: dict) -> str:
    short_v = str(data.get("CFBundleShortVersionString", "")).strip()
    build_v = str(data.get("CFBundleVersion", "")).strip()

    # Decode packed Audio Unit versions.
    if bundle_path.suffix == ".component":
        for component in data.get("AudioComponents", []):
            if not isinstance(component, dict):
                continue
            version = component.get("version")

            if isinstance(version, int) and not isinstance(version, bool) and 0 <= version <= 0xFFFFFFFF:
                decoded = (
                    f"{version >> 16}."
                    f"{(version >> 8) & 0xFF}."
                    f"{version & 0xFF}"
                )

                if short_v == str(version):
                    short_v = decoded

                if build_v == str(version):
                    build_v = decoded

    if short_v and build_v and short_v != build_v:
        return f"{short_v} ({build_v})"

    return short_v or build_v


def scan_plugin_bundles_by_format() -> dict[str, dict[str, list[Path]]]:
    by_fmt: dict[str, dict[str, list[Path]]] = {fmt: {} for fmt in PLUGIN_DIRS_BY_FORMAT}
    for fmt, dirs in PLUGIN_DIRS_BY_FORMAT.items():
        for base_dir in dirs:
            if not base_dir.is_dir():
                continue
            for root_dir, dirnames, _ in os.walk(base_dir):
                kept_dirs: list[str] = []
                for dirname in dirnames:
                    full_path = Path(root_dir) / dirname
                    if full_path.suffix in BUNDLE_SUFFIX_FORMATS:
                        key = normalize(full_path.stem)
                        if key:
                            bucket = by_fmt[fmt].setdefault(key, [])
                            if full_path not in bucket:
                                bucket.append(full_path)
                    else:
                        kept_dirs.append(dirname)
                dirnames[:] = kept_dirs
    return by_fmt


class PluginInspector:
    def __init__(self) -> None:
        self._scanned = False
        self.bundles_by_format: dict[str, dict[str, list[Path]]] = {}
        self.plist_cache: dict[Path, dict] = {}
        self.plist_ver_cache: dict[Path, str] = {}
        self.arch_cache: dict[Path, str] = {}

    def _ensure_bundles(self) -> None:
        if not self._scanned:
            self.bundles_by_format = scan_plugin_bundles_by_format()
            self._scanned = True

    def _get_plist(self, bundle: Path) -> dict:
        if bundle not in self.plist_cache:
            self.plist_cache[bundle] = read_plist(bundle / "Contents" / "Info.plist")
        return self.plist_cache[bundle]

    def _get_bundle_version(self, bundle: Path) -> str:
        if bundle not in self.plist_ver_cache:
            self.plist_ver_cache[bundle] = extract_plist_version(bundle, self._get_plist(bundle))
        return self.plist_ver_cache[bundle]

    def _get_bundle_arch(self, bundle: Path) -> str:
        if bundle not in self.arch_cache:
            self.arch_cache[bundle] = detect_bundle_arch(bundle, plist_data=self._get_plist(bundle))
        return self.arch_cache[bundle]

    def _bundles_by_format_for_plugin(self, raw_names: list[str], details: list[str]) -> dict[str, list[Path]]:
        found: dict[str, list[Path]] = {fmt: [] for fmt in FORMAT_ORDER}

        def add_bundle(fmt: str, path: Path) -> None:
            bucket = found.setdefault(fmt, [])
            if path not in bucket:
                bucket.append(path)

        for detail in details:
            if not detail:
                continue
            dpath = Path(detail)
            if dpath.exists():
                for candidate in (dpath, *dpath.parents):
                    fmt = BUNDLE_SUFFIX_FORMATS.get(candidate.suffix)
                    if fmt and candidate.is_dir():
                        add_bundle(fmt, candidate)
                        break

        self._ensure_bundles()
        keys = [k for raw_name in raw_names if (k := normalize(raw_name))]
        for key in keys:
            for fmt in FORMAT_ORDER:
                for bundle in self.bundles_by_format.get(fmt, {}).get(key, ()):
                    add_bundle(fmt, bundle)

        return found

    def _format_local_summary(self, title: str, raw_names: list[str], details: list[str]) -> str:
        bundles_by_fmt = self._bundles_by_format_for_plugin(raw_names, details)
        parts: list[str] = []

        for fmt in FORMAT_ORDER:
            bundles = bundles_by_fmt.get(fmt, ())
            if not bundles:
                continue
            best_ver = ""
            best_arch = "arch unknown"
            for bundle in bundles:
                ver = self._get_bundle_version(bundle)
                arch = self._get_bundle_arch(bundle)
                if not best_ver or version_sort_key(ver) > version_sort_key(best_ver):
                    best_ver = ver
                    best_arch = arch

            ver_display = format_version(best_ver) if best_ver else "version unknown"
            parts.append(f"[{fmt}: {ver_display} - {best_arch}]")

        if not parts:
            return f"{title} | no local match found"
        return f"{title} | local: {' '.join(parts)}"

    def resolve_project(self, raw_plugins: list[dict], show_local: bool = False) -> list[str]:
        grouped: dict[tuple[str, str], dict] = {}
        order: list[tuple[str, str]] = []

        for raw in raw_plugins:
            key = (raw["name"], raw["xml_version"])
            if key not in grouped:
                grouped[key] = {
                    "name": raw["name"],
                    "xml_version": raw["xml_version"],
                    "formats": [],
                    "any_enabled": False,
                    "raw_names": [],
                    "details": [],
                }
                order.append(key)

            entry = grouped[key]
            if raw["format"] and raw["format"] not in entry["formats"]:
                entry["formats"].append(raw["format"])
            if raw["enabled"]:
                entry["any_enabled"] = True
            if raw["raw_name"] and raw["raw_name"] not in entry["raw_names"]:
                entry["raw_names"].append(raw["raw_name"])
            if raw["detail"] and raw["detail"] not in entry["details"]:
                entry["details"].append(raw["detail"])

        lines: list[str] = []
        for key in order:
            entry = grouped[key]
            title = format_project_title(
                entry["name"],
                entry["xml_version"],
                entry["formats"],
                entry["any_enabled"],
            )
            if not show_local:
                lines.append(title)
            else:
                lines.append(self._format_local_summary(title, entry["raw_names"], entry["details"]))

        return lines


def group_als_by_folder(root_dir: Path) -> list[tuple[str, list[Path]]]:
    by_folder: dict[Path, list[Path]] = {}
    for als in root_dir.rglob("*.als"):
        if als.name.startswith("._"):
            continue
        if any(part.lower() == "backup" for part in als.relative_to(root_dir).parts):
            continue
        by_folder.setdefault(als.parent, []).append(als)

    return [(folder.name, files) for folder, files in sorted(by_folder.items())]


def main() -> None:
    parser = argparse.ArgumentParser(description="List plugins used in Ableton .als files.")
    parser.add_argument("target", type=Path, help="Path to an .als file or a root folder containing Ableton projects")
    parser.add_argument(
        "--show-local",
        action="store_true",
        help="Inspect and display locally installed plugin version, format, and architecture",
    )
    args = parser.parse_args()

    target = args.target.expanduser().resolve()
    if not target.exists():
        sys.exit(f"Path not found: {target}")

    if target.is_file():
        candidates: list[tuple[str, Path | None, list[Path] | None]] = [(target.name, target, None)]
    else:
        folder_groups = group_als_by_folder(target)
        if not folder_groups:
            print(f"No .als files found under: {target}")
            return
        candidates = [(folder_name, None, files) for folder_name, files in folder_groups]

    inspector = PluginInspector()
    for label, single_file, folder_files in candidates:
        try:
            if single_file is not None:
                als_path = single_file
                count = 1
            else:
                assert folder_files is not None
                als_path = max(folder_files, key=lambda p: p.stat().st_mtime)
                count = len(folder_files)

            live_ver, raw_plugins = parse_als(als_path)
            lines = inspector.resolve_project(raw_plugins, show_local=args.show_local)
        except Exception as exc:
            print(f"Warning: Could not read {label} ({exc})", file=sys.stderr)
            continue

        note = f" (latest of {count} .als in folder)" if count > 1 else ""
        plugin_word = "plugin" if len(lines) == 1 else "plugins"
        print(f"{als_path.name}{note} | {live_ver} | {len(lines)} {plugin_word}")
        for line in lines:
            print(f"  {line}")
        print(flush=True)


if __name__ == "__main__":
    main()