"""Composite HID report descriptor and report encoders.

The bridge presents a single HID-over-GATT peripheral that exposes three
top-level collections:

* Report ID 1 - boot-compatible 8-byte keyboard report (modifiers + 6 keys)
* Report ID 2 - relative mouse (5 buttons, X, Y, wheel)
* Report ID 3 - consumer control (media keys), 16-bit usage array

The descriptor is built byte-by-byte rather than pasted as a hex blob so the
item structure stays auditable, and a real HID item parser (below) verifies the
resulting report layout.  The tests assert the exact bit widths that the
encoders produce, which is what actually keeps the two halves honest.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Report identifiers
# ---------------------------------------------------------------------------

REPORT_ID_KEYBOARD = 1
REPORT_ID_MOUSE = 2
REPORT_ID_CONSUMER = 3

KEYBOARD_REPORT_SIZE = 8  # modifiers, reserved, 6 key slots
MOUSE_REPORT_SIZE = 4  # buttons, dx, dy, wheel
CONSUMER_REPORT_SIZE = 2  # 16-bit usage

# ---------------------------------------------------------------------------
# HID item helpers
# ---------------------------------------------------------------------------

TAG_INPUT = 0x8
TAG_OUTPUT = 0x9
TAG_COLLECTION = 0xA
TAG_FEATURE = 0xB
TAG_END_COLLECTION = 0xC

TYPE_MAIN = 0
TYPE_GLOBAL = 1
TYPE_LOCAL = 2


def _item(tag: int, item_type: int, data: int, size: int | None = None) -> bytes:
    """Encode one short HID item."""
    if size is None:
        if data == 0:
            size = 0
        elif -128 <= data <= 127:
            size = 1
        elif -32768 <= data <= 32767:
            size = 2
        else:
            size = 4
    prefix = (tag << 4) | (item_type << 2) | size
    if size == 0:
        return bytes([prefix])
    if size == 1:
        return bytes([prefix, data & 0xFF])
    if size == 2:
        return bytes([prefix]) + (data & 0xFFFF).to_bytes(2, "little")
    return bytes([prefix]) + (data & 0xFFFFFFFF).to_bytes(4, "little")


def _u16(value: int) -> bytes:
    return _item(0x2, TYPE_GLOBAL, value, 2)


# Usage pages
PAGE_GENERIC_DESKTOP = 0x01
PAGE_KEYBOARD = 0x07
PAGE_LED = 0x08
PAGE_BUTTON = 0x09
PAGE_CONSUMER = 0x0C

# Generic desktop usages
USAGE_POINTER = 0x01
USAGE_MOUSE = 0x02
USAGE_KEYBOARD = 0x06
USAGE_X = 0x30
USAGE_Y = 0x31
USAGE_WHEEL = 0x38


def build_keyboard_collection() -> bytes:
    """8-byte keyboard report: 8 modifier bits, 1 pad byte, 6 usage slots."""
    return b"".join(
        [
            _item(0x0, TYPE_GLOBAL, PAGE_GENERIC_DESKTOP),  # Usage Page (Generic Desktop)
            _item(0x0, TYPE_LOCAL, USAGE_KEYBOARD),  # Usage (Keyboard)
            _item(TAG_COLLECTION, TYPE_MAIN, 0x01),  # Collection (Application)
            _item(0x8, TYPE_GLOBAL, REPORT_ID_KEYBOARD),  # Report ID (1)
            # --- Modifier byte -------------------------------------------------
            _item(0x0, TYPE_GLOBAL, PAGE_KEYBOARD),  # Usage Page (Keyboard/Keypad)
            _item(0x1, TYPE_LOCAL, 0xE0, 1),  # Usage Minimum (Left Control)
            _item(0x2, TYPE_LOCAL, 0xE7, 1),  # Usage Maximum (Right GUI)
            _item(0x1, TYPE_GLOBAL, 0),  # Logical Minimum (0)
            _item(0x2, TYPE_GLOBAL, 1),  # Logical Maximum (1)
            _item(0x7, TYPE_GLOBAL, 1),  # Report Size (1)
            _item(0x9, TYPE_GLOBAL, 8),  # Report Count (8)
            _item(TAG_INPUT, TYPE_MAIN, 0x02),  # Input (Data,Var,Abs)
            # --- Reserved byte -------------------------------------------------
            _item(0x7, TYPE_GLOBAL, 8),  # Report Size (8)
            _item(0x9, TYPE_GLOBAL, 1),  # Report Count (1)
            _item(TAG_INPUT, TYPE_MAIN, 0x03),  # Input (Const,Var,Abs)
            # --- Six key slots --------------------------------------------------
            _item(0x0, TYPE_GLOBAL, PAGE_KEYBOARD),
            _item(0x1, TYPE_LOCAL, 0x00, 1),  # Usage Minimum (0)
            _item(0x2, TYPE_LOCAL, 0xFF, 1),  # Usage Maximum (0xFF)
            _item(0x1, TYPE_GLOBAL, 0),  # Logical Minimum (0)
            _u16(0x00FF),  # Logical Maximum (255)
            _item(0x7, TYPE_GLOBAL, 8),  # Report Size (8)
            _item(0x9, TYPE_GLOBAL, 6),  # Report Count (6)
            _item(TAG_INPUT, TYPE_MAIN, 0x00),  # Input (Data,Array,Abs)
            # --- LED output report ---------------------------------------------
            _item(0x0, TYPE_GLOBAL, PAGE_LED),
            _item(0x1, TYPE_LOCAL, 0x01, 1),  # Usage Minimum (Num Lock)
            _item(0x2, TYPE_LOCAL, 0x05, 1),  # Usage Maximum (Kana)
            _item(0x9, TYPE_GLOBAL, 5),  # Report Count (5)
            _item(0x7, TYPE_GLOBAL, 1),  # Report Size (1)
            _item(TAG_OUTPUT, TYPE_MAIN, 0x02),  # Output (Data,Var,Abs)
            _item(0x9, TYPE_GLOBAL, 1),  # Report Count (1)
            _item(0x7, TYPE_GLOBAL, 3),  # Report Size (3)
            _item(TAG_OUTPUT, TYPE_MAIN, 0x01),  # Output (Const,Var,Abs)
            _item(TAG_END_COLLECTION, TYPE_MAIN, 0),
        ]
    )


def build_mouse_collection() -> bytes:
    """Relative mouse report: 5 buttons + 3 pad bits, dx, dy, wheel (int8)."""
    return b"".join(
        [
            _item(0x0, TYPE_GLOBAL, PAGE_GENERIC_DESKTOP),
            _item(0x0, TYPE_LOCAL, USAGE_MOUSE),
            _item(TAG_COLLECTION, TYPE_MAIN, 0x01),  # Collection (Application)
            _item(0x8, TYPE_GLOBAL, REPORT_ID_MOUSE),
            _item(0x0, TYPE_LOCAL, USAGE_POINTER),
            _item(TAG_COLLECTION, TYPE_MAIN, 0x00),  # Collection (Physical)
            # --- Buttons -------------------------------------------------------
            _item(0x0, TYPE_GLOBAL, PAGE_BUTTON),
            _item(0x1, TYPE_LOCAL, 0x01, 1),
            _item(0x2, TYPE_LOCAL, 0x05, 1),
            _item(0x1, TYPE_GLOBAL, 0),
            _item(0x2, TYPE_GLOBAL, 1),
            _item(0x9, TYPE_GLOBAL, 5),
            _item(0x7, TYPE_GLOBAL, 1),
            _item(TAG_INPUT, TYPE_MAIN, 0x02),
            _item(0x9, TYPE_GLOBAL, 1),
            _item(0x7, TYPE_GLOBAL, 3),
            _item(TAG_INPUT, TYPE_MAIN, 0x03),
            # --- Axes (relative) -----------------------------------------------
            _item(0x0, TYPE_GLOBAL, PAGE_GENERIC_DESKTOP),
            _item(0x0, TYPE_LOCAL, USAGE_X),
            _item(0x0, TYPE_LOCAL, USAGE_Y),
            _item(0x0, TYPE_LOCAL, USAGE_WHEEL),
            _item(0x1, TYPE_GLOBAL, -127),
            _item(0x2, TYPE_GLOBAL, 127),
            _item(0x7, TYPE_GLOBAL, 8),
            _item(0x9, TYPE_GLOBAL, 3),
            _item(TAG_INPUT, TYPE_MAIN, 0x06),  # Input (Data,Var,Rel)
            _item(TAG_END_COLLECTION, TYPE_MAIN, 0),
            _item(TAG_END_COLLECTION, TYPE_MAIN, 0),
        ]
    )


def build_consumer_collection() -> bytes:
    """16-bit consumer usage array, used for media keys."""
    return b"".join(
        [
            _item(0x0, TYPE_GLOBAL, PAGE_CONSUMER),
            _item(0x0, TYPE_LOCAL, 0x01),  # Usage (Consumer Control)
            _item(TAG_COLLECTION, TYPE_MAIN, 0x01),
            _item(0x8, TYPE_GLOBAL, REPORT_ID_CONSUMER),
            _item(0x1, TYPE_GLOBAL, 0),  # Logical Minimum
            _u16(0x03FF),  # Logical Maximum
            _item(0x1, TYPE_LOCAL, 0x00),  # Usage Minimum
            _u16(0x03FF),  # Usage Maximum
            _item(0x7, TYPE_GLOBAL, 16),
            _item(0x9, TYPE_GLOBAL, 1),
            _item(TAG_INPUT, TYPE_MAIN, 0x00),  # Input (Data,Array,Abs)
            _item(TAG_END_COLLECTION, TYPE_MAIN, 0),
        ]
    )


def build_report_descriptor() -> bytes:
    """Return the full composite report descriptor."""
    return build_keyboard_collection() + build_mouse_collection() + build_consumer_collection()


# ---------------------------------------------------------------------------
# Encoders
# ---------------------------------------------------------------------------

#: HID modifier bit positions (byte 0 of the keyboard report)
MOD_LEFT_CTRL = 0x01
MOD_LEFT_SHIFT = 0x02
MOD_LEFT_ALT = 0x04
MOD_LEFT_GUI = 0x08
MOD_RIGHT_CTRL = 0x10
MOD_RIGHT_SHIFT = 0x20
MOD_RIGHT_ALT = 0x40
MOD_RIGHT_GUI = 0x80

MOUSE_BUTTON_LEFT = 0x01
MOUSE_BUTTON_RIGHT = 0x02
MOUSE_BUTTON_MIDDLE = 0x04
MOUSE_BUTTON_BACK = 0x08
MOUSE_BUTTON_FORWARD = 0x10

AXIS_MIN = -127
AXIS_MAX = 127

EMPTY_KEYBOARD_REPORT = bytes(KEYBOARD_REPORT_SIZE)
EMPTY_MOUSE_REPORT = bytes(MOUSE_REPORT_SIZE)


def keyboard_report(modifiers: int, keycodes: list[int] | tuple[int, ...]) -> bytes:
    """Encode an 8-byte keyboard report (without the report ID byte)."""
    if not 0 <= modifiers <= 0xFF:
        raise ValueError("modifiers out of range")
    keys = list(keycodes)[:6]
    if len(keys) < 6:
        keys.extend([0] * (6 - len(keys)))
    for code in keys:
        if not 0 <= code <= 0xFF:
            raise ValueError(f"keycode out of range: {code}")
    return bytes([modifiers, 0x00, *keys])


def mouse_report(
    buttons: int, dx: int, dy: int, wheel: int = 0
) -> bytes:
    """Encode a 4-byte relative mouse report (without the report ID byte).

    Axis values are clamped to the int8 range declared by the descriptor.
    Callers that need larger deltas split the move across reports; the
    accumulator in :mod:`nthbridge.input.pipeline` does exactly that.
    """
    def clamp(value: int) -> int:
        return max(AXIS_MIN, min(AXIS_MAX, int(value)))

    return bytes(
        [
            buttons & 0x1F,
            clamp(dx) & 0xFF,
            clamp(dy) & 0xFF,
            clamp(wheel) & 0xFF,
        ]
    )


def consumer_report(usage: int) -> bytes:
    """Encode a 2-byte consumer control report (0 means 'no key')."""
    if not 0 <= usage <= 0x03FF:
        raise ValueError("consumer usage out of range")
    return usage.to_bytes(2, "little")


# ---------------------------------------------------------------------------
# HID information
# ---------------------------------------------------------------------------

HID_INFORMATION = bytes(
    [
        0x11,  # bcdHID 1.11 (low byte)
        0x01,  # bcdHID 1.11 (high byte)
        0x00,  # bCountryCode
        0x02,  # Flags: NormallyConnectable
    ]
)

#: Appearance value advertised: HID Keyboard (0x03C1). A composite device is
#: allowed to report the HID generic value, but keyboards are what iPadOS
#: surfaces most reliably in Settings > Bluetooth.
APPEARANCE_HID_KEYBOARD = 0x03C1
APPEARANCE_HID_GENERIC = 0x03C0


# ---------------------------------------------------------------------------
# Descriptor parser / validator
# ---------------------------------------------------------------------------

@dataclass
class ReportLayout:
    """Bit layout of one report type for one report ID."""

    report_id: int
    kind: str  # "input" | "output" | "feature"
    bits: int = 0
    usages: list[tuple[int, int]] = field(default_factory=list)

    @property
    def size_bytes(self) -> int:
        if self.bits % 8:
            raise ValueError(
                f"report 0x{self.report_id:02X} {self.kind} is not byte aligned"
            )
        return self.bits // 8


class DescriptorError(ValueError):
    """Raised when a report descriptor is structurally invalid."""


def parse_report_descriptor(data: bytes) -> dict[tuple[int, str], ReportLayout]:
    """Parse a HID report descriptor into per-report bit layouts.

    This is a real (if intentionally small) HID item parser: it tracks global
    and local item state, validates collection nesting, and rejects truncated
    or unknown items.  It is used by the tests and by ``--validate-hid``.
    """
    layouts: dict[tuple[int, str], ReportLayout] = {}
    pos = 0
    report_id = 0
    report_size = 0
    report_count = 0
    logical_min = 0
    usage_page = 0
    usage_min = None
    usage_max = None
    usages: list[int] = []
    depth = 0

    while pos < len(data):
        prefix = data[pos]
        pos += 1
        size = prefix & 0x03
        if size == 3:
            size = 4
        item_type = (prefix >> 2) & 0x03
        tag = (prefix >> 4) & 0x0F
        if pos + size > len(data):
            raise DescriptorError(f"truncated item at offset {pos - 1}")
        raw = data[pos : pos + size]
        pos += size
        value = int.from_bytes(raw, "little") if size else 0

        if item_type == TYPE_MAIN:
            if tag == TAG_COLLECTION:
                depth += 1
            elif tag == TAG_END_COLLECTION:
                depth -= 1
                if depth < 0:
                    raise DescriptorError("unbalanced End Collection")
            elif tag in (TAG_INPUT, TAG_OUTPUT, TAG_FEATURE):
                kind = {TAG_INPUT: "input", TAG_OUTPUT: "output", TAG_FEATURE: "feature"}[tag]
                key = (report_id, kind)
                layout = layouts.setdefault(key, ReportLayout(report_id, kind))
                layout.bits += report_size * report_count
                if usage_min is not None and usage_max is not None:
                    layout.usages.append((usage_page << 16 | usage_min, usage_max))
                for usage in usages:
                    layout.usages.append((usage_page << 16 | usage, usage))
                # Local state is cleared after each main item.
                usage_min = usage_max = None
                usages = []
            # Other main items (e.g. Collection) do not clear local state in a
            # way this validator cares about.
        elif item_type == TYPE_GLOBAL:
            if tag == 0x0:
                usage_page = value
            elif tag == 0x1:
                logical_min = value - (1 << (8 * size)) if size and value >> (8 * size - 1) else value
            elif tag == 0x7:
                report_size = value
            elif tag == 0x8:
                report_id = value
            elif tag == 0x9:
                report_count = value
            # Logical maximum / physical / unit items are irrelevant here.
        elif item_type == TYPE_LOCAL:
            if tag == 0x0:
                usages.append(value)
            elif tag == 0x1:
                usage_min = value
            elif tag == 0x2:
                usage_max = value
        else:
            raise DescriptorError(f"invalid item type at offset {pos - 1}")

    if depth != 0:
        raise DescriptorError("unbalanced collections in report descriptor")
    if logical_min > 0x7F:  # pragma: no cover - defensive
        raise DescriptorError("implausible logical minimum")
    return layouts


def validate_report_descriptor(data: bytes | None = None) -> dict[tuple[int, str], ReportLayout]:
    """Validate the composite descriptor and return its layout.

    Raises :class:`DescriptorError` if any report's width disagrees with the
    encoders in this module.
    """
    data = build_report_descriptor() if data is None else data
    layouts = parse_report_descriptor(data)

    expected = {
        (REPORT_ID_KEYBOARD, "input"): KEYBOARD_REPORT_SIZE,
        (REPORT_ID_KEYBOARD, "output"): 1,
        (REPORT_ID_MOUSE, "input"): MOUSE_REPORT_SIZE,
        (REPORT_ID_CONSUMER, "input"): CONSUMER_REPORT_SIZE,
    }
    for key, want in expected.items():
        layout = layouts.get(key)
        if layout is None:
            raise DescriptorError(f"missing report {key}")
        if layout.size_bytes != want:
            raise DescriptorError(
                f"report {key} is {layout.size_bytes} bytes, encoder writes {want}"
            )
    extra = set(layouts) - set(expected)
    if extra:
        raise DescriptorError(f"unexpected reports in descriptor: {sorted(extra)}")
    # Cross-check the encoders against the declared widths.
    if len(keyboard_report(0, [])) != KEYBOARD_REPORT_SIZE:
        raise DescriptorError("keyboard encoder size mismatch")
    if len(mouse_report(0, 0, 0, 0)) != MOUSE_REPORT_SIZE:
        raise DescriptorError("mouse encoder size mismatch")
    if len(consumer_report(0)) != CONSUMER_REPORT_SIZE:
        raise DescriptorError("consumer encoder size mismatch")
    if len(data) > 512:
        raise DescriptorError("report descriptor exceeds the 512-byte GATT limit")
    return layouts
