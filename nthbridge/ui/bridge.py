"""Qt-facing adapter between the interface and the forwarding engine.

Everything here runs on the Qt main thread.  The engine runs in its own thread
with its own asyncio loop and only ever hands us immutable
:class:`~nthbridge.engine.Snapshot` objects, so no lock is shared with the
input hot path and a busy UI cannot stall forwarding.

Design rules that this file exists to enforce:

* the UI never imports Bumble and never touches a connection;
* measurement values that are unknown stay ``None`` all the way to QML, which
  renders them as "unavailable" rather than as zero;
* every slot is safe to call at any time, including before the engine is up.
"""

from __future__ import annotations

import contextlib
import logging
import time
from typing import Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from nthbridge import __version__, paths
from nthbridge.config import ConfigError, Settings
from nthbridge.engine import BridgeEngine, EngineHost, Snapshot

logger = logging.getLogger(__name__)

#: Windows shown in the UI, in navigation order.
PAGES = ("dashboard", "settings", "diagnostics")


def _ms(value: float | None) -> float | None:
    return None if value is None else round(float(value), 3)


def _stats(stats) -> dict[str, Any]:
    """Flatten a Stats record for QML, preserving unavailability."""
    return {
        "count": int(getattr(stats, "count", 0) or 0),
        "median": _ms(getattr(stats, "median_ns", None) and stats.median_ns / 1e6),
        "p95": _ms(getattr(stats, "p95_ns", None) and stats.p95_ns / 1e6),
        "p99": _ms(getattr(stats, "p99_ns", None) and stats.p99_ns / 1e6),
        "max": _ms(getattr(stats, "maximum_ns", None) and stats.maximum_ns / 1e6),
        "mean": _ms(getattr(stats, "mean_ns", None) and stats.mean_ns / 1e6),
    }


class Bridge(QObject):
    """Publishes engine state to QML and accepts user commands from it."""

    snapshotChanged = Signal()
    settingsChanged = Signal()
    toast = Signal(str, str)  # (message, severity: info | warn | error)
    engineStateChanged = Signal(str)  # idle | starting | running | failed
    forwardingChanged = Signal(bool)
    modeChanged = Signal(str)  # full | minimal | overlay

    def __init__(self, settings: Settings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._snapshot: Snapshot = Snapshot()
        self._snapshot_map: dict[str, Any] = self._to_map(self._snapshot)
        self._engine_state = "idle"
        self._mode = "minimal" if settings.minimal_mode else "full"
        self._host: EngineHost | None = None
        self._pending_toasts: list[tuple[str, str]] = []
        # Engine thread -> Qt main thread.  Auto-queued because the receiver
        # lives on the main thread, so this is the only cross-thread hop.
        self._latest_ready.connect(self._publish)

    # -- properties --------------------------------------------------------

    @Property("QVariantMap", notify=snapshotChanged)
    def snapshot(self) -> dict[str, Any]:
        return self._snapshot_map

    @Property("QVariantMap", notify=settingsChanged)
    def settings(self) -> dict[str, Any]:
        return {
            "deviceName": self._settings.device_name,
            "transport": self._settings.transport,
            "mouseSensitivity": self._settings.mouse_sensitivity,
            "mouseRateHz": self._settings.mouse_rate_hz,
            "invertScroll": self._settings.invert_scroll,
            "scrollStep": self._settings.scroll_step,
            "captureMode": self._settings.capture_mode,
            "panicHotkey": self._settings.panic_hotkey,
            "autoReconnect": self._settings.auto_reconnect,
            "prefer2mPhy": self._settings.prefer_2m_phy,
            "requestLowInterval": self._settings.request_low_interval,
            "diagnostics": self._settings.diagnostics,
            "overlayEnabled": self._settings.overlay_enabled,
            "minimalMode": self._settings.minimal_mode,
            "keyRemap": dict(self._settings.key_remap),
            "connectionMethod": self._settings.connection_method,
            "lastSuccessfulBackend": self._settings.last_successful_backend,
        }

    @Property(str, notify=engineStateChanged)
    def engineState(self) -> str:
        return self._engine_state

    @Property(str, notify=modeChanged)
    def mode(self) -> str:
        return self._mode

    @Property(str, constant=True)
    def version(self) -> str:
        return __version__

    @Property(str, constant=True)
    def appDataPath(self) -> str:
        return str(paths.app_data_dir())

    @Property("QVariantList", constant=True)
    def mouseRateChoices(self) -> list[int]:
        return [0, 125, 250, 500, 1000]

    @Property("QVariantList", constant=True)
    def backends(self) -> list[dict]:
        from nthbridge.backends import all_backend_infos
        from nthbridge.backends.driver_detect import detect_driver
        driver = detect_driver()
        out = []
        for info in all_backend_infos():
            compatible = (info.key in driver.compatible) if driver.present else None
            out.append({"key": info.key, "label": info.label, "protocol": info.protocol,
                        "driver": info.driver, "support": info.support, "reason": info.reason,
                        "needsDriver": info.needs_driver, "compatible": compatible})
        return out

    # -- engine lifecycle --------------------------------------------------

    def start_engine(self) -> None:
        if self._host is not None:
            return
        self._engine_state = "starting"
        self.engineStateChanged.emit(self._engine_state)
        try:
            engine = BridgeEngine(self._settings, self._on_snapshot_threadsafe)
            host = EngineHost(engine)
            host.start()
        except Exception as exc:  # noqa: BLE001 - surface, never crash the shell
            logger.exception("engine failed to start")
            self._engine_state = "failed"
            self.engineStateChanged.emit(self._engine_state)
            self.toast.emit(f"Engine failed to start: {exc}", "error")
            return
        self._host = host
        self._engine_state = "running"
        self.engineStateChanged.emit(self._engine_state)

    def shutdown(self) -> None:
        host, self._host = self._host, None
        if host is None:
            return
        try:
            host.stop()
        except Exception:  # noqa: BLE001 - shutdown must not raise
            logger.exception("engine shutdown failed")
        self._engine_state = "idle"
        self.engineStateChanged.emit(self._engine_state)

    # -- publishing --------------------------------------------------------

    def _on_snapshot_threadsafe(self, snapshot: Snapshot) -> None:
        """Called from the engine thread; hop to the UI thread via a signal."""
        self._snapshot = snapshot
        self._latest_ready.emit()

    _latest_ready = Signal()

    def _publish(self) -> None:
        snapshot = self._snapshot
        previous_forwarding = self._snapshot_map.get("forwarding", False)
        previous_status = self._snapshot_map.get("status", "")
        self._snapshot_map = self._to_map(snapshot)
        self.snapshotChanged.emit()
        if bool(snapshot.forwarding) != bool(previous_forwarding):
            self.forwardingChanged.emit(bool(snapshot.forwarding))
        if snapshot.status != previous_status and snapshot.last_error:
            self.toast.emit(snapshot.last_error, "error")

    def _to_map(self, snapshot: Snapshot) -> dict[str, Any]:
        controller = snapshot.controller
        link = snapshot.link
        capture = _stats(snapshot.capture_to_consume)
        processing = _stats(snapshot.processing)
        hci = _stats(snapshot.hci_submission)
        tx = _stats(snapshot.tx_completion)
        return {
            "status": snapshot.status,
            "statusDetail": snapshot.status_detail,
            "forwarding": bool(snapshot.forwarding),
            "captureBackend": snapshot.capture_backend,
            "captureHealthy": bool(snapshot.capture_healthy),
            "advertising": bool(snapshot.advertising),
            "bondedPeers": list(snapshot.bonded_peers),
            "controller": {
                "available": bool(controller.available),
                "transport": controller.transport,
                "hciVersion": controller.hci_version,
                "manufacturer": controller.manufacturer,
                "address": controller.address,
                "le2mPhy": bool(controller.le_2m_phy),
                "extendedAdvertising": bool(controller.extended_advertising),
                "dataLengthExtension": bool(controller.data_length_extension),
                "connectionParametersRequest": bool(
                    controller.connection_parameters_request
                ),
                "encryption": bool(controller.le_encryption),
                "error": controller.error,
            },
            "link": {
                "connected": bool(link.connected),
                "peerName": link.peer_name,
                "peerAddress": link.peer_address,
                "peerBonded": bool(link.peer_bonded),
                "intervalMs": link.connection_interval_ms,
                "peripheralLatency": link.peripheral_latency,
                "supervisionTimeoutMs": link.supervision_timeout_ms,
                "txPhy": link.tx_phy,
                "rxPhy": link.rx_phy,
                "mtu": link.mtu,
                "rssi": link.rssi_dbm,
                "encrypted": bool(link.encrypted),
                "subscribed": bool(link.subscribed),
                "granted": list(link.parameters_granted) if link.parameters_granted else None,
            },
            "reportRate": round(float(snapshot.report_rate_hz), 1),
            "capture": capture,
            "processing": processing,
            "hci": hci,
            "tx": tx,
            "transportMs": _ms(snapshot.estimated_transport_ms),
            "endToEndMs": _ms(snapshot.estimated_end_to_end_ms),
            "cpu": None if snapshot.cpu_percent is None else round(snapshot.cpu_percent, 1),
            "rss": None if snapshot.rss_mb is None else round(snapshot.rss_mb, 1),
            "keysHeld": int(snapshot.keys_held),
            "keyboardActive": bool(snapshot.keyboard_active),
            "mouseActive": bool(snapshot.mouse_active),
            "lastKey": snapshot.last_key,
            "dropped": int(snapshot.dropped_events),
            "history": [round(float(point), 3) for point in snapshot.history],
            "lastError": snapshot.last_error,
            "version": snapshot.version,
            "timestamp": time.time(),
            "backendKey": snapshot.backend_key,
            "backendLabel": snapshot.backend_label,
            "backendSupport": snapshot.backend_support,
            "stages": snapshot.stages,
            "driver": snapshot.driver,
            "trace": snapshot.trace,
        }

    # -- commands ----------------------------------------------------------

    def _engine(self) -> BridgeEngine | None:
        return self._host.engine if self._host else None

    @Slot()
    def startForwarding(self) -> None:
        engine = self._engine()
        if engine is None:
            self.toast.emit("Engine is not running", "error")
            return
        future = self._host.call(engine.start_forwarding())

        def done(fut) -> None:
            try:
                ok, message = fut.result()
            except Exception as exc:  # noqa: BLE001
                self.toast.emit(str(exc), "error")
                return
            if not ok:
                self.toast.emit(message, "warn")

        future.add_done_callback(done)

    @Slot()
    def stopForwarding(self) -> None:
        engine = self._engine()
        if engine is None:
            return
        self._host.call(engine.stop_forwarding("Stopped from dashboard"))

    @Slot()
    def panic(self) -> None:
        engine = self._engine()
        if engine is None:
            return
        engine.panic("Emergency stop from interface")
        self.toast.emit("Local input restored", "info")

    @Slot(str, "QVariant")
    def setSetting(self, key: str, value: Any) -> None:
        """Validate, persist and hot-apply a single setting."""
        current = self._settings
        candidate = Settings(**{**current.__dict__})
        attribute = {
            "deviceName": "device_name",
            "mouseSensitivity": "mouse_sensitivity",
            "mouseRateHz": "mouse_rate_hz",
            "invertScroll": "invert_scroll",
            "scrollStep": "scroll_step",
            "captureMode": "capture_mode",
            "panicHotkey": "panic_hotkey",
            "autoReconnect": "auto_reconnect",
            "prefer2mPhy": "prefer_2m_phy",
            "requestLowInterval": "request_low_interval",
            "diagnostics": "diagnostics",
            "overlayEnabled": "overlay_enabled",
            "minimalMode": "minimal_mode",
        }.get(key)
        if attribute is None:
            self.toast.emit(f"Unknown setting: {key}", "error")
            return
        setattr(candidate, attribute, value)
        try:
            candidate.validate()
        except ConfigError as exc:
            self.toast.emit(str(exc), "warn")
            self.settingsChanged.emit()
            return
        self._settings = candidate
        try:
            candidate.save()
        except ConfigError as exc:
            self.toast.emit(f"Could not save settings: {exc}", "error")
        engine = self._engine()
        if engine is not None:
            engine.apply_settings(candidate)
        self.settingsChanged.emit()

    @Slot(str, str)
    def setKeyRemap(self, source: str, target: str) -> None:
        candidate = Settings(**{**self._settings.__dict__})
        mapping = dict(candidate.key_remap)
        if target:
            mapping[source.strip()] = target.strip()
        else:
            mapping.pop(source.strip(), None)
        candidate.key_remap = mapping
        try:
            candidate.validate()
        except ConfigError as exc:
            self.toast.emit(str(exc), "warn")
            return
        self._settings = candidate
        candidate.save()
        engine = self._engine()
        if engine is not None:
            engine.apply_settings(candidate)
        self.settingsChanged.emit()

    @Slot(str)
    def setMode(self, mode: str) -> None:
        if mode not in ("full", "minimal", "overlay"):
            return
        self._mode = mode
        self.modeChanged.emit(mode)

    @Slot()
    def forgetBonds(self) -> None:
        engine = self._engine()
        if engine is None:
            return
        future = self._host.call(engine.forget_bonds())

        def done(fut) -> None:
            try:
                ok, message = fut.result()
            except Exception as exc:  # noqa: BLE001
                self.toast.emit(str(exc), "error")
                return
            self.toast.emit(message, "info" if ok else "warn")

        future.add_done_callback(done)

    def _run_test(self, coro, label: str) -> None:
        engine = self._engine()
        if engine is None or self._host is None:
            self.toast.emit("Engine is not running", "error")
            return
        future = self._host.call(coro)

        def done(fut) -> None:
            try:
                ok, message = fut.result()
            except Exception as exc:  # noqa: BLE001
                self.toast.emit(f"{label}: {exc}", "error")
                return
            self.toast.emit(f"{label}: {message}", "info" if ok else "warn")

        future.add_done_callback(done)

    @Slot()
    def testKeyboard(self) -> None:
        engine = self._engine()
        if engine is not None:
            self._run_test(engine.test_keyboard(), "Test keyboard")

    @Slot()
    def testMouseMove(self) -> None:
        engine = self._engine()
        if engine is not None:
            self._run_test(engine.test_mouse_move(), "Test mouse move")

    @Slot()
    def testMouseClick(self) -> None:
        engine = self._engine()
        if engine is not None:
            self._run_test(engine.test_mouse_click(), "Test mouse click")

    @Slot()
    def releaseAllInputs(self) -> None:
        engine = self._engine()
        if engine is not None:
            self._run_test(engine.release_all_inputs(), "Release all")

    @Slot(str)
    def switchBackend(self, key: str) -> None:
        engine = self._engine()
        if engine is None or self._host is None:
            self.toast.emit("Engine is not running", "error")
            return
        self.toast.emit(f"Switching to {key}...", "info")
        future = self._host.call(engine.switch_backend(key))

        def done(fut) -> None:
            try:
                ok, message = fut.result()
            except Exception as exc:  # noqa: BLE001
                self.toast.emit(str(exc), "error")
                return
            self.toast.emit(message, "info" if ok else "error")
            self.settingsChanged.emit()

        future.add_done_callback(done)

    @Slot()
    def connectBackend(self) -> None:
        engine = self._engine()
        if engine is not None and self._host is not None and engine.backend is not None:
            self._host.call(engine.backend.start())

    @Slot()
    def disconnectBackend(self) -> None:
        engine = self._engine()
        if engine is not None:
            self._run_test(engine.stop_forwarding("Disconnected from dashboard"), "Disconnect")

    @Slot()
    def openDataFolder(self) -> None:
        """Reveal %APPDATA%/NthBridge in Explorer - no shell injection risk."""
        folder = paths.app_data_dir()
        folder.mkdir(parents=True, exist_ok=True)
        if __import__("sys").platform == "win32":
            import subprocess

            with contextlib.suppress(OSError):
                subprocess.Popen(["explorer", str(folder)])
        self.toast.emit(f"Data folder: {folder}", "info")
