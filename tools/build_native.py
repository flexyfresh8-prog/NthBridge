"""Build the native capture module.

Compiles ``native/src/nthbridge_input.cpp`` into ``.build/native/nthbridge_input.dll``
and caches the result: if the DLL is newer than every source file and the
compiler stamp, nothing happens.  That keeps START.bat fast on the second run
and makes a failed build a normal, recoverable condition rather than a startup
blocker - the app simply uses the pure-ctypes fallback and the UI says so.

Usage:
    python tools/build_native.py [--force] [--check]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "native" / "src"
SOURCES = [SRC_DIR / "nthbridge_input.cpp"]
HEADERS = [SRC_DIR / "nthbridge_input.h"]
BUILD_DIR = ROOT / ".build" / "native"
OUTPUT = BUILD_DIR / "nthbridge_input.dll"
STAMP = BUILD_DIR / "build.json"

VSWHERE = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / \
    "Microsoft Visual Studio" / "Installer" / "vswhere.exe"


def _log(message: str) -> None:
    print(f"[build_native] {message}", flush=True)


def source_fingerprint() -> str:
    digest = hashlib.sha256()
    for path in SOURCES + HEADERS:
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    digest.update(sys.version.encode())
    return digest.hexdigest()


def cached_build_valid(fingerprint: str) -> bool:
    if not OUTPUT.is_file() or not STAMP.is_file():
        return False
    try:
        stamp = json.loads(STAMP.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if stamp.get("fingerprint") != fingerprint:
        return False
    return all(OUTPUT.stat().st_mtime >= path.stat().st_mtime for path in SOURCES + HEADERS)


def _run(command: list[str], cwd: Path, env: dict[str, str] | None = None) -> tuple[bool, str]:
    try:
        result = subprocess.run(
            command, cwd=str(cwd), capture_output=True, text=True, env=env, timeout=300
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    output = "\n".join(part for part in (result.stdout, result.stderr) if part).strip()
    return result.returncode == 0, output


def find_msvc() -> tuple[Path, dict[str, str]] | None:
    """Locate cl.exe through vswhere, then through the standard build tools."""
    candidates: list[Path] = []
    if VSWHERE.is_file():
        ok, output = _run([str(VSWHERE), "-latest", "-products", "*",
                           "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                           "-property", "installationPath"], ROOT)
        if ok:
            for line in output.splitlines():
                line = line.strip()
                if line:
                    candidates.append(Path(line))
    for root in (
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft Visual Studio",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft Visual Studio",
    ):
        if root.is_dir():
            candidates.extend(sorted(root.glob("**/VC/Auxiliary/Build/vcvars64.bat")))

    for candidate in candidates:
        vcvars = candidate if candidate.suffix.lower() == ".bat" else \
            candidate / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
        if not vcvars.is_file():
            continue
        env = dict(os.environ)
        ok, output = _run(["cmd", "/c", f'call "{vcvars}" >nul && set'], ROOT)
        if not ok:
            continue
        for line in output.splitlines():
            if "=" in line:
                key, _, value = line.partition("=")
                env[key] = value
        if shutil.which("cl.exe", path=env.get("PATH", "")):
            return vcvars, env
    return None


def build_with_msvc(env: dict[str, str]) -> tuple[bool, str]:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    command = [
        "cl.exe", "/nologo", "/std:c++17", "/O2", "/GL", "/EHsc", "/DNDEBUG",
        "/W4", "/external:W0", "/LD",
        f"/Fe:{OUTPUT}", f"/Fo:{BUILD_DIR / 'nthbridge_input.obj'}",
        "/link", "/LTCG", "/OPT:REF", "/OPT:ICF",
        "user32.lib", "kernel32.lib",
        str(SOURCES[0]),
    ]
    ok, output = _run(command, BUILD_DIR, env)
    return ok, output


MINGW_NAMES = ("x86_64-w64-mingw32-g++", "g++.exe", "g++")

# Toolchains installed outside PATH, which is the normal case for the winget
# WinLibs package: it unpacks under WinGet\Packages and adds nothing to PATH.
MINGW_DIRS = (
    r"C:\mingw64\bin",
    r"C:\msys64\ucrt64\bin",
    r"C:\msys64\mingw64\bin",
    r"C:\Program Files\mingw64\bin",
    r"C:\Program Files (x86)\mingw64\bin",
)


def _mingw_candidates() -> list[Path]:
    found: list[Path] = []
    for directory in MINGW_DIRS:
        found.append(Path(directory))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        winget = Path(local) / "Microsoft" / "WinGet" / "Packages"
        if winget.is_dir():
            found.extend(sorted(winget.glob("BrechtSanders.WinLibs*/mingw64/bin")))
        found.append(Path(local) / "Programs" / "mingw64" / "bin")
    return found


def find_mingw() -> str | None:
    for name in MINGW_NAMES:
        found = shutil.which(name)
        if found:
            return found
    for directory in _mingw_candidates():
        for name in MINGW_NAMES:
            candidate = directory / name
            if candidate.is_file():
                return str(candidate)
    return None


def build_with_mingw(compiler: str) -> tuple[bool, str]:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    command = [
        compiler, "-std=c++17", "-O2", "-shared", "-static-libgcc", "-static-libstdc++",
        "-DNDEBUG", "-Wall", "-Wextra",
        "-o", str(OUTPUT), str(SOURCES[0]),
        "-luser32", "-lkernel32", "-Wl,--kill-at",
    ]
    return _run(command, BUILD_DIR)


def read_stamp() -> dict:
    if not STAMP.is_file():
        return {}
    try:
        return json.loads(STAMP.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_stamp(fingerprint: str, toolchain: str, compiler: str) -> None:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    STAMP.write_text(
        json.dumps(
            {
                "fingerprint": fingerprint,
                "toolchain": toolchain,
                "compiler": compiler,
                "output": str(OUTPUT),
                "sources": [str(path) for path in SOURCES],
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the NthBridge capture module")
    parser.add_argument("--force", action="store_true", help="rebuild even if cached")
    parser.add_argument("--check", action="store_true",
                        help="exit 0 if a cached build exists, 1 otherwise")
    args = parser.parse_args(argv)

    fingerprint = source_fingerprint()

    if args.check:
        if cached_build_valid(fingerprint):
            _log(f"cached build is current: {OUTPUT}")
            return 0
        _log("no current cached build")
        return 1

    if not args.force and cached_build_valid(fingerprint):
        _log(f"using cached build: {OUTPUT}")
        return 0

    if os.name != "nt":
        _log("not running on Windows; the native module cannot be cross-compiled here")
        return 2

    msvc = find_msvc()
    if msvc is not None:
        vcvars, env = msvc
        _log(f"using MSVC via {vcvars}")
        ok, output = build_with_msvc(env)
        if ok:
            write_stamp(fingerprint, "msvc", "cl.exe")
            _log(f"built {OUTPUT}")
            return 0
        _log("MSVC build failed:")
        print(output, file=sys.stderr)
    else:
        _log("MSVC not found")

    mingw = find_mingw()
    if mingw is not None:
        _log(f"trying {mingw}")
        ok, output = build_with_mingw(mingw)
        if ok:
            write_stamp(fingerprint, "mingw", mingw)
            _log(f"built {OUTPUT}")
            return 0
        _log("MinGW build failed:")
        print(output, file=sys.stderr)

    _log("no usable C++ compiler; NthBridge will run with the ctypes fallback capture")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
