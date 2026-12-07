"""Capture backends, event wire format and backend selection."""

from __future__ import annotations

import sys
import time

import pytest

from nthbridge.input import capture as capture_mod
from nthbridge.input.capture import (
    ReplayCapture,
    create_capture,
    interleave,
    is_supported_platform,
    replay,
    synthetic_mouse_track,
)
from nthbridge.input.events import (
    EVENT_STRUCT_SIZE,
    CaptureState,
    EventKind,
    InputEvent,
    decode_key,
    key_event,
    mouse_move_event,
    mouse_wheel_event,
)


class TestEventWireFormat:
    def test_record_is_twenty_four_bytes(self):
        # The native producer and this struct must agree byte for byte.
        assert EVENT_STRUCT_SIZE == 24

    def test_pack_unpack_round_trip_preserves_negative_deltas(self):
        event = InputEvent(123_456_789, EventKind.MOUSE_MOVE, 0, -300, 275)
        restored = InputEvent.unpack(event.pack())
        assert restored == event

    def test_key_event_round_trip(self):
        event = key_event(42, 0x10, True, True, 0xA2)
        assert decode_key(event) == (0x10, 0xA2, True, True)

    def test_key_event_release(self):
        assert decode_key(key_event(0, 0x1E, False, False, 0x41))[2] is False

    def test_unknown_kind_is_rejected_on_unpack(self):
        import struct

        with pytest.raises(ValueError):
            InputEvent.unpack(struct.pack("<QIIii", 0, 99, 0, 0, 0))


class TestReplayCapture:
    def test_delivers_every_event_in_order_then_reports_stopped(self):
        events = [
            key_event(1, 0x11, True, False, 0x57),
            mouse_move_event(2, 5, -5),
            mouse_wheel_event(3, 120),
            key_event(4, 0x11, False, False, 0x57),
        ]
        received: list[InputEvent] = []
        source = replay(events)
        source.start(received.append)
        deadline = time.monotonic() + 2.0
        while len(received) < len(events) + 1 and time.monotonic() < deadline:
            time.sleep(0.005)
        source.stop()

        assert [e for e in received if e.kind is not EventKind.CAPTURE_STATE] == events
        assert received[-1].kind is EventKind.CAPTURE_STATE
        assert received[-1].value1 == int(CaptureState.STOPPED)

    def test_is_running_only_between_start_and_stop(self):
        # A paced gap keeps the source alive long enough to observe the state.
        source = ReplayCapture(
            events=(
                mouse_move_event(0, 1, 0),
                mouse_move_event(400_000_000, 1, 0),
            ),
            paced=True,
        )
        assert source.running is False
        source.start(lambda event: None)
        assert source.running is True
        source.stop()
        assert source.running is False

    def test_stop_is_idempotent(self):
        source = replay([])
        source.start(lambda event: None)
        source.stop()
        source.stop()
        assert source.running is False

    def test_paced_delivery_respects_gaps_and_stays_stoppable(self):
        events = [mouse_move_event(0, 1, 0), mouse_move_event(40_000_000, 1, 0)]
        received: list[InputEvent] = []
        source = ReplayCapture(events=tuple(events), paced=True)
        started = time.perf_counter()
        source.start(received.append)
        while len(received) < 2 and time.perf_counter() - started < 2.0:
            time.sleep(0.002)
        source.stop()
        assert len(received) >= 2
        assert time.perf_counter() - started >= 0.035

    def test_callback_exceptions_do_not_kill_the_source_thread(self):
        def boom(event: InputEvent) -> None:
            raise RuntimeError("consumer bug")

        source = replay([key_event(1, 0x11, True, False, 0x57)])
        source.start(boom)
        deadline = time.monotonic() + 1.0
        while source.running and time.monotonic() < deadline:
            time.sleep(0.01)
        assert source.delivered >= 1


class TestBackendSelection:
    def test_non_windows_platform_is_detected(self):
        assert is_supported_platform() is (sys.platform == "win32")

    def test_off_windows_the_replay_backend_is_chosen_with_a_reason(self):
        if sys.platform == "win32":  # pragma: no cover - runs on Windows only
            pytest.skip("Windows-specific branch")
        selection = create_capture("auto")
        assert selection.capture.name == "replay"
        assert "Windows-only" in selection.reason
        assert isinstance(selection.capture, ReplayCapture)

    def test_selection_never_raises_off_windows(self):
        if sys.platform == "win32":  # pragma: no cover
            pytest.skip("Windows-specific branch")
        for mode in ("auto", "native", "fallback"):
            assert create_capture(mode).capture is not None

    def test_native_absent_falls_back_with_reason(self, monkeypatch):
        if sys.platform != "win32":  # pragma: no cover
            pytest.skip("exercises the Windows fallback path")
        from nthbridge.input import native

        def unavailable(*args, **kwargs):
            raise native.NativeUnavailable("dll missing")

        monkeypatch.setattr(native, "NativeCapture", unavailable)
        selection = capture_mod.create_capture("auto")
        assert selection.capture.name == "fallback"
        assert "dll missing" in selection.reason


class TestSyntheticTracks:
    def test_mouse_track_generates_requested_count(self):
        events = synthetic_mouse_track(count=10, start_ns=0)
        assert len(events) == 10
        assert all(e.kind is EventKind.MOUSE_MOVE for e in events)
        assert events[0].timestamp_ns == 0

    def test_interleave_is_stable_and_complete(self):
        left = [key_event(i, 0x11, True, False, 0x57) for i in range(0, 10, 2)]
        right = [mouse_move_event(i, 1, 1) for i in range(1, 10, 2)]
        merged = interleave(left, right)
        assert len(merged) == len(left) + len(right)
        assert merged == sorted(merged, key=lambda e: e.timestamp_ns)
