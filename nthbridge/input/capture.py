"""Capture backend selection and the test/replay backend.

Three implementations share one contract - ``start(callback)``, ``stop()``,
``running`` - so the engine never learns which one it is talking to:

``native``    the compiled module, ring buffer, ~microsecond overhead
``fallback``  pure ctypes Raw Input, usable without a compiler
``replay``    deterministic event source for tests and benchmarks
"""

from __future__ import annotations

import itertools
import threading
import time
from dataclasses import dataclass, field
import logging
from typing import Callable, Iterable, Sequence

from .events import CaptureState, EventKind, InputEvent

logger = logging.getLogger(__name__)

Callback = Callable[[InputEvent], None]


class CaptureBase:
    """Common interface plus the bookkeeping the engine relies on."""

    name = "base"

    def __init__(self) -> None:
        self._callback: Callback | None = None
        self._state = CaptureState.STOPPED

    # -- lifecycle ---------------------------------------------------------

    def start(self, callback: Callback) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def stop(self) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    @property
    def running(self) -> bool:
        return self._state is CaptureState.STARTED

    @property
    def state(self) -> CaptureState:
        return self._state

    @property
    def dropped(self) -> int:
        return 0

    # -- helpers -----------------------------------------------------------

    def _emit(self, event: InputEvent) -> None:
        callback = self._callback
        if callback is None:
            return
        try:
            callback(event)
        except Exception:  # noqa: BLE001 - a consumer bug must not kill capture
            # Losing the whole producer thread over one bad event would leave
            # input unconsumed and the user without a keyboard.
            logger.exception("input consumer raised; event dropped")

    def _emit_state(self, state: CaptureState) -> None:
        self._state = state
        self._emit(
            InputEvent(
                time.perf_counter_ns(),
                EventKind.CAPTURE_STATE,
                0,
                int(state),
                0,
            )
        )


class NativeBackend(CaptureBase):
    """Thin adapter so :class:`~nthbridge.input.native.NativeCapture` fits."""

    name = "native"

    def __init__(self, capture) -> None:
        super().__init__()
        self._capture = capture

    @property
    def dropped(self) -> int:
        return self._capture.dropped

    @property
    def library_path(self) -> str | None:
        return self._capture.library_path

    def start(self, callback: Callback) -> None:
        self._callback = callback
        self._capture.start(callback)
        self._state = CaptureState.STARTED

    def stop(self) -> None:
        self._capture.stop()
        self._state = CaptureState.STOPPED


class FallbackBackend(CaptureBase):
    """Adapter for :class:`~nthbridge.input.fallback.FallbackCapture`."""

    name = "fallback"

    def __init__(self, capture) -> None:
        super().__init__()
        self._capture = capture

    def start(self, callback: Callback) -> None:
        self._callback = callback
        self._capture.start(callback)
        self._state = CaptureState.STARTED

    def stop(self) -> None:
        self._capture.stop()
        self._state = CaptureState.STOPPED


@dataclass
class ReplayCapture(CaptureBase):
    """Deterministic event source.

    ``events`` is delivered in order on a helper thread.  With ``paced=False``
    it is delivered as fast as possible (benchmarks); with ``paced=True`` the
    producer sleeps to match the original inter-event gaps (UI demos, and
    checking that latency accounting does not depend on arrival rate).
    """

    events: Sequence[InputEvent]
    paced: bool = False
    speed: float = 1.0
    name: str = "replay"
    delivered: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        CaptureBase.__init__(self)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def start(self, callback: Callback) -> None:
        self._callback = callback
        self._stop.clear()
        self._state = CaptureState.STARTED
        self.delivered = 0
        self._thread = threading.Thread(target=self._run, name="nthbridge-replay", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None
        self._state = CaptureState.STOPPED

    def _run(self) -> None:
        previous: int | None = None
        for event in self.events:
            if self._stop.is_set():
                return
            if self.paced and previous is not None:
                gap = (event.timestamp_ns - previous) / 1e9 / max(self.speed, 0.01)
                if gap > 0:
                    # Never sleep in one long block: stop() must stay responsive.
                    if self._stop.wait(timeout=min(gap, 0.25)):
                        return
            previous = event.timestamp_ns
            self.delivered += 1
            self._emit(event)
        self._emit_state(CaptureState.STOPPED)


@dataclass(frozen=True)
class CaptureSelection:
    """Result of :func:`create_capture`, including why a backend was chosen."""

    capture: CaptureBase
    requested: str
    reason: str = ""
    native_path: str | None = None


def is_supported_platform() -> bool:
    import sys

    return sys.platform == "win32"


def create_capture(
    mode: str = "auto",
    *,
    hotkey_vk: int = 0x51,
    hotkey_modifiers: int = 0x03,
    exclusive: bool = False,
) -> CaptureSelection:
    """Build the best available capture backend.

    ``auto`` prefers the native module and falls back to ctypes Raw Input with
    the reason recorded, so the UI can explain the difference instead of
    silently degrading.  On non-Windows platforms this returns a ``replay``
    backend with no events so the application still starts for UI work.
    """
    requested = (mode or "auto").lower()
    if not is_supported_platform():
        return CaptureSelection(
            capture=ReplayCapture(events=()), requested=requested,
            reason="capture backends are Windows-only; replay backend active",
        )

    if requested in ("auto", "native"):
        from .native import NativeUnavailable, NativeCapture, find_library

        try:
            native = NativeCapture(
                hotkey_vk=hotkey_vk,
                hotkey_modifiers=hotkey_modifiers,
                exclusive=exclusive,
            )
            return CaptureSelection(
                capture=NativeBackend(native),
                requested=requested,
                reason="native capture module",
                native_path=native.library_path,
            )
        except NativeUnavailable as exc:
            if requested == "native":
                raise
            native_reason = str(exc)
        except Exception as exc:  # pragma: no cover - defensive
            if requested == "native":
                raise
            native_reason = f"native capture unavailable: {exc}"
        _ = find_library
    else:
        native_reason = "native capture not requested"

    from .fallback import FallbackCapture

    fallback = FallbackCapture(
        hotkey_vk=hotkey_vk,
        hotkey_modifiers=hotkey_modifiers,
        exclusive=exclusive,
    )
    return CaptureSelection(
        capture=FallbackBackend(fallback),
        requested=requested,
        reason=native_reason,
    )


def replay(events: Iterable[InputEvent], *, paced: bool = False, speed: float = 1.0) -> ReplayCapture:
    return ReplayCapture(events=tuple(events), paced=paced, speed=speed)


def synthetic_mouse_track(
    *,
    count: int = 240,
    dx: int = 6,
    dy: int = -3,
    interval_ns: int = 8_000_000,
    start_ns: int | None = None,
) -> list[InputEvent]:
    """Events with the timing shape of a 125 Hz mouse - useful for benchmarks."""
    from .events import mouse_move_event

    base = time.perf_counter_ns() if start_ns is None else start_ns
    return [
        mouse_move_event(base + index * interval_ns, dx, dy)
        for index in range(count)
    ]


def interleave(*streams: Iterable[InputEvent]) -> list[InputEvent]:
    """Round-robin merge, preserving each stream's internal order."""
    return [event for group in itertools.zip_longest(*streams) for event in group if event is not None]
