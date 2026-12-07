
"""Backend 2: native Windows WinRT BLE HID (Windows GATT server).

Uses Windows' own Bluetooth stack (inbox BTHUSB/ibtusb) via the WinRT
GattServiceProvider API -- no Bumble, no WinUSB, no driver change.  Mirrors the
proven Universal Bridge / windows-ble-hid approach with working keyboard+mouse on
real iPads.  Requires Windows 11, BLE Peripheral role, inbox driver (NOT WinUSB),
Bluetooth on.  PyWinRT.  Hardware-unverified in CI.
"""
from __future__ import annotations

import asyncio
import logging
import sys
import time
import uuid

from nthbridge.backends.base import Backend, BackendInfo, BackendUnsupported, ConnectionShim, report_parts
from nthbridge.bt import hid_descriptors as hid
from nthbridge.bt.peripheral import ControllerStatus

logger = logging.getLogger(__name__)


def _u16(value):
    return uuid.UUID(f"0000{value:04x}-0000-1000-8000-00805f9b34fb")


HID_SERVICE = _u16(0x1812)
HID_INFORMATION = _u16(0x2A4A)
REPORT_MAP = _u16(0x2A4B)
HID_CONTROL_POINT = _u16(0x2A4C)
REPORT = _u16(0x2A4D)
REPORT_REFERENCE = _u16(0x2908)


def canonical_mouse_to_winrt(payload):
    buttons = payload[0] & 0x07
    dx = int.from_bytes(payload[1:2], "little", signed=True)
    dy = int.from_bytes(payload[2:3], "little", signed=True)
    wheel = int.from_bytes(payload[3:4], "little", signed=True)
    return (bytes([buttons]) + dx.to_bytes(2, "little", signed=True)
            + dy.to_bytes(2, "little", signed=True)
            + wheel.to_bytes(1, "little", signed=True) + b"\x00")


WINRT_REPORT_MAP = bytes([
    0x05, 0x01, 0x09, 0x06, 0xA1, 0x01, 0x85, 0x01,
    0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7, 0x15, 0x00, 0x25, 0x01,
    0x75, 0x01, 0x95, 0x08, 0x81, 0x02, 0x95, 0x01, 0x75, 0x08, 0x81, 0x01,
    0x15, 0x00, 0x25, 0x01, 0x95, 0x05, 0x75, 0x01, 0x05, 0x08,
    0x19, 0x01, 0x29, 0x05, 0x91, 0x02, 0x95, 0x01, 0x75, 0x03, 0x91, 0x01,
    0x95, 0x06, 0x75, 0x08, 0x15, 0x00, 0x26, 0xDF, 0x00, 0x05, 0x07,
    0x19, 0x00, 0x2A, 0xDF, 0x00, 0x81, 0x00, 0xC0,
    0x05, 0x01, 0x09, 0x02, 0xA1, 0x01, 0x85, 0x02,
    0x09, 0x01, 0xA1, 0x00, 0x05, 0x09, 0x19, 0x01, 0x29, 0x03,
    0x15, 0x00, 0x25, 0x01, 0x95, 0x03, 0x75, 0x01, 0x81, 0x02,
    0x95, 0x01, 0x75, 0x05, 0x81, 0x01,
    0x05, 0x01, 0x09, 0x30, 0x09, 0x31, 0x16, 0x01, 0x80, 0x26, 0xFF, 0x7F,
    0x75, 0x10, 0x95, 0x02, 0x81, 0x06,
    0x09, 0x38, 0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x01, 0x81, 0x06,
    0x05, 0x0C, 0x0A, 0x38, 0x02, 0x81, 0x06, 0xC0, 0xC0,
])


class WinRtBleBackend(Backend):
    info = BackendInfo(
        key="winrt_ble", label="Windows WinRT BLE (native stack)", protocol="BLE HOGP",
        driver="BTHUSB (Windows stack)", support="experimental",
        reason=("Publishes HID 0x1812 through the Windows GATT server using the inbox "
                "Bluetooth driver. Needs BLE Peripheral role; no WinUSB. Hardware-unverified in CI."),
        needs_driver="BTHUSB")

    def __init__(self, settings):
        super().__init__(settings)
        self._provider = None
        self._keyboard = None
        self._mouse = None
        self._radio = None
        self._loop = None
        self._clients = {}
        self._winrt = None

    def _import_winrt(self):
        if sys.platform != "win32":
            raise BackendUnsupported(
                "The WinRT backend requires Windows 11 with the inbox Bluetooth driver (BTHUSB), not WinUSB.")
        try:
            from winrt.windows.devices.bluetooth import BluetoothAdapter, BluetoothError
            from winrt.windows.devices.bluetooth.genericattributeprofile import (
                GattServiceProvider, GattServiceProviderAdvertisingParameters,
                GattServiceProviderAdvertisementStatus, GattLocalCharacteristicParameters,
                GattLocalDescriptorParameters, GattCharacteristicProperties,
                GattProtectionLevel, GattCommunicationStatus, GattSessionStatus, GattWriteOption)
            from winrt.windows.devices.radios import RadioState
        except ImportError as exc:
            raise BackendUnsupported(f"PyWinRT is not installed ({exc}). Run START.bat setup.")
        self._winrt = {
            "BluetoothAdapter": BluetoothAdapter, "BluetoothError": BluetoothError,
            "GattServiceProvider": GattServiceProvider,
            "AdvParams": GattServiceProviderAdvertisingParameters,
            "AdvStatus": GattServiceProviderAdvertisementStatus,
            "CharParams": GattLocalCharacteristicParameters,
            "DescParams": GattLocalDescriptorParameters,
            "Props": GattCharacteristicProperties, "Protection": GattProtectionLevel,
            "CommStatus": GattCommunicationStatus, "SessionStatus": GattSessionStatus,
            "WriteOption": GattWriteOption, "RadioState": RadioState}

    async def open(self):
        self._import_winrt()
        self._loop = asyncio.get_running_loop()
        w = self._winrt
        adapter = await w["BluetoothAdapter"].get_default_async()
        if adapter is None:
            raise BackendUnsupported("No Bluetooth adapter found.")
        if not adapter.is_low_energy_supported or not adapter.is_peripheral_role_supported:
            raise BackendUnsupported("This adapter/driver does not support the BLE Peripheral role.")
        self._radio = await adapter.get_radio_async()
        if self._radio is None or self._radio.state != w["RadioState"].ON:
            raise BackendUnsupported("Windows Bluetooth is off. Turn it on in Settings.")
        result = await w["GattServiceProvider"].create_async(HID_SERVICE)
        if result.error != w["BluetoothError"].SUCCESS:
            raise BackendUnsupported(f"Creating HID service 0x1812 failed: {result.error}. WinUSB must NOT be bound.")
        self._provider = result.service_provider
        self._provider.add_advertisement_status_changed(self._adv_changed)
        await self._build_characteristics()
        self.peripheral.status = ControllerStatus(
            available=True, transport="WinRT", manufacturer="Windows stack", address="", le_encryption=True)
        self.set_stage("controller", "ok", "Windows BLE peripheral role available")
        return self.peripheral.status

    async def _constant(self, uuid_val, value):
        w = self._winrt
        params = w["CharParams"](characteristic_properties=w["Props"].READ,
                                 read_protection_level=w["Protection"].ENCRYPTION_REQUIRED, static_value=value)
        result = await self._provider.service.create_characteristic_async(uuid_val, params)
        if result.error != w["BluetoothError"].SUCCESS:
            raise BackendUnsupported(f"GATT characteristic {uuid_val} failed: {result.error}")
        return result.characteristic

    async def _characteristic(self, uuid_val, props):
        w = self._winrt
        params = w["CharParams"](characteristic_properties=props,
                                 read_protection_level=w["Protection"].ENCRYPTION_REQUIRED,
                                 write_protection_level=w["Protection"].ENCRYPTION_REQUIRED)
        result = await self._provider.service.create_characteristic_async(uuid_val, params)
        if result.error != w["BluetoothError"].SUCCESS:
            raise BackendUnsupported(f"GATT characteristic {uuid_val} failed: {result.error}")
        return result.characteristic

    async def _reference(self, characteristic, report_id, report_type):
        w = self._winrt
        params = w["DescParams"](static_value=bytes([report_id, report_type]),
                                 read_protection_level=w["Protection"].ENCRYPTION_REQUIRED)
        result = await characteristic.create_descriptor_async(REPORT_REFERENCE, params)
        if result.error != w["BluetoothError"].SUCCESS:
            raise BackendUnsupported(f"Report Reference descriptor failed: {result.error}")

    async def _build_characteristics(self):
        w = self._winrt
        await self._constant(HID_INFORMATION, bytes([0x11, 0x01, 0x00, 0x02]))
        await self._constant(REPORT_MAP, WINRT_REPORT_MAP)
        control = await self._characteristic(HID_CONTROL_POINT, w["Props"].WRITE_WITHOUT_RESPONSE)
        control.add_write_requested(self._on_control_write)
        self._keyboard = await self._characteristic(REPORT, w["Props"].READ | w["Props"].NOTIFY)
        self._keyboard.add_subscribed_clients_changed(self._on_subscribers)
        self._keyboard.add_read_requested(self._on_read_keyboard)
        await self._reference(self._keyboard, 1, 1)
        output = await self._characteristic(REPORT, w["Props"].READ | w["Props"].WRITE | w["Props"].WRITE_WITHOUT_RESPONSE)
        output.add_read_requested(self._on_read_output)
        output.add_write_requested(self._on_write_output)
        await self._reference(output, 1, 2)
        self._mouse = await self._characteristic(REPORT, w["Props"].READ | w["Props"].NOTIFY)
        self._mouse.add_subscribed_clients_changed(self._on_subscribers)
        self._mouse.add_read_requested(self._on_read_mouse)
        await self._reference(self._mouse, 2, 1)
        self.set_stage("hid_discovered", "ok", "HID GATT service published")

    async def start(self):
        w = self._winrt
        self._provider.start_advertising(w["AdvParams"](is_connectable=True, is_discoverable=True))
        self.peripheral._advertising = True
        self.set_stage("advertising", "ok", "advertising via Windows stack")

    def _adv_changed(self, sender, args):
        w = self._winrt
        if args.status == w["AdvStatus"].STARTED:
            self._call(self.set_stage, "advertising", "ok", "advertising started")
        elif args.status == w["AdvStatus"].ABORTED:
            self._call(self.fail, "advertising", f"advertising aborted: {getattr(args,'error','')}")

    def _on_subscribers(self, sender, args):
        self._call(self._refresh_state)

    def _refresh_state(self):
        try:
            kb = self._subscribed_clients(self._keyboard)
            ms = self._subscribed_clients(self._mouse)
            both = bool(kb) and bool(ms)
            self._clients = {"keyboard": kb, "mouse": ms}
            self.link.set_subscribed(both)
            if both:
                self.link.connection = ConnectionShim(encrypted=True, interval_ms=15.0)
                for s in ("connected", "encrypted", "authenticated", "subscribed"):
                    self.set_stage(s, "ok")
            else:
                self.link.connection = None
                self.set_stage("subscribed", "pending", "waiting for keyboard+mouse subscription")
            self.peripheral.link.subscribed = both
            self.peripheral.link.connected = both
            self.peripheral.link.encrypted = both
        except Exception as exc:
            logger.exception("winrt state refresh failed")
            self.fail("subscribed", str(exc))

    def _subscribed_clients(self, characteristic):
        w = self._winrt
        if characteristic is None:
            return []
        return [c for c in characteristic.subscribed_clients
                if c.session.session_status == w["SessionStatus"].ACTIVE]

    def _on_read_keyboard(self, sender, args):
        self._call(self._respond_read, args, bytes(8))

    def _on_read_mouse(self, sender, args):
        self._call(self._respond_read, args, bytes(7))

    def _on_read_output(self, sender, args):
        self._call(self._respond_read, args, bytes(1))

    def _on_write_output(self, sender, args):
        self._call(self._respond_write, args)

    def _on_control_write(self, sender, args):
        self._call(self._respond_write, args)

    async def _respond_read(self, args, value):
        try:
            deferral = args.get_deferral()
            request = await args.get_request_async()
            if request is not None:
                offset = request.offset
                request.respond_with_value(value[offset:] if offset <= len(value) else b"")
            deferral.complete()
        except Exception:
            logger.exception("winrt read handler failed")

    async def _respond_write(self, args):
        try:
            deferral = args.get_deferral()
            request = await args.get_request_async()
            if request is not None and request.option == self._winrt["WriteOption"].WRITE_WITH_RESPONSE:
                request.respond()
            deferral.complete()
        except Exception:
            logger.exception("winrt write handler failed")

    def transmit(self, report):
        report_id, payload = report_parts(report)
        if report_id == hid.REPORT_ID_KEYBOARD:
            characteristic, data, key = self._keyboard, bytes(payload), "keyboard"
        elif report_id == hid.REPORT_ID_MOUSE:
            characteristic, data, key = self._mouse, canonical_mouse_to_winrt(bytes(payload)), "mouse"
        else:
            return None
        if characteristic is None or not self.link.ready:
            return None
        clients = self._clients.get(key, [])
        if not clients:
            return None
        client = clients[0]
        if client.max_notification_size < len(data):
            return None
        self._loop.create_task(self._notify(characteristic, data, client))
        return time.perf_counter_ns()

    async def _notify(self, characteristic, data, client):
        try:
            result = await characteristic.notify_value_async(data, client)
            if result.status == self._winrt["CommStatus"].SUCCESS:
                self.set_stage("report_submitted", "ok", "notification accepted by stack")
            else:
                self.set_stage("report_submitted", "fail", f"notify status {result.status}")
        except Exception as exc:
            self.fail("report_submitted", str(exc))

    def _call(self, fn, *a):
        if self._loop is not None:
            self._loop.call_soon_threadsafe(fn, *a)

    async def close(self):
        try:
            if self._provider is not None:
                self._provider.stop_advertising()
        except Exception:
            pass
        self.peripheral._advertising = False
        self.link.connection = None
        self.link.set_subscribed(False)
