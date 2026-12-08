"""Guardrails for the Bumble API surface NthBridge depends on.

The HCI probe once called ``Device.create()``, an attribute that does not exist
in Bumble 0.0.236, and the resulting ``AttributeError`` was reported as a
Bluetooth driver problem. These tests pin down three things:

* the attributes this code calls really exist in the installed Bumble;
* the probe initialises a controller over a transport and reports its facts;
* an API mismatch is reported as an API mismatch, never as a driver fault.

The controller here is Bumble's in-process virtual controller, so the test needs
no radio and no WinUSB binding.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from bumble import core
from bumble import device as bumble_device
from bumble.controller import Controller
from bumble.link import LocalLink
from bumble.transport.common import AsyncPipeSink, Transport

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tools.hci_probe as hci_probe  # noqa: E402

from nthbridge.bt import peripheral as peripheral_module  # noqa: E402
from nthbridge.bt.peripheral import (  # noqa: E402
    BumbleApiError,
    HciPeripheral,
    PeripheralSettings,
)


class VirtualTransport(Transport):
    """Same surface as a real transport, backed by a virtual controller."""

    def __init__(self, public_address: str = "11:22:33:44:55:66") -> None:
        self.controller = Controller(
            "virtual", link=LocalLink(), public_address=public_address
        )
        super().__init__(self.controller, AsyncPipeSink(self.controller))

    async def close(self) -> None:
        return None


def test_device_api_used_by_this_code_exists() -> None:
    """The exact calls in peripheral.py and hci_probe.py must exist."""
    for name in (
        "with_hci",
        "from_config_with_hci",
        "from_config_file_with_hci",
        "power_on",
        "power_off",
        "start_advertising",
        "stop_advertising",
        "set_connection_phy",
        "set_data_length",
        "update_connection_parameters",
        "get_connection_phy",
        "get_connection_rssi",
        "indicate_subscriber",
        "is_advertising",
    ):
        assert hasattr(bumble_device.Device, name), f"Device.{name} is missing"


def test_device_create_does_not_exist() -> None:
    """Naming the phantom API explicitly documents why the probe was broken."""
    assert not hasattr(bumble_device.Device, "create")


async def test_probe_initialises_controller(monkeypatch: pytest.MonkeyPatch) -> None:
    from bumble import transport as bumble_transport

    async def open_virtual(name: str) -> VirtualTransport:
        return VirtualTransport()

    monkeypatch.setattr(bumble_transport, "open_transport", open_virtual)
    result = await hci_probe.probe("usb:8087:0026", timeout=5)

    assert result["reachable"] is True
    assert result["bd_addr"] == "11:22:33:44:55:66"
    assert isinstance(result["hci_version"], int)
    assert isinstance(result["le_features"], dict)


async def test_probe_api_mismatch_is_not_a_driver_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bumble import transport as bumble_transport

    async def open_virtual(name: str) -> VirtualTransport:
        return VirtualTransport()

    monkeypatch.setattr(bumble_transport, "open_transport", open_virtual)
    monkeypatch.delattr(bumble_device.Device, "with_hci")

    with pytest.raises(hci_probe.ProbeApiError) as caught:
        await hci_probe.probe("usb:8087:0026", timeout=5)

    message = str(caught.value)
    assert "not a Bluetooth driver" in message
    assert "Zadig" not in message


def test_probe_exit_code_distinguishes_api_from_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bumble import transport as bumble_transport

    async def open_virtual(name: str) -> VirtualTransport:
        return VirtualTransport()

    monkeypatch.setattr(bumble_transport, "open_transport", open_virtual)
    monkeypatch.delattr(bumble_device.Device, "with_hci")
    assert hci_probe.main(["--json"]) == 4

    async def open_failing(name: str) -> VirtualTransport:
        raise OSError("LIBUSB_ERROR_OTHER")

    monkeypatch.setattr(bumble_transport, "open_transport", open_failing)
    assert hci_probe.main(["--json"]) == 2


async def test_peripheral_opens_over_a_transport(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async def open_virtual(name: str) -> VirtualTransport:
        return VirtualTransport()

    monkeypatch.setattr(peripheral_module, "open_transport", open_virtual)
    peripheral = HciPeripheral(
        PeripheralSettings(
            keystore=str(tmp_path / "bonds.json"),
            address="C0:11:22:33:44:55",
        )
    )
    status = await peripheral.open()
    try:
        assert status.available is True
        assert status.error == ""
        assert status.address == "11:22:33:44:55:66"
        # Read back from the controller, not guessed: manufacturer comes from
        # company_identifier and the version is a SpecificationVersion.
        assert status.manufacturer
        assert status.hci_version.startswith("Bluetooth ")
        await peripheral.start_advertising()
        assert peripheral._advertising is True
    finally:
        await peripheral.close()
    assert peripheral.device is None


async def test_peripheral_api_mismatch_is_not_a_driver_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async def open_virtual(name: str) -> VirtualTransport:
        return VirtualTransport()

    monkeypatch.setattr(peripheral_module, "open_transport", open_virtual)
    monkeypatch.delattr(bumble_device.Device, "from_config_with_hci")

    peripheral = HciPeripheral(
        PeripheralSettings(keystore=str(tmp_path / "bonds.json"))
    )
    with pytest.raises(BumbleApiError) as caught:
        await peripheral.open()

    message = str(caught.value)
    assert "API mismatch" in message
    assert "WinUSB" not in message


async def test_virtual_controller_reports_bytes_for_advertising(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The advertising payload must be a core.AdvertisingData, not data_types."""
    async def open_virtual(name: str) -> VirtualTransport:
        return VirtualTransport()

    monkeypatch.setattr(peripheral_module, "open_transport", open_virtual)
    peripheral = HciPeripheral(PeripheralSettings(name="超長 Bluetooth mouse 🎮"))
    payload = peripheral._advertising_data()
    assert isinstance(payload, bytes)
    assert len(payload) <= 31
    assert payload[0] == 0x02 and payload[1] == 0x01
    assert b"\x03\x03\x12\x18" in payload
    assert b"\x02\x0a\x00" in payload
    data = core.AdvertisingData.from_bytes(payload)
    assert data.get(core.AdvertisingData.SHORTENED_LOCAL_NAME) == "超長 Bluetoot"


async def test_advertising_switches_interval_only_while_enabled(monkeypatch):
    async def open_virtual(name):
        return VirtualTransport()

    monkeypatch.setattr(peripheral_module, "open_transport", open_virtual)
    assert peripheral_module.FAST_ADVERTISING_SECONDS == 30.0
    monkeypatch.setattr(peripheral_module, "FAST_ADVERTISING_SECONDS", 0)
    peripheral = HciPeripheral(PeripheralSettings())
    await peripheral.open()
    try:
        await peripheral.start_advertising()
        assert peripheral.device.advertising_interval_min == 20
        assert peripheral.device.advertising_interval_max == 20
        await peripheral._slow_advertising_task
        assert peripheral.device.is_advertising
        assert peripheral.device.advertising_interval_min == 152.5
        assert peripheral.device.advertising_interval_max == 152.5
        await peripheral.stop_advertising()
        await peripheral._slow_advertising()
        assert not peripheral.device.is_advertising
    finally:
        await peripheral.close()


@pytest.mark.parametrize("address", ["C0:11:22:33:44:55"])
async def test_close_does_not_raise_without_connections(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, address: str
) -> None:
    async def open_virtual(name: str) -> VirtualTransport:
        return VirtualTransport()

    monkeypatch.setattr(peripheral_module, "open_transport", open_virtual)
    peripheral = HciPeripheral(
        PeripheralSettings(keystore=str(tmp_path / "bonds.json"), address=address)
    )
    await peripheral.open()
    await peripheral.close()
    await asyncio.sleep(0)
    assert peripheral.status.available is False
