
"""Backend 3: Bumble Bluetooth Classic HID over L2CAP (BR/EDR).

SDP HID Device record (0x1124) + L2CAP control (PSM 0x11) and interrupt (PSM 0x13)
channels with HIDP-framed reports -- the path ordinary Bluetooth keyboards use,
handled natively by iPadOS' Classic HID host.  Same WinUSB HCI transport as Bumble
BLE but its own SSP pairing, SDP and L2CAP.  Hardware-unverified in CI.
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import AsyncExitStack

from bumble import core, device, l2cap, sdp
from bumble.transport import open_transport

from nthbridge import paths
from nthbridge.backends.base import Backend, BackendInfo, BackendUnsupported, ConnectionShim, report_parts
from nthbridge.bt import hid_descriptors as hid
from nthbridge.bt.peripheral import ControllerStatus

logger = logging.getLogger(__name__)

HID_CONTROL_PSM = 0x11
HID_INTERRUPT_PSM = 0x13
HIDP_DATA_INPUT = 0xA1
HIDP_HANDSHAKE_OK = 0x00


def build_hid_sdp_record(descriptor, name):
    U = core.UUID.from_16_bits
    DE = sdp.DataElement
    hid_uuid = U(0x1124)
    l2cap_u = U(0x0100)
    hidp = U(0x0011)
    browse = U(0x1002)
    return [
        sdp.ServiceAttribute(0x0001, DE.sequence([DE.uuid(hid_uuid)])),
        sdp.ServiceAttribute(0x0004, DE.sequence([
            DE.sequence([DE.uuid(l2cap_u), DE.unsigned_integer_16(HID_CONTROL_PSM)]),
            DE.sequence([DE.uuid(hidp)])])),
        sdp.ServiceAttribute(0x0005, DE.sequence([DE.uuid(browse)])),
        sdp.ServiceAttribute(0x0006, DE.sequence([
            DE.unsigned_integer_16(0x656E), DE.unsigned_integer_16(0x006A), DE.unsigned_integer_16(0x0100)])),
        sdp.ServiceAttribute(0x0009, DE.sequence([
            DE.sequence([DE.uuid(hid_uuid), DE.unsigned_integer_16(0x0111)])])),
        sdp.ServiceAttribute(0x000D, DE.sequence([
            DE.sequence([
                DE.sequence([DE.uuid(l2cap_u), DE.unsigned_integer_16(HID_INTERRUPT_PSM)]),
                DE.sequence([DE.uuid(hidp)])])])),
        sdp.ServiceAttribute(0x0100, DE.text_string(name.encode())),
        sdp.ServiceAttribute(0x0101, DE.text_string(b"NthBridge HID Bridge")),
        sdp.ServiceAttribute(0x0102, DE.text_string(b"NthBridge")),
        sdp.ServiceAttribute(0x0200, DE.unsigned_integer_16(0x0100)),
        sdp.ServiceAttribute(0x0201, DE.unsigned_integer_16(0x0111)),
        sdp.ServiceAttribute(0x0202, DE.unsigned_integer_8(0xC0)),
        sdp.ServiceAttribute(0x0203, DE.unsigned_integer_8(0x00)),
        sdp.ServiceAttribute(0x0204, DE.boolean(True)),
        sdp.ServiceAttribute(0x0205, DE.boolean(True)),
        sdp.ServiceAttribute(0x0206, DE.sequence([
            DE.sequence([DE.unsigned_integer_8(0x22), DE.text_string(descriptor)])])),
        sdp.ServiceAttribute(0x0207, DE.sequence([
            DE.sequence([DE.unsigned_integer_16(0x0409), DE.unsigned_integer_16(0x0100)])])),
        sdp.ServiceAttribute(0x020D, DE.boolean(True)),
        sdp.ServiceAttribute(0x020E, DE.boolean(False)),
    ]


class BumbleClassicBackend(Backend):
    info = BackendInfo(
        key="bumble_classic", label="Bumble Classic HID (L2CAP)", protocol="Classic HID",
        driver="WinUSB", support="experimental",
        reason=("BR/EDR HID Device via SDP + L2CAP control/interrupt channels over WinUSB HCI. "
                "The path standard Bluetooth keyboards use. Hardware-unverified in CI."),
        needs_driver="WinUSB")

    def __init__(self, settings):
        super().__init__(settings)
        self._stack = AsyncExitStack()
        self._device = None
        self._transport = None
        self._interrupt = None
        self._control = None
        self._encrypted = False
        self._loop = None

    async def open(self):
        self._loop = asyncio.get_running_loop()
        try:
            self._transport = await open_transport(self.settings.transport)
            source, sink = await self._stack.enter_async_context(self._transport)
        except Exception as exc:
            raise BackendUnsupported(
                f"Could not open HCI transport '{self.settings.transport}': {exc}. Classic HID needs WinUSB.")
        config = device.DeviceConfiguration(
            name=self.settings.device_name, classic_enabled=True, le_enabled=False,
            connectable=True, discoverable=True,
            io_capability=device.pairing.PairingDelegate.IoCapability.NO_OUTPUT_NO_INPUT,
            keystore=str(paths.keystore_path()))
        self._device = device.Device.from_config_with_hci(config, source, sink)
        self._device.on(device.Device.EVENT_CONNECTION, self._on_connection)
        self._device.on(device.Device.EVENT_DISCONNECTION, self._on_disconnection)
        await self._device.power_on()
        self._device.sdp_server.service_records[0x00010001] = build_hid_sdp_record(
            hid.build_report_descriptor(), self.settings.device_name)
        self._device.l2cap_channel_manager.create_classic_server(
            spec=l2cap.ClassicChannelSpec(psm=HID_CONTROL_PSM), handler=self._on_control_channel)
        self._device.l2cap_channel_manager.create_classic_server(
            spec=l2cap.ClassicChannelSpec(psm=HID_INTERRUPT_PSM), handler=self._on_interrupt_channel)
        self.peripheral.status = ControllerStatus(
            available=True, transport=self.settings.transport, manufacturer="Intel (Classic)",
            address=str(self._device.public_address), le_encryption=True)
        self.address = str(self._device.public_address)
        self.set_stage("controller", "ok", f"Classic controller {self.address}")
        return self.peripheral.status

    async def start(self):
        await self._device.set_connectable(True)
        await self._device.set_discoverable(True)
        self.peripheral._advertising = True
        self.set_stage("advertising", "ok", "discoverable + connectable (Classic)")

    def _on_connection(self, connection):
        self.set_stage("connected", "ok", "iPad connected (Classic)")
        connection.on(connection.EVENT_CONNECTION_ENCRYPTION_CHANGE, self._on_encryption)
        if self.on_connection:
            self.on_connection(ConnectionShim(encrypted=False))
        asyncio.create_task(self._secure(connection))

    async def _secure(self, connection):
        try:
            await connection.authenticate()
            self.set_stage("authenticated", "ok", "SSP authenticated")
            await connection.encrypt()
        except Exception as exc:
            self.fail("authenticated", f"Classic pairing failed: {exc}")

    def _on_encryption(self, *args):
        self._encrypted = True
        self.set_stage("encrypted", "ok", "link encrypted")
        self._update_ready()

    def _on_disconnection(self, connection, reason):
        self._interrupt = None
        self._control = None
        self._encrypted = False
        self.link.connection = None
        self.link.set_subscribed(False)
        self.set_stage("connected", "pending", f"disconnected 0x{reason:02X}")
        if self.on_disconnection:
            self.on_disconnection(reason)

    def _on_control_channel(self, channel):
        self._control = channel
        channel.sink = self._on_control_sdu
        channel.on(channel.EVENT_CLOSE, lambda: setattr(self, "_control", None))
        self.set_stage("hid_discovered", "ok", "HID control channel open")

    def _on_interrupt_channel(self, channel):
        self._interrupt = channel
        channel.sink = lambda sdu: None
        channel.on(channel.EVENT_CLOSE, self._on_interrupt_close)
        self.set_stage("hid_discovered", "ok", "HID interrupt channel open")
        self._update_ready()

    def _on_interrupt_close(self):
        self._interrupt = None
        self.link.set_subscribed(False)
        self.link.connection = None

    def _on_control_sdu(self, sdu):
        if not sdu or self._control is None:
            return
        if (sdu[0] & 0xF0) in (0x50, 0x70, 0x80):
            try:
                self._control.write(bytes([HIDP_HANDSHAKE_OK]))
            except Exception:
                pass

    def _update_ready(self):
        if self._interrupt and self._encrypted:
            self.link.connection = ConnectionShim(encrypted=True, interval_ms=None)
            self.link.set_subscribed(True)
            self.set_stage("subscribed", "ok", "interrupt channel ready")
            self.peripheral.link.subscribed = True
            self.peripheral.link.connected = True
            self.peripheral.link.encrypted = True
        else:
            self.link.set_subscribed(False)

    def transmit(self, report):
        if self._interrupt is None or not self._encrypted:
            return None
        report_id, payload = report_parts(report)
        frame = bytes([HIDP_DATA_INPUT, report_id]) + bytes(payload)
        try:
            self._interrupt.write(frame)
        except Exception as exc:
            self.fail("report_submitted", str(exc))
            return None
        self.set_stage("report_submitted", "ok", "HIDP frame sent on interrupt channel")
        return time.perf_counter_ns()

    async def close(self):
        try:
            if self._device is not None:
                await self._device.set_discoverable(False)
                await self._device.set_connectable(False)
                await self._device.power_off()
        except Exception:
            pass
        try:
            await self._stack.aclose()
        except Exception:
            pass
        self.peripheral._advertising = False
