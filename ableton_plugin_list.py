#!/usr/bin/env python3
"""List plugins in Ableton Live (.als) projects, including versions and macOS CPU architectures."""

from __future__ import annotations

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
INFO_TAGS = ("Vst3PluginInfo", "VstPluginInfo", "AuPluginInfo", "PluginDesc")
DEVICE_FORMATS = {"PluginDevice": "VST2", "Vst3PluginDevice": "VST3", "AuPluginDevice": "AU"}
INFO_TAG_FORMATS = {"Vst3PluginInfo": "VST3", "VstPluginInfo": "VST2", "AuPluginInfo": "AU"}
BUNDLE_SUFFIX_FORMATS = {".vst3": "VST3", ".vst": "VST2", ".component": "AU"}

PLUGIN_DIRS_BY_FORMAT: dict[str, tuple[Path, ...]] = {
    "VST3": (Path("/Library/Audio/Plug-Ins/VST3"), Path.home() / "Library/Audio/Plug-Ins/VST3"),
    "VST2": (Path("/Library/Audio/Plug-Ins/VST"), Path.home() / "Library/Audio/Plug-Ins/VST"),
    "AU": (Path("/Library/Audio/Plug-Ins/Components"), Path.home() / "Library/Audio/Plug-Ins/Components"),
}
CPU_TYPE_NAMES = {0x01000007: "x86_64", 0x0100000C: "arm64"}
OS_VERSION_PREFIXES = tuple(f"{n}." for n in (*range(10, 21), 26, 27))
MAX_BINARY_BYTES = 50 * 1024 * 1024  # 50 MB cap for binary strings fallback


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def format_version(ver: str) -> str:
    cleaned = ver.strip()
    if not cleaned:
        return ""
    return cleaned if cleaned.lower().startswith("v") else f"v{cleaned}"


def format_project_title(name: str, xml_version: str) -> str:
    ver = format_version(xml_version)
    return f"{name} {ver}" if ver else name


def version_sort_key(ver_str: str) -> tuple[tuple[int, ...], str]:
    cleaned = re.sub(r"\s*\[[^\]]+\]\s*$", "", ver_str).strip()
    return (tuple(int(n) for n in re.findall(r"\d+", cleaned)), cleaned)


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
        and is_device_enabled(elem)
        and (plugin := _extract_plugin_info(elem, base_fmt)) is not None
    ]
    return live_version, plugins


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
        if candidate.suffix in BUNDLE_SUFFIX_FORMATS and candidate.is_dir():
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


def detect_bundle_arch(bundle_path: Path) -> str:
    archs: list[str] = []
    for exe in get_bundle_executables(bundle_path):
        for arch in _parse_macho_archs(exe):
            if arch not in archs:
                archs.append(arch)

    if not archs:
        return ""
    if "arm64" in archs and "x86_64" in archs:
        return "ARM/Intel"
    if "arm64" in archs:
        return "ARM only"
    if "x86_64" in archs:
        return "Intel only"
    return "+".join(archs)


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
    by_fmt: dict[str, dict[str, list[Path]]] = {fmt: {} for fmt in PLUGIN_DIRS_BY_FORMAT}
    for fmt, dirs in PLUGIN_DIRS_BY_FORMAT.items():
        for base_dir in dirs:
            if not base_dir.is_dir():
                continue
            for bundle in base_dir.rglob("*"):
                if bundle.suffix in BUNDLE_SUFFIX_FORMATS and bundle.is_dir():
                    key = normalize(bundle.stem)
                    if key:
                        bucket = by_fmt[fmt].setdefault(key, [])
                        if bundle not in bucket:
                            bucket.append(bundle)
    return by_fmt


class PluginInspector:
    def __init__(self) -> None:
        self._scanned = False
        self.bundles_by_format: dict[str, dict[str, list[Path]]] = {}
        self.plist_ver_cache: dict[Path, str] = {}
        self.pkg_cache: dict[str, str] = {}
        self.bin_cache: dict[Path, str] = {}
        self.arch_cache: dict[Path, str] = {}

    def _ensure_bundles(self) -> None:
        if not self._scanned:
            self.bundles_by_format = scan_plugin_bundles_by_format()
            self._scanned = True

    def _find_bundles_with_format(self, fmt: str, lookup_name: str, detail: str) -> tuple[str, list[Path]]:
        if detail:
            dpath = Path(detail)
            if dpath.exists():
                for candidate in (dpath, *dpath.parents):
                    if candidate.suffix in BUNDLE_SUFFIX_FORMATS and candidate.is_dir():
                        return BUNDLE_SUFFIX_FORMATS[candidate.suffix], [candidate]
                if dpath.is_file():
                    return fmt, [dpath]

        self._ensure_bundles()
        key = normalize(lookup_name)
        if not key:
            return fmt, []

        if fmt in ("VST2", "VST3"):
            vst2 = list(self.bundles_by_format.get("VST2", {}).get(key, ()))
            vst3 = list(self.bundles_by_format.get("VST3", {}).get(key, ()))
            if vst2 and vst3:
                return "VST2/VST3", vst2 + vst3
            if vst3:
                return "VST3", vst3
            if vst2:
                return "VST2", vst2
            return fmt, []

        return fmt, list(self.bundles_by_format.get(fmt, {}).get(key, ()))

    def _get_bundle_version(self, bundle: Path, norm_name: str) -> str:
        if bundle not in self.plist_ver_cache:
            self.plist_ver_cache[bundle] = read_plist_version(bundle / "Contents" / "Info.plist")
        if self.plist_ver_cache[bundle]:
            return self.plist_ver_cache[bundle]

        if norm_name:
            if norm_name not in self.pkg_cache:
                self.pkg_cache[norm_name] = query_pkg_version(norm_name)
            if self.pkg_cache[norm_name]:
                return self.pkg_cache[norm_name]

        if bundle not in self.bin_cache:
            self.bin_cache[bundle] = read_binary_version(bundle)
        return self.bin_cache[bundle]

    def _get_bundle_arch(self, bundle: Path) -> str:
        if bundle not in self.arch_cache:
            self.arch_cache[bundle] = detect_bundle_arch(bundle)
        return self.arch_cache[bundle]

    def _resolve_local_line(self, raw_plugin: dict, title: str) -> tuple[str, str]:
        lookup_name = raw_plugin["raw_name"]
        norm_name = normalize(lookup_name)
        resolved_fmt, bundles = self._find_bundles_with_format(raw_plugin["format"], lookup_name, raw_plugin["detail"])
        if not bundles:
            return f"{title} | not found locally", ""

        best_line = ""
        best_ver = ""
        for bundle in bundles:
            local_ver = self._get_bundle_version(bundle, norm_name)
            arch = self._get_bundle_arch(bundle) or "arch unknown"
            ver_label = f"local: {format_version(local_ver)}" if local_ver.strip() else "local: version unknown"
            line = f"{title} | {ver_label} - {resolved_fmt} - {arch}"
            if not best_line or version_sort_key(local_ver) > version_sort_key(best_ver):
                best_line = line
                best_ver = local_ver
        return best_line, best_ver

    def resolve_project(self, raw_plugins: list[dict], show_local: bool = False) -> list[str]:
        lines: list[str] = []
        seen: set[tuple[str, str]] = set()
        index_by_title: dict[str, int] = {}
        best_ver_by_title: dict[str, str] = {}

        for raw in raw_plugins:
            title = format_project_title(raw["name"], raw["xml_version"])
            if not show_local:
                if title not in seen:
                    seen.add(title)
                    lines.append(title)
                continue

            line, raw_local_ver = self._resolve_local_line(raw, title)
            if title in index_by_title:
                idx = index_by_title[title]
                if version_sort_key(raw_local_ver) > version_sort_key(best_ver_by_title[title]):
                    lines[idx] = line
                    best_ver_by_title[title] = raw_local_ver
            elif (title, line) not in seen:
                seen.add((title, line))
                index_by_title[title] = len(lines)
                best_ver_by_title[title] = raw_local_ver
                lines.append(line)

        return lines


def find_latest_als_per_folder(root_dir: Path) -> list[tuple[Path, int]]:
    by_folder: dict[Path, list[Path]] = {}
    for als in root_dir.rglob("*.als"):
        if als.name.startswith("._"):
            continue
        if any(part.lower() == "backup" for part in als.relative_to(root_dir).parts):
            continue
        by_folder.setdefault(als.parent, []).append(als)

    return [
        (max(files, key=lambda p: p.stat().st_mtime), len(files))
        for _, files in sorted(by_folder.items())
    ]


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

    targets = [(target, 1)] if target.is_file() else find_latest_als_per_folder(target)
    if not targets:
        print(f"No .als files found under: {target}")
        return

    inspector = PluginInspector()
    for als_path, count in targets:
        try:
            live_ver, raw_plugins = parse_als(als_path)
            lines = inspector.resolve_project(raw_plugins, show_local=args.show_local)
        except Exception as exc:
            print(f"Warning: Could not read {als_path.name} ({exc})", file=sys.stderr)
            continue

        note = f" (latest of {count} .als in folder)" if count > 1 else ""
        plugin_word = "plugin" if len(lines) == 1 else "plugins"
        print(f"{als_path.name}{note} | {live_ver} | {len(lines)} {plugin_word}")
        for line in lines:
            print(f"  {line}")
        print(flush=True)


if __name__ == "__main__":
    main()