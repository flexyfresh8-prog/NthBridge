
"""HOGP profile completeness and subscription-state mirroring."""
from __future__ import annotations
import sys
from pathlib import Path
import pytest
import nthbridge
from bumble import core, gatt
from bumble.controller import Controller
from bumble.link import LocalLink
from bumble.transport.common import AsyncPipeSink, Transport
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from nthbridge.bt import peripheral as peripheral_module
from nthbridge.bt.peripheral import HciPeripheral, PeripheralSettings
from nthbridge.bt.hogp import HidService
from nthbridge.bt.link import HidLink

class VirtualTransport(Transport):
    def __init__(self, public_address="11:22:33:44:55:66"):
        self.controller = Controller("virtual", link=LocalLink(), public_address=public_address)
        super().__init__(self.controller, AsyncPipeSink(self.controller))
    async def close(self):
        return None

@pytest.mark.parametrize("mouse_only, product_id", [(False, 1), (True, 2)])
async def test_hogp_companion_services_present(monkeypatch, tmp_path, mouse_only, product_id):
    async def open_virtual(name):
        return VirtualTransport()
    monkeypatch.setattr(peripheral_module, "open_transport", open_virtual)
    monkeypatch.setattr(nthbridge, "__version__", "3.7.42")
    peripheral = HciPeripheral(PeripheralSettings(
        keystore=str(tmp_path / "bonds.json"), address="C0:11:22:33:44:55",
        mouse_only=mouse_only,
    ))
    await peripheral.open()
    try:
        services = peripheral.device.gatt_server.services
        uuids = [s.uuid for s in services]
        assert core.UUID(0x180F) in uuids
        assert core.UUID(0x180A) in uuids
        assert gatt.GATT_HUMAN_INTERFACE_DEVICE_SERVICE in uuids
        dis = next(s for s in services if s.uuid == core.UUID(0x180A))
        dis_uuids = [c.uuid for c in dis.characteristics]
        assert core.UUID(0x2A50) in dis_uuids
        assert core.UUID(0x2A29) in dis_uuids
        pnp_id = next(c.value for c in dis.characteristics if c.uuid == core.UUID(0x2A50))
        assert pnp_id == bytes([2, 0x09, 0x12, product_id, 0, 7, 3])
        bas = next(s for s in services if s.uuid == core.UUID(0x180F))
        assert core.UUID(0x2A19) in [c.uuid for c in bas.characteristics]
    finally:
        await peripheral.close()

def test_subscription_change_callback():
    service = HidService()
    link = HidLink(service)
    seen = []
    link.on_subscription_changed = seen.append
    link._on_subscription(1, True)
    assert link.subscribed is True and seen == [True]
    link._on_subscription(2, True)
    assert seen == [True]
    link._on_subscription(1, False)
    assert link.subscribed is True
    link._on_subscription(2, False)
    assert link.subscribed is False and seen == [True, False]

def test_detach_notifies_and_clears():
    service = HidService()
    link = HidLink(service)
    seen = []
    link.on_subscription_changed = seen.append
    link._on_subscription(1, True)
    link.detach()
    assert link.subscribed is False and seen[-1] is False
    assert link._subscription_handlers == {}
