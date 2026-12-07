
"""Verify the native capture DLL exists AND loads (used by START.bat stage 5)."""
from __future__ import annotations
import ctypes
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DLL = ROOT / ".build" / "native" / "nthbridge_input.dll"


def main() -> int:
    if not DLL.exists():
        print("native DLL not built")
        return 1
    try:
        ctypes.CDLL(str(DLL))
    except OSError as exc:
        print(f"native DLL failed to load: {exc}")
        return 1
    print("native DLL loads correctly")
    return 0


if __name__ == "__main__":
    sys.exit(main())
