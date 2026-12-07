"""HID descriptor and report encoding tests.

The descriptor is the contract with iPadOS: if it is wrong the device pairs and
then does nothing, which is the hardest failure to diagnose. These tests parse
the descriptor back with a real HID item parser rather than trusting the bytes.
"""

from __future__ import annotations

import struct

import pytest

from nthbridge.bt import hid_descriptors as hid


def test_descriptor_parses_and_declares_three_input_reports():
    layouts = hid.validate_report_descriptor()
    input_reports = {rid for (rid, kind) in layouts if kind == "input"}
    assert input_reports == {1, 2, 3}


def test_keyboard_report_is_eight_bytes_with_six_key_slots():
    layout = hid.validate_report_descriptor()[(1, "input")]
    assert layout.size_bytes == 8
    report = hid.keyboard_report(0x02, [0x04, 0x05, 0x06, 0x07, 0x08, 0x09])
    assert len(report) == 8
    # modifier byte, reserved byte, then six keycodes
    assert report[0] == 0x02
    assert report[1] == 0x00
    assert list(report[2:]) == [0x04, 0x05, 0x06, 0x07, 0x08, 0x09]


def test_mouse_report_has_buttons_axes_and_wheel():
    layout = hid.validate_report_descriptor()[(2, "input")]
    assert layout.size_bytes == 7
    report = hid.mouse_report(buttons=0x05, dx=120, dy=-40, wheel=1)
    assert len(report) == 7
    buttons, dx, dy, wheel, pan = struct.unpack("<Bhhbb", report)
    assert (buttons, dx, dy, wheel, pan) == (0x05, 120, -40, 1, 0)


def test_mouse_axis_is_clamped_to_descriptor_range():
    # -127..127 is what the descriptor declares; anything larger must be split
    # by the pipeline, never silently wrapped by the encoder.
    report = hid.mouse_report(0, 40000, -40000, 0)
    _, dx, dy, _, _ = struct.unpack("<Bhhbb", report)
    assert dx == 32767
    assert dy == -32767


def test_mouse_wheel_clamps_to_signed_byte():
    report = hid.mouse_report(0, 0, 0, 900)
    assert struct.unpack("<Bhhbb", report)[3] == 127


def test_consumer_report_carries_usage_little_endian():
    layout = hid.validate_report_descriptor()[(3, "input")]
    assert layout.size_bytes == 2
    assert hid.consumer_report(0x00CD) == b"\xcd\x00"
    assert hid.consumer_report(0) == b"\x00\x00"


def test_descriptor_opens_with_a_keyboard_collection():
    raw = hid.build_report_descriptor()
    # Generic Desktop / Keyboard / Application -- iPadOS recognises this as a
    # keyboard before it looks at anything else.
    assert raw[:6] == bytes([0x05, 0x01, 0x09, 0x06, 0xA1, 0x01])
    for report_id in (1, 2, 3):
        assert bytes([0x85, report_id]) in raw
    # Balanced collections are proven by the parser (validate_report_descriptor),
    # not by counting bytes: 0xA1/0xC0 also appear inside data fields.


def test_parser_rejects_truncated_descriptor():
    with pytest.raises(hid.DescriptorError):
        hid.parse_report_descriptor(b"\x05\x01\x09")


def test_keyboard_report_truncates_beyond_six_keys_instead_of_raising():
    # The encoder must never raise on the hot path; the pipeline already keeps
    # rollover at six, so a seventh key is dropped rather than crashing capture.
    report = hid.keyboard_report(0, [1, 2, 3, 4, 5, 6, 7])
    assert list(report[2:]) == [1, 2, 3, 4, 5, 6]


def test_report_ids_are_unique_and_sequential():
    assert hid.REPORT_ID_KEYBOARD == 1
    assert hid.REPORT_ID_MOUSE == 2
    assert hid.REPORT_ID_CONSUMER == 3
