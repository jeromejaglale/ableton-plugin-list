#!/usr/bin/env python3
"""List all AU, VST2, and VST3 plugins installed on macOS with versions and architectures."""

from __future__ import annotations

import os
from pathlib import Path
import plistlib
import re
import struct


BUNDLE_SUFFIX_FORMATS = {".component": "AU", ".vst": "VST2", ".vst3": "VST3"}
FORMAT_ORDER = ("AU", "VST2", "VST3")

PLUGIN_DIRS_BY_FORMAT: dict[str, tuple[Path, ...]] = {
    "AU": (Path("/Library/Audio/Plug-Ins/Components"), Path.home() / "Library/Audio/Plug-Ins/Components"),
    "VST2": (Path("/Library/Audio/Plug-Ins/VST"), Path.home() / "Library/Audio/Plug-Ins/VST"),
    "VST3": (Path("/Library/Audio/Plug-Ins/VST3"), Path.home() / "Library/Audio/Plug-Ins/VST3"),
}
CPU_TYPE_NAMES = {0x01000007: "x86_64", 0x0100000C: "arm64"}
VERSION_PREFIX_RE = re.compile(r"^[vV]?(\d+(?:\.\d+)+)")


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _clean_version_field(raw: object) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    match = VERSION_PREFIX_RE.match(text)
    return match.group(1) if match else text


def format_version(ver: str) -> str:
    cleaned = ver.strip()
    if not cleaned:
        return ""
    return cleaned if cleaned.lower().startswith("v") else f"v{cleaned}"


def version_sort_key(ver_str: str) -> tuple[tuple[int, ...], str]:
    nums = tuple(int(n) for n in re.findall(r"\d+", ver_str))
    return (nums, ver_str.strip())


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
    raw_short = str(data.get("CFBundleShortVersionString", "")).strip()
    raw_build = str(data.get("CFBundleVersion", "")).strip()
    short_v = _clean_version_field(raw_short)
    build_v = _clean_version_field(raw_build)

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
                if raw_short == str(version):
                    short_v = decoded
                if raw_build == str(version):
                    build_v = decoded

    if short_v and build_v and short_v != build_v:
        return f"{short_v} ({build_v})"
    return short_v or build_v


def extract_bundle_display_name(bundle_path: Path, data: dict) -> str:
    if bundle_path.suffix == ".component":
        for component in data.get("AudioComponents", []):
            if isinstance(component, dict):
                comp_name = str(component.get("name", "")).strip()
                if comp_name:
                    # AU component names often look like "Vendor: Plugin Name".
                    return comp_name.split(":", 1)[-1].strip() or comp_name

    for key in ("CFBundleName", "CFBundleDisplayName"):
        val = str(data.get(key, "")).strip()
        if val:
            return val
    return bundle_path.stem


def scan_installed_bundles() -> dict[str, dict[str, list[Path]]]:
    """Return {fmt: {normalized_stem: [bundle_path, ...]}}."""
    by_fmt: dict[str, dict[str, list[Path]]] = {fmt: {} for fmt in FORMAT_ORDER}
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


class InstalledPluginLister:
    def __init__(self) -> None:
        self.plist_cache: dict[Path, dict] = {}
        self.ver_cache: dict[Path, str] = {}
        self.arch_cache: dict[Path, str] = {}

    def _get_plist(self, bundle: Path) -> dict:
        if bundle not in self.plist_cache:
            self.plist_cache[bundle] = read_plist(bundle / "Contents" / "Info.plist")
        return self.plist_cache[bundle]

    def _get_version(self, bundle: Path) -> str:
        if bundle not in self.ver_cache:
            self.ver_cache[bundle] = extract_plist_version(bundle, self._get_plist(bundle))
        return self.ver_cache[bundle]

    def _get_arch(self, bundle: Path) -> str:
        if bundle not in self.arch_cache:
            self.arch_cache[bundle] = detect_bundle_arch(bundle, plist_data=self._get_plist(bundle))
        return self.arch_cache[bundle]

    def list_plugins(self) -> list[str]:
        by_fmt = scan_installed_bundles()
        grouped: dict[str, dict] = {}

        for fmt in FORMAT_ORDER:
            for norm_key, bundles in by_fmt.get(fmt, {}).items():
                best_ver = ""
                best_arch = "arch unknown"
                display_name = ""

                for bundle in bundles:
                    if not display_name:
                        display_name = extract_bundle_display_name(bundle, self._get_plist(bundle))
                    ver = self._get_version(bundle)
                    arch = self._get_arch(bundle)
                    if not best_ver or version_sort_key(ver) > version_sort_key(best_ver):
                        best_ver = ver
                        best_arch = arch

                ver_display = format_version(best_ver) if best_ver else "version unknown"
                entry = grouped.setdefault(norm_key, {"name": display_name or norm_key, "parts": []})
                if display_name and len(display_name) > len(entry["name"]):
                    entry["name"] = display_name
                entry["parts"].append(f"[{fmt}: {ver_display} - {best_arch}]")

        sorted_entries = sorted(grouped.values(), key=lambda item: item["name"].lower())
        if not sorted_entries:
            return []

        name_col_width = max(len(item["name"]) for item in sorted_entries) + 1
        return [
            f"{item['name']:<{name_col_width}} {' '.join(item['parts'])}"
            for item in sorted_entries
        ]


def main() -> None:
    lister = InstalledPluginLister()
    lines = lister.list_plugins()
    for line in lines:
        print(line)


if __name__ == "__main__":
    main()