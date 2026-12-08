#!/usr/bin/env python3
"""List plugins in Ableton Live (.als) projects, including versions and macOS CPU architectures"""

import argparse
import gzip
from pathlib import Path
import plistlib
import re
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET


VERSION_TAGS = ("Version", "PluginVersion", "Revision", "SubVersion", "Build", "ProductVersion")
DEVICE_FORMATS = {
    "PluginDevice": "VST2",
    "Vst3PluginDevice": "VST3",
    "AuPluginDevice": "AU",
}
INFO_TAG_FORMATS = {
    "Vst3PluginInfo": "VST3",
    "VstPluginInfo": "VST2",
    "AuPluginInfo": "AU",
}
PLUGIN_DIRS_BY_FORMAT: dict[str, tuple[Path, ...]] = {
    "VST3": (
        Path("/Library/Audio/Plug-Ins/VST3"),
        Path.home() / "Library/Audio/Plug-Ins/VST3",
    ),
    "VST2": (
        Path("/Library/Audio/Plug-Ins/VST"),
        Path.home() / "Library/Audio/Plug-Ins/VST",
    ),
    "AU": (
        Path("/Library/Audio/Plug-Ins/Components"),
        Path.home() / "Library/Audio/Plug-Ins/Components",
    ),
}
OS_VERSION_PREFIXES = tuple(f"{n}." for n in (*range(10, 21), 26, 27))
MAX_BINARY_BYTES = 50 * 1024 * 1024  # 50 MB cap for binary strings fallback

CPU_TYPE_NAMES = {
    0x01000007: "x86_64",
    0x0100000C: "arm64",
}


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _fmt_ver(ver: str) -> str:
    v = ver.strip()
    if not v:
        return ""
    return v if v.lower().startswith("v") else f"v{v}"


def _format_title(name: str, xml_version: str) -> str:
    proj_ver_fmt = _fmt_ver(xml_version)
    return f"{name} {proj_ver_fmt}" if proj_ver_fmt else name


def _version_sort_key(ver_str: str) -> tuple[tuple[int, ...], str]:
    """Build a comparable version key from a version string like '6.0.4.6366 (123)'."""
    cleaned = re.sub(r"\s*\[[^\]]+\]\s*$", "", ver_str).strip()
    nums = tuple(int(n) for n in re.findall(r"\d+", cleaned))
    return (nums, cleaned)


def find_xml_value(parent: ET.Element, tags: tuple[str, ...]) -> str:
    for tag in tags:
        for el in parent.iter(tag):
            val = el.attrib.get("Value", "").strip() or (el.text or "").strip()
            if val:
                return val
    return ""


def _is_device_enabled(elem: ET.Element) -> bool:
    """Return False if an Ableton device has an explicit On/IsOn parameter set to false."""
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


def read_plist(plist_path: Path) -> dict:
    try:
        with plist_path.open("rb") as f:
            return plistlib.load(f)
    except Exception:
        return {}


def get_bundle_executables(bundle_path: Path) -> list[Path]:
    if not bundle_path.exists():
        return []
    if bundle_path.is_file():
        return [bundle_path]

    for candidate in (bundle_path, *bundle_path.parents):
        if candidate.suffix in (".vst3", ".vst", ".component") and candidate.is_dir():
            bundle_path = candidate
            break

    macos_dir = bundle_path / "Contents" / "MacOS"
    exec_name = str(read_plist(bundle_path / "Contents" / "Info.plist").get("CFBundleExecutable", "")).strip()

    if exec_name and (macos_dir / exec_name).is_file():
        return [macos_dir / exec_name]
    if macos_dir.is_dir():
        return sorted(p for p in macos_dir.iterdir() if p.is_file() and not p.name.startswith("."))
    return []


def _parse_macho_archs(exe: Path) -> list[str]:
    """Read Mach-O CPU architectures directly from the binary header without external tools."""
    try:
        with exe.open("rb") as f:
            header = f.read(8)
            if len(header) < 8:
                return []

            magic_be = struct.unpack(">I", header[:4])[0]
            magic_le = struct.unpack("<I", header[:4])[0]

            # 64-bit Mach-O: magic (4B) + cputype (4B)
            if magic_be == 0xFEEDFACF:
                cputype = struct.unpack(">I", header[4:8])[0]
                name = CPU_TYPE_NAMES.get(cputype)
                return [name] if name else []
            if magic_le == 0xFEEDFACF:
                cputype = struct.unpack("<I", header[4:8])[0]
                name = CPU_TYPE_NAMES.get(cputype)
                return [name] if name else []

            # Universal / Fat binary: magic (4B) + nfat_arch (4B)
            if magic_be in (0xCAFEBABE, 0xBEBAFECA):
                endian = ">" if magic_be == 0xCAFEBABE else "<"
                count = struct.unpack(f"{endian}I", header[4:8])[0]
                if count == 0 or count > 16:
                    return []
                table_bytes = f.read(count * 20)
                if len(table_bytes) < count * 20:
                    return []
                archs = []
                for i in range(count):
                    cputype = struct.unpack_from(f"{endian}I", table_bytes, i * 20)[0]
                    name = CPU_TYPE_NAMES.get(cputype)
                    if name and name not in archs:
                        archs.append(name)
                return archs
    except Exception:
        return []
    return []


def detect_bundle_arch(bundle_path: Path) -> tuple[str, bool]:
    archs = []
    for exe in get_bundle_executables(bundle_path):
        for arch in _parse_macho_archs(exe):
            if arch not in archs:
                archs.append(arch)

    if not archs:
        return "", False
    if "arm64" in archs and "x86_64" in archs:
        return "ARM/Intel", False
    if "arm64" in archs:
        return "ARM only", False
    if "x86_64" in archs:
        return "Intel only", True
    return "+".join(archs), False


def read_plist_version(plist_path: Path) -> str:
    data = read_plist(plist_path)
    short_v = str(data.get("CFBundleShortVersionString", "")).strip()
    build_v = str(data.get("CFBundleVersion", "")).strip()
    if short_v and build_v and short_v != build_v:
        return f"{short_v} ({build_v})"
    return short_v or build_v


def read_binary_version(bundle_path: Path) -> str:
    for exe in get_bundle_executables(bundle_path):
        try:
            if exe.stat().st_size > MAX_BINARY_BYTES:
                continue
            text = subprocess.check_output(["strings", str(exe)], stderr=subprocess.DEVNULL, text=True, errors="ignore")
            for line in text.splitlines():
                if re.search(r"\b(ver|version|v)\b", line, re.IGNORECASE):
                    m = re.search(r"\b[vV]?(\d+\.\d+(?:\.\d+){0,2})\b", line)
                    if m and not m.group(1).startswith(OS_VERSION_PREFIXES):
                        return f"{m.group(1)} [bin]"
            for ver in re.findall(r"\b[vV]?(\d+\.\d+(?:\.\d+){0,2})\b", text):
                if not ver.startswith(OS_VERSION_PREFIXES):
                    return f"{ver} [bin]"
        except Exception:
            continue
    return ""


def query_pkg_version(norm_name: str) -> str:
    if len(norm_name) < 4:
        return ""
    try:
        pkgs = subprocess.check_output(["pkgutil", "--pkgs"], stderr=subprocess.DEVNULL, text=True).splitlines()
    except Exception:
        return ""

    for pkg in pkgs:
        pnorm = normalize(pkg)
        if len(pnorm) >= 4 and (norm_name in pnorm or pnorm in norm_name):
            try:
                info = subprocess.check_output(["pkgutil", "--pkg-info", pkg], stderr=subprocess.DEVNULL, text=True)
                m = re.search(r"(?im)^version:\s*(.+)$", info)
                if m and m.group(1).strip():
                    return f"{m.group(1).strip()} [pkg]"
            except Exception:
                continue
    return ""


def scan_plugin_bundles_by_format() -> dict[str, dict[str, list[Path]]]:
    """Return {fmt: {normalized_stem: [bundle_path, ...]}}."""
    by_fmt: dict[str, dict[str, list[Path]]] = {fmt: {} for fmt in PLUGIN_DIRS_BY_FORMAT}

    for fmt, dirs in PLUGIN_DIRS_BY_FORMAT.items():
        for base_dir in dirs:
            if not base_dir.is_dir():
                continue
            for bundle in base_dir.rglob("*"):
                if bundle.suffix in (".vst3", ".vst", ".component") and bundle.is_dir():
                    key = normalize(bundle.stem)
                    if not key:
                        continue
                    bucket = by_fmt[fmt].setdefault(key, [])
                    if bundle not in bucket:
                        bucket.append(bundle)
    return by_fmt


def _infer_format(elem: ET.Element, default_fmt: str) -> str:
    for tag, fmt in INFO_TAG_FORMATS.items():
        if elem.find(f".//{tag}") is not None:
            return fmt
    return default_fmt


def _format_display_name(raw_name: str, vendor: str) -> str:
    name = raw_name.strip() or "(unknown)"
    company = vendor.strip()
    if company and name != "(unknown)":
        if not name.lower().startswith(company.lower()):
            return f"{company} {name}"
    return name


def parse_als(als_path: Path) -> tuple[str, list[dict]]:
    raw = als_path.read_bytes()
    try:
        xml_bytes = gzip.decompress(raw)
    except gzip.BadGzipFile:
        xml_bytes = raw

    root = ET.fromstring(xml_bytes)
    live_version = extract_live_version(root)
    plugins = []

    for elem in root.iter():
        base_fmt = DEVICE_FORMATS.get(elem.tag)
        if not base_fmt:
            continue

        if not _is_device_enabled(elem):
            continue

        fmt = _infer_format(elem, base_fmt)
        info = next(
            (elem.find(f".//{t}") for t in ("Vst3PluginInfo", "VstPluginInfo", "AuPluginInfo", "PluginDesc")
             if elem.find(f".//{t}") is not None),
            elem,
        )
        raw_name = find_xml_value(info, ("PlugName", "Name")) or find_xml_value(elem, ("UserName",))
        vendor = find_xml_value(info, ("Vendor", "Manufacturer")) or find_xml_value(elem, ("Vendor", "Manufacturer"))
        name = _format_display_name(raw_name, vendor)

        detail_tags = ("Path", "FilePath") if fmt == "VST2" else ("Vendor", "Manufacturer")
        detail = find_xml_value(info, detail_tags)

        if name != "(unknown)" or detail:
            plugins.append({
                "format": fmt,
                "name": name,
                "lookup_name": raw_name.strip() or name,
                "xml_version": find_xml_value(info, VERSION_TAGS),
                "detail": detail,
            })

    return live_version, plugins


def _match_bundles_for_format(fmt_bundles: dict[str, list[Path]], key: str) -> list[Path]:
    """Find exact normalized matches within a single format."""
    if not key or key not in fmt_bundles:
        return []
    return list(fmt_bundles[key])


class PluginInspector:
    def __init__(self) -> None:
        self._scanned = False
        self.bundles_by_format: dict[str, dict[str, list[Path]]] = {}
        self.plist_ver_cache: dict[Path, str] = {}
        self.pkg_cache: dict[str, str] = {}
        self.bin_cache: dict[Path, str] = {}
        self.arch_cache: dict[Path, tuple[str, bool]] = {}

    def _ensure_bundles(self) -> None:
        if not self._scanned:
            self.bundles_by_format = scan_plugin_bundles_by_format()
            self._scanned = True

    def _find_bundles_with_format(self, fmt: str, name: str, detail: str) -> tuple[str, list[Path]]:
        if detail:
            dpath = Path(detail)
            if dpath.exists():
                for candidate in (dpath, *dpath.parents):
                    if candidate.suffix in (".vst3", ".vst", ".component") and candidate.is_dir():
                        detected_fmt = (
                            "VST3" if candidate.suffix == ".vst3"
                            else "VST2" if candidate.suffix == ".vst"
                            else "AU" if candidate.suffix == ".component"
                            else fmt
                        )
                        return detected_fmt, [candidate]
                if dpath.is_file():
                    return fmt, [dpath]

        self._ensure_bundles()
        key = normalize(name)

        if fmt in ("VST2", "VST3"):
            vst2_matches = _match_bundles_for_format(self.bundles_by_format.get("VST2", {}), key)
            vst3_matches = _match_bundles_for_format(self.bundles_by_format.get("VST3", {}), key)
            if vst2_matches and vst3_matches:
                return "VST2/VST3", vst2_matches + vst3_matches
            if vst3_matches:
                return "VST3", vst3_matches
            if vst2_matches:
                return "VST2", vst2_matches
            return fmt, []

        fmt_map = self.bundles_by_format.get(fmt, {})
        return fmt, _match_bundles_for_format(fmt_map, key)

    def _get_bundle_version(self, bundle: Path, norm_name: str) -> str:
        if bundle not in self.plist_ver_cache:
            self.plist_ver_cache[bundle] = read_plist_version(bundle / "Contents" / "Info.plist")
        ver = self.plist_ver_cache[bundle]
        if ver:
            return ver

        if norm_name:
            if norm_name not in self.pkg_cache:
                self.pkg_cache[norm_name] = query_pkg_version(norm_name)
            if self.pkg_cache[norm_name]:
                return self.pkg_cache[norm_name]

        if bundle not in self.bin_cache:
            self.bin_cache[bundle] = read_binary_version(bundle)
        return self.bin_cache[bundle]

    def _build_line(
        self,
        name: str,
        xml_version: str,
        local_version: str,
        fmt: str,
        arch: str,
        found_locally: bool,
    ) -> str:
        title = _format_title(name, xml_version)
        if not found_locally:
            return f"{title} | not found locally"

        local_ver_fmt = _fmt_ver(local_version)
        local_part = f"local: {local_ver_fmt}" if local_ver_fmt else "local: version unknown"
        arch_part = arch if arch else "arch unknown"

        return f"{title} | {local_part} - {fmt} - {arch_part}"

    def resolve_project(self, raw_plugins: list[dict], show_local: bool = False) -> list[dict]:
        unique: list[dict] = []
        seen: set[tuple] = set()
        index_by_plugin: dict[tuple[str, str, str], int] = {}

        for p in raw_plugins:
            name = p["name"]
            proj_ver_fmt = _fmt_ver(p["xml_version"])
            project_label = _format_title(name, p["xml_version"])

            if not show_local:
                entry = {
                    "name": name,
                    "project_label": project_label,
                    "line": project_label,
                    "_raw_local_ver": "",
                }
                sig = (name, project_label)
                if sig not in seen:
                    seen.add(sig)
                    unique.append(entry)
                continue

            lookup_name = p.get("lookup_name", name)
            norm_name = normalize(lookup_name)
            resolved_fmt, bundles = self._find_bundles_with_format(p["format"], lookup_name, p["detail"])

            if not bundles:
                line = self._build_line(
                    name=name,
                    xml_version=p["xml_version"],
                    local_version="",
                    fmt=resolved_fmt,
                    arch="",
                    found_locally=False,
                )
                entry = {
                    "name": name,
                    "project_label": project_label,
                    "line": line,
                    "_raw_local_ver": "",
                }
                sig = (resolved_fmt, name, proj_ver_fmt, line)
                if sig not in seen:
                    seen.add(sig)
                    unique.append(entry)
                continue

            for bundle in bundles:
                local_ver = self._get_bundle_version(bundle, norm_name)
                if bundle not in self.arch_cache:
                    self.arch_cache[bundle] = detect_bundle_arch(bundle)
                arch, _ = self.arch_cache[bundle]
                line = self._build_line(
                    name=name,
                    xml_version=p["xml_version"],
                    local_version=local_ver,
                    fmt=resolved_fmt,
                    arch=arch,
                    found_locally=True,
                )

                entry = {
                    "name": name,
                    "project_label": project_label,
                    "line": line,
                    "_raw_local_ver": local_ver,
                }
                plugin_key = (resolved_fmt, name, proj_ver_fmt)
                existing_idx = index_by_plugin.get(plugin_key)
                if existing_idx is not None:
                    existing = unique[existing_idx]
                    if _version_sort_key(local_ver) > _version_sort_key(existing["_raw_local_ver"]):
                        unique[existing_idx] = entry
                    continue

                index_by_plugin[plugin_key] = len(unique)
                unique.append(entry)

        return unique


def find_latest_als_per_folder(root_dir: Path, include_backups: bool = False) -> list[tuple[Path, int]]:
    by_folder: dict[Path, list[Path]] = {}
    for als in root_dir.rglob("*.als"):
        if als.name.startswith("._"):
            continue
        if not include_backups and any(part.lower() == "backup" for part in als.relative_to(root_dir).parts):
            continue
        by_folder.setdefault(als.parent, []).append(als)

    results = []
    for folder in sorted(by_folder):
        files = by_folder[folder]
        latest = max(files, key=lambda p: p.stat().st_mtime)
        results.append((latest, len(files)))
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="List plugins, versions, and CPU architectures used in Ableton .als files.")
    parser.add_argument("target", type=Path, help="Path to an .als file or a root folder containing Ableton projects")
    parser.add_argument("--include-backups", action="store_true", help="Include Ableton Backup folders when scanning")
    parser.add_argument("--names-only", action="store_true", help="Display only plugin names")
    parser.add_argument("--show-local", action="store_true", help="Inspect and display locally installed plugin version, format, and architecture")
    args = parser.parse_args()

    target = args.target.expanduser().resolve()
    if not target.exists():
        sys.exit(f"Path not found: {target}")

    targets = [(target, 1)] if target.is_file() else find_latest_als_per_folder(target, args.include_backups)
    if not targets:
        print(f"No .als files found under: {target}")
        return

    inspector = PluginInspector()
    for als_path, count in targets:
        try:
            live_ver, raw_plugins = parse_als(als_path)
            plugins = inspector.resolve_project(raw_plugins, show_local=args.show_local)
        except Exception as exc:
            print(f"Warning: Could not read {als_path.name} ({exc})", file=sys.stderr)
            continue

        if args.names_only:
            display_items = list(dict.fromkeys(p["name"] for p in plugins))
        else:
            display_items = [p["line"] for p in plugins]

        note = f" (latest of {count} .als in folder)" if count > 1 else ""
        count_plugins = len(display_items)
        plugin_word = "plugin" if count_plugins == 1 else "plugins"
        print(f"{als_path.name}{note} | {live_ver} | {count_plugins} {plugin_word}")
        for line in display_items:
            print(f"  {line}")
        print(flush=True)


if __name__ == "__main__":
    main()