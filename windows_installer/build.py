#!/usr/bin/env python3
"""
Build script for EchoBloomSetup.exe (Windows installer wrapper for Echo Bloom).

Reads VERSION dynamically from ../version.py, stages the PowerShell scripts
with a UTF-8 BOM + CRLF line endings (so Windows PowerShell 5.1 -File parses
all UTF-8 box-drawing and arrow characters as UTF-8 instead of Windows-1252),
generates a multi-resolution Windows .ico from ../static/icons/icon-512.png,
and builds dist/EchoBloomSetup.exe using either:
  - MinGW-w64 (x86_64-w64-mingw32-gcc, official Arch 'extra' repo) [default]
  - NSIS (makensis, AUR 'nsis' package) [--backend nsis]

Usage:
  python3 windows_installer/build.py                # auto-detect mingw or nsis
  python3 windows_installer/build.py --backend mingw
  python3 windows_installer/build.py --backend nsis
  python3 windows_installer/build.py --stage-only   # stage + verify resources
"""

from __future__ import annotations

import argparse
import ast
import pathlib
import re
import shutil
import subprocess
import sys
from typing import Tuple

UTF8_BOM = b"\xef\xbb\xbf"

HERE = pathlib.Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
BUILD_DIR = HERE / "build"
DIST_DIR = HERE / "dist"


def read_version_from_repo(repo_root: pathlib.Path = REPO_ROOT) -> str:
    """Parse VERSION = '...' from version.py using AST (no code execution)."""
    version_py = repo_root / "version.py"
    if not version_py.is_file():
        raise FileNotFoundError(f"Missing version.py at {version_py}")

    tree = ast.parse(version_py.read_text(encoding="utf-8"), filename=str(version_py))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "VERSION":
                    if isinstance(node.value, ast.Constant) and isinstance(
                        node.value.value, str
                    ):
                        ver = node.value.value.strip()
                        if ver:
                            return ver
    raise ValueError(f"Could not find VERSION string literal in {version_py}")


def parse_windows_four_part_version(version_str: str) -> Tuple[int, int, int, int]:
    """Convert a version string like '1.3.6.4' into a 4-tuple of uint16 integers."""
    nums = [int(part) for part in re.findall(r"\d+", version_str)]
    while len(nums) < 4:
        nums.append(0)
    tuple4 = tuple(max(0, min(65535, n)) for n in nums[:4])
    return (tuple4[0], tuple4[1], tuple4[2], tuple4[3])


def stage_powershell_script(
    src_path: pathlib.Path,
    dest_path: pathlib.Path,
    *,
    prepend_utf8_bom: bool = True,
) -> bytes:
    """
    Stage a PowerShell script for Windows PowerShell 5.1 (-File) execution.

    Why prepend_utf8_bom is critical for install_wizard.ps1:
      install_wizard.ps1 contains UTF-8 em-dashes (0xE2 0x80 0x94) and box
      drawing characters (0xE2 0x94 0x80). When read via `iwr | iex`, .NET
      decodes HTTP UTF-8 in memory. When read from disk via `powershell -File`,
      Windows PowerShell 5.1 defaults to Windows-1252 on BOM-less files, where
      byte 0x94 is parsed as a closing curly double-quote (”), breaking syntax.
      Adding the 3-byte UTF-8 BOM (\xEF\xBB\xBF) forces PowerShell 5.1 to read
      the file as UTF-8.
    """
    raw = src_path.read_bytes()
    if raw.startswith(UTF8_BOM):
        raw = raw[len(UTF8_BOM) :]

    text = raw.decode("utf-8")
    # Normalize line endings to Windows CRLF
    text_crlf = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    payload = (UTF8_BOM if prepend_utf8_bom else b"") + text_crlf.encode("utf-8")
    dest_path.write_bytes(payload)
    return payload


def _load_png_with_ihdr_repair(src_png: pathlib.Path) -> bytes:
    """
    Return valid PNG bytes for src_png, repairing IHDR color_type if needed.

    Note: static/icons/icon-512.png and icon-192.png in 1.3.6.4 contain RGBA
    scanlines (1 + width*4 bytes per row) in IDAT, but their IHDR chunk has
    color_type=2 (RGB) instead of color_type=6 (RGBA). We repair the IHDR
    byte and CRC in memory without modifying tracked repository files.
    """
    import struct
    import zlib

    raw = src_png.read_bytes()
    if len(raw) < 33 or raw[:8] != b"\x89PNG\r\n\x1a\n":
        return raw

    ihdr_len, ihdr_type = struct.unpack(">I4s", raw[8:16])
    if ihdr_len == 13 and ihdr_type == b"IHDR":
        ihdr = bytearray(raw[16:29])
        width, height, bit_depth, color_type = struct.unpack(">IIBB", bytes(ihdr[:10]))
        if bit_depth == 8 and color_type == 2:
            # Check if IDAT decompresses to RGBA scanline size: height * (1 + width * 4)
            pos = 8
            idat = bytearray()
            while pos + 8 <= len(raw):
                clen, ctype = struct.unpack(">I4s", raw[pos : pos + 8])
                if ctype == b"IDAT":
                    idat.extend(raw[pos + 8 : pos + 8 + clen])
                pos += 12 + clen
            try:
                decompressed = zlib.decompress(bytes(idat))
                if len(decompressed) == height * (1 + width * 4):
                    ihdr[9] = 6  # RGBA
                    new_crc = struct.pack(
                        ">I", zlib.crc32(b"IHDR" + bytes(ihdr)) & 0xFFFFFFFF
                    )
                    return raw[:16] + bytes(ihdr) + new_crc + raw[33:]
            except zlib.error:
                pass
    return raw


def generate_ico(src_png: pathlib.Path, dest_ico: pathlib.Path) -> None:
    """Generate a multi-resolution Windows .ico from static/icons/icon-512.png."""
    import io

    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "Python Pillow (PIL) is required to build echo_bloom.ico from icon-512.png"
        ) from exc

    png_bytes = _load_png_with_ihdr_repair(src_png)
    with Image.open(io.BytesIO(png_bytes)) as im:
        rgba = im.convert("RGBA")
        sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
        rgba.save(dest_ico, format="ICO", sizes=sizes)


def write_version_headers(
    version_str: str,
    ver_tuple: Tuple[int, int, int, int],
    out_exe: pathlib.Path,
) -> None:
    """Write C/RC and NSIS version include files into windows_installer/build/."""
    major, minor, patch, build_num = ver_tuple
    vi_version = f"{major}.{minor}.{patch}.{build_num}"

    header_c = (
        "/* Auto-generated by windows_installer/build.py from version.py — DO NOT EDIT */\n"
        "#ifndef ECHOBLOOM_VERSION_AUTOGEN_H\n"
        "#define ECHOBLOOM_VERSION_AUTOGEN_H\n\n"
        f"#define EB_VER_MAJOR      {major}\n"
        f"#define EB_VER_MINOR      {minor}\n"
        f"#define EB_VER_PATCH      {patch}\n"
        f"#define EB_VER_BUILD      {build_num}\n"
        f'#define EB_VERSION_STR    "{version_str}"\n'
        f'#define EB_VERSION_WSTR   L"{version_str}"\n'
        f'#define EB_VI_VERSION_STR "{vi_version}"\n\n'
        "#endif /* ECHOBLOOM_VERSION_AUTOGEN_H */\n"
    )
    (BUILD_DIR / "version_autogen.h").write_text(header_c, encoding="utf-8")

    header_nsi = (
        "; Auto-generated by windows_installer/build.py from version.py — DO NOT EDIT\n"
        f'!define EB_VERSION_STR "{version_str}"\n'
        f'!define EB_VI_VERSION "{vi_version}"\n'
        f'!define EB_OUTFILE "{out_exe}"\n'
    )
    (BUILD_DIR / "version_autogen.nsh").write_text(header_nsi, encoding="utf-8")


def verify_wizard_contract(wizard_text: str) -> None:
    """Ensure install_wizard.ps1 preserves its transparency screen & uninstall entry."""
    required_snippets = [
        "WHAT THIS INSTALLS",
        "Windows may ask your permission once or twice while this installs",
        r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\EchoBloom",
        "uninstall.ps1",
    ]
    for snippet in required_snippets:
        if snippet not in wizard_text:
            raise ValueError(
                f"install_wizard.ps1 is missing required contract snippet: {snippet!r}"
            )
    # The wizard must not promise what Windows will not do. Python's installer,
    # the voice's Microsoft runtime and Windows Firewall each raise a permission
    # box; a clean Win11 standard-account test (2026-11-29) saw all three.
    forbidden_snippets = [
        "No admin rights required",
        "Nothing is installed system-wide",
    ]
    for snippet in forbidden_snippets:
        if snippet in wizard_text:
            raise ValueError(
                f"install_wizard.ps1 makes a claim the install does not keep: {snippet!r}"
            )


def stage_all(repo_root: pathlib.Path = REPO_ROOT) -> Tuple[str, pathlib.Path]:
    """Stage all inputs into windows_installer/build/ and return (version, out_exe)."""
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    version_str = read_version_from_repo(repo_root)
    ver_tuple = parse_windows_four_part_version(version_str)

    wizard_src = repo_root / "install_wizard.ps1"
    launcher_src = repo_root / "open_echo_bloom.ps1"
    uninstall_src = repo_root / "uninstall.ps1"
    icon_src = repo_root / "static" / "icons" / "icon-512.png"

    for p in (wizard_src, launcher_src, uninstall_src, icon_src):
        if not p.is_file():
            raise FileNotFoundError(f"Required source file not found: {p}")

    verify_wizard_contract(wizard_src.read_text(encoding="utf-8"))

    # Stage scripts: install_wizard.ps1 gets UTF-8 BOM; ASCII scripts remain clean
    stage_powershell_script(
        wizard_src, BUILD_DIR / "install_wizard.ps1", prepend_utf8_bom=True
    )
    stage_powershell_script(
        launcher_src, BUILD_DIR / "open_echo_bloom.ps1", prepend_utf8_bom=False
    )
    stage_powershell_script(
        uninstall_src, BUILD_DIR / "uninstall.ps1", prepend_utf8_bom=False
    )

    generate_ico(icon_src, BUILD_DIR / "echo_bloom.ico")

    out_exe = DIST_DIR / "EchoBloomSetup.exe"
    write_version_headers(version_str, ver_tuple, out_exe)
    return version_str, out_exe


def compile_rc_object(res_out: pathlib.Path) -> str:
    """Compile EchoBloomSetup.rc using x86_64-w64-mingw32-windres or llvm-windres."""
    windres = (
        shutil.which("x86_64-w64-mingw32-windres")
        or shutil.which("llvm-windres")
        or shutil.which("windres")
    )
    if not windres:
        raise FileNotFoundError(
            "No windres compiler found (checked x86_64-w64-mingw32-windres, llvm-windres)."
        )

    cmd = [
        windres,
        "-I",
        str(HERE),
        "-O",
        "coff",
        "-i",
        str(HERE / "EchoBloomSetup.rc"),
        "-o",
        str(res_out),
    ]
    subprocess.run(cmd, cwd=str(HERE), check=True)
    return windres


def build_with_mingw(version_str: str, out_exe: pathlib.Path) -> pathlib.Path:
    """Compile EchoBloomSetup.exe using MinGW-w64 (x86_64-w64-mingw32-gcc)."""
    gcc = shutil.which("x86_64-w64-mingw32-gcc")
    if not gcc:
        raise FileNotFoundError(
            "x86_64-w64-mingw32-gcc is not installed.\n"
            "Ask Don to install it from the official Arch 'extra' repository:\n"
            "  sudo pacman -S mingw-w64-gcc"
        )

    res_obj = BUILD_DIR / "EchoBloomSetup.res.o"
    compile_rc_object(res_obj)

    cmd = [
        gcc,
        "-O2",
        "-Wall",
        "-Wextra",
        "-municode",
        "-mwindows",
        "-s",
        "-Wl,--no-insert-timestamp",
        "-I",
        str(HERE),
        str(HERE / "EchoBloomSetup.c"),
        str(res_obj),
        "-lshell32",
        "-ladvapi32",
        "-luser32",
        "-lkernel32",
        "-o",
        str(out_exe),
    ]
    subprocess.run(cmd, cwd=str(HERE), check=True)

    versioned_exe = DIST_DIR / f"EchoBloomSetup-{version_str}.exe"
    shutil.copy2(out_exe, versioned_exe)
    return out_exe


def build_with_nsis(version_str: str, out_exe: pathlib.Path) -> pathlib.Path:
    """Compile EchoBloomSetup.exe using NSIS (makensis)."""
    makensis = shutil.which("makensis")
    if not makensis:
        raise FileNotFoundError(
            "makensis is not installed.\n"
            "Ask Don to install NSIS from the AUR:\n"
            "  paru -S nsis"
        )

    cmd = [makensis, "-V2", str(HERE / "EchoBloomSetup.nsi")]
    subprocess.run(cmd, cwd=str(HERE), check=True)

    versioned_exe = DIST_DIR / f"EchoBloomSetup-{version_str}.exe"
    shutil.copy2(out_exe, versioned_exe)
    return out_exe


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build EchoBloomSetup.exe for Windows from Linux."
    )
    parser.add_argument(
        "--backend",
        choices=("auto", "mingw", "nsis"),
        default="auto",
        help="Installer compiler backend (default: auto, prefers mingw then nsis).",
    )
    parser.add_argument(
        "--stage-only",
        action="store_true",
        help="Stage PowerShell scripts, generate .ico/headers, and compile .rc if llvm-windres is available.",
    )
    args = parser.parse_args(argv)

    version_str, out_exe = stage_all(REPO_ROOT)
    print(f"[stage] Echo Bloom VERSION = {version_str}")
    print(f"[stage] Staged UTF-8-BOM install_wizard.ps1 -> {BUILD_DIR / 'install_wizard.ps1'}")
    print(f"[stage] Generated multi-size icon         -> {BUILD_DIR / 'echo_bloom.ico'}")

    if args.stage_only:
        try:
            res_obj = BUILD_DIR / "EchoBloomSetup.res.o"
            used = compile_rc_object(res_obj)
            print(f"[stage] Verified PE resource compilation via {used} -> {res_obj}")
        except FileNotFoundError as exc:
            print(f"[stage] Note: {exc}")
        return 0

    backend = args.backend
    if backend == "auto":
        if shutil.which("x86_64-w64-mingw32-gcc"):
            backend = "mingw"
        elif shutil.which("makensis"):
            backend = "nsis"
        else:
            print(
                "\n[!] Neither x86_64-w64-mingw32-gcc nor makensis is currently installed on Frosty.\n"
                "    Staged files are ready in windows_installer/build/.\n"
                "    Once Don approves installing the compiler:\n"
                "      Option A (Recommended, official Arch 'extra' repo):\n"
                "        sudo pacman -S mingw-w64-gcc\n"
                "      Option B (Alternative, AUR):\n"
                "        paru -S nsis\n",
                file=sys.stderr,
            )
            return 2

    if backend == "mingw":
        built = build_with_mingw(version_str, out_exe)
    else:
        built = build_with_nsis(version_str, out_exe)

    print(f"[build] Built unsigned installer ({backend}): {built}")
    print(f"[build] Versioned copy: {DIST_DIR / f'EchoBloomSetup-{version_str}.exe'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
