
"""iPadOS acceptance: mouse-only probe, protocol trace, identity persistence."""
from __future__ import annotations
import asyncio
import json
import sys
from pathlib import Path
import pytest
from bumble import att, core, device, gatt, hci, keys, pairing
from bumble.controller import Controller
from bumble.host import Host
from bumble.link import LocalLink
from bumble.transport.common import AsyncPipeSink, Transport
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from nthbridge.bt import hid_descriptors as hid
from nthbridge.bt import peripheral as pmod
from nthbridge.bt.hogp import HidService
from nthbridge.bt.trace import ProtocolTrace
from nthbridge.backends.bumble_ble import BumbleBleBackend, BumbleBleMouseBackend
from nthbridge.config import Settings


class VirtualTransport(Transport):
    def __init__(self, public_address="11:22:33:44:55:66", link=None):
        c = Controller("virtual", link=link or LocalLink(), public_address=public_address)
        self.controller = c
        super().__init__(c, AsyncPipeSink(c))
    async def close(self):
        self.controller.link.remove_controller(self.controller)


@pytest.fixture
async def central(monkeypatch, tmp_path):
    link = LocalLink()
    controller = Controller("central", link=link, public_address="F0:F0:F0:F0:F0:F0")
    peer = device.Device(
        address=hci.Address("F0:F0:F0:F0:F0:F0"),
        host=Host(controller, AsyncPipeSink(controller)),
        config=device.DeviceConfiguration(identity_address_type=pairing.PairingConfig.AddressType.RANDOM),
    )
    await peer.power_on()
    peer.keystore = keys.MemoryKeyStore()

    async def open_virtual(name):
        return VirtualTransport(link=link)

    monkeypatch.setattr(pmod, "open_transport", open_virtual)
    monkeypatch.setattr("nthbridge.paths.keystore_path", lambda: tmp_path / "bonds.json")
    return peer


class FakeConn:
    is_encrypted = True
    handle = 0x40
    class parameters:
        connection_interval = 15.0
        peripheral_latency = 0
    def __init__(self):
        self.pdus = []
    def send_l2cap_pdu(self, cid, pdu):
        self.pdus.append(bytes(pdu))


def test_mouse_only_descriptor_single_report():
    d = hid.build_mouse_only_descriptor()
    layouts = hid.parse_report_descriptor(d)
    assert (1, "input") in layouts
    assert layouts[(1, "input")].size_bytes == 7
    assert (2, "input") not in layouts


def test_mouse_only_service():
    s = HidService(mouse_only=True)
    assert list(s.input_reports) == [1]
    assert s.input_handle is not None


async def test_mouse_only_backend_probe(central):
    b = BumbleBleMouseBackend(Settings(static_address="C0:11:22:33:44:55"))
    b.on_connection = lambda connection: b.link.attach(connection)
    await b.open()
    await b.start()
    try:
        connection = await central.connect(b.peripheral.device.random_address, timeout=1)
        await connection.pair()
        client = connection.gatt_client
        services = {service.uuid: service for service in await client.discover_services()}
        assert core.UUID(0x180F) in services
        assert core.UUID(0x180A) in services
        hid_service = services[gatt.GATT_HUMAN_INTERFACE_DEVICE_SERVICE]
        reports = await client.discover_characteristics([gatt.GATT_REPORT_CHARACTERISTIC], hid_service)
        assert len(reports) == 1
        received = asyncio.Queue()
        await client.subscribe(reports[0], received.put_nowait)

        ok, _message = await b.test_mouse_move()
        assert ok
        assert await asyncio.wait_for(received.get(), 1) == b"\x00\x1e\x00\x00\x00\x00\x00"
    finally:
        await b.close()


async def test_gap_name_write_is_discoverable_and_readable(central):
    peripheral = pmod.HciPeripheral(pmod.PeripheralSettings())
    await peripheral.open()
    await peripheral.start_advertising()
    try:
        connection = await central.connect(peripheral.device.random_address, timeout=1)
        client = connection.gatt_client
        gap, = await client.discover_services([gatt.GATT_GENERIC_ACCESS_SERVICE])
        name, = await client.discover_characteristics([gatt.GATT_DEVICE_NAME_CHARACTERISTIC], gap)
        assert name.properties & gatt.Characteristic.Properties.WRITE
        assert await client.read_value(name) == b"NthBridge"
        with pytest.raises(att.ATT_Error) as caught:
            await client.write_value(name, b"\xff", with_response=True)
        assert caught.value.error_code == att.ErrorCode.VALUE_NOT_ALLOWED
        await client.write_value(name, b"Renamed", with_response=True)
        assert await client.read_value(name) == b"Renamed"
        assert peripheral.device.name == "Renamed"
    finally:
        await peripheral.close()


async def test_dle_requested_before_link_parameter_tuning(central, monkeypatch):
    peripheral = pmod.HciPeripheral(pmod.PeripheralSettings(request_2m_phy=False))
    await peripheral.open()
    await peripheral.start_advertising()
    calls = []
    requested = asyncio.Event()

    async def request_length(connection, octets, duration):
        calls.append(("dle", octets, duration))
        requested.set()

    async def update_parameters(connection, **parameters):
        calls.append(("parameters", parameters))

    monkeypatch.setattr(peripheral.device, "set_data_length", request_length)
    monkeypatch.setattr(peripheral.device, "update_connection_parameters", update_parameters)
    peripheral.status.connection_parameters_request = False
    peripheral.status.data_length_extension = True
    try:
        connection = await central.connect(peripheral.device.random_address, timeout=1)
        await asyncio.wait_for(requested.wait(), 0.5)
        assert await connection.gatt_client.request_mtu(64) == 64
        assert calls == [("dle", 251, 0x0848)]
        async with asyncio.timeout(2):
            while len(calls) < 2:
                await asyncio.sleep(0.01)
        assert calls[1] == ("parameters", {
            "connection_interval_min": 11.25,
            "connection_interval_max": 11.25,
            "max_latency": 0,
            "supervision_timeout": 6000.0,
            "use_l2cap": True,
        })
    finally:
        await peripheral.close()


async def test_database_hash_and_bonded_service_changed(central, tmp_path, monkeypatch):
    settings = pmod.PeripheralSettings(
        address="C0:11:22:33:44:55",
        keystore=str(tmp_path / "bonds.json"),
    )
    cache_path = tmp_path / "bonds.gatt.json"
    peripheral = pmod.HciPeripheral(settings)
    await peripheral.open()
    await peripheral.start_advertising()
    try:
        first = await central.connect(peripheral.device.random_address, timeout=1)
        client = first.gatt_client
        gap, = await client.discover_services([gatt.GATT_GENERIC_ATTRIBUTE_SERVICE])
        changed, = await client.discover_characteristics([gatt.GATT_SERVICE_CHANGED_CHARACTERISTIC], gap)
        old_hash, = await client.read_characteristics_by_uuid(gatt.GATT_DATABASE_HASH_CHARACTERISTIC, gap)
        assert len(old_hash) == 16
        await first.pair()
        await client.subscribe(changed)
        async with asyncio.timeout(1):
            while not json.loads(cache_path.read_text())["subscribed_peers"]:
                await asyncio.sleep(0.01)
        before = json.loads(cache_path.read_text())
        assert before["hash_key"] == "00" * 16
    finally:
        await peripheral.close()

    settings.mouse_only = True
    peripheral = pmod.HciPeripheral(settings)
    await peripheral.open()
    await peripheral.start_advertising()
    try:
        second = await central.connect(peripheral.device.random_address, timeout=1)
        assert await peripheral.device.keystore.get(str(peripheral.connection.peer_address))
        client = second.gatt_client
        received = asyncio.Queue()
        original = client.on_att_handle_value_indication

        def receive_indication(indication):
            received.put_nowait(indication)
            original(indication)

        monkeypatch.setattr(client, "on_att_handle_value_indication", receive_indication)
        await second.encrypt()
        indication = await asyncio.wait_for(received.get(), 1)
        assert indication.attribute_handle == changed.handle
        assert indication.attribute_value == b"\x01\x00\xff\xff"
        new_hash, = await client.read_characteristics_by_uuid(gatt.GATT_DATABASE_HASH_CHARACTERISTIC, None)
        assert len(new_hash) == 16 and old_hash != new_hash
        updated = json.loads(cache_path.read_text())
        assert updated["fingerprint"] != before["fingerprint"]
        assert set(updated["subscribed_peers"].values()) == {updated["fingerprint"]}
    finally:
        await peripheral.close()


async def test_trace_records_subscription_and_notify(monkeypatch, tmp_path):
    async def open_virtual(name):
        return VirtualTransport()
    monkeypatch.setattr(pmod, "open_transport", open_virtual)
    monkeypatch.setattr("nthbridge.paths.keystore_path", lambda: tmp_path / "bonds.json")
    s = Settings()
    s.static_address = "C0:11:22:33:44:55"
    b = BumbleBleBackend(s)
    await b.open()
    await b.start()
    try:
        assert isinstance(b.trace, ProtocolTrace)
        fc = FakeConn()
        b.trace._on_connection(fc)
        b.link.attach(fc)
        b.link.subscribed = True
        b.transmit((hid.REPORT_ID_MOUSE, hid.mouse_report(0, 30, 0, 0)))
        summary = b.trace_summary()
        assert summary["notifications"] >= 1
        assert summary["recent"][-1]["detail"].endswith("length=7")
        assert fc.pdus
    finally:
        await b.close()


def test_persistent_irk_stable():
    from nthbridge.bt.peripheral import HciPeripheral, PeripheralSettings
    ps = PeripheralSettings()
    p = HciPeripheral(ps)
    a = p._persistent_irk()
    b = p._persistent_irk()
    assert a == b
    assert len(a) == 16
    assert ps.irk == a.hex()
