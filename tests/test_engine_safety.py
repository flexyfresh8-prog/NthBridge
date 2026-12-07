"""Safety behaviour of the forwarding engine.

These are the guarantees the user was promised: nothing is forwarded before an
explicit start, never over an unencrypted or unsubscribed link, everything is
released on stop, the panic key never reaches the iPad, and a dead capture
producer stops forwarding instead of leaving keys stuck.
"""

from __future__ import annotations

import asyncio
import struct

import pytest

from nthbridge.bt import hid_descriptors as hid
from nthbridge.bt.hogp import HidService
from nthbridge.bt.link import HidLink
from nthbridge.config import Settings
from nthbridge.engine import BridgeEngine
from nthbridge.input import capture as capture_module
from nthbridge.input.capture import CaptureSelection, ReplayCapture
from nthbridge.input.events import CaptureState, EventKind, InputEvent, key_event as make_key
from nthbridge.input.pipeline import InputPipeline


class FakeParameters:
    """Mirrors the negotiated values the engine reads for its estimate."""

    connection_interval = 15.0  # ms
    peripheral_latency = 0


class FakeConnection:
    def __init__(self, encrypted: bool = True) -> None:
        self.is_encrypted = encrypted
        self.handle = 0x0040
        self.parameters = FakeParameters()
        self.pdus: list[bytes] = []

    def send_l2cap_pdu(self, cid: int, pdu: bytes) -> None:
        self.pdus.append(pdu)


def make_engine(encrypted: bool = True, subscribed: bool = True):
    settings = Settings()
    published: list = []
    engine = BridgeEngine(settings, published.append)
    service = HidService()
    service.bind()  # handles are assigned when the service joins a server
    engine.link = HidLink(service)
    engine.link.attach(FakeConnection(encrypted=encrypted))
    engine.link.subscribed = subscribed
    return engine, engine.link, published


def key_event(scan: int, vk: int, down: bool, extended: bool = False) -> InputEvent:
    return make_key(1, scan, down, extended, vk)


def run(coro):
    return asyncio.run(coro)


async def pump(engine, *events: InputEvent) -> None:
    """Feed events through the real hot path with the loop behaving normally."""
    engine._loop = asyncio.get_running_loop()
    for event in events:
        engine._on_event(event)
    engine._drain()
    await asyncio.sleep(0)


class TestStartGating:
    def test_no_link_means_no_forwarding(self):
        engine, _, _ = make_engine()
        engine.link.connection = None
        ok, message = run(engine.start_forwarding())
        assert ok is False
        assert "Pair" in message

    def test_unencrypted_link_is_refused(self):
        engine, _, _ = make_engine(encrypted=False)
        ok, message = run(engine.start_forwarding())
        assert ok is False
        assert "encrypted" in message.lower()

    def test_unsubscribed_link_is_refused(self):
        engine, _, _ = make_engine(subscribed=False)
        ok, message = run(engine.start_forwarding())
        assert ok is False
        assert "subscribed" in message.lower()

    def test_no_capture_exists_before_start(self):
        engine, _, _ = make_engine()
        assert engine._capture is None


class TestPanic:
    def test_panic_releases_held_keys_over_the_link(self):
        engine, _, _ = make_engine()
        connection = engine.link.connection
        engine.pipeline.key(0x1A, 0x02, True)  # shift+W held
        before = len(connection.pdus)
        run(engine.stop_forwarding("test"))
        released = connection.pdus[before:]
        assert released, "stop must send release reports"
        # One of the release reports is an all-zero keyboard report.
        assert any(p.endswith(bytes(8)) for p in released)

    def test_stop_releases_every_modifier_and_button(self):
        engine, _, _ = make_engine()
        connection = engine.link.connection
        engine.pipeline.key(0x1A, 0xFF, True)
        engine.pipeline.mouse_button(hid.MOUSE_BUTTON_LEFT, True)
        engine.pipeline.consumer(0x00E2, True)
        before = len(connection.pdus)
        run(engine.stop_forwarding("test"))
        assert len(connection.pdus) - before >= 3
        assert engine.pipeline.held_key_count == 0
        assert engine.pipeline._mouse_buttons == 0
        assert engine.pipeline._consumer_usage == 0

    def test_panic_hotkey_is_swallowed_never_forwarded(self):
        engine, _, _ = make_engine()
        connection = engine.link.connection

        async def scenario():
            await pump(
                engine,
                key_event(0x1D, 0xA2, True),
                key_event(0x38, 0xA4, True),
                # Q completes ctrl+alt: this event must not be forwarded.
                key_event(0x10, 0x51, True),
            )

        run(scenario())
        forwarded = []
        for pdu in connection.pdus:
            forwarded.extend(b for b in pdu[-8:][2:] if b)
        assert 0x14 not in forwarded, "the panic key reached the iPad"

    def test_panic_does_nothing_when_already_idle(self):
        engine, _, published = make_engine()
        engine._loop = asyncio.new_event_loop()
        try:
            run(engine._panic_async("nothing to do"))
        finally:
            engine._loop.close()
            engine._loop = None
        # An idle panic must not spam an error into the interface.
        assert "nothing to do" not in engine._last_error


class TestForwardingPath:
    def test_start_uses_capture_selection_and_single_event_callback(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        settings = Settings(
            capture_mode="exclusive",
            panic_hotkey="ctrl+alt+shift+x",
        )
        engine = BridgeEngine(settings, lambda _snapshot: None)
        service = HidService()
        service.bind()
        engine.link = HidLink(service)
        engine.link.attach(FakeConnection())
        engine.link.subscribed = True

        class FakeCapture:
            name = "test-capture"

            def __init__(self) -> None:
                self.callback = None

            def start(self, callback) -> None:
                self.callback = callback

            def stop(self) -> None:
                pass

        capture = FakeCapture()
        calls: dict[str, object] = {}

        def fake_create_capture(mode: str, **kwargs) -> CaptureSelection:
            calls["mode"] = mode
            calls.update(kwargs)
            return CaptureSelection(capture, mode, "test backend")

        monkeypatch.setattr(capture_module, "create_capture", fake_create_capture)

        ok, message = run(engine.start_forwarding())

        assert (ok, message) == (True, "Forwarding")
        assert calls == {
            "mode": "auto",
            "hotkey_vk": 0x58,
            "hotkey_modifiers": 0x07,
            "exclusive": True,
        }
        assert engine._capture is capture
        event = InputEvent(2, EventKind.HEARTBEAT, 0, 0, 0)
        capture.callback(event)
        assert engine._inbox == [[event]]

    def test_key_reports_reach_the_link_once_forwarding_is_live(self):
        engine, _, _ = make_engine()
        connection = engine.link.connection

        async def scenario():
            await pump(engine, key_event(0x11, 0x57, True))

        run(scenario())
        assert connection.pdus
        assert b"\x1a" in connection.pdus[-1]

    def test_key_tap_preserves_press_and_release_in_one_drain(self):
        engine, _, _ = make_engine()
        connection = engine.link.connection

        async def scenario():
            await pump(
                engine,
                key_event(0x11, 0x57, True),
                key_event(0x11, 0x57, False),
            )

        run(scenario())
        assert [pdu[-8:] for pdu in connection.pdus] == [
            hid.keyboard_report(0, [0x1A]),
            bytes(hid.KEYBOARD_REPORT_SIZE),
        ]

    def test_mouse_click_preserves_down_and_up_in_one_drain(self):
        engine, _, _ = make_engine()
        connection = engine.link.connection

        async def scenario():
            await pump(
                engine,
                InputEvent(1, EventKind.MOUSE_BUTTON, 0, 1, 0),
                InputEvent(2, EventKind.MOUSE_BUTTON, 0, 0, 0),
            )

        run(scenario())
        assert [pdu[-hid.MOUSE_REPORT_SIZE:] for pdu in connection.pdus] == [
            hid.mouse_report(hid.MOUSE_BUTTON_LEFT, 0, 0, 0),
            hid.mouse_report(0, 0, 0, 0),
        ]

    def test_nothing_is_forwarded_when_the_link_is_not_ready(self):
        engine, link, _ = make_engine()
        link.subscribed = False
        connection = link.connection

        async def scenario():
            await pump(engine, key_event(0x11, 0x57, True))

        run(scenario())
        assert connection.pdus == []

    def test_watchdog_stop_state_triggers_an_emergency_stop(self):
        engine, _, _ = make_engine()
        # Simulate active forwarding, otherwise a stop is a no-op.
        engine._capture = ReplayCapture(events=())

        async def scenario():
            await pump(
                engine,
                InputEvent(1, EventKind.CAPTURE_STATE, 0, int(CaptureState.RESTORED_BY_WATCHDOG), 0),
            )
            await asyncio.sleep(0.01)

        run(scenario())
        assert "watchdog" in engine._last_error.lower()

    def test_device_error_marks_capture_unhealthy(self):
        engine, _, _ = make_engine()

        async def scenario():
            await pump(
                engine,
                InputEvent(1, EventKind.CAPTURE_STATE, 0, int(CaptureState.DEVICE_ERROR), 0),
            )

        run(scenario())
        assert engine._capture_healthy is False


class TestSnapshotHonesty:
    def test_empty_statistics_are_none_not_zero(self):
        engine, _, _ = make_engine()
        snapshot = engine.snapshot()
        assert snapshot.capture_to_consume.median_ns is None
        assert snapshot.processing.p95_ns is None
        assert snapshot.hci_submission.p99_ns is None
        assert snapshot.estimated_end_to_end_ms is None
        assert snapshot.report_rate_hz == 0.0

    def test_transport_estimate_is_none_without_a_connection(self):
        engine, link, _ = make_engine()
        link.connection = None
        assert engine.snapshot().estimated_transport_ms is None

    def test_transport_estimate_is_labelled_and_uses_negotiated_interval(self):
        engine, _, _ = make_engine()
        # 15 ms interval, zero latency -> half an interval of expected queuing.
        assert engine.snapshot().estimated_transport_ms == pytest.approx(7.5)

    def test_hci_submission_is_reported_separately_from_transport(self):
        engine, _, _ = make_engine()
        snapshot = engine.snapshot()
        # Distinct fields, so submission latency can never be shown as total.
        assert snapshot.hci_submission is not snapshot.processing
        assert snapshot.hci_submission is not snapshot.capture_to_consume

    def test_forwarding_flag_reflects_capture_presence(self):
        engine, _, _ = make_engine()
        assert engine.snapshot().forwarding is False
