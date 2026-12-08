
"""Backend 1: Bumble BLE HID over GATT (HOGP) over WinUSB HCI.

The original path, verified against Bumble's virtual controller.  Wraps the
existing HciPeripheral + HidLink unchanged.  Requires WinUSB on the controller.
"""
from __future__ import annotations

import logging

from nthbridge import paths
from nthbridge.backends.base import Backend, BackendInfo, report_parts
from nthbridge.bt.link import HidLink
from nthbridge.bt.trace import ProtocolTrace
from nthbridge.bt.peripheral import (
    HciPeripheral, INTERVAL_LADDER, NORMAL_INTERVAL_LADDER, PeripheralSettings,
)
from nthbridge.input.pipeline import Report

logger = logging.getLogger(__name__)


class BumbleBleBackend(Backend):
    info = BackendInfo(
        key="bumble_ble", label="Bumble BLE (HID over GATT)", protocol="BLE HOGP",
        driver="WinUSB", support="supported",
        reason="Composite HOGP peripheral via Google Bumble speaking HCI over WinUSB.",
        needs_driver="WinUSB")

    def __init__(self, settings):
        super().__init__(settings)
        self._p = None
        self._link = None

    async def open(self):
        ps = PeripheralSettings(
            transport=self.settings.transport, name=self.settings.device_name,
            address=self.settings.static_address, irk=getattr(self.settings,'irk',''),
            mouse_only=getattr(self, 'mouse_only', False),
            keystore=str(paths.keystore_path()),
            auto_reconnect=self.settings.auto_reconnect,
            request_2m_phy=self.settings.prefer_2m_phy,
            interval_ladder=(INTERVAL_LADDER
                             if self.settings.request_low_interval
                             else NORMAL_INTERVAL_LADDER))
        self._p = HciPeripheral(ps)
        self._p.on_connection = self._conn
        self._p.on_disconnection = self._disc
        status = await self._p.open()
        self.peripheral = self._p
        self.address = self._p.settings.address
        self.settings.irk = self._p.settings.irk
        self._link = HidLink(self._p.service)
        self._link.on_subscription_changed = self._sub_changed
        self._link.tx.install(self._p.device)
        self.link = self._link
        self.trace = ProtocolTrace()
        try:
            self.trace.attach(self._p.device, self._p.service)
        except Exception:
            pass
        self.set_stage("controller", "ok", f"{status.manufacturer} {status.address}")
        self.set_stage("encrypted", "pending", "pairing required")
        return status

    def _conn(self, connection):
        self.set_stage("connected", "ok", "iPad connected")
        if self.on_connection:
            self.on_connection(connection)

    def _disc(self, reason):
        self.set_stage("connected", "pending", f"disconnected 0x{reason:02X}")
        self.set_stage("subscribed", "pending")
        if self.on_disconnection:
            self.on_disconnection(reason)

    def _sub_changed(self, subscribed):
        try:
            self.peripheral.link.subscribed = subscribed
        except Exception:
            pass
        self.set_stage("subscribed", "ok" if subscribed else "pending")
        if self.on_subscription_changed:
            self.on_subscription_changed(subscribed)

    async def start(self):
        await self._p.start_advertising()
        self.set_stage("advertising", "ok", f"advertising as {self.settings.device_name}")

    async def close(self):
        if self._link is not None:
            self._link.tx.uninstall()
        if self._p is not None:
            await self._p.close()

    def transmit(self, report):
        if self._link is None:
            return None
        rid, payload = report_parts(report)
        return self._link.submit(Report(rid, payload))

    def trace_summary(self):
        return self.trace.summary() if getattr(self, 'trace', None) else {}


class BumbleBleMouseBackend(BumbleBleBackend):
    """Minimal mouse-only HOGP peripheral for the iPadOS acceptance probe."""
    mouse_only = True
    info = BackendInfo(
        key='bumble_ble_mouse', label='Bumble BLE - mouse-only probe', protocol='BLE HOGP',
        driver='WinUSB', support='experimental',
        reason='Minimal single-mouse diagnostic peripheral (16-bit relative, report ID 1). '
               'Use Test mouse to send one known-valid movement; bypasses capture.',
        needs_driver='WinUSB')

    async def test_mouse_move(self):
        from nthbridge.bt import hid_descriptors as hid
        ok = self.transmit((0x01, hid.mouse_report(0, 30, 0, 0))) is not None
        return ok, ('Moved right 30 (mouse-only ID 1)' if ok else 'No active link')

    async def test_mouse_click(self):
        from nthbridge.bt import hid_descriptors as hid
        ok1 = self.transmit((0x01, hid.mouse_report(1, 0, 0, 0))) is not None
        ok2 = self.transmit((0x01, hid.mouse_report(0, 0, 0, 0))) is not None
        return (ok1 and ok2), ('Left click sent' if ok1 and ok2 else 'No active link')
