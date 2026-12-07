"""Forwarding engine.

Threading model
---------------
* Qt main thread - renders the interface, never touches the engine's state
  except through ``EngineHost.call()`` and immutable snapshots.
* Engine thread - owns the asyncio loop, Bumble, and all Bluetooth state.
* Capture thread - owned by the native module (or the ctypes fallback); it
  only pushes events into the inbox and signals the loop.

The inbox is the single hand-off between capture and Bluetooth. It is a plain
list guarded by a lock held for a few microseconds, and the loop is woken with
``call_soon_threadsafe`` only when the inbox transitions from empty to
non-empty, so a burst of input costs one wake-up rather than one per event.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field, replace

from nthbridge import __version__, paths
from nthbridge.bt import hid_descriptors as hid
from nthbridge.bt.hogp import HidService
from nthbridge.bt.link import HidLink
from nthbridge.bt.peripheral import (
    BumbleApiError,
    ControllerStatus,
    HciPeripheral,
    LinkStatus,
    PeripheralError,
    PeripheralSettings,
)
from nthbridge.config import Hotkey, Settings, parse_hotkey
from nthbridge.input import keymap
from nthbridge.input.keymap import build_remap_table
from nthbridge.input.events import CaptureState, EventKind, InputEvent, decode_key
from nthbridge.input.pipeline import InputPipeline
from nthbridge.metrics.latency import LatencyHistogram, RateMeter, Stats

logger = logging.getLogger(__name__)

HISTORY_POINTS = 180
PUBLISH_INTERVAL_S = 0.1  # 10 Hz UI refresh; never on the input path
HEARTBEAT_TIMEOUT_S = 2.5


@dataclass(frozen=True)
class Snapshot:
    """Immutable state published to the interface."""

    version: str = __version__
    status: str = "idle"  # idle | advertising | connected | forwarding | error
    status_detail: str = ""
    controller: ControllerStatus = field(default_factory=ControllerStatus)
    link: LinkStatus = field(default_factory=LinkStatus)
    forwarding: bool = False
    capture_backend: str = "none"
    capture_healthy: bool = True
    advertising: bool = False
    bonded_peers: tuple[str, ...] = ()

    report_rate_hz: float = 0.0
    capture_to_consume: Stats = field(default_factory=lambda: Stats(0, None, None, None, None, None))
    processing: Stats = field(default_factory=lambda: Stats(0, None, None, None, None, None))
    hci_submission: Stats = field(default_factory=lambda: Stats(0, None, None, None, None, None))
    tx_completion: Stats = field(default_factory=lambda: Stats(0, None, None, None, None, None))
    estimated_transport_ms: float | None = None
    estimated_end_to_end_ms: float | None = None

    cpu_percent: float | None = None
    rss_mb: float | None = None

    keys_held: int = 0
    keyboard_active: bool = False
    mouse_active: bool = False
    last_key: str = ""
    dropped_events: int = 0

    history: tuple[float, ...] = ()
    last_error: str = ""
    backend_key: str = "bumble_ble"
    backend_label: str = ""
    backend_support: str = ""
    stages: dict = field(default_factory=dict)
    driver: dict = field(default_factory=dict)
    trace: dict = field(default_factory=dict)


class BridgeEngine:
    def __init__(self, settings: Settings, publish) -> None:
        self.settings = settings
        self._publish_cb = publish
        self.peripheral: HciPeripheral | None = None
        self.link: HidLink | None = None
        self.backend = None
        self.pipeline = InputPipeline(
            sensitivity=settings.mouse_sensitivity,
            mouse_rate_limit_hz=settings.mouse_rate_hz,
            invert_scroll=settings.invert_scroll,
            scroll_step=settings.scroll_step,
        )
        self.hotkey: Hotkey = parse_hotkey(settings.panic_hotkey)
        self.mapper = keymap.KeyMapper(build_remap_table(settings.key_remap))

        self._loop: asyncio.AbstractEventLoop | None = None
        self._inbox: list[list[InputEvent]] = []
        self._inbox_lock = threading.Lock()
        self._scheduled = False
        self._stop_event: asyncio.Event | None = None
        self._capture = None
        self._capture_healthy = True
        self._last_heartbeat_ns = 0
        self._flush_handle: asyncio.TimerHandle | None = None
        self._publish_handle: asyncio.TimerHandle | None = None
        self._housekeeping_task: asyncio.Task | None = None
        self._dirty = True

        self.capture_to_consume_hist = LatencyHistogram()
        self.processing_hist = LatencyHistogram()
        self.hci_submit_hist = LatencyHistogram()
        self.report_rate = RateMeter(window=3)
        self.history: deque[float] = deque(maxlen=HISTORY_POINTS)
        self._history_bucket = 0.0
        self._history_samples: list[int] = []

        self._status = "idle"
        self._status_detail = ""
        self._last_error = ""
        self._last_key = ""
        self._keyboard_activity_until = 0.0
        self._mouse_activity_until = 0.0
        self._dropped = 0
        self._psutil_process = None
        self._cpu_percent: float | None = None
        self._rss_mb: float | None = None
        self._bonded: tuple[str, ...] = ()

    # -- lifecycle ---------------------------------------------------------

    async def main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        self._init_psutil()
        self._schedule_publish()
        self._housekeeping_task = asyncio.create_task(self._housekeeping())
        try:
            await self._open_backend()
        except BumbleApiError as error:
            # Not a radio or driver problem: the installed Bumble does not match
            # this code. The message says so and the UI must not suggest Zadig.
            self._set_status("error", str(error))
            logger.error("Bluetooth library mismatch: %s", error)
        except PeripheralError as error:
            self._set_status("error", str(error))
            logger.error("%s", error)
        except (AttributeError, TypeError, NameError) as error:
            detail = (
                f"Python API mismatch while bringing up Bluetooth: "
                f"{type(error).__name__}: {error}. This is not a driver fault. "
                "Run START.bat setup to install the pinned Bumble version."
            )
            self._set_status("error", detail)
            logger.exception("Bluetooth API mismatch")
        except Exception as error:  # noqa: BLE001 - never kill the UI thread
            detail = f"Unexpected Bluetooth startup failure: {type(error).__name__}: {error}"
            self._set_status("error", detail)
            logger.exception("unexpected peripheral startup failure")
        await self._stop_event.wait()
        await self._shutdown()

    async def _open_backend(self) -> None:
        from nthbridge.backends import create_backend
        from nthbridge.backends.base import LinkFacade
        from nthbridge.backends.driver_detect import detect_driver

        self._driver_info = detect_driver()
        key = getattr(self.settings, "connection_method", "bumble_ble") or "bumble_ble"
        self.backend = create_backend(key, self.settings)
        self.backend.on_connection = self._on_connection
        self.backend.on_disconnection = self._on_disconnection
        self.backend.on_subscription_changed = self._on_link_subscription_changed
        self.backend.on_state = self._publish_now
        await self.backend.open()
        self.peripheral = self.backend.peripheral
        self.link = self.backend.link
        if isinstance(self.link, LinkFacade):
            self.link.on_subscription_changed = self._on_link_subscription_changed
            self.link._submit = self.backend.transmit
        if self.backend.address:
            self.settings.static_address = self.backend.address
            self._save_settings_quietly()
        await self.backend.start()
        self._bonded = tuple(await self.backend.bonded_peers())
        self._set_status("advertising", f"Advertising as {self.settings.device_name}")
        self._publish_now()

    async def _shutdown(self) -> None:
        await self.stop_forwarding("Application closing")
        if self._housekeeping_task:
            self._housekeeping_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._housekeeping_task
        if self.backend is not None:
            await self.backend.close()
        elif self.peripheral:
            if self.link:
                self.link.tx.uninstall()
            await self.peripheral.close()

    def request_stop(self) -> None:
        if self._loop and self._stop_event:
            self._loop.call_soon_threadsafe(self._stop_event.set)

    # -- status ------------------------------------------------------------

    def _set_status(self, status: str, detail: str = "") -> None:
        self._status = status
        self._status_detail = detail
        self._dirty = True

    # -- connection events -------------------------------------------------

    def _on_link_subscription_changed(self, subscribed: bool) -> None:
        if self.peripheral is not None:
            self.peripheral.link.subscribed = subscribed
        self._dirty = True
        self._publish_now()

    def _on_connection(self, connection) -> None:
        assert self.link is not None
        self.link.attach(connection)
        self._set_status("connected", "iPad connected")
        asyncio.create_task(self._read_bonded_state())
        self._publish_now()

    async def _read_bonded_state(self) -> None:
        if self.peripheral:
            self._bonded = tuple(await self.peripheral.bonded_peers())
        self._dirty = True

    def _on_disconnection(self, reason: int) -> None:
        # Safety first: never leave a key or button held on the iPad.
        asyncio.create_task(self.stop_forwarding(f"Disconnected (0x{reason:02X})"))
        if self.link:
            self.link.detach()
        self._set_status(
            "advertising" if self.peripheral and self.peripheral._advertising else "connected",
            "Waiting for iPad",
        )
        self._publish_now()

    # -- forwarding control ------------------------------------------------

    async def start_forwarding(self) -> tuple[bool, str]:
        if self.link is None or self.link.connection is None:
            return False, "No iPad connected. Pair your iPad first."
        if not self.link.connection.is_encrypted:
            return False, "The link is not encrypted yet. Finish pairing on the iPad."
        if not self.link.subscribed:
            return False, (
                "The iPad has not subscribed to HID reports yet. "
                "If it is connected but idle, toggle Bluetooth on the iPad and reconnect."
            )
        if self._capture is not None:
            return True, "Already forwarding"

        from nthbridge.input.capture import create_capture

        try:
            hotkey_modifiers = sum(
                bit
                for name, bit in (
                    ("ctrl", 0x01),
                    ("alt", 0x02),
                    ("shift", 0x04),
                    ("win", 0x08),
                )
                if name in self.hotkey.modifiers
            )
            selection = create_capture(
                "auto",
                hotkey_vk=self.hotkey.vk,
                hotkey_modifiers=hotkey_modifiers,
                exclusive=self.settings.capture_mode == "exclusive",
            )
            capture = selection.capture
            capture.start(self._on_event)
        except Exception as error:  # noqa: BLE001 - report to the UI verbatim
            logger.exception("capture failed to start")
            self._last_error = str(error)
            self._set_status("error", f"Input capture failed: {error}")
            self._publish_now()
            return False, str(error)

        self._capture = capture
        logger.info("Input capture started: %s (%s)", capture.name, selection.reason)
        self._last_heartbeat_ns = time.perf_counter_ns()
        self.pipeline.reset()
        self._set_status("forwarding", "Forwarding input")
        self._publish_now()
        return True, "Forwarding"

    async def stop_forwarding(self, reason: str = "Stopped") -> None:
        capture, self._capture = self._capture, None
        if capture is not None:
            with contextlib.suppress(Exception):
                capture.stop()

        # Release everything we may have told the iPad we were holding.
        if self.link is not None and self.link.connection is not None:
            for report in self.pipeline.release_all():
                self.link.submit(report)
        else:
            self.pipeline.reset()

        if self._status == "forwarding":
            self._set_status(
                "connected" if self.link and self.link.connection else "advertising", reason
            )
        self._publish_now()

    def panic(self, detail: str = "Emergency stop (Ctrl+Alt+Q)") -> None:
        """Restore local input immediately. Callable from any thread."""
        if self._loop is None:
            return
        self._loop.call_soon_threadsafe(
            lambda: asyncio.create_task(self._panic_async(detail))
        )

    async def _panic_async(self, detail: str) -> None:
        if self._capture is None and not self.pipeline.held_key_count:
            return
        logger.warning("panic stop: %s", detail)
        await self.stop_forwarding(detail)
        self._last_error = detail

    # -- input path --------------------------------------------------------

    def _on_event(self, event: InputEvent) -> None:
        """Queue one event from the capture thread for the engine loop."""
        with self._inbox_lock:
            self._inbox.append([event])
            if self._scheduled:
                return
            self._scheduled = True
        loop = self._loop
        if loop is not None:
            loop.call_soon_threadsafe(self._drain)

    def _drain(self) -> None:
        with self._inbox_lock:
            if not self._inbox:
                self._scheduled = False
                return
            batches = self._inbox
            self._inbox = []
            self._scheduled = False

        entered = time.perf_counter_ns()
        first_ts = batches[0][0].timestamp_ns if batches[0] else entered
        panic = False
        latest_ts = first_ts
        link = self.link
        pending_reports = []

        for batch in batches:
            for event in batch:
                latest_ts = event.timestamp_ns
                kind = event.kind
                if kind == EventKind.KEY:
                    scan_code, vk, down, extended = decode_key(event)
                    mapped = self.mapper.translate(
                        scan_code=scan_code, extended=extended, vk=vk, down=down
                    )
                    if down and self.hotkey.matches(self.mapper.modifier_bits, vk):
                        panic = True
                        latest_ts = event.timestamp_ns
                        continue
                    if mapped.usage is None:
                        continue
                    if mapped.page == "consumer":
                        self.pipeline.consumer(mapped.usage, down)
                    else:
                        self.pipeline.key(mapped.usage, mapped.modifiers, down)
                    # Preserve every key transition before a later release in
                    # this drain can overwrite it. Reports are still submitted
                    # together below, after panic-hotkey detection is complete.
                    if link is not None and link.ready:
                        pending_reports.extend(
                            self.pipeline.take_reports(event.timestamp_ns)
                        )
                    self._last_key = mapped.label
                    self._keyboard_activity_until = time.monotonic() + 0.25
                elif kind == EventKind.MOUSE_MOVE:
                    self.pipeline.mouse_move(event.value1, event.value2)
                    self._mouse_activity_until = time.monotonic() + 0.25
                elif kind == EventKind.MOUSE_BUTTON:
                    bit = keymap.MOUSE_INDEX_TO_BUTTON.get(event.code)
                    if bit:
                        self.pipeline.mouse_button(bit, event.value1 != 0)
                        self._mouse_activity_until = time.monotonic() + 0.25
                        if link is not None and link.ready:
                            pending_reports.extend(
                                self.pipeline.take_reports(event.timestamp_ns)
                            )
                elif kind == EventKind.MOUSE_WHEEL:
                    self.pipeline.wheel(event.value1)
                    self._mouse_activity_until = time.monotonic() + 0.25
                    if link is not None and link.ready:
                        pending_reports.extend(
                            self.pipeline.take_reports(event.timestamp_ns)
                        )
                elif kind == EventKind.CAPTURE_STATE:
                    self._handle_capture_state(event)
                elif kind == EventKind.HEARTBEAT:
                    self._last_heartbeat_ns = time.perf_counter_ns()

        if panic:
            self.panic()
            # Do not forward anything from this batch; the Q that triggered the
            # panic must never reach the iPad.
            self.processing_hist.record(time.perf_counter_ns() - entered)
            return

        if link is None or not link.ready:
            return

        # Mouse motion remains coalesced across the input drain. Key/button
        # snapshots above retain their ordered press/release transitions.
        pending_reports.extend(self.pipeline.take_reports(entered))
        last_submit = entered
        submitted_any = False
        for report in pending_reports:
            submitted = link.submit(report)
            if submitted is not None:
                last_submit = submitted
                submitted_any = True
                self.report_rate.record(1, submitted)

        finished = time.perf_counter_ns()
        self.capture_to_consume_hist.record(entered - first_ts)
        self.processing_hist.record(finished - entered)
        if submitted_any:
            self.hci_submit_hist.record(last_submit - first_ts)
            self._history_samples.append(last_submit - first_ts)
            self._dirty = True

        deadline = self.pipeline.next_mouse_deadline_ns()
        if deadline is not None:
            self._schedule_flush(deadline)

    def _handle_capture_state(self, event: InputEvent) -> None:
        try:
            state = CaptureState(event.value1)
        except ValueError:
            return
        if state == CaptureState.RESTORED_BY_PANIC:
            self.panic("Emergency stop (capture layer)")
        elif state == CaptureState.RESTORED_BY_WATCHDOG:
            self.panic("Capture watchdog restored local input")
        elif state == CaptureState.DEVICE_ERROR:
            self._capture_healthy = False
            asyncio.create_task(self.stop_forwarding("Input device error"))

    def _schedule_flush(self, deadline_ns: int) -> None:
        if self._loop is None:
            return
        delay = max(0.0, (deadline_ns - time.perf_counter_ns()) / 1e9)
        if self._flush_handle is not None:
            self._flush_handle.cancel()
        self._flush_handle = self._loop.call_later(delay, self._flush_tick)

    def _flush_tick(self) -> None:
        self._flush_handle = None
        if self.link is None or not self.link.ready or not self.pipeline.has_pending_motion():
            return
        now = time.perf_counter_ns()
        for report in self.pipeline.take_reports(now):
            self.link.submit(report)
            self.report_rate.record(1, now)
        deadline = self.pipeline.next_mouse_deadline_ns()
        if deadline is not None:
            self._schedule_flush(deadline)

    # -- monitoring --------------------------------------------------------

    async def _housekeeping(self) -> None:
        while True:
            try:
                await asyncio.sleep(1.0)
                if self.peripheral:
                    await self.peripheral.refresh_link_status()
                if self._capture is not None:
                    now = time.perf_counter_ns()
                    if now - self._last_heartbeat_ns > HEARTBEAT_TIMEOUT_S * 1e9:
                        logger.warning("capture heartbeat lost")
                        await self.stop_forwarding("Input capture stopped responding")
                    elif self.link and not self.link.ready:
                        await self.stop_forwarding("HID subscription lost")
                self._sample_process()
                self._dirty = True
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - housekeeping must never die
                logger.exception("housekeeping iteration failed")

    def _init_psutil(self) -> None:
        try:
            import psutil

            self._psutil_process = psutil.Process()
            self._psutil_process.cpu_percent(None)
        except Exception:  # noqa: BLE001 - metrics degrade to unavailable
            self._psutil_process = None

    def _sample_process(self) -> None:
        if self._psutil_process is None:
            self._cpu_percent = None
            self._rss_mb = None
            return
        try:
            self._cpu_percent = self._psutil_process.cpu_percent(None)
            self._rss_mb = self._psutil_process.memory_info().rss / (1024 * 1024)
        except Exception:  # noqa: BLE001
            self._cpu_percent = None
            self._rss_mb = None

    # -- publishing --------------------------------------------------------

    def _schedule_publish(self) -> None:
        if self._loop is None:
            return
        self._publish_handle = self._loop.call_later(PUBLISH_INTERVAL_S, self._publish_tick)

    def _publish_tick(self) -> None:
        self._publish_handle = None
        self._publish_now()
        self._schedule_publish()

    def _publish_now(self) -> None:
        if self._loop is None:
            return
        now = time.perf_counter_ns()
        self._roll_history(now)
        snapshot = self.snapshot()
        try:
            self._publish_cb(snapshot)
        except Exception:  # noqa: BLE001 - the UI must never break the engine
            logger.exception("snapshot publish failed")

    def _roll_history(self, now_ns: int) -> None:
        second = now_ns / 1e9
        if second - self._history_bucket >= 1.0:
            if self._history_samples:
                self.history.append(
                    sum(self._history_samples) / len(self._history_samples) / 1e6
                )
                self._history_samples = []
            self._history_bucket = second

    def snapshot(self) -> Snapshot:
        now_ns = time.perf_counter_ns()
        link = self.link
        peripheral = self.peripheral
        estimated_transport = None
        estimated_e2e = None
        if link and link.ready and link.connection is not None:
            interval = link.connection.parameters.connection_interval
            latency = link.connection.parameters.peripheral_latency
            # Model: the report is queued at a uniformly random phase, so it
            # waits on average half an interval; each unit of peripheral latency
            # can add a whole interval. Radio and iPad processing are excluded.
            estimated_transport = interval * (0.5 + latency)
            median = self.hci_submit_hist.stats().median_ns
            if median is not None:
                estimated_e2e = median / 1e6 + estimated_transport
        mouse_recent = time.monotonic() < self._mouse_activity_until
        keyboard_recent = time.monotonic() < self._keyboard_activity_until
        return Snapshot(
            status=self._status,
            status_detail=self._status_detail,
            controller=peripheral.status if peripheral else ControllerStatus(),
            link=peripheral.link if peripheral else LinkStatus(),
            forwarding=self._capture is not None,
            capture_backend=getattr(self._capture, "name", "none") if self._capture else "none",
            capture_healthy=self._capture_healthy,
            advertising=bool(peripheral and peripheral._advertising),
            bonded_peers=self._bonded,
            report_rate_hz=link.report_rate.rate(now_ns) if link else 0.0,
            capture_to_consume=self.capture_to_consume_hist.stats(),
            processing=self.processing_hist.stats(),
            hci_submission=self.hci_submit_hist.stats(),
            tx_completion=link.tx.histogram.stats() if link else Stats(0, None, None, None, None, None),
            estimated_transport_ms=estimated_transport,
            estimated_end_to_end_ms=estimated_e2e,
            cpu_percent=self._cpu_percent,
            rss_mb=self._rss_mb,
            keys_held=self.pipeline.held_key_count,
            keyboard_active=keyboard_recent,
            mouse_active=mouse_recent,
            last_key=self._last_key,
            dropped_events=self._dropped,
            history=tuple(self.history),
            last_error=self._last_error,
            backend_key=self.backend.info.key if self.backend else "bumble_ble",
            backend_label=self.backend.info.label if self.backend else "",
            backend_support=self.backend.info.support if self.backend else "",
            stages=self.backend.stages_map() if self.backend else {},
            driver=self._driver_info.as_dict() if getattr(self, "_driver_info", None) else {},
            trace=self.backend.trace_summary() if self.backend and hasattr(self.backend, "trace_summary") else {},
        )

    # -- settings ----------------------------------------------------------

    def apply_settings(self, settings: Settings) -> None:
        """Apply settings from the UI thread (thread-safe)."""
        if self._loop is None:
            return
        self._loop.call_soon_threadsafe(self._apply_settings_in_loop, settings)

    def _apply_settings_in_loop(self, settings: Settings) -> None:
        self.settings = settings
        self.pipeline.set_sensitivity(settings.mouse_sensitivity)
        self.pipeline.set_rate_limit(settings.mouse_rate_hz)
        self.pipeline.invert_scroll = settings.invert_scroll
        self.pipeline.scroll_step = settings.scroll_step
        self.hotkey = parse_hotkey(settings.panic_hotkey)
        self.mapper.set_remap(build_remap_table(settings.key_remap))
        self._save_settings_quietly()
        self._dirty = True

    def _save_settings_quietly(self) -> None:
        try:
            self.settings.save()
        except Exception:  # noqa: BLE001 - persistence is best effort
            logger.exception("could not save settings")

    async def test_keyboard(self) -> tuple[bool, str]:
        if self.backend is None:
            return False, "Backend not ready"
        return await self.backend.test_keyboard()

    async def test_mouse_move(self) -> tuple[bool, str]:
        if self.backend is None:
            return False, "Backend not ready"
        return await self.backend.test_mouse_move()

    async def test_mouse_click(self) -> tuple[bool, str]:
        if self.backend is None:
            return False, "Backend not ready"
        return await self.backend.test_mouse_click()

    async def release_all_inputs(self) -> tuple[bool, str]:
        if self.backend is None:
            return False, "Backend not ready"
        return await self.backend.release_all()

    async def switch_backend(self, key: str) -> tuple[bool, str]:
        await self.stop_forwarding("Switching connection method")
        if self.backend is not None:
            await self.backend.close()
        self.settings.connection_method = key
        self._save_settings_quietly()
        try:
            await self._open_backend()
        except Exception as exc:  # noqa: BLE001
            self._set_status("error", f"{key}: {exc}")
            self._publish_now()
            return False, str(exc)
        return True, f"Activated {key}"

    async def forget_bonds(self) -> tuple[bool, str]:
        if not self.peripheral:
            return False, "Controller not ready"
        await self.peripheral.forget_bonds()
        self._bonded = ()
        self._publish_now()
        return True, "Paired devices forgotten. Remove NthBridge from the iPad's Bluetooth settings too."


class EngineHost:
    """Runs the engine's asyncio loop on a dedicated thread."""

    def __init__(self, engine: BridgeEngine) -> None:
        self.engine = engine
        self.thread = threading.Thread(target=self._run, name="nthbridge-engine", daemon=True)
        self.loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        self.loop = loop
        asyncio.set_event_loop(loop)
        self._ready.set()
        try:
            loop.run_until_complete(self.engine.main())
        finally:
            with contextlib.suppress(Exception):
                loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()

    def start(self) -> None:
        self.thread.start()
        self._ready.wait(5.0)

    def call(self, coro):
        if self.loop is None:
            raise RuntimeError("engine loop is not running")
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def stop(self) -> None:
        self.engine.request_stop()
        self.thread.join(timeout=5.0)


__all__ = ["BridgeEngine", "EngineHost", "Snapshot", "PeripheralError", "HidService", "hid", "replace"]
