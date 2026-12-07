"""Input event model shared by the native capture module and Python.

The wire format is a fixed 24-byte record so that the native producer and the
Python consumer can share a ring buffer without ever serialising anything.
On Windows the timestamp is QueryPerformanceCounter converted to nanoseconds by
the producer; ``time.perf_counter_ns()`` uses the same QPC time base, so
capture-to-consume latency is measured on one clock with no resynchronisation.
"""

from __future__ import annotations

import ctypes
import struct
from dataclasses import dataclass
from enum import IntEnum

EVENT_STRUCT_FORMAT = "<QIIii"
EVENT_STRUCT_SIZE = struct.calcsize(EVENT_STRUCT_FORMAT)  # 24 bytes


class EventKind(IntEnum):
    KEY = 1
    MOUSE_BUTTON = 2
    MOUSE_MOVE = 3
    MOUSE_WHEEL = 4
    #: Emitted by the capture layer when capture starts/stops or a watchdog
    #: forces local input back on.  ``value1`` carries a CaptureState value.
    CAPTURE_STATE = 5
    #: Periodic liveness marker; lets the consumer detect a dead producer.
    HEARTBEAT = 6


class CaptureState(IntEnum):
    STOPPED = 0
    STARTED = 1
    RESTORED_BY_PANIC = 2
    RESTORED_BY_WATCHDOG = 3
    DEVICE_ERROR = 4


class RawEvent(ctypes.Structure):
    """ctypes mirror of the native ``nb_event`` struct."""

    _fields_ = [
        ("timestamp_ns", ctypes.c_uint64),
        ("kind", ctypes.c_uint32),
        ("code", ctypes.c_uint32),
        ("value1", ctypes.c_int32),
        ("value2", ctypes.c_int32),
    ]


assert ctypes.sizeof(RawEvent) == EVENT_STRUCT_SIZE


@dataclass(frozen=True, slots=True)
class InputEvent:
    timestamp_ns: int
    kind: EventKind
    code: int
    value1: int
    value2: int

    def pack(self) -> bytes:
        return struct.pack(
            EVENT_STRUCT_FORMAT,
            self.timestamp_ns,
            int(self.kind),
            self.code,
            self.value1,
            self.value2,
        )

    @classmethod
    def unpack(cls, data: bytes) -> "InputEvent":
        ts, kind, code, v1, v2 = struct.unpack(EVENT_STRUCT_FORMAT, data)
        return cls(ts, EventKind(kind), code, v1, v2)


# ---------------------------------------------------------------------------
# Event constructors used by tests, the replay tool and the fallback backend
# ---------------------------------------------------------------------------


def key_event(timestamp_ns: int, scan_code: int, down: bool, extended: bool, vk: int) -> InputEvent:
    return InputEvent(
        timestamp_ns,
        EventKind.KEY,
        (scan_code & 0xFF) | (vk << 8),
        1 if down else 0,
        (0x1 if extended else 0),
    )


def mouse_button_event(timestamp_ns: int, raw_flag: int, down: bool) -> InputEvent:
    return InputEvent(timestamp_ns, EventKind.MOUSE_BUTTON, raw_flag, 1 if down else 0, 0)


def mouse_move_event(timestamp_ns: int, dx: int, dy: int) -> InputEvent:
    return InputEvent(timestamp_ns, EventKind.MOUSE_MOVE, 0, dx, dy)


def mouse_wheel_event(timestamp_ns: int, delta: int) -> InputEvent:
    return InputEvent(timestamp_ns, EventKind.MOUSE_WHEEL, 0, delta, 0)


def decode_key(event: InputEvent) -> tuple[int, int, bool, bool]:
    """Return ``(scan_code, vk, down, extended)`` for a KEY event."""
    return (
        event.code & 0xFF,
        (event.code >> 8) & 0xFF,
        event.value1 != 0,
        bool(event.value2 & 0x1),
    )
