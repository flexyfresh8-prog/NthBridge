from __future__ import annotations

import struct

import pytest
from bumble import hci
from bumble.drivers import intel

import nthbridge.bt.intel_ax201 as intel_ax201
from nthbridge.bt.intel_ax201 import (
    IntelAX201BulkEventDemux,
    IntelAX201Driver,
    IntelAX201Error,
    LegacyIntelVersion,
    _parse_intel_version_tlvs,
    install_ax201_bulk_event_demux,
    parse_sfi_payload,
)


def test_parses_ax201_legacy_bootloader_version_from_live_controller() -> None:
    version = LegacyIntelVersion.parse(bytes.fromhex("3713000604001e1200"))

    assert version.hardware_platform == 0x37
    assert version.hardware_variant == 0x13
    assert version.firmware_variant == 0x06
    assert version.firmware_base_name == "ibt-19-0-4"


def test_parses_ax201_operational_intel_tlvs() -> None:
    data = bytes.fromhex(
        "10040203002011040405300112041037130013"
        "0420371200150211111602020017028780180226001c0103"
    )

    values = _parse_intel_version_tlvs(data)

    assert values[0x12] == bytes.fromhex("10371300")
    assert values[0x17] == 0x8087
    assert values[0x18] == 0x0026
    assert values[0x1C] == 0x03


def test_parses_rsa_sfi_commands_and_boot_address() -> None:
    image = bytearray(644)
    struct.pack_into("<I", image, 8, 0x00010000)
    boot_params = struct.pack("<HBIB", intel.HCI_INTEL_WRITE_BOOT_PARAMS_COMMAND, 5, 0x24800, 0)
    payload_command = struct.pack("<HB", 0x0001, 1) + b"\x7f"
    image.extend(boot_params + payload_command)

    fragments, boot_address = parse_sfi_payload(bytes(image))

    assert fragments == [boot_params, payload_command]
    assert boot_address == 0x24800


def test_rejects_unaligned_sfi_command_payload() -> None:
    image = bytearray(644)
    struct.pack_into("<I", image, 8, 0x00010000)
    image.extend(struct.pack("<HB", intel.HCI_INTEL_WRITE_BOOT_PARAMS_COMMAND, 5))
    image.extend(b"\x00\x00\x00\x00\x00")
    image.extend(struct.pack("<HB", 0x0001, 2) + b"ab")

    with pytest.raises(IntelAX201Error, match="not 4-byte aligned"):
        parse_sfi_payload(bytes(image))


class _RecordingSplitter:
    def __init__(self) -> None:
        self.packets: list[bytes] = []

    def feed(self, data: bytes) -> None:
        self.packets.append(data)


class _FakeSource:
    def __init__(self) -> None:
        self.metadata = {"vendor_id": 0x8087, "product_id": 0x0026}
        self.original_splitter = _RecordingSplitter()
        self.splitters = {hci.HCI_ACL_DATA_PACKET: self.original_splitter}
        self.queued: list[tuple[int, bytes]] = []

    def queue_packet(self, packet_type: int, packet_data: bytes) -> None:
        self.queued.append((packet_type, packet_data))


def test_bulk_event_demux_is_dormant_and_preserves_acl_packet_framing() -> None:
    source = _FakeSource()
    demux = install_ax201_bulk_event_demux(source)

    assert isinstance(demux, IntelAX201BulkEventDemux)
    demux.feed(b"\x01\x02\x03")
    assert source.original_splitter.packets == [b"\x01\x02\x03"]

    demux.active = True
    event = bytes.fromhex("0e040109fc00")
    acl = bytes.fromhex("01000200aabb")
    demux.feed(event[:3])
    demux.feed(event[3:] + acl)

    assert source.queued == [
        (hci.HCI_EVENT_PACKET, event),
        (hci.HCI_ACL_DATA_PACKET, acl),
    ]


def test_bulk_event_demux_only_installs_for_ax201() -> None:
    source = _FakeSource()
    source.metadata["product_id"] = 0x0025

    assert install_ax201_bulk_event_demux(source) is None
    assert source.splitters[hci.HCI_ACL_DATA_PACKET] is source.original_splitter


@pytest.mark.asyncio
async def test_firmware_reset_waits_for_boot_event_without_command_complete(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    image = bytearray(644)
    struct.pack_into("<I", image, 8, 0x00010000)
    image.extend(
        struct.pack("<HBIB", intel.HCI_INTEL_WRITE_BOOT_PARAMS_COMMAND, 5, 0x24800, 0)
    )
    firmware_path = tmp_path / "ibt-19-0-4.sfi"
    firmware_path.write_bytes(image)
    monkeypatch.setattr(
        intel_ax201, "find_ax201_firmware", lambda _name: firmware_path
    )

    class FakeHost:
        def __init__(self) -> None:
            self.hci_metadata = {}
            self.on_packet = lambda _packet: None
            self.listeners: dict[str, list] = {}
            self.driver: IntelAX201Driver | None = None
            self.commands: list[hci.HCI_Command] = []

        def on(self, event_name: str, listener) -> None:
            self.listeners.setdefault(event_name, []).append(listener)

        def remove_listener(self, event_name: str, listener) -> None:
            self.listeners[event_name].remove(listener)

        def on_hci_event_packet(self, event: hci.HCI_Event) -> None:
            for listener in self.listeners.get("vendor_event", []):
                listener(event)

        def send_hci_packet(self, command: hci.HCI_Command) -> None:
            self.commands.append(command)
            if isinstance(command, intel.Hci_Intel_Secure_Send_Command):
                assert self.driver is not None
                # USB bulk-IN delivers HCI event packets without the HCI packet
                # type byte; UsbPacketSource adds it before calling the host.
                self.driver.on_packet(bytes.fromhex("040e040109fc00"))
                if command.data_type == 0x01:
                    self.on_hci_event_packet(
                        hci.HCI_Packet.from_bytes(bytes.fromhex("04ff020600"))
                    )
            elif isinstance(command, intel.HCI_Intel_Reset_Command):
                # Intel Reset emits the boot event instead of a normal Command
                # Complete, which is the behavior this regression protects.
                self.on_hci_event_packet(
                    hci.HCI_Packet.from_bytes(bytes.fromhex("04ff020200"))
                )

    host = FakeHost()
    driver = IntelAX201Driver(host)
    host.driver = driver
    original_packet_handler = host.on_packet

    await driver._load_firmware("ibt-19-0-4")

    assert isinstance(host.commands[-1], intel.HCI_Intel_Reset_Command)
    assert host.commands[-1].boot_address == 0x24800
    assert host.on_packet is original_packet_handler
    assert host.listeners.get("vendor_event") == []
