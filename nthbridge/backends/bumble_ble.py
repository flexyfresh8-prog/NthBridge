
"""Backend 1: Bumble BLE HID over GATT (HOGP) over WinUSB HCI.

The original path, verified against Bumble's virtual controller.  Wraps the
existing HciPeripheral + HidLink unchanged.  Requires WinUSB on the controller.
"""
from __future__ import annotations

import logging

from nthbridge import paths
from nthbridge.backends.base import Backend, BackendInfo, report_parts
from nthbridge.bt.link import HidLink
from nthbridge.bt.peripheral import HciPeripheral, PeripheralSettings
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
            address=self.settings.static_address, keystore=str(paths.keystore_path()),
            auto_reconnect=self.settings.auto_reconnect,
            request_2m_phy=self.settings.prefer_2m_phy,
            interval_ladder=(((7.5, 7.5), (7.5, 15.0), (15.0, 15.0))
                             if self.settings.request_low_interval
                             else ((15.0, 15.0), (15.0, 30.0))))
        self._p = HciPeripheral(ps)
        self._p.on_connection = self._conn
        self._p.on_disconnection = self._disc
        status = await self._p.open()
        self.peripheral = self._p
        self.address = self._p.settings.address
        self._link = HidLink(self._p.service)
        self._link.on_subscription_changed = self._sub_changed
        self._link.tx.install(self._p.device)
        self.link = self._link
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
