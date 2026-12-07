"""Windows scan code -> HID usage translation.

Mapping is done from the PS/2 set-1 make code rather than the virtual key,
because scan codes describe physical keys and are therefore layout-stable:
a French AZERTY laptop and a US QWERTY laptop send the same scan code for the
physical key in the same position, which is exactly what a HID keyboard should
report.  Virtual keys are used only for modifiers and for media keys, where
Windows normalises them for us.
"""

from __future__ import annotations

from dataclasses import dataclass

from nthbridge.bt import hid_descriptors as hid

# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------

#: (hid_usage, set-1 make code, extended)
_KEY_TABLE: tuple[tuple[int, int, bool], ...] = (
    # Letters
    (0x04, 0x1E, False), (0x05, 0x30, False), (0x06, 0x2E, False),
    (0x07, 0x20, False), (0x08, 0x12, False), (0x09, 0x21, False),
    (0x0A, 0x22, False), (0x0B, 0x23, False), (0x0C, 0x17, False),
    (0x0D, 0x24, False), (0x0E, 0x25, False), (0x0F, 0x26, False),
    (0x10, 0x32, False), (0x11, 0x31, False), (0x12, 0x18, False),
    (0x13, 0x19, False), (0x14, 0x10, False), (0x15, 0x13, False),
    (0x16, 0x1F, False), (0x17, 0x14, False), (0x18, 0x16, False),
    (0x19, 0x2F, False), (0x1A, 0x11, False), (0x1B, 0x2D, False),
    (0x1C, 0x15, False), (0x1D, 0x2C, False),
    # Digits 1..0
    (0x1E, 0x02, False), (0x1F, 0x03, False), (0x20, 0x04, False),
    (0x21, 0x05, False), (0x22, 0x06, False), (0x23, 0x07, False),
    (0x24, 0x08, False), (0x25, 0x09, False), (0x26, 0x0A, False),
    (0x27, 0x0B, False),
    # Punctuation
    (0x2D, 0x0C, False), (0x2E, 0x0D, False), (0x2F, 0x1A, False),
    (0x30, 0x1B, False), (0x31, 0x2B, False), (0x33, 0x27, False),
    (0x34, 0x28, False), (0x35, 0x29, False), (0x36, 0x33, False),
    (0x37, 0x34, False), (0x38, 0x35, False),
    # Editing / whitespace
    (0x28, 0x1C, False),  # Enter
    (0x29, 0x01, False),  # Escape
    (0x2A, 0x0E, False),  # Backspace
    (0x2B, 0x0F, False),  # Tab
    (0x2C, 0x39, False),  # Space
    (0x39, 0x3A, False),  # Caps Lock
    # Function row
    (0x3A, 0x3B, False), (0x3B, 0x3C, False), (0x3C, 0x3D, False),
    (0x3D, 0x3E, False), (0x3E, 0x3F, False), (0x3F, 0x40, False),
    (0x40, 0x41, False), (0x41, 0x42, False), (0x42, 0x43, False),
    (0x43, 0x44, False), (0x44, 0x57, False), (0x45, 0x58, False),
    # System
    (0x47, 0x46, False),  # Scroll Lock
    (0x48, 0x45, False),  # Pause (handled by VK override too)
    (0x49, 0x52, True),   # Insert
    (0x4A, 0x47, True),   # Home
    (0x4B, 0x49, True),   # Page Up
    (0x4C, 0x53, True),   # Delete
    (0x4D, 0x4F, True),   # End
    (0x4E, 0x51, True),   # Page Down
    (0x4F, 0x4D, True),   # Right
    (0x50, 0x4B, True),   # Left
    (0x51, 0x50, True),   # Down
    (0x52, 0x48, True),   # Up
    (0x65, 0x5D, True),   # Application / Menu
    # Keypad (num lock on)
    (0x53, 0x45, False),  # Num Lock
    (0x54, 0x35, True),   # KP /
    (0x55, 0x37, False),  # KP *
    (0x56, 0x4A, False),  # KP -
    (0x57, 0x4E, False),  # KP +
    (0x58, 0x1C, True),   # KP Enter
    (0x59, 0x47, False), (0x5A, 0x48, False), (0x5B, 0x49, False),
    (0x5C, 0x4B, False), (0x5D, 0x4C, False), (0x5E, 0x4D, False),
    (0x5F, 0x4F, False), (0x60, 0x50, False), (0x61, 0x51, False),
    (0x62, 0x52, False), (0x63, 0x53, False),
    # Modifiers (reported through the modifier byte, tracked here so that a
    # scan code is never silently dropped)
    (0xE0, 0x1D, False), (0xE1, 0x2A, False), (0xE2, 0x38, False),
    (0xE3, 0x5B, True), (0xE4, 0x1D, True), (0xE5, 0x36, False),
    (0xE6, 0x38, True), (0xE7, 0x5C, True),
)

SCANCODE_TO_USAGE: dict[tuple[int, bool], int] = {
    (scan, ext): usage for usage, scan, ext in _KEY_TABLE
}
USAGE_TO_SCANCODE: dict[int, tuple[int, bool]] = {
    usage: (scan, ext) for usage, scan, ext in _KEY_TABLE
}

MODIFIER_USAGES: frozenset[int] = frozenset(range(0xE0, 0xE8))

#: Windows virtual-key -> HID modifier bit
VK_MODIFIERS: dict[int, int] = {
    0xA0: hid.MOD_LEFT_SHIFT,
    0xA1: hid.MOD_RIGHT_SHIFT,
    0xA2: hid.MOD_LEFT_CTRL,
    0xA3: hid.MOD_RIGHT_CTRL,
    0xA4: hid.MOD_LEFT_ALT,
    0xA5: hid.MOD_RIGHT_ALT,
    0x5B: hid.MOD_LEFT_GUI,
    0x5C: hid.MOD_RIGHT_GUI,
}

#: Virtual keys whose scan code is ambiguous and must be resolved by VK
VK_OVERRIDES: dict[int, int] = {
    0x13: 0x48,  # Pause
    0x2C: 0x46,  # Print Screen
    0x90: 0x53,  # Num Lock (when toggled off, scan code is 0x45 anyway)
}

#: Media keys -> Consumer page usages
VK_CONSUMER: dict[int, int] = {
    0xAD: 0xE2,  # Volume Mute
    0xAE: 0xEA,  # Volume Down
    0xAF: 0xE9,  # Volume Up
    0xB0: 0xB6,  # Next Track
    0xB1: 0xB5,  # Previous Track
    0xB2: 0xB7,  # Stop
    0xB3: 0xCD,  # Play / Pause
    0x24: 0x00,  # (placeholder: VK_HOME is a normal key)
    0x6F: 0x70,  # Brightness Down (OEM)
    0x70: 0x6F,  # Brightness Up (OEM)
    0x71: 0xE8,  # Media Launch
    0x72: 0xED,  # Media Browser
    0x73: 0xEF,  # Media Eject (not on iPad, harmless)
}
del VK_CONSUMER[0x24]

#: Raw Input mouse flag -> HID button bit (used by the pure-Python fallback
#: backend, which forwards ``usButtonFlags`` verbatim).
MOUSE_FLAG_TO_BUTTON: dict[int, int] = {
    0x0001: hid.MOUSE_BUTTON_LEFT,
    0x0002: hid.MOUSE_BUTTON_RIGHT,
    0x0004: hid.MOUSE_BUTTON_MIDDLE,
    0x0008: hid.MOUSE_BUTTON_BACK,      # RI_MOUSE_BUTTON_4
    0x0010: hid.MOUSE_BUTTON_FORWARD,   # RI_MOUSE_BUTTON_5
}

#: Normalised button index -> HID button bit.  The native capture module emits
#: 0..4 (left, right, middle, back, forward) so that the flag layout never
#: leaks across the ABI boundary.
MOUSE_INDEX_TO_BUTTON: dict[int, int] = {
    0: hid.MOUSE_BUTTON_LEFT,
    1: hid.MOUSE_BUTTON_RIGHT,
    2: hid.MOUSE_BUTTON_MIDDLE,
    3: hid.MOUSE_BUTTON_BACK,
    4: hid.MOUSE_BUTTON_FORWARD,
}


@dataclass(frozen=True)
class MappedKey:
    """Result of translating one Windows key event."""

    usage: int | None
    modifiers: int
    is_modifier: bool
    page: str  # "keyboard" | "consumer" | "unknown"
    label: str


def _label(usage: int) -> str:
    """Human-readable label used by the diagnostics view."""
    if 0x04 <= usage <= 0x1D:
        return chr(ord("A") + usage - 0x04)
    if 0x1E <= usage <= 0x27:
        digit = usage - 0x1E
        return "0" if digit == 9 else str(digit + 1)
    if usage in USAGE_TO_SCANCODE:
        return f"usage 0x{usage:02X}"
    return "unknown"


class KeyMapper:
    """Stateful translator: keeps modifier state and resolves keys.

    The mapper is deliberately allocation-light: it is called from the
    forwarding path for every key transition, so it only touches plain ints
    and sets.
    """

    def __init__(self, remap: dict[int, int] | None = None) -> None:
        self.modifier_bits = 0
        self._held_modifier_vks: set[int] = set()
        self.remap: dict[int, int] = dict(remap or {})
        self._remap_held: dict[int, int] = {}

    def set_remap(self, remap: dict[int, int]) -> None:
        self.remap = dict(remap)
        self._remap_held.clear()

    def reset(self) -> None:
        self.modifier_bits = 0
        self._held_modifier_vks.clear()
        self._remap_held.clear()

    def translate(
        self,
        *,
        scan_code: int,
        extended: bool,
        vk: int,
        down: bool,
    ) -> MappedKey:
        """Translate one physical key transition into a HID usage."""
        # A modifier's own key-down must be reflected in the same report as the
        # key it modifies, so modifier state is updated before returning.
        modifier_bit = VK_MODIFIERS.get(vk)
        if modifier_bit is not None:
            if down:
                self._held_modifier_vks.add(vk)
                self.modifier_bits |= modifier_bit
            else:
                self._held_modifier_vks.discard(vk)
                self.modifier_bits &= ~modifier_bit
            return MappedKey(
                usage=0xE0 + (modifier_bit.bit_length() - 1),
                modifiers=self.modifier_bits,
                is_modifier=True,
                page="keyboard",
                label="modifier",
            )

        consumer = VK_CONSUMER.get(vk)
        if consumer is not None:
            return MappedKey(
                usage=consumer,
                modifiers=self.modifier_bits,
                is_modifier=False,
                page="consumer",
                label="media",
            )

        usage = VK_OVERRIDES.get(vk)
        if usage is None:
            usage = SCANCODE_TO_USAGE.get((scan_code, extended))
        if usage is None and not extended:
            usage = SCANCODE_TO_USAGE.get((scan_code, False))
        if usage is None:
            return MappedKey(
                usage=None,
                modifiers=self.modifier_bits,
                is_modifier=False,
                page="unknown",
                label="unknown",
            )

        # Optional user remapping. Remapping onto a modifier is supported by
        # synthesising the modifier bit while the source key is held.
        target = self.remap.get(usage)
        if target is not None:
            if target in MODIFIER_BITS_BY_USAGE:
                bit = MODIFIER_BITS_BY_USAGE[target]
                if down:
                    self._remap_held[usage] = bit
                    self.modifier_bits |= bit
                else:
                    bit = self._remap_held.pop(usage, bit)
                    self.modifier_bits &= ~bit
                return MappedKey(
                    usage=target,
                    modifiers=self.modifier_bits,
                    is_modifier=True,
                    page="keyboard",
                    label="remapped",
                )
            usage = target

        return MappedKey(
            usage=usage,
            modifiers=self.modifier_bits,
            is_modifier=usage in MODIFIER_USAGES,
            page="keyboard",
            label=_label(usage),
        )


# ---------------------------------------------------------------------------
# Remapping support
# ---------------------------------------------------------------------------

MODIFIER_BITS_BY_USAGE: dict[int, int] = {
    0xE0: hid.MOD_LEFT_CTRL,
    0xE1: hid.MOD_LEFT_SHIFT,
    0xE2: hid.MOD_LEFT_ALT,
    0xE3: hid.MOD_LEFT_GUI,
    0xE4: hid.MOD_RIGHT_CTRL,
    0xE5: hid.MOD_RIGHT_SHIFT,
    0xE6: hid.MOD_RIGHT_ALT,
    0xE7: hid.MOD_RIGHT_GUI,
}

_NAMED_USAGES: dict[str, int] = {
    "escape": 0x29,
    "tab": 0x2B,
    "caps_lock": 0x39,
    "space": 0x2C,
    "enter": 0x28,
    "backspace": 0x2A,
    "insert": 0x49,
    "delete": 0x4C,
    "home": 0x4A,
    "end": 0x4D,
    "page_up": 0x4B,
    "page_down": 0x4E,
    "up": 0x52,
    "down": 0x51,
    "left": 0x50,
    "right": 0x4F,
    "print_screen": 0x46,
    "scroll_lock": 0x47,
    "pause": 0x48,
    "num_lock": 0x53,
    "menu": 0x65,
    "left_ctrl": 0xE0,
    "left_shift": 0xE1,
    "left_alt": 0xE2,
    "left_gui": 0xE3,
    "right_ctrl": 0xE4,
    "right_shift": 0xE5,
    "right_alt": 0xE6,
    "right_gui": 0xE7,
}

for _index, _letter in enumerate("abcdefghijklmnopqrstuvwxyz"):
    _NAMED_USAGES[_letter] = 0x04 + _index
for _index, _digit in enumerate("1234567890"):
    _NAMED_USAGES[_digit] = 0x1E + _index
for _index in range(1, 13):
    _NAMED_USAGES[f"f{_index}"] = 0x3A + _index - 1


def parse_key_name(name: str) -> int:
    """Resolve a human key name to a HID usage (used by remapping)."""
    key = name.strip().lower().replace(" ", "_").replace("-", "_")
    if key in _NAMED_USAGES:
        return _NAMED_USAGES[key]
    if key.startswith("0x"):
        return int(key, 16)
    raise ValueError(f"unknown key name: {name}")


def build_remap_table(remap: dict[str, str]) -> dict[int, int]:
    """Turn a settings mapping of key names into a usage-to-usage table."""
    table: dict[int, int] = {}
    for source, target in remap.items():
        table[parse_key_name(source)] = parse_key_name(target)
    return table


class RemapMixin:  # pragma: no cover - documentation anchor
    """Remapping is implemented directly on :class:`KeyMapper`."""
