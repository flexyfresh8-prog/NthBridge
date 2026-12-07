
"""Multi-backend Bluetooth HID abstraction.

Each backend is an independent Bluetooth HID peripheral implementation exposing
the same facade the engine uses (``peripheral`` and ``link``).  Unsupported
backends report a concrete reason; implemented-but-not-hardware-verified ones
are marked experimental.  Nothing is simulated.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from nthbridge.bt.peripheral import ControllerStatus, LinkStatus
from nthbridge.metrics.latency import LatencyHistogram, RateMeter
from nthbridge.backends._util import report_parts

logger = logging.getLogger(__name__)


class BackendUnsupported(RuntimeError):
    """Raised when a backend cannot run on the current machine/driver."""


STAGES = ("controller", "advertising", "discovered", "connected", "authenticated",
          "encrypted", "hid_discovered", "subscribed", "input_captured",
          "report_built", "report_submitted", "hci_tx")


@dataclass
class StageState:
    state: str = "pending"
    detail: str = ""

    def as_dict(self):
        return {"state": self.state, "detail": self.detail}


@dataclass
class BackendInfo:
    key: str
    label: str
    protocol: str
    driver: str
    support: str
    reason: str = ""
    needs_driver: str = ""


class _Params:
    def __init__(self, interval_ms, latency):
        self.connection_interval = interval_ms if interval_ms is not None else 0.0
        self.peripheral_latency = latency


class ConnectionShim:
    def __init__(self, encrypted=False, interval_ms=None, latency=0, handle=0):
        self.is_encrypted = encrypted
        self.handle = handle
        self.parameters = _Params(interval_ms, latency)

    def send_l2cap_pdu(self, cid, pdu):  # pragma: no cover
        raise NotImplementedError


class _Tx:
    def __init__(self):
        self.histogram = LatencyHistogram()

    def install(self, device):
        return None

    def uninstall(self):
        return None


class LinkFacade:
    def __init__(self):
        self.connection = None
        self.subscribed = False
        self.report_rate = RateMeter(window=3)
        self.tx = _Tx()
        self.on_subscription_changed = None
        self._submit = None
        self._ready_check = None

    @property
    def ready(self):
        if self._ready_check is not None:
            return self._ready_check()
        return bool(self.connection and self.connection.is_encrypted and self.subscribed)

    def submit(self, report):
        return self._submit(report) if self._submit else None

    def attach(self, connection):
        self.connection = connection

    def detach(self):
        self.connection = None
        self.subscribed = False

    def set_subscribed(self, value):
        if value != self.subscribed:
            self.subscribed = value
            if self.on_subscription_changed:
                self.on_subscription_changed(value)


class _Settings:
    def __init__(self):
        self.address = ""


class PeripheralFacade:
    def __init__(self):
        self.status = ControllerStatus()
        self.link = LinkStatus()
        self._advertising = False
        self.settings = _Settings()
        self.device = None
        self.on_connection = None
        self.on_disconnection = None

    async def refresh_link_status(self):
        return None

    async def bonded_peers(self):
        return []

    async def forget_bonds(self):
        return None


class Backend:
    info: BackendInfo

    def __init__(self, settings):
        self.settings = settings
        self.peripheral = PeripheralFacade()
        self.link = LinkFacade()
        self.stages = {s: StageState() for s in STAGES}
        self.on_connection = None
        self.on_disconnection = None
        self.on_subscription_changed = None
        self.on_state = None
        self.address = ""
        self.last_error = ""

    async def open(self):
        raise NotImplementedError

    async def start(self):
        raise NotImplementedError

    async def close(self):
        return None

    async def bonded_peers(self):
        return await self.peripheral.bonded_peers()

    async def forget_bonds(self):
        await self.peripheral.forget_bonds()

    def set_stage(self, name, state, detail=""):
        if name in self.stages:
            self.stages[name].state = state
            self.stages[name].detail = detail
            if self.on_state:
                self.on_state()

    def stages_map(self):
        return {k: v.as_dict() for k, v in self.stages.items()}

    def fail(self, stage, detail):
        self.last_error = detail
        self.set_stage(stage, "fail", detail)

    def transmit(self, report):
        raise NotImplementedError

    async def test_keyboard(self):
        from nthbridge.bt import hid_descriptors as hid
        ok1 = self.transmit((hid.REPORT_ID_KEYBOARD, hid.keyboard_report(0, [0x04]))) is not None
        ok2 = self.transmit((hid.REPORT_ID_KEYBOARD, hid.keyboard_report(0, []))) is not None
        return (ok1 and ok2), ("Sent A press+release" if ok1 and ok2 else "No active link")

    async def test_mouse_move(self):
        from nthbridge.bt import hid_descriptors as hid
        ok = self.transmit((hid.REPORT_ID_MOUSE, hid.mouse_report(0, 30, 0, 0))) is not None
        return ok, ("Moved right 30" if ok else "No active link")

    async def test_mouse_click(self):
        from nthbridge.bt import hid_descriptors as hid
        ok1 = self.transmit((hid.REPORT_ID_MOUSE, hid.mouse_report(1, 0, 0, 0))) is not None
        ok2 = self.transmit((hid.REPORT_ID_MOUSE, hid.mouse_report(0, 0, 0, 0))) is not None
        return (ok1 and ok2), ("Left click sent" if ok1 and ok2 else "No active link")

    async def release_all(self):
        from nthbridge.bt import hid_descriptors as hid
        self.transmit((hid.REPORT_ID_KEYBOARD, hid.keyboard_report(0, [])))
        self.transmit((hid.REPORT_ID_MOUSE, hid.mouse_report(0, 0, 0, 0)))
        self.transmit((hid.REPORT_ID_CONSUMER, hid.consumer_report(0)))
        return True, "Released all inputs"


__all__ = ["Backend", "BackendInfo", "LinkFacade", "PeripheralFacade",
           "ConnectionShim", "StageState", "STAGES", "BackendUnsupported", "report_parts"]
