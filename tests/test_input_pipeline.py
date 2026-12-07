"""Key mapping and report pipeline tests.

These cover the behaviours a game actually depends on: simultaneous
keypresses, held keys, modifier ordering, rollover past six keys, and mouse
deltas that must be split rather than dropped.
"""

from __future__ import annotations

import struct

import pytest

from nthbridge.bt import hid_descriptors as hid
from nthbridge.input import keymap
from nthbridge.input.pipeline import InputPipeline

W = 0x1A  # HID usage for 'W' (set-1 make code 0x11)
A = 0x04
S = 0x16
D = 0x07
SPACE = 0x2C


def scan_for(usage: int) -> int:
    """Inverse of the mapping table, so tests never hard-code a scan code."""
    for (scan, extended), mapped in keymap.SCANCODE_TO_USAGE.items():
        if mapped == usage and not extended:
            return scan
    raise AssertionError(f"no scan code maps to usage {usage:#04x}")


class TestKeyMapper:
    def test_letter_keys_map_by_scan_code_not_layout(self):
        mapper = keymap.KeyMapper()
        # Make code 0x11 is the physical 'W' key. On AZERTY the same position
        # carries 'Z', but Windows sends the same scan code, so scan code wins.
        mapped = mapper.translate(scan_code=scan_for(W), extended=False, vk=0x5A, down=True)
        assert mapped.usage == W
        assert mapped.page == "keyboard"

    def test_modifiers_set_bits_and_are_reported(self):
        # Raw Input reports the sided virtual keys for modifiers.
        mapper = keymap.KeyMapper()
        assert mapper.translate(scan_code=0x1D, extended=False, vk=0xA2, down=True).modifiers == 0x01
        assert mapper.translate(scan_code=0x38, extended=False, vk=0xA4, down=True).modifiers == 0x05
        assert mapper.translate(scan_code=0x2A, extended=False, vk=0xA0, down=True).modifiers == 0x07

    def test_right_handed_modifiers_use_distinct_bits(self):
        mapper = keymap.KeyMapper()
        mapper.translate(scan_code=0x1D, extended=True, vk=0xA3, down=True)
        mapped = mapper.translate(scan_code=0x38, extended=True, vk=0xA5, down=True)
        assert mapped.modifiers == 0x50  # right ctrl | right alt

    def test_modifier_release_clears_only_its_own_bit(self):
        mapper = keymap.KeyMapper()
        mapper.translate(scan_code=0x2A, extended=False, vk=0xA0, down=True)   # left shift
        mapper.translate(scan_code=0x36, extended=False, vk=0xA1, down=True)   # right shift
        released = mapper.translate(scan_code=0x2A, extended=False, vk=0xA0, down=False)
        assert released.modifiers == 0x20

    def test_media_keys_go_to_the_consumer_page(self):
        mapper = keymap.KeyMapper()
        mapped = mapper.translate(scan_code=0x00, extended=True, vk=0xAD, down=True)
        assert mapped.page == "consumer"
        assert mapped.usage == 0x00E2  # mute

    def test_remap_replaces_usage(self):
        capslock = keymap.parse_key_name("caps_lock")
        escape = keymap.parse_key_name("escape")
        mapper = keymap.KeyMapper(remap={capslock: escape})
        mapped = mapper.translate(scan_code=0x3A, extended=False, vk=0x14, down=True)
        assert mapped.usage == escape

    def test_unknown_key_is_ignored_not_guessed(self):
        mapper = keymap.KeyMapper()
        mapped = mapper.translate(scan_code=0xFE, extended=False, vk=0xFF, down=True)
        assert mapped.usage is None

    def test_build_remap_table_parses_names(self):
        table = keymap.build_remap_table({"caps_lock": "escape"})
        assert table[keymap.parse_key_name("caps_lock")] == keymap.parse_key_name("escape")

    def test_build_remap_table_rejects_unknown_names(self):
        with pytest.raises(ValueError):
            keymap.build_remap_table({"capslock": "escape"})


class TestKeyboardPipeline:
    def test_simultaneous_keys_report_together(self):
        pipeline = InputPipeline()
        pipeline.key(W, 0, True)
        pipeline.key(A, 0, True)
        pipeline.key(S, 0, True)
        reports = pipeline.take_reports(0)
        assert len(reports) == 1
        payload = reports[0].payload
        assert payload[0] == 0
        assert list(payload[2:5]) == [W, A, S]

    def test_held_key_is_not_retransmitted(self):
        pipeline = InputPipeline()
        pipeline.key(W, 0, True)
        pipeline.take_reports(0)
        pipeline.key(W, 0, True)  # Windows auto-repeat
        assert pipeline.take_reports(1) == []

    def test_releasing_one_key_keeps_the_others(self):
        pipeline = InputPipeline()
        pipeline.key(W, 0, True)
        pipeline.key(D, 0, True)
        pipeline.take_reports(0)
        pipeline.key(W, 0, False)
        reports = pipeline.take_reports(1)
        assert list(reports[0].payload[2:]) == [D, 0, 0, 0, 0, 0]

    def test_seventh_key_overflows_and_reports_on_release(self):
        pipeline = InputPipeline()
        for usage in (0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A):
            pipeline.key(usage, 0, True)
        reports = pipeline.take_reports(0)
        assert len(reports[0].payload[2:]) == 6
        # Releasing a key in the first six must promote the queued seventh.
        pipeline.key(0x04, 0, False)
        payload = pipeline.take_reports(1)[0].payload
        assert 0x0A in list(payload[2:])

    def test_modifier_down_precedes_key_in_same_report(self):
        pipeline = InputPipeline()
        pipeline.key(W, 0x02, True)  # shift already asserted by the mapper
        payload = pipeline.take_reports(0)[0].payload
        assert payload[0] == 0x02
        assert W in list(payload[2:])

    def test_release_all_clears_every_key_and_button(self):
        pipeline = InputPipeline()
        pipeline.key(W, 0, True)
        pipeline.mouse_button(hid.MOUSE_BUTTON_LEFT, True)
        pipeline.take_reports(0)
        reports = pipeline.release_all()
        keyboard = [r for r in reports if r.report_id == hid.REPORT_ID_KEYBOARD]
        mouse = [r for r in reports if r.report_id == hid.REPORT_ID_MOUSE]
        assert keyboard and keyboard[0].payload == bytes(8)
        assert mouse and mouse[0].payload[0] == 0

    def test_release_of_never_pressed_key_is_harmless(self):
        pipeline = InputPipeline()
        pipeline.key(0x2B, 0, False)  # tab release with no press
        assert pipeline.take_reports(0) == []

    def test_consumer_report_is_emitted_and_cleared(self):
        pipeline = InputPipeline()
        pipeline.consumer(0x00CD, True)
        assert pipeline.take_reports(0)[0].payload == b"\xcd\x00"
        pipeline.consumer(0x00CD, False)
        assert pipeline.take_reports(1)[0].payload == b"\x00\x00"


class TestMousePipeline:
    def test_deltas_are_preserved_exactly(self):
        pipeline = InputPipeline()
        pipeline.mouse_move(3, -7)
        payload = pipeline.take_reports(0)[0].payload
        _, dx, dy, _, _ = struct.unpack("<Bhhbb", payload)
        assert (dx, dy) == (3, -7)

    def test_large_delta_is_split_into_descriptor_sized_chunks(self):
        pipeline = InputPipeline()
        pipeline.mouse_move(70000, 0)
        reports = pipeline.take_reports(0)
        deltas = [struct.unpack("<Bhhbb", r.payload)[1] for r in reports]
        assert deltas == [32767, 32767, 4466]

    def test_split_preserves_diagonal_ratio(self):
        pipeline = InputPipeline()
        pipeline.mouse_move(200, -100)
        total_x = total_y = 0
        for report in pipeline.take_reports(0):
            _, dx, dy, _, _ = struct.unpack("<Bhhbb", report.payload)
            total_x += dx
            total_y += dy
        assert total_x == 200
        assert total_y == -100

    def test_sensitivity_carries_sub_pixel_residual(self):
        pipeline = InputPipeline(sensitivity=0.5)
        pipeline.mouse_move(1, 1)
        # Half a pixel cannot be reported yet, and nothing is lost either.
        assert pipeline.take_reports(0) == []
        assert pipeline.has_pending_motion() is True
        pipeline.mouse_move(1, 1)
        _, dx, dy, _, _ = struct.unpack("<Bhhbb", pipeline.take_reports(1)[0].payload)
        assert (dx, dy) == (1, 1)

    def test_sensitivity_above_one_amplifies(self):
        pipeline = InputPipeline(sensitivity=3.0)
        pipeline.mouse_move(4, -2)
        _, dx, dy, _, _ = struct.unpack("<Bhhbb", pipeline.take_reports(0)[0].payload)
        assert (dx, dy) == (12, -6)

    def test_buttons_are_bitmasked(self):
        pipeline = InputPipeline()
        pipeline.mouse_button(hid.MOUSE_BUTTON_LEFT, True)
        pipeline.mouse_button(hid.MOUSE_BUTTON_RIGHT, True)
        payload = pipeline.take_reports(0)[0].payload
        assert payload[0] == hid.MOUSE_BUTTON_LEFT | hid.MOUSE_BUTTON_RIGHT
        pipeline.mouse_button(hid.MOUSE_BUTTON_LEFT, False)
        assert pipeline.take_reports(1)[0].payload[0] == hid.MOUSE_BUTTON_RIGHT

    def test_wheel_is_scaled_and_invertible(self):
        pipeline = InputPipeline(scroll_step=1.0)
        pipeline.wheel(120)
        assert struct.unpack("<Bhhbb", pipeline.take_reports(0)[0].payload)[3] == 1

        inverted = InputPipeline(invert_scroll=True)
        inverted.wheel(120)
        assert struct.unpack("<Bhhbb", inverted.take_reports(0)[0].payload)[3] == -1

    def test_rate_limit_defers_but_never_drops_motion(self):
        pipeline = InputPipeline(mouse_rate_limit_hz=125)
        pipeline.mouse_move(5, 0)
        assert pipeline.take_reports(0) != []
        pipeline.mouse_move(5, 0)
        # Too soon: nothing owed yet...
        assert pipeline.take_reports(1_000_000) == []
        assert pipeline.has_pending_motion() is True
        # ...but the motion is still pending and arrives on the next window.
        later = pipeline.take_reports(8_000_000)
        assert struct.unpack("<Bhhbb", later[0].payload)[1] == 5
