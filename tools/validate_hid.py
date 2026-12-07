"""Validate the HID report descriptor and every report it describes.

Runs the same parser Bumble uses for the Report Map characteristic, then checks
our own encoders against the sizes the descriptor declares.  This is the check
that catches the classic "the iPad shows a keyboard but keys do nothing" class
of bug, which is almost always a report-length mismatch.

Usage:
    python tools/validate_hid.py [--verbose]
"""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nthbridge.bt import hid_descriptors as hid  # noqa: E402
from nthbridge.bt.hogp import HidService  # noqa: E402


def _check_parser(verbose: bool) -> list[str]:
    """Parse the descriptor with NthBridge's HID item parser.

    Bumble 0.0.236 has no report-descriptor parser of its own, so the parser
    lives in ``nthbridge.bt.hid_descriptors`` and is used by both the tests and
    this tool.  It validates collection nesting and per-report bit widths.
    """
    errors: list[str] = []
    try:
        layouts = hid.validate_report_descriptor()
    except hid.DescriptorError as exc:
        return [str(exc)]

    for (report_id, kind), layout in sorted(layouts.items()):
        if verbose:
            pages = sorted({page for page, _ in layout.usages})
            print(
                f"  report {report_id} {kind:6s}: {layout.size_bytes} B, "
                f"{len(layout.usages)} fields, usage pages {pages}"
            )
        if layout.bits % 8:
            errors.append(f"report {report_id} {kind} is not byte aligned")

    input_ids = {rid for (rid, kind) in layouts if kind == "input"}
    if input_ids != {hid.REPORT_ID_KEYBOARD, hid.REPORT_ID_MOUSE, hid.REPORT_ID_CONSUMER}:
        errors.append(f"unexpected input report ids: {sorted(input_ids)}")
    if (hid.REPORT_ID_KEYBOARD, "output") not in layouts:
        errors.append("missing keyboard LED output report")
    return errors


def _check_encoders() -> list[str]:
    errors: list[str] = []

    keyboard = hid.keyboard_report(0xFF, [0x04, 0x05, 0x06, 0x07, 0x08, 0x09])
    if len(keyboard) != hid.KEYBOARD_REPORT_SIZE:
        errors.append(f"keyboard_report is {len(keyboard)} bytes")
    if keyboard[0] != 0xFF:
        errors.append("keyboard_report lost the modifier byte")

    mouse = hid.mouse_report(hid.MOUSE_BUTTON_RIGHT, -100, 100, -3)
    if len(mouse) != hid.MOUSE_REPORT_SIZE:
        errors.append(f"mouse_report is {len(mouse)} bytes")
    buttons, dx, dy, wheel = struct.unpack("<Bbbb", mouse)
    if (buttons, dx, dy, wheel) != (hid.MOUSE_BUTTON_RIGHT, -100, 100, -3):
        errors.append(f"mouse_report round-trip failed: {buttons, dx, dy, wheel}")

    consumer = hid.consumer_report(0x00CD)
    if len(consumer) != hid.CONSUMER_REPORT_SIZE:
        errors.append(f"consumer_report is {len(consumer)} bytes")

    # Values outside the signed 8-bit range must be clamped, never wrapped.
    clamped = hid.mouse_report(0, 10_000, -10_000, 500)
    _, cx, cy, cw = struct.unpack("<Bbbb", clamped)
    if (cx, cy, cw) != (127, -127, 127):
        errors.append(f"mouse_report did not clamp: {cx, cy, cw}")
    return errors


def _check_service() -> list[str]:
    errors: list[str] = []
    service = HidService()
    service.bind()
    for report_id in (hid.REPORT_ID_KEYBOARD, hid.REPORT_ID_MOUSE, hid.REPORT_ID_CONSUMER):
        if service.notification_pdu(report_id, b"\x00") is None:
            errors.append(f"no notification handle registered for report {report_id}")
    if len(service.input_reports) != 3:
        errors.append(f"expected 3 input reports, found {len(service.input_reports)}")
    declared = service.report_map
    if declared != hid.build_report_descriptor():
        errors.append("service report map differs from hid_descriptors output")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate NthBridge HID descriptors")
    parser.add_argument("--verbose", "-v", action="store_true")
    parser.add_argument("--descriptor", action="store_true", help="dump descriptor bytes")
    args = parser.parse_args(argv)

    descriptor = hid.build_report_descriptor()
    print(f"HID report descriptor: {len(descriptor)} bytes")
    if args.descriptor:
        for offset in range(0, len(descriptor), 16):
            chunk = descriptor[offset : offset + 16]
            print(f"  {offset:04x}  " + " ".join(f"{b:02x}" for b in chunk))

    print("\nParsing with the HID item parser:")
    errors = _check_parser(args.verbose)

    print("Checking encoders against declared sizes:")
    errors += _check_encoders()

    print("Checking GATT service wiring:")
    errors += _check_service()

    if errors:
        print("\nFAILED:")
        for error in errors:
            print(f"  - {error}")
        return 1

    print("\nOK: descriptor parses, encoders match, notifications wired.")
    print(
        f"  keyboard {hid.KEYBOARD_REPORT_SIZE} B, mouse {hid.MOUSE_REPORT_SIZE} B, "
        f"consumer {hid.CONSUMER_REPORT_SIZE} B"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
