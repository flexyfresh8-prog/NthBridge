"""User settings: validation, persistence and hotkey parsing."""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from nthbridge import paths

MOUSE_RATE_CHOICES = (0, 125, 250, 500, 1000)

CAPTURE_OBSERVE = "observe"
CAPTURE_EXCLUSIVE = "exclusive"
CAPTURE_MODES = (CAPTURE_OBSERVE, CAPTURE_EXCLUSIVE)


class ConfigError(ValueError):
    """Raised when a settings value is not acceptable."""


@dataclass
class Settings:
    # Device
    device_name: str = "NthBridge"
    transport: str = "usb:8087:0026"
    static_address: str = ""
    connection_method: str = "bumble_ble"
    last_successful_backend: str = ""
    irk: str = ""

    # Input
    mouse_sensitivity: float = 1.0
    mouse_rate_hz: int = 0
    invert_scroll: bool = False
    scroll_step: float = 1.0
    capture_mode: str = CAPTURE_OBSERVE
    panic_hotkey: str = "ctrl+alt+q"
    key_remap: dict[str, str] = field(default_factory=dict)

    # Link
    auto_reconnect: bool = True
    prefer_2m_phy: bool = True
    request_low_interval: bool = True
    diagnostics: bool = False

    # Interface
    overlay_enabled: bool = False
    minimal_mode: bool = False
    remember_window: bool = True

    # Never auto-start capture: forwarding always requires an explicit click.
    start_forwarding_on_connect: bool = False

    def validate(self) -> None:
        if not 0.05 <= float(self.mouse_sensitivity) <= 10.0:
            raise ConfigError("Mouse sensitivity must be between 0.05 and 10.0")
        if int(self.mouse_rate_hz) not in MOUSE_RATE_CHOICES:
            raise ConfigError(f"Mouse rate must be one of {MOUSE_RATE_CHOICES}")
        if not 0.1 <= float(self.scroll_step) <= 5.0:
            raise ConfigError("Scroll step must be between 0.1 and 5.0")
        if self.capture_mode not in CAPTURE_MODES:
            raise ConfigError(f"Capture mode must be one of {CAPTURE_MODES}")
        if not self.device_name.strip():
            raise ConfigError("Device name cannot be empty")
        if len(self.device_name.encode("utf-8")) > 20:
            raise ConfigError("Device name must fit in a 20-byte advertising packet")
        parse_hotkey(self.panic_hotkey)
        for source, target in self.key_remap.items():
            if not source or not target:
                raise ConfigError("Key remapping entries cannot be empty")

    # -- persistence -------------------------------------------------------

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        path = path or paths.config_path()
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls()
        except (OSError, json.JSONDecodeError):
            # A corrupt settings file must never prevent the app from starting.
            return cls()
        known = {f.name for f in fields(cls)}
        settings = cls(**{k: v for k, v in raw.items() if k in known})
        try:
            settings.validate()
        except ConfigError:
            return cls()
        return settings

    def save(self, path: Path | None = None) -> None:
        self.validate()
        save_json_settings(Path(path or paths.config_path()), asdict(self))


def save_json_settings(path: Path, values: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(values, indent=2, sort_keys=True)
    fd, temp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


# ---------------------------------------------------------------------------
# Panic hotkey
# ---------------------------------------------------------------------------

MODIFIER_ALIASES = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "shift": "shift",
    "alt": "alt",
    "menu": "alt",
    "win": "win",
    "super": "win",
    "meta": "win",
    "cmd": "win",
}

#: Virtual-key codes for the supported trigger keys.
_TRIGGER_KEYS = {
    **{chr(code).lower(): code for code in range(ord("A"), ord("Z") + 1)},
    **{str(digit): 0x30 + digit for digit in range(10)},
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
}


@dataclass(frozen=True)
class Hotkey:
    modifiers: frozenset[str]
    vk: int
    text: str

    def matches(self, modifier_state: int, vk: int) -> bool:
        """Check a candidate key-down against this hotkey.

        ``modifier_state`` uses the HID modifier bit layout so it can be fed
        straight from the key mapper.
        """
        if vk != self.vk:
            return False
        ctrl = bool(modifier_state & 0x11)  # left or right control
        shift = bool(modifier_state & 0x22)
        alt = bool(modifier_state & 0x44)
        win = bool(modifier_state & 0x88)
        actual = set()
        if ctrl:
            actual.add("ctrl")
        if shift:
            actual.add("shift")
        if alt:
            actual.add("alt")
        if win:
            actual.add("win")
        return actual == set(self.modifiers)


def parse_hotkey(text: str) -> Hotkey:
    parts = [part.strip().lower() for part in re.split(r"[+\-]", text) if part.strip()]
    if len(parts) < 2:
        raise ConfigError("Hotkey needs at least one modifier and a key, e.g. ctrl+alt+q")
    modifiers: set[str] = set()
    key = None
    for part in parts:
        if part in MODIFIER_ALIASES:
            modifiers.add(MODIFIER_ALIASES[part])
        elif key is None:
            key = part
        else:
            raise ConfigError(f"Unexpected hotkey component: {part}")
    if key is None:
        raise ConfigError("Hotkey is missing its trigger key")
    if key not in _TRIGGER_KEYS:
        raise ConfigError(f"Unsupported hotkey key: {key}")
    if "ctrl" not in modifiers or "alt" not in modifiers:
        raise ConfigError("The emergency hotkey must include Ctrl and Alt")
    return Hotkey(frozenset(modifiers), _TRIGGER_KEYS[key], text.strip())


def default_hotkey() -> Hotkey:
    return parse_hotkey("ctrl+alt+q")
