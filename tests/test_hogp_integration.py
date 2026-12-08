"""End-to-end HID-over-GATT tests on Bumble's virtual controller link.

These exercise the real GATT server, the real ATT layer and the same
notification path used in production, without any Bluetooth hardware.
"""

from __future__ import annotations

import asyncio

import pytest
from bumble import att, gatt
from bumble.testing.test_utils import TwoDevices

from nthbridge.bt import hid_descriptors as hid
from nthbridge.bt.hogp import HidService, send_notification


async def _make_pair():
    devices = TwoDevices()
    service = HidService()
    devices[1].add_service(service)
    await devices.setup_connection()
    service.bind()
    return devices, service


def _central(devices: TwoDevices):
    return next(iter(devices[0].connections.values()))


def _peripheral(devices: TwoDevices):
    return next(iter(devices[1].connections.values()))


async def test_service_discovery_and_report_map():
    devices, service = await _make_pair()
    client = _central(devices)

    services = await client.gatt_client.discover_services(
        [gatt.GATT_HUMAN_INTERFACE_DEVICE_SERVICE]
    )
    assert services, "HID service not discovered"
    assert services[0].uuid == gatt.GATT_HUMAN_INTERFACE_DEVICE_SERVICE

    characteristics = await client.gatt_client.discover_characteristics([], services[0])
    uuids = [c.uuid for c in characteristics]
    assert gatt.GATT_HID_INFORMATION_CHARACTERISTIC in uuids
    assert gatt.GATT_REPORT_MAP_CHARACTERISTIC in uuids
    assert gatt.GATT_PROTOCOL_MODE_CHARACTERISTIC in uuids
    assert uuids.count(gatt.GATT_REPORT_CHARACTERISTIC) == 4

    report_map_char = next(c for c in characteristics if c.uuid == gatt.GATT_REPORT_MAP_CHARACTERISTIC)
    report_refs = []
    for characteristic in characteristics:
        if characteristic.uuid == gatt.GATT_REPORT_CHARACTERISTIC:
            descriptors = await client.gatt_client.discover_descriptors(characteristic)
            report_refs.extend(d for d in descriptors if d.type == gatt.GATT_REPORT_REFERENCE_DESCRIPTOR)
    assert len(report_refs) == 4
    for descriptor in (report_map_char, *report_refs):
        with pytest.raises(att.ATT_Error) as caught:
            await client.gatt_client.read_value(descriptor)
        assert caught.value.error_code == att.ErrorCode.INSUFFICIENT_ENCRYPTION

    await client.pair()
    await asyncio.sleep(0.05)
    report_map = await client.gatt_client.read_value(report_map_char)
    assert report_map == hid.build_report_descriptor()
    assert {await client.gatt_client.read_value(ref) for ref in report_refs} == {
        bytes([hid.REPORT_ID_KEYBOARD, 1]), bytes([hid.REPORT_ID_KEYBOARD, 2]),
        bytes([hid.REPORT_ID_MOUSE, 1]), bytes([hid.REPORT_ID_CONSUMER, 1]),
    }


async def test_notification_delivers_keyboard_report():
    devices, service = await _make_pair()
    client = _central(devices)
    await client.pair()
    await asyncio.sleep(0.05)

    services = await client.gatt_client.discover_services(
        [gatt.GATT_HUMAN_INTERFACE_DEVICE_SERVICE]
    )
    characteristics = await client.gatt_client.discover_characteristics([], services[0])
    report_chars = [
        c for c in characteristics if c.uuid == gatt.GATT_REPORT_CHARACTERISTIC
    ]

    received: asyncio.Queue[bytes] = asyncio.Queue()

    # Subscribe to the keyboard input report (Report Reference 01 01).
    keyboard_char = None
    for characteristic in report_chars:
        descriptors = await client.gatt_client.discover_descriptors(characteristic)
        for descriptor in descriptors:
            if descriptor.type == gatt.GATT_REPORT_REFERENCE_DESCRIPTOR:
                value = await client.gatt_client.read_value(descriptor)
                if value[:2] == bytes([hid.REPORT_ID_KEYBOARD, 0x01]):
                    keyboard_char = characteristic

    assert keyboard_char is not None
    await client.gatt_client.subscribe(
        keyboard_char, lambda value: received.put_nowait(value)
    )

    payload = hid.keyboard_report(hid.MOD_LEFT_SHIFT, [0x04])
    pdu = service.notification_pdu(hid.REPORT_ID_KEYBOARD, payload)
    assert pdu is not None
    send_notification(_peripheral(devices), pdu)

    value = await asyncio.wait_for(received.get(), timeout=1.0)
    assert value == payload


async def test_notification_without_subscription_is_not_delivered():
    devices, service = await _make_pair()
    client = _central(devices)
    await client.pair()
    await asyncio.sleep(0.05)

    received: asyncio.Queue[bytes] = asyncio.Queue()
    # Subscribe only to the keyboard report, then send a mouse report: the
    # peer's ATT layer must discard it because its CCCD is not enabled.
    services = await client.gatt_client.discover_services(
        [gatt.GATT_HUMAN_INTERFACE_DEVICE_SERVICE]
    )
    characteristics = await client.gatt_client.discover_characteristics([], services[0])
    for characteristic in characteristics:
        if characteristic.uuid != gatt.GATT_REPORT_CHARACTERISTIC:
            continue
        descriptors = await client.gatt_client.discover_descriptors(characteristic)
        for descriptor in descriptors:
            if descriptor.type == gatt.GATT_REPORT_REFERENCE_DESCRIPTOR:
                value = await client.gatt_client.read_value(descriptor)
                if value[:2] == bytes([hid.REPORT_ID_KEYBOARD, 0x01]):
                    await client.gatt_client.subscribe(
                        characteristic, lambda v: received.put_nowait(v)
                    )

    payload = hid.mouse_report(hid.MOUSE_BUTTON_LEFT, 10, -10)
    pdu = service.notification_pdu(hid.REPORT_ID_MOUSE, payload)
    assert pdu is not None
    send_notification(_peripheral(devices), pdu)

    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(received.get(), timeout=0.3)
