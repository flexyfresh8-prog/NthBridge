"""Report generation: key rollover, mouse accumulation, rate limiting.

This module is intentionally free of Bluetooth and Windows dependencies so it
can be unit-tested deterministically.  ``take_reports()`` is the only way
reports leave the pipeline, which keeps ordering and coalescing explicit.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from nthbridge.bt import hid_descriptors as hid
from nthbridge.input.keymap import MODIFIER_USAGES

MAX_KEYS = 6
MAX_AXIS_CHUNK = hid.AXIS_MAX
MAX_WHEEL_CHUNK = hid.WHEEL_MAX
#: Hard cap on how many mouse reports a single flush may produce. Anything
#: beyond this stays queued for the next flush instead of flooding the link.
MAX_MOUSE_REPORTS_PER_FLUSH = 16


@dataclass(frozen=True, slots=True)
class Report:
    report_id: int
    payload: bytes


class InputPipeline:
    """Turns translated input into HID reports.

    Guarantees:

    * every key transition is preserved, in order, or explicitly deferred;
    * no key is ever reported twice (auto-repeat is suppressed);
    * releasing a key that was never reported cannot corrupt the report;
    * mouse movement is never smoothed, accelerated or rounded away -- only
      scaled linearly and split into descriptor-sized chunks.
    """

    def __init__(
        self,
        *,
        sensitivity: float = 1.0,
        mouse_rate_limit_hz: int = 0,
        invert_scroll: bool = False,
        scroll_step: float = 1.0,
    ) -> None:
        self.sensitivity = max(0.05, min(10.0, float(sensitivity)))
        self.mouse_rate_limit_hz = max(0, int(mouse_rate_limit_hz))
        self.invert_scroll = bool(invert_scroll)
        self.scroll_step = max(0.1, min(5.0, float(scroll_step)))

        self._modifiers = 0
        self._slots: list[int] = []
        self._overflow: deque[int] = deque()
        self._held: set[int] = set()
        self._kb_dirty = False

        self._mouse_buttons = 0
        self._mouse_dirty = False
        self._dx = 0.0
        self._dy = 0.0
        self._wheel = 0.0
        # Far in the past so the very first movement is never held back by the
        # rate limiter (a 0 here would swallow the first report of a session).
        self._last_mouse_send_ns = -(1 << 62)

        self._consumer_usage = 0
        self._consumer_dirty = False

        # Diagnostics counters (cheap ints, no allocation on the hot path)
        self.keys_pressed = 0
        self.keys_suppressed_repeat = 0
        self.keys_dropped_overflow = 0
        self.mouse_reports = 0
        self.keyboard_reports = 0

    # -- state ------------------------------------------------------------

    @property
    def held_key_count(self) -> int:
        return len(self._held)

    @property
    def modifier_byte(self) -> int:
        return self._modifiers

    @property
    def mouse_buttons(self) -> int:
        return self._mouse_buttons

    def reset(self) -> None:
        self._modifiers = 0
        self._slots.clear()
        self._overflow.clear()
        self._held.clear()
        self._kb_dirty = False
        self._mouse_buttons = 0
        self._mouse_dirty = False
        self._dx = self._dy = 0.0
        self._wheel = 0.0
        self._consumer_usage = 0
        self._consumer_dirty = False

    def set_sensitivity(self, value: float) -> None:
        self.sensitivity = max(0.05, min(10.0, float(value)))

    def set_rate_limit(self, hz: int) -> None:
        self.mouse_rate_limit_hz = max(0, int(hz))

    # -- events -----------------------------------------------------------

    def key(self, usage: int, modifiers: int, down: bool) -> None:
        """Record one key transition (already translated to a HID usage)."""
        self._modifiers = modifiers & 0xFF
        if usage in MODIFIER_USAGES:
            # Modifier state travels in byte 0; it never occupies a key slot.
            self._kb_dirty = True
            return
        if down:
            if usage in self._held:
                self.keys_suppressed_repeat += 1
                return
            self._held.add(usage)
            self.keys_pressed += 1
            if len(self._slots) < MAX_KEYS:
                self._slots.append(usage)
            else:
                # Keep the key tracked so its release is matched later, but
                # defer reporting until a slot frees up.
                self._overflow.append(usage)
                self.keys_dropped_overflow += 1
            self._kb_dirty = True
        else:
            if usage not in self._held:
                return
            self._held.discard(usage)
            if usage in self._slots:
                self._slots.remove(usage)
                if self._overflow:
                    self._slots.append(self._overflow.popleft())
            else:
                try:
                    self._overflow.remove(usage)
                except ValueError:
                    pass
            self._kb_dirty = True

    def mouse_move(self, dx: int, dy: int) -> None:
        if not dx and not dy:
            return
        self._dx += dx * self.sensitivity
        self._dy += dy * self.sensitivity

    def mouse_button(self, bit: int, down: bool) -> None:
        before = self._mouse_buttons
        if down:
            self._mouse_buttons |= bit
        else:
            self._mouse_buttons &= ~bit
        if before != self._mouse_buttons:
            self._mouse_dirty = True

    def wheel(self, raw_delta: int) -> None:
        if not raw_delta:
            return
        ticks = raw_delta / 120.0 * self.scroll_step
        if self.invert_scroll:
            ticks = -ticks
        self._wheel += ticks

    def consumer(self, usage: int, down: bool) -> None:
        new = usage if down else 0
        if new != self._consumer_usage:
            self._consumer_usage = new
            self._consumer_dirty = True

    # -- output -----------------------------------------------------------

    def has_pending_motion(self) -> bool:
        # Compare the raw accumulators, not their integer parts: a sub-pixel
        # residual is still motion owed to the tablet.
        return bool(self._dx or self._dy or self._wheel)

    def next_mouse_deadline_ns(self) -> int | None:
        """When rate limiting defers a report, the earliest time to retry."""
        if not self.has_pending_motion() or not self.mouse_rate_limit_hz:
            return None
        period = 1_000_000_000 // self.mouse_rate_limit_hz
        return self._last_mouse_send_ns + period

    def take_reports(self, now_ns: int) -> list[Report]:
        """Produce the reports owed for the events recorded so far."""
        reports: list[Report] = []

        if self._kb_dirty:
            self._kb_dirty = False
            reports.append(
                Report(
                    hid.REPORT_ID_KEYBOARD,
                    hid.keyboard_report(self._modifiers, self._slots),
                )
            )
            self.keyboard_reports += 1

        if self._consumer_dirty:
            self._consumer_dirty = False
            reports.append(
                Report(hid.REPORT_ID_CONSUMER, hid.consumer_report(self._consumer_usage))
            )

        # Whole-pixel motion is what the report carries; sub-pixel residue stays
        # in the accumulator and must not provoke an empty report of its own.
        dx = int(self._dx)
        dy = int(self._dy)
        wheel = int(self._wheel)
        if dx or dy or wheel or self._mouse_dirty:
            if self.mouse_rate_limit_hz:
                period = 1_000_000_000 // self.mouse_rate_limit_hz
                if now_ns - self._last_mouse_send_ns < period:
                    return reports
            self._last_mouse_send_ns = now_ns
            self._mouse_dirty = False

            self._dx -= dx
            self._dy -= dy
            self._wheel -= wheel

            emitted = 0
            while emitted < MAX_MOUSE_REPORTS_PER_FLUSH:
                chunk_x = max(-MAX_AXIS_CHUNK, min(MAX_AXIS_CHUNK, dx))
                chunk_y = max(-MAX_AXIS_CHUNK, min(MAX_AXIS_CHUNK, dy))
                chunk_w = max(-MAX_WHEEL_CHUNK, min(MAX_WHEEL_CHUNK, wheel))
                if not (chunk_x or chunk_y or chunk_w or self._mouse_buttons):
                    # Still emit a button-only report if buttons changed.
                    if emitted:
                        break
                # When chunking a large move, buttons are reported only once,
                # on the first chunk, so a click is not repeated mid-move.
                buttons = self._mouse_buttons if emitted == 0 else 0
                reports.append(
                    Report(
                        hid.REPORT_ID_MOUSE,
                        hid.mouse_report(buttons, chunk_x, chunk_y, chunk_w),
                    )
                )
                self.mouse_reports += 1
                emitted += 1
                dx -= chunk_x
                dy -= chunk_y
                wheel -= chunk_w
                if not (dx or dy or wheel):
                    break
            # Leftovers (beyond the per-flush cap) return to the accumulator
            # so the motion is preserved rather than lost.
            self._dx += dx
            self._dy += dy
            self._wheel += wheel

        return reports

    def release_all(self) -> list[Report]:
        """Return reports that release every key, button and media key."""
        self.reset()
        return [
            Report(hid.REPORT_ID_KEYBOARD, hid.keyboard_report(0, [])),
            Report(hid.REPORT_ID_MOUSE, hid.mouse_report(0, 0, 0, 0)),
            Report(hid.REPORT_ID_CONSUMER, hid.consumer_report(0)),
        ]
