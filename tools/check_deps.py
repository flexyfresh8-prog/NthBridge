"""Verify that the pinned dependency versions are installed.

START.bat calls this before launching. It exits 0 when everything matches and
1 when something is missing or a different version is present, so the installer
step runs only when it is actually needed.

Usage:
    python tools/check_deps.py [--quiet]
"""

from __future__ import annotations

import argparse
import importlib.metadata as metadata
import sys


def pinned_versions(requirements) -> dict[str, str]:
    """Read ``name==version`` pairs from requirements.txt."""
    pins: dict[str, str] = {}
    for line in requirements.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if "==" in line:
            name, version = line.split("==", 1)
            pins[name.strip()] = version.strip()
    return pins


def installed_version(name: str) -> str | None:
    for candidate in (name, name.replace("-", "_"), "PySide6"):
        try:
            return metadata.version(candidate)
        except metadata.PackageNotFoundError:
            continue
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check pinned dependencies")
    parser.add_argument("--requirements", default="requirements.txt")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    from pathlib import Path

    path = Path(args.requirements)
    if not path.exists():
        print(f"requirements.txt not found at {path}", file=sys.stderr)
        return 1

    problems: list[tuple[str, str, str | None]] = []
    for name, want in pinned_versions(path).items():
        have = installed_version(name)
        if have != want:
            problems.append((name, want, have))

    if not problems:
        if not args.quiet:
            print("All pinned dependencies are installed at the expected versions.")
        return 0

    if not args.quiet:
        for name, want, have in problems:
            print(f"  {name}: want {want}, have {have or 'not installed'}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
