
"""Independent tests for every Bluetooth backend and protocol implementation."""
from __future__ import annotations

import asyncio
import struct
import sys
from pathlib import Path

import pytest
import nthbridge
from bumble import core, crypto as bcrypto
from bumble.controller import Controller
from bumble.link import LocalLink
from bumble.transport.common import AsyncPipeSink, Transport

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nthbridge.backends import all_backend_infos, create_backend, backend_info
from nthbridge.backends.base import BackendUnsupported
from nthbridge.backends import raw_hci_ble as raw
from nthbridge.backends import bumble_classic as classic
from nthbridge.backends import winrt_ble as winrt
from nthbridge.backends.driver_detect import _classify, detect_driver
from nthbridge.bt import hid_descriptors as hid
from nthbridge.config import Settings


class VirtualTransport(Transport):
    def __init__(self, public_address="11:22:33:44:55:66"):
        self.controller = Controller("virtual", link=LocalLink(), public_address=public_address)
        super().__init__(self.controller, AsyncPipeSink(self.controller))

    async def close(self):
        return None


def test_registry_lists_all_methods():
    keys = {i.key for i in all_backend_infos()}
    assert {"bumble_ble", "winrt_ble", "bumble_classic", "raw_hci_ble",
            "win_classic_native", "raw_hci_classic"} <= keys
    assert backend_info("win_classic_native").support == "unsupported"
    assert backend_info("bumble_ble").support == "supported"


def test_create_backend_default_and_unknown():
    assert create_backend("bumble_ble", Settings()).info.key == "bumble_ble"
    assert create_backend("nonexistent", Settings()).info.key == "bumble_ble"


@pytest.mark.parametrize("low_interval", [False, True])
async def test_bumble_ble_backend_open_and_tests(monkeypatch, tmp_path, low_interval):
    from nthbridge.bt import peripheral as pmod
    from nthbridge.backends.bumble_ble import BumbleBleBackend

    async def open_virtual(name):
        return VirtualTransport()

    monkeypatch.setattr(pmod, "open_transport", open_virtual)
    monkeypatch.setattr("nthbridge.paths.keystore_path", lambda: tmp_path / "bonds.json")
    s = Settings(request_low_interval=low_interval)
    s.static_address = "C0:11:22:33:44:55"
    backend = BumbleBleBackend(s)
    await backend.open()
    await backend.start()
    try:
        assert backend.peripheral.status.available
        expected_ladder = ((15.0, 15.0), (30.0, 30.0))
        if low_interval:
            expected_ladder = ((11.25, 11.25), *expected_ladder)
        assert backend.peripheral.settings.interval_ladder == expected_ladder
        assert backend.stages["controller"].state == "ok"
        assert backend.stages["advertising"].state == "ok"
        ok, msg = await backend.test_keyboard()
        assert ok is False  # no link yet

        class FakeConn:
            is_encrypted = True
            handle = 0x40
            class parameters:
                connection_interval = 15.0
                peripheral_latency = 0
            def send_l2cap_pdu(self, cid, pdu):
                self.last = pdu
        fc = FakeConn()
        backend.link.attach(fc)
        backend.link.subscribed = True
        ts = backend.transmit((hid.REPORT_ID_KEYBOARD, hid.keyboard_report(0, [0x04])))
        assert ts is not None
        assert hasattr(fc, "last")
    finally:
        await backend.close()


def test_winrt_mouse_conversion():
    canonical = hid.mouse_report(0x01, -5, 10, -1)
    out = winrt.canonical_mouse_to_winrt(canonical)
    assert out == canonical
    assert len(out) == 7
    assert int.from_bytes(out[1:3], "little", signed=True) == -5
    assert int.from_bytes(out[3:5], "little", signed=True) == 10


def test_winrt_report_map_has_both_reports():
    assert bytes([0x85, 0x01]) in winrt.WINRT_REPORT_MAP
    assert bytes([0x85, 0x02]) in winrt.WINRT_REPORT_MAP
    assert len(winrt.WINRT_REPORT_MAP) > 80


def test_winrt_unsupported_on_non_windows():
    if sys.platform == "win32":
        pytest.skip("Windows-only check")
    backend = winrt.WinRtBleBackend(Settings())
    with pytest.raises(BackendUnsupported):
        asyncio.run(backend.open())


def test_classic_sdp_record():
    rec = classic.build_hid_sdp_record(hid.build_report_descriptor(), "NthBridge")
    by_id = {a.id: a for a in rec}
    assert 0x0001 in by_id and 0x0004 in by_id and 0x0206 in by_id
    assert by_id[0x0001].value.value[0].value == core.UUID.from_16_bits(0x1124)
    desc_seq = by_id[0x0206].value.value[0].value
    assert desc_seq[0].value == 0x22
    assert bytes(desc_seq[1].value) == hid.build_report_descriptor()
    assert by_id[0x020F].value.value == 720
    assert by_id[0x0210].value.value == 72


async def test_classic_controller_and_device_id(monkeypatch, tmp_path):
    controller_settings = []
    write_class = Controller.on_hci_write_class_of_device_command

    def record_class(controller, command):
        controller_settings.append(command.class_of_device)
        return write_class(controller, command)

    async def open_virtual(name):
        return VirtualTransport()

    monkeypatch.setattr(Controller, "on_hci_write_class_of_device_command", record_class)
    monkeypatch.setattr(classic, "open_transport", open_virtual)
    monkeypatch.setattr("nthbridge.paths.keystore_path", lambda: tmp_path / "bonds.json")
    monkeypatch.setattr(nthbridge, "__version__", "3.7.42")
    backend = classic.BumbleClassicBackend(Settings())
    await backend.open()
    try:
        assert controller_settings == [0x002580]
        assert backend._device.classic_ssp_enabled
        records = backend._device.sdp_server.service_records
        did = {attribute.id: attribute.value.value for attribute in records[0x00010002]}
        assert did[0] == 0x00010002
        assert did[1][0].value == core.UUID(0x1200)
        assert [element.value for element in did[4][0].value] == [core.UUID(0x0100), 1]
        assert did[4][1].value[0].value == core.BT_SDP_PROTOCOL_ID
        assert [element.value for element in did[9][0].value] == [core.UUID(0x1200), 0x0103]
        assert [did[i] for i in range(0x0200, 0x0206)] == [0x0103, 0x1209, 1, 0x0307, True, 2]
        server_record = {attribute.id: attribute.value.value for attribute in records[0]}
        assert server_record[1][0].value == core.UUID(0x1000)
        changed = classic.build_sdp_records(hid.build_report_descriptor(), "Changed")
        assert server_record[0x0201] != changed[0][-1].value.value
    finally:
        await backend.close()


def test_classic_hidp_framing():
    frame = bytes([classic.HIDP_DATA_INPUT, hid.REPORT_ID_KEYBOARD]) + hid.keyboard_report(0, [0x04])
    assert frame[0] == 0xA1 and frame[1] == 1 and len(frame) == 10


def test_raw_c1_matches_reference():
    tk = bytes(16)
    rand = bytes(range(16))
    preq = bytes([0x01, 0x03, 0x00, 0x00, 0x10, 0x00, 0x00])
    pres = bytes([0x02, 0x03, 0x00, 0x00, 0x10, 0x00, 0x00])
    ia = bytes([0x01, 0x02, 0x03, 0x04, 0x05, 0x06])
    ra = bytes([0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F])
    assert raw.c1(tk, rand, pres, preq, 0, 0, ia, ra) == bcrypto.c1(tk, rand, preq, pres, 0, 0, ia, ra)


def test_raw_s1_matches_reference():
    tk = bytes(range(16))
    srand = bytes(range(16, 32))
    mrand = bytes(range(32, 48))
    assert raw.s1(tk, srand, mrand) == bcrypto.s1(tk, srand, mrand)


def test_raw_ah_matches_reference():
    irk = bytes(range(16))
    prand = bytes([0xAA, 0xBB, 0xCC])
    assert raw.ah(irk, prand) == bcrypto.ah(irk, prand)


def test_raw_gatt_db_notification():
    db = raw.GattDb(hid.build_report_descriptor())
    pdu = db.notification(hid.REPORT_ID_KEYBOARD, hid.keyboard_report(0, [0x04]))
    assert pdu[0] == raw.ATT_HANDLE_VALUE_NTF
    handle = struct.unpack("<H", pdu[1:3])[0]
    assert handle == db.input_handles[hid.REPORT_ID_KEYBOARD]
    assert pdu[3:] == hid.keyboard_report(0, [0x04])


def test_raw_adv_data_and_command():
    adv = raw.le_adv_data("NthBridge")
    assert len(adv) == 31
    assert struct.pack("<H", 0x1812) in adv
    assert raw.hci_command(raw.HCI_RESET) == struct.pack("<HB", 0x0C03, 0)


def test_driver_classify():
    assert _classify("WinUSB").raw_hci is True
    assert "bumble_ble" in _classify("WinUSB").compatible
    assert _classify("BTHUSB").windows_stack is True
    assert "winrt_ble" in _classify("BTHUSB").compatible


def test_driver_detect_non_windows():
    if sys.platform == "win32":
        pytest.skip("non-Windows check")
    assert detect_driver().present is False


async def test_engine_test_helpers_and_switch(monkeypatch, tmp_path):
    from nthbridge.bt import peripheral as pmod
    from nthbridge.engine import BridgeEngine

    async def open_virtual(name):
        return VirtualTransport()

    monkeypatch.setattr(pmod, "open_transport", open_virtual)
    s = Settings()
    s.static_address = "C0:11:22:33:44:55"
    engine = BridgeEngine(s, lambda snap: None)
    engine._loop = asyncio.get_running_loop()
    await engine._open_backend()
    try:
        assert engine.backend.info.key == "bumble_ble"
        ok, _ = await engine.test_keyboard()
        assert ok is False
        ok, msg = await engine.switch_backend("bumble_ble")
        assert ok is True
    finally:
        await engine.backend.close()
