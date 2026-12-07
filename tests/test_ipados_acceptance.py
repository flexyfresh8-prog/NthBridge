
"""iPadOS acceptance: mouse-only probe, protocol trace, identity persistence."""
from __future__ import annotations
import asyncio
import sys
from pathlib import Path
import pytest
from bumble.controller import Controller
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
    def __init__(self, public_address="11:22:33:44:55:66"):
        c = Controller("virtual", link=LocalLink(), public_address=public_address)
        super().__init__(c, AsyncPipeSink(c))
    async def close(self):
        return None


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


async def test_mouse_only_backend_probe(monkeypatch, tmp_path):
    async def open_virtual(name):
        return VirtualTransport()
    monkeypatch.setattr(pmod, "open_transport", open_virtual)
    s = Settings()
    s.static_address = "C0:11:22:33:44:55"
    b = BumbleBleMouseBackend(s)
    await b.open()
    await b.start()
    try:
        assert b.mouse_only is True
        fc = FakeConn()
        b.link.attach(fc)
        b.link.subscribed = True
        ok, msg = await b.test_mouse_move()
        assert ok is True
        assert fc.pdus, "probe notification was not submitted"
    finally:
        await b.close()


async def test_trace_records_subscription_and_notify(monkeypatch, tmp_path):
    async def open_virtual(name):
        return VirtualTransport()
    monkeypatch.setattr(pmod, "open_transport", open_virtual)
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
