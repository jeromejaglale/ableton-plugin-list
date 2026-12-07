#!/usr/bin/env python3
"""List plugins in Ableton Live (.als) projects,  including versions and macOS CPU architectures"""

import argparse
import gzip
from pathlib import Path
import plistlib
import re
import struct
import sys
import xml.etree.ElementTree as ET


VERSION_TAGS = ("Version", "PluginVersion", "Revision", "SubVersion", "Build", "ProductVersion")
DEVICE_FORMATS = {
    "PluginDevice": "VST2",
    "Vst3PluginDevice": "VST3",
    "AuPluginDevice": "AU",
}
PLUGIN_DIRS = (
    Path("/Library/Audio/Plug-Ins/VST3"),
    Path.home() / "Library/Audio/Plug-Ins/VST3",
    Path("/Library/Audio/Plug-Ins/VST"),
    Path.home() / "Library/Audio/Plug-Ins/VST",
    Path("/Library/Audio/Plug-Ins/Components"),
    Path.home() / "Library/Audio/Plug-Ins/Components",
)
OS_VERSION_PREFIXES = tuple(f"{n}." for n in (*range(10, 21), 26, 27))
MAX_BINARY_BYTES = 50 * 1024 * 1024  # 50 MB cap for binary strings fallback

CPU_TYPE_NAMES = {
    0x01000007: "x86_64",
    0x0100000C: "arm64",
}


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def fuzzy_get(mapping: dict[str, str], key: str, min_len: int = 3) -> str:
    if key in mapping:
        return mapping[key]
    if len(key) >= min_len:
        for k, v in mapping.items():
            if key in k or k in key:
                return v
    return ""


def find_xml_value(parent: ET.Element, tags: tuple[str, ...]) -> str:
    for tag in tags:
        for el in parent.iter(tag):
            val = el.attrib.get("Value", "").strip() or (el.text or "").strip()
            if val:
                return val
    return ""


def extract_live_version(root: ET.Element) -> str:
    creator = root.attrib.get("Creator", "").strip()
    if creator:
        return creator

    live_tag_val = find_xml_value(root, ("LiveVersion", "Creator"))
    if live_tag_val:
        return live_tag_val

    attrs = root.attrib
    parts = [attrs.get(k, "").strip() for k in ("MajorVersion", "MinorVersion", "PatchVersion")]
    return ".".join(p for p in parts if p) or attrs.get("Version", "").strip() or find_xml_value(root, ("Version",)) or "version unknown"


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
                # Guard against non-Mach-O files (e.g. Java .class) that share 0xCAFEBABE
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
            import subprocess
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
        import subprocess
        pkgs = subprocess.check_output(["pkgutil", "--pkgs"], stderr=subprocess.DEVNULL, text=True).splitlines()
    except Exception:
        return ""

    for pkg in pkgs:
        pnorm = normalize(pkg)
        if len(pnorm) >= 4 and (norm_name in pnorm or pnorm in norm_name):
            try:
                import subprocess
                info = subprocess.check_output(["pkgutil", "--pkg-info", pkg], stderr=subprocess.DEVNULL, text=True)
                m = re.search(r"(?im)^version:\s*(.+)$", info)
                if m and m.group(1).strip():
                    return f"{m.group(1).strip()} [pkg]"
            except Exception:
                continue
    return ""


def scan_plugin_bundles() -> tuple[dict[str, str], dict[str, Path]]:
    versions: dict[str, str] = {}
    bundles: dict[str, Path] = {}

    for base_dir in PLUGIN_DIRS:
        if not base_dir.is_dir():
            continue
        for bundle in base_dir.rglob("*"):
            if bundle.suffix in (".vst3", ".vst", ".component") and bundle.is_dir():
                key = normalize(bundle.stem)
                if not key:
                    continue
                bundles.setdefault(key, bundle)
                ver = read_plist_version(bundle / "Contents" / "Info.plist")
                if ver:
                    versions.setdefault(key, ver)
    return versions, bundles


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
        fmt = DEVICE_FORMATS.get(elem.tag)
        if not fmt:
            continue

        info = next(
            (elem.find(f".//{t}") for t in ("VstPluginInfo", "Vst3PluginInfo", "AuPluginInfo", "PluginDesc")
             if elem.find(f".//{t}") is not None),
            elem,
        )
        name = find_xml_value(info, ("PlugName", "Name")) or find_xml_value(elem, ("UserName",))
        detail_tags = ("Path", "FilePath") if fmt == "VST2" else ("Vendor", "Manufacturer")
        detail = find_xml_value(info, detail_tags)

        if name or detail:
            plugins.append({
                "format": fmt,
                "name": name or "(unknown)",
                "xml_version": find_xml_value(info, VERSION_TAGS),
                "detail": detail,
            })

    return live_version, plugins


class PluginInspector:
    def __init__(self) -> None:
        self._scanned = False
        self.plist_versions: dict[str, str] = {}
        self.bundles: dict[str, Path] = {}
        self.pkg_cache: dict[str, str] = {}
        self.bin_cache: dict[str, str] = {}
        self.arch_cache: dict[Path, tuple[str, bool]] = {}

    def _ensure_bundles(self) -> None:
        if not self._scanned:
            self.plist_versions, self.bundles = scan_plugin_bundles()
            self._scanned = True

    def _find_bundle(self, name: str, detail: str) -> Path | None:
        if detail and Path(detail).exists():
            return Path(detail)
        self._ensure_bundles()
        key = normalize(name)
        if key in self.bundles:
            return self.bundles[key]
        if len(key) >= 3:
            for k, path in self.bundles.items():
                if key in k or k in key:
                    return path
        return None

    def _resolve_version(self, name: str, xml_version: str, bundle: Path | None) -> str:
        if xml_version:
            return xml_version
        key = normalize(name)
        if not key:
            return ""

        self._ensure_bundles()
        ver = fuzzy_get(self.plist_versions, key)
        if not ver:
            if key not in self.pkg_cache:
                self.pkg_cache[key] = query_pkg_version(key)
            ver = self.pkg_cache[key]
        if not ver and bundle:
            if key not in self.bin_cache:
                self.bin_cache[key] = read_binary_version(bundle)
            ver = self.bin_cache[key]
        return ver

    def resolve_project(self, raw_plugins: list[dict]) -> list[dict]:
        unique = []
        seen = set()

        for p in raw_plugins:
            bundle = self._find_bundle(p["name"], p["detail"])
            version = self._resolve_version(p["name"], p["xml_version"], bundle)
            if bundle and bundle not in self.arch_cache:
                self.arch_cache[bundle] = detect_bundle_arch(bundle)
            arch, intel_only = self.arch_cache.get(bundle, ("", False)) if bundle else ("", False)

            sig = (p["format"], p["name"], version, p["detail"], arch, intel_only)
            if sig not in seen:
                seen.add(sig)
                unique.append({
                    "format": p["format"],
                    "name": p["name"],
                    "version": version,
                    "detail": p["detail"],
                    "arch": arch,
                    "intel_only": intel_only,
                })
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
        live_ver, raw_plugins = parse_als(als_path)
        plugins = inspector.resolve_project(raw_plugins)
        note = f" [latest of {count} .als in folder]" if count > 1 else ""
        count_plugins = len(plugins)
        plugin_word = "plugins" if count_plugins >= 2 else "plugin"
        print(f"Project: {als_path.name} | {live_ver}{note} | {count_plugins} {plugin_word}")
        for p in plugins:
            ver = f" v{p['version']}" if p["version"] else " [version unknown]"
            arch = f" [{p['arch']}]" if p["arch"] else " [arch unknown]"
            print(f"  [{p['format']}] {p['name']}{ver}{arch}")
        print(flush=True)


if __name__ == "__main__":
    main()