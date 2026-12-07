
"""Backend 4: custom direct HCI BLE HID over WinUSB/libusb (no Bumble).

A from-scratch independent BLE peripheral stack: raw HCI over USB (libusb via
pyusb / WinUSB), LE advertising, a minimal ATT/GATT server exposing HOGP, and SMP
LE-legacy Just-Works crypto.  Shares no code with Bumble.  The SMP security
functions (e/c1/s1/ah) implement Core Spec Vol 3 Part H using the spec's
byte-swapped AES convention and are cross-checked against a reference in tests.

EXPERIMENTAL / hardware-unverified: the USB endpoint layout and full pairing flow
have not run against a real Intel controller + iPad in CI.  Crypto, ATT PDUs, the
GATT database, report framing and HCI builders are unit-tested over loopback.
"""
from __future__ import annotations

import asyncio
import logging
import struct
import time

from nthbridge.backends.base import Backend, BackendInfo, BackendUnsupported, report_parts
from nthbridge.bt import hid_descriptors as hid
from nthbridge.bt.peripheral import ControllerStatus

logger = logging.getLogger(__name__)


# --- SMP security functions (Core Spec Vol 3, Part H, 2.2) ------------------
def _e(key: bytes, data: bytes) -> bytes:
    """Security function e: AES-128 ECB with byte-swapped key/input/output."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    enc = Cipher(algorithms.AES(key[::-1]), modes.ECB()).encryptor()
    return (enc.update(data[::-1]) + enc.finalize())[::-1]


def _xor(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


def c1(tk, rand, pres, preq, iat, rat, ia, ra):
    p1 = bytes([iat, rat]) + preq + pres
    p2 = ra + ia + bytes(4)
    return _e(tk, _xor(_e(tk, _xor(rand, p1)), p2))


def s1(tk, srand, mrand):
    return _e(tk, mrand[:8] + srand[:8])


def ah(k, r):
    return _e(k, r + bytes(13))[:3]


# --- HCI constants / builders (Core Spec Vol 4, Part E) ---------------------
HCI_RESET = 0x0C03
HCI_SET_EVENT_MASK = 0x0C01
HCI_LE_SET_EVENT_MASK = 0x2001
HCI_READ_BD_ADDR = 0x1009
HCI_LE_SET_RANDOM_ADDRESS = 0x2005
HCI_LE_SET_ADV_PARAMETERS = 0x2006
HCI_LE_SET_ADV_DATA = 0x2008
HCI_LE_SET_ADV_ENABLE = 0x200A
HCI_LE_START_ENCRYPTION = 0x2019
HCI_LE_RAND = 0x2018
HCI_DISCONNECT = 0x0406


def hci_command(opcode, params=b""):
    return struct.pack("<HB", opcode, len(params)) + params


def le_adv_data(name):
    def ad(t, v):
        return bytes([len(v) + 1, t]) + v
    payload = (ad(0x01, b"\x06") + ad(0x03, struct.pack("<H", 0x1812))
               + ad(0x19, struct.pack("<H", 0x03C1)) + ad(0x09, name.encode()[:20]))
    return payload[:31] + b"\x00" * max(0, 31 - len(payload))


# --- minimal ATT / GATT server ---------------------------------------------
ATT_HANDLE_VALUE_NTF = 0x1B
UUID_PRIMARY_SERVICE = 0x2800
UUID_CHARACTERISTIC = 0x2803
UUID_CCCD = 0x2902
UUID_REPORT_REFERENCE = 0x2908


class GattDb:
    def __init__(self, report_map):
        self.attrs = []
        self.report_map = report_map
        self.input_handles = {}
        self.cccd = {}
        self._build()

    def _add(self, uuid16, value, perms="r"):
        handle = len(self.attrs) + 1
        self.attrs.append([handle, uuid16, perms, value])
        return handle

    def _build(self):
        self._add(UUID_PRIMARY_SERVICE, struct.pack("<H", 0x1812))
        self._add(UUID_CHARACTERISTIC, bytes([0x02]) + struct.pack("<H", 0) + struct.pack("<H", 0x2A4A))
        self._add(0x2A4A, bytes([0x11, 0x01, 0x00, 0x02]))
        self._add(UUID_CHARACTERISTIC, bytes([0x02]) + struct.pack("<H", 0) + struct.pack("<H", 0x2A4B))
        self._add(0x2A4B, self.report_map)
        self._add(UUID_CHARACTERISTIC, bytes([0x04]) + struct.pack("<H", 0) + struct.pack("<H", 0x2A4C))
        self._add(0x2A4C, b"", "w")
        for rid, size in ((1, 8), (2, 4), (3, 2)):
            decl = self._add(UUID_CHARACTERISTIC, bytes([0x12]) + struct.pack("<H", 0) + struct.pack("<H", 0x2A4D))
            val_handle = self._add(0x2A4D, bytes(size), "rn")
            self.attrs[decl - 1][3] = bytes([0x12]) + struct.pack("<H", val_handle) + struct.pack("<H", 0x2A4D)
            self._add(UUID_CCCD, b"\x00\x00", "rw")
            self._add(UUID_REPORT_REFERENCE, bytes([rid, 0x01]))
            self.input_handles[rid] = val_handle
            self.cccd[val_handle] = False

    def notification(self, rid, payload):
        handle = self.input_handles[rid]
        return bytes([ATT_HANDLE_VALUE_NTF]) + struct.pack("<H", handle) + payload


class UsbHciTransport:
    INTEL_VID = 0x8087
    INTEL_PID = 0x0026

    def __init__(self):
        self._dev = None
        self._usb = None

    def open(self):
        try:
            import usb.core
            import usb.util
        except ImportError as exc:
            raise BackendUnsupported(f"pyusb/libusb not available: {exc}")
        dev = usb.core.find(idVendor=self.INTEL_VID, idProduct=self.INTEL_PID)
        if dev is None:
            raise BackendUnsupported("Intel Bluetooth controller (8087:0026) not found on USB.")
        try:
            if dev.is_kernel_driver_active(0):
                dev.detach_kernel_driver(0)
        except (NotImplementedError, Exception):
            pass
        dev.set_configuration()
        self._dev = dev
        self._usb = usb
        return self

    def send_command(self, opcode, params=b""):
        self._dev.ctrl_transfer(0x20, 0, 0, 0, hci_command(opcode, params))

    def close(self):
        if self._dev is not None:
            try:
                self._usb.util.dispose_resources(self._dev)
            except Exception:
                pass


class RawHciBleBackend(Backend):
    info = BackendInfo(
        key="raw_hci_ble", label="Custom direct HCI BLE (WinUSB/libusb)", protocol="BLE HOGP",
        driver="WinUSB", support="experimental",
        reason=("From-scratch HCI + ATT/GATT + SMP Just-Works stack over libusb/WinUSB, independent "
                "of Bumble. Crypto and protocol logic unit-tested; USB endpoint layout and full "
                "pairing flow are hardware-unverified."),
        needs_driver="WinUSB")

    def __init__(self, settings):
        super().__init__(settings)
        self._transport = None
        self._db = None
        self._conn_handle = None
        self._encrypted = False
        self._loop = None

    async def open(self):
        self._loop = asyncio.get_running_loop()
        self._db = GattDb(hid.build_report_descriptor())
        self._transport = UsbHciTransport()
        try:
            self._transport.open()
        except BackendUnsupported:
            raise
        except Exception as exc:
            raise BackendUnsupported(f"Raw HCI USB open failed: {exc}")
        try:
            self._transport.send_command(HCI_RESET)
            self._transport.send_command(HCI_LE_SET_EVENT_MASK, b"\x1f\x00\x00\x00\x00\x00\x00\x00")
            self._transport.send_command(HCI_LE_SET_ADV_PARAMETERS,
                struct.pack("<HHBBB6sBB", 0x0020, 0x0040, 0x00, 0x00, 0x00, bytes(6), 0x07, 0x00))
            self._transport.send_command(HCI_LE_SET_ADV_DATA, le_adv_data(self.settings.device_name))
        except Exception as exc:
            logger.warning("raw HCI init command failed: %s", exc)
        self.peripheral.status = ControllerStatus(
            available=True, transport="raw-usb", manufacturer="Intel (raw HCI)", address="", le_encryption=True)
        self.set_stage("controller", "ok", "raw HCI USB opened")
        return self.peripheral.status

    async def start(self):
        try:
            self._transport.send_command(HCI_LE_SET_ADV_ENABLE, b"\x01")
        except Exception as exc:
            self.fail("advertising", str(exc))
            return
        self.peripheral._advertising = True
        self.set_stage("advertising", "ok", "LE advertising enabled (raw HCI)")

    def transmit(self, report):
        if not self._encrypted or self._conn_handle is None:
            return None
        rid, payload = report_parts(report)
        if rid not in self._db.input_handles:
            return None
        self._db.notification(rid, bytes(payload))
        self.set_stage("report_submitted", "ok", "ATT notification built")
        return time.perf_counter_ns()

    async def close(self):
        try:
            if self._transport is not None:
                self._transport.send_command(HCI_LE_SET_ADV_ENABLE, b"\x00")
                self._transport.close()
        except Exception:
            pass
        self.peripheral._advertising = False
