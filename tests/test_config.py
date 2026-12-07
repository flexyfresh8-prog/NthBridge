"""Settings validation, hotkey parsing and persistence."""

from __future__ import annotations

import json

import pytest

from nthbridge.config import (
    ConfigError,
    Settings,
    default_hotkey,
    parse_hotkey,
)


class TestValidation:
    def test_defaults_are_valid(self):
        Settings().validate()

    def test_forwarding_never_starts_automatically(self):
        # Safety invariant: capture requires an explicit user action every launch.
        assert Settings().start_forwarding_on_connect is False

    @pytest.mark.parametrize("value", [0.0, 0.01, 10.5, -1.0])
    def test_sensitivity_out_of_range_rejected(self, value):
        with pytest.raises(ConfigError):
            Settings(mouse_sensitivity=value).validate()

    @pytest.mark.parametrize("value", [0.05, 1.0, 10.0])
    def test_sensitivity_bounds_accepted(self, value):
        Settings(mouse_sensitivity=value).validate()

    def test_unknown_mouse_rate_rejected(self):
        with pytest.raises(ConfigError):
            Settings(mouse_rate_hz=333).validate()

    def test_known_mouse_rates_accepted(self):
        for rate in (0, 125, 250, 500, 1000):
            Settings(mouse_rate_hz=rate).validate()

    def test_empty_device_name_rejected(self):
        with pytest.raises(ConfigError):
            Settings(device_name="   ").validate()

    def test_overlong_device_name_rejected_because_advertising_is_capped(self):
        with pytest.raises(ConfigError):
            Settings(device_name="N" * 21).validate()

    def test_unknown_capture_mode_rejected(self):
        with pytest.raises(ConfigError):
            Settings(capture_mode="aggressive").validate()


class TestHotkey:
    def test_default_hotkey_is_ctrl_alt_q(self):
        hotkey = default_hotkey()
        assert hotkey.vk == 0x51
        assert hotkey.modifiers == frozenset({"ctrl", "alt"})

    def test_matches_left_and_right_modifiers(self):
        hotkey = default_hotkey()
        assert hotkey.matches(0x05, 0x51) is True   # left ctrl + left alt
        assert hotkey.matches(0x15, 0x51) is True   # right ctrl + left alt
        assert hotkey.matches(0x04, 0x51) is False  # alt alone is not enough

    def test_extra_modifier_prevents_match(self):
        hotkey = default_hotkey()
        assert hotkey.matches(0x07, 0x51) is False  # ctrl+alt+shift is not it

    def test_wrong_key_does_not_match(self):
        assert default_hotkey().matches(0x05, 0x57) is False

    @pytest.mark.parametrize("text", ["ctrl+alt+f9", "control+menu+f9", "CTRL-ALT-F9"])
    def test_aliases_and_separators(self, text):
        hotkey = parse_hotkey(text)
        assert hotkey.vk == 0x78
        assert "ctrl" in hotkey.modifiers and "alt" in hotkey.modifiers

    @pytest.mark.parametrize(
        "text",
        ["q", "ctrl+q", "alt+q", "ctrl+alt", "ctrl+alt+pause", "ctrl+alt+q+z"],
    )
    def test_invalid_hotkeys_rejected(self, text):
        with pytest.raises(ConfigError):
            parse_hotkey(text)

    def test_settings_validate_rejects_bad_hotkey(self):
        with pytest.raises(ConfigError):
            Settings(panic_hotkey="shift+q").validate()


class TestPersistence:
    def test_round_trip(self, tmp_path):
        path = tmp_path / "config.json"
        settings = Settings(mouse_sensitivity=1.75, invert_scroll=True, mouse_rate_hz=250)
        settings.save(path)
        loaded = Settings.load(path)
        assert loaded.mouse_sensitivity == 1.75
        assert loaded.invert_scroll is True
        assert loaded.mouse_rate_hz == 250

    def test_missing_file_returns_defaults(self, tmp_path):
        assert Settings.load(tmp_path / "nope.json") == Settings()

    def test_corrupt_json_falls_back_to_defaults(self, tmp_path):
        path = tmp_path / "config.json"
        path.write_text("{ this is not json", encoding="utf-8")
        assert Settings.load(path) == Settings()

    def test_invalid_values_in_file_fall_back_to_defaults(self, tmp_path):
        path = tmp_path / "config.json"
        path.write_text(json.dumps({"mouse_sensitivity": 99}), encoding="utf-8")
        assert Settings.load(path).mouse_sensitivity == 1.0

    def test_unknown_keys_are_ignored_not_fatal(self, tmp_path):
        path = tmp_path / "config.json"
        path.write_text(json.dumps({"telemetry": True, "mouse_sensitivity": 2.0}), encoding="utf-8")
        loaded = Settings.load(path)
        assert loaded.mouse_sensitivity == 2.0
        assert not hasattr(loaded, "telemetry")

    def test_save_creates_parent_directory(self, tmp_path):
        path = tmp_path / "deep" / "nested" / "config.json"
        Settings().save(path)
        assert path.exists()

    def test_save_is_atomic_leaving_no_temp_files(self, tmp_path):
        Settings().save(tmp_path / "config.json")
        assert [p.name for p in tmp_path.iterdir()] == ["config.json"]

    def test_saving_invalid_settings_raises_instead_of_writing(self, tmp_path):
        path = tmp_path / "config.json"
        with pytest.raises(ConfigError):
            Settings(mouse_rate_hz=7).save(path)
        assert not path.exists()

    def test_json_is_human_readable(self, tmp_path):
        path = tmp_path / "config.json"
        Settings().save(path)
        text = path.read_text(encoding="utf-8")
        assert "\n  " in text and "device_name" in text
