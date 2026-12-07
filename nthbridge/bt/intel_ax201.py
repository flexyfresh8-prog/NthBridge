"""Intel AX201 legacy bootloader support for Bumble's USB HCI host.

Bumble 0.0.236's built-in Intel driver handles newer TLV-based controllers,
but the AX201 (8087:0026) reports the older 9-byte version structure. On a
cold boot its ROM bootloader does not implement the standard HCI Reset command;
that is the state Bumble's Intel firmware flow must recognize and initialize.
"""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import logging
import os
import pathlib
import struct
from typing import Any

from bumble import drivers, hci
from bumble.drivers import intel

from nthbridge import paths

logger = logging.getLogger(__name__)

AX201_VENDOR_ID = 0x8087
AX201_PRODUCT_ID = 0x0026
AX201_HARDWARE_PLATFORM = 0x37
AX201_HARDWARE_VARIANT = 0x13
AX201_BOOTLOADER_VARIANT = 0x06
AX201_OPERATIONAL_VARIANT = 0x23
AX201_SFI_HEADER_SIZE = 644
AX201_COMMAND_TIMEOUT_SECONDS = 4.0
AX201_FIRMWARE_TIMEOUT_SECONDS = 30.0
AX201_RESET_TIMEOUT_SECONDS = 6.0
HCI_INTEL_READ_BOOT_PARAMS_COMMAND = hci.hci_vendor_command_op_code(0x000D)

hci.HCI_Command.register_commands(globals())


@dataclasses.dataclass
class HCI_Intel_Read_Boot_Params_ReturnParameters(hci.HCI_StatusReturnParameters):
    data: bytes = hci.field(metadata=hci.metadata("*"))


@hci.HCI_SyncCommand.sync_command(HCI_Intel_Read_Boot_Params_ReturnParameters)
@dataclasses.dataclass
class HCI_Intel_Read_Boot_Params_Command(
    hci.HCI_SyncCommand[HCI_Intel_Read_Boot_Params_ReturnParameters]
):
    pass


@dataclasses.dataclass(frozen=True)
class LegacyIntelVersion:
    hardware_platform: int
    hardware_variant: int
    hardware_revision: int
    firmware_variant: int
    firmware_revision: int
    firmware_build: int
    firmware_week: int
    firmware_year: int
    firmware_patch: int

    @classmethod
    def parse(cls, data: bytes) -> LegacyIntelVersion:
        if len(data) != 9:
            raise IntelAX201Error(
                f"AX201 legacy version response was {len(data)} bytes; expected 9"
            )
        return cls(*struct.unpack("<9B", data))

    @property
    def firmware_base_name(self) -> str:
        return (
            f"ibt-{self.hardware_variant}-{self.hardware_revision}-"
            f"{self.firmware_revision}"
        )


class IntelAX201Error(RuntimeError):
    """The AX201 legacy bootstrap failed and should be shown to the user."""


class IntelAX201BulkEventDemux:
    """Route AX201 firmware events that arrive on the USB bulk-IN endpoint."""

    _EVENT_CODES = {0x0E, 0x0F, 0xFF}

    def __init__(self, source: Any) -> None:
        self.source = source
        self.original_splitter = source.splitters[hci.HCI_ACL_DATA_PACKET]
        self.active = False
        self.buffer = bytearray()

    def feed(self, data: bytes) -> None:
        if not self.active:
            self.original_splitter.feed(data)
            return

        self.buffer.extend(data)
        while self.buffer:
            if self.buffer[0] in self._EVENT_CODES:
                if len(self.buffer) < 2:
                    return
                packet_type = hci.HCI_EVENT_PACKET
                packet_length = 2 + self.buffer[1]
            else:
                if len(self.buffer) < 4:
                    return
                packet_type = hci.HCI_ACL_DATA_PACKET
                packet_length = 4 + int.from_bytes(self.buffer[2:4], "little")

            if len(self.buffer) < packet_length:
                return

            packet = bytes(self.buffer[:packet_length])
            del self.buffer[:packet_length]
            self.source.queue_packet(packet_type, packet)


def install_ax201_bulk_event_demux(source: Any) -> IntelAX201BulkEventDemux | None:
    """Install a dormant bulk-IN demultiplexer only for USB ID 8087:0026."""
    metadata = getattr(source, "metadata", {})
    if (
        metadata.get("vendor_id") != AX201_VENDOR_ID
        or metadata.get("product_id") != AX201_PRODUCT_ID
        or not hasattr(source, "splitters")
        or hci.HCI_ACL_DATA_PACKET not in source.splitters
        or not hasattr(source, "queue_packet")
    ):
        return None

    demux = IntelAX201BulkEventDemux(source)
    source.splitters[hci.HCI_ACL_DATA_PACKET] = demux
    logger.debug("Installed dormant AX201 bulk-IN event demultiplexer")
    return demux


def firmware_search_dirs() -> list[pathlib.Path]:
    """Return user-writable firmware locations, honoring Bumble's override."""
    if firmware_dir := os.environ.get(intel.INTEL_FIRMWARE_DIR_ENV):
        return [pathlib.Path(firmware_dir)]

    return [
        paths.app_data_dir() / "firmware" / "intel",
        intel.intel_firmware_dir(),
        pathlib.Path(intel.__file__).parent / "intel_fw",
        pathlib.Path.cwd(),
    ]


def find_ax201_firmware(name: str) -> pathlib.Path | None:
    return next(
        (candidate for directory in firmware_search_dirs()
         if (candidate := directory / name).is_file()),
        None,
    )


def parse_sfi_payload(image: bytes) -> tuple[list[bytes], int]:
    """Validate an AX201 RSA SFI image and split its aligned command payload."""
    if len(image) < AX201_SFI_HEADER_SIZE:
        raise IntelAX201Error(
            f"Intel firmware image is too small ({len(image)} bytes)"
        )

    css_version = struct.unpack_from("<I", image, 8)[0]
    if css_version != 0x00010000:
        raise IntelAX201Error(
            f"AX201 requires an RSA SFI image; CSS header version is 0x{css_version:08X}"
        )

    fragments: list[bytes] = []
    fragment = bytearray()
    offset = AX201_SFI_HEADER_SIZE
    boot_address: int | None = None

    while offset < len(image):
        if len(image) - offset < 3:
            raise IntelAX201Error("Intel firmware ends in a partial HCI command header")

        opcode, parameter_length = struct.unpack_from("<HB", image, offset)
        command_length = 3 + parameter_length
        if offset + command_length > len(image):
            raise IntelAX201Error(
                f"Intel firmware command 0x{opcode:04X} exceeds the image boundary"
            )

        if opcode == intel.HCI_INTEL_WRITE_BOOT_PARAMS_COMMAND:
            if parameter_length < 4:
                raise IntelAX201Error("Intel firmware boot parameters are truncated")
            boot_address = struct.unpack_from("<I", image, offset + 3)[0]

        fragment.extend(image[offset : offset + command_length])
        offset += command_length
        if len(fragment) % 4 == 0:
            fragments.append(bytes(fragment))
            fragment.clear()

    if fragment:
        raise IntelAX201Error("Intel firmware command payload is not 4-byte aligned")
    if boot_address is None:
        raise IntelAX201Error("Intel firmware has no HCI_INTEL_WRITE_BOOT_PARAMS_COMMAND")
    if not fragments:
        raise IntelAX201Error("Intel firmware has an empty command payload")

    return fragments, boot_address


class IntelAX201Driver(intel.Driver):
    """Load Intel's supported legacy SFI image for USB product 8087:0026."""

    def __init__(
        self,
        host: Any,
        bulk_event_demux: IntelAX201BulkEventDemux | None = None,
    ) -> None:
        super().__init__(host)
        self.bulk_event_demux = bulk_event_demux
        self._secure_send_ack: asyncio.Future[hci.HCI_Command_Complete_Event] | None = None
        self._firmware_load_event = asyncio.Event()
        self._firmware_load_error: str | None = None
        self._boot_event = asyncio.Event()

    async def init_controller(self) -> None:
        self.host.ready = True
        logger.debug("Sending HCI_RESET_COMMAND (opcode 0x0C03)")
        reset_response = await self.host.send_sync_command_raw(hci.HCI_Reset_Command())
        reset_status = getattr(reset_response.return_parameters, "status", None)
        logger.debug(
            "HCI_RESET_COMMAND (opcode 0x0C03) returned %s",
            _status_name(reset_status),
        )
        if reset_status not in (
            hci.HCI_SUCCESS,
            hci.HCI_UNKNOWN_HCI_COMMAND_ERROR,
        ):
            raise IntelAX201Error(
                "HCI_RESET_COMMAND (opcode 0x0C03) failed with "
                f"{_status_name(reset_status)}"
            )

        version_data = await self._read_intel_version()
        if len(version_data) != 9:
            info = _parse_intel_version_tlvs(version_data)
            hardware = info.get(0x12)
            vendor_id = info.get(0x17)
            product_id = info.get(0x18)
            mode = info.get(0x1C)
            if (
                hardware is None
                or len(hardware) != 4
                or vendor_id != AX201_VENDOR_ID
                or product_id != AX201_PRODUCT_ID
            ):
                raise IntelAX201Error(
                    "HCI_INTEL_READ_VERSION_COMMAND (opcode 0xFC05) returned an "
                    "unrecognized Intel TLV response for USB ID 8087:0026"
                )
            platform = hardware[1]
            variant = hardware[2] & 0x3F
            if platform != AX201_HARDWARE_PLATFORM or variant != AX201_HARDWARE_VARIANT:
                raise IntelAX201Error(
                    "USB ID 8087:0026 returned unexpected Intel TLV hardware "
                    f"platform=0x{platform:02X}, variant=0x{variant:02X}"
                )
            if mode == 0x03:  # Intel's TLV says operational firmware is running.
                if reset_status != hci.HCI_SUCCESS:
                    raise IntelAX201Error(
                        "HCI_RESET_COMMAND (opcode 0x0C03) was rejected even though "
                        "the Intel version response reports operational firmware"
                    )
                logger.debug("AX201 TLV reports operational firmware")
                return
            raise IntelAX201Error(
                "AX201 returned an unsupported Intel TLV firmware state "
                f"(mode={mode!r}); refusing to guess a firmware image"
            )

        version = LegacyIntelVersion.parse(version_data)
        if (
            version.hardware_platform != AX201_HARDWARE_PLATFORM
            or version.hardware_variant != AX201_HARDWARE_VARIANT
        ):
            raise IntelAX201Error(
                "USB ID 8087:0026 returned unexpected Intel hardware version "
                f"platform=0x{version.hardware_platform:02X}, "
                f"variant=0x{version.hardware_variant:02X}"
            )

        if version.firmware_variant == AX201_OPERATIONAL_VARIANT:
            if reset_status != hci.HCI_SUCCESS:
                raise IntelAX201Error(
                    "HCI_RESET_COMMAND (opcode 0x0C03) was rejected even though "
                    "the Intel version response reports operational firmware"
                )
            logger.debug("AX201 firmware is already operational")
            return

        if version.firmware_variant != AX201_BOOTLOADER_VARIANT:
            raise IntelAX201Error(
                "Unsupported AX201 firmware state: "
                f"Intel firmware variant 0x{version.firmware_variant:02X}"
            )

        if reset_status == hci.HCI_UNKNOWN_HCI_COMMAND_ERROR:
            logger.info(
                "AX201 bootloader rejected HCI_RESET_COMMAND (opcode 0x0C03) "
                "with UNKNOWN_HCI_COMMAND_ERROR; continuing with its Intel "
                "bootloader protocol"
            )

        boot_params = await self._read_boot_params()
        limited_cce = boot_params[-2]
        if limited_cce != 0:
            raise IntelAX201Error(
                "AX201 bootloader reports limited command-complete events "
                f"(limited_cce={limited_cce}); safe firmware loading is unsupported"
            )

        if version.firmware_base_name != "ibt-19-0-4":
            raise IntelAX201Error(
                "AX201 version does not match a validated firmware image: "
                f"{version.firmware_base_name}"
            )

        await self._load_firmware(version.firmware_base_name)

    async def _read_intel_version(self) -> bytes:
        logger.debug("Sending HCI_INTEL_READ_VERSION_COMMAND (opcode 0xFC05)")
        response = await self.host.send_sync_command_raw(
            intel.HCI_Intel_Read_Version_Command(param0=0xFF)
        )
        return_parameters = response.return_parameters
        if not isinstance(
            return_parameters, intel.HCI_Intel_Read_Version_ReturnParameters
        ) or return_parameters.status != hci.HCI_SUCCESS:
            status = getattr(return_parameters, "status", None)
            raise IntelAX201Error(
                "HCI_INTEL_READ_VERSION_COMMAND (opcode 0xFC05) failed with "
                f"{_status_name(status)}"
            )
        logger.debug(
            "HCI_INTEL_READ_VERSION_COMMAND (opcode 0xFC05) returned %d bytes",
            len(return_parameters.tlv),
        )
        return return_parameters.tlv

    async def _read_boot_params(self) -> bytes:
        logger.debug("Sending HCI_INTEL_READ_BOOT_PARAMS_COMMAND (opcode 0xFC0D)")
        response = await self.host.send_sync_command_raw(
            HCI_Intel_Read_Boot_Params_Command()
        )
        return_parameters = response.return_parameters
        if not isinstance(
            return_parameters, HCI_Intel_Read_Boot_Params_ReturnParameters
        ) or return_parameters.status != hci.HCI_SUCCESS:
            status = getattr(return_parameters, "status", None)
            raise IntelAX201Error(
                "HCI_INTEL_READ_BOOT_PARAMS_COMMAND (opcode 0xFC0D) failed with "
                f"{_status_name(status)}"
            )
        if len(return_parameters.data) != 22:
            raise IntelAX201Error(
                "Intel boot parameter response was "
                f"{len(return_parameters.data)} bytes; expected 22"
            )
        logger.debug("AX201 Intel boot parameters read successfully")
        return return_parameters.data

    async def _load_firmware(self, firmware_base_name: str) -> None:
        firmware_name = f"{firmware_base_name}.sfi"
        firmware_path = find_ax201_firmware(firmware_name)
        if firmware_path is None:
            search_paths = ", ".join(str(path) for path in firmware_search_dirs())
            raise IntelAX201Error(
                f"Intel AX201 is in bootloader mode and needs {firmware_name}. "
                "Place that file in %APPDATA%\\NthBridge\\firmware\\intel or "
                "run `python -m bumble.tools.intel_fw_download "
                "--single ibt-19-0-4` to save it to Bumble's user data folder. "
                f"Searched: {search_paths}"
            )

        image = firmware_path.read_bytes()
        fragments, boot_address = parse_sfi_payload(image)
        logger.info("Loading Intel AX201 firmware from %s", firmware_path)

        original_on_packet = self.host.on_packet
        self._firmware_load_event.clear()
        self._firmware_load_error = None
        self.host.on("vendor_event", self._on_vendor_event)
        if self.bulk_event_demux is not None:
            self.bulk_event_demux.active = True
        self.host.on_packet = self.on_packet  # type: ignore[method-assign]
        try:
            try:
                await self._send_secure_data(0x00, image[:128])
                await self._send_secure_data(0x03, image[128:384])
                await self._send_secure_data(0x02, image[388:644])
                for fragment in fragments:
                    await self._send_secure_data(0x01, fragment)

                try:
                    await asyncio.wait_for(
                        self._firmware_load_event.wait(),
                        timeout=AX201_FIRMWARE_TIMEOUT_SECONDS,
                    )
                except TimeoutError as error:
                    raise IntelAX201Error(
                        "Timed out waiting for the AX201 firmware-load-complete event"
                    ) from error
                if self._firmware_load_error:
                    raise IntelAX201Error(self._firmware_load_error)
            finally:
                self.host.on_packet = original_on_packet  # type: ignore[method-assign]
                if self.bulk_event_demux is not None:
                    self.bulk_event_demux.active = False

            self._boot_event.clear()
            # Intel Reset reboots the controller before it can send the normal
            # Command Complete response. Bumble's Intel driver therefore
            # sends it asynchronously and waits for the vendor boot event.
            reset_command = intel.HCI_Intel_Reset_Command(
                reset_type=0x00,
                patch_enable=0x01,
                ddc_reload=0x00,
                boot_option=0x01,
                boot_address=boot_address,
            )
            logger.debug(
                "Sending HCI_INTEL_RESET_COMMAND (opcode 0xFC01) to boot address 0x%X",
                boot_address,
            )
            self.host.send_hci_packet(reset_command)
            await asyncio.wait_for(
                self._boot_event.wait(), timeout=AX201_RESET_TIMEOUT_SECONDS
            )
        except TimeoutError as error:
            raise IntelAX201Error(
                "Timed out waiting for the AX201 Intel reset/boot event"
            ) from error
        finally:
            self.host.on_packet = original_on_packet  # type: ignore[method-assign]
            if self.bulk_event_demux is not None:
                self.bulk_event_demux.active = False
            self.host.remove_listener("vendor_event", self._on_vendor_event)

        logger.info("Intel AX201 firmware initialized at boot address 0x%X", boot_address)

    async def _send_secure_data(self, data_type: int, data: bytes) -> None:
        while data:
            fragment = data[:252]
            data = data[len(fragment) :]
            logger.debug(
                "Sending HCI_INTEL_SECURE_SEND_COMMAND (opcode 0xFC09), "
                "data_type=0x%02X, bytes=%d",
                data_type,
                len(fragment),
            )
            loop = asyncio.get_running_loop()
            ack: asyncio.Future[hci.HCI_Command_Complete_Event] = loop.create_future()
            self._secure_send_ack = ack
            self.host.send_hci_packet(
                intel.Hci_Intel_Secure_Send_Command(
                    data_type=data_type,
                    data=fragment,
                )
            )
            try:
                await asyncio.wait_for(ack, timeout=AX201_COMMAND_TIMEOUT_SECONDS)
            except TimeoutError as error:
                raise IntelAX201Error(
                    "Timed out waiting for HCI_INTEL_SECURE_SEND_COMMAND "
                    "(opcode 0xFC09) acknowledgement"
                ) from error
            finally:
                self._secure_send_ack = None

    def on_packet(self, packet: bytes) -> None:
        hci_packet = hci.HCI_Packet.from_bytes(packet)
        if not isinstance(hci_packet, hci.HCI_Event):
            if isinstance(hci_packet, hci.HCI_AclDataPacket):
                self.host.on_hci_acl_data_packet(hci_packet)
            else:
                self.host.on_hci_packet(hci_packet)
            return

        event = hci_packet
        logger.debug("AX201 firmware response: %s", event)
        if isinstance(event, hci.HCI_Command_Complete_Event):
            ack = self._secure_send_ack
            if ack is None or ack.done():
                self.host.on_hci_event_packet(event)
                return
            if event.command_opcode != intel.HCI_INTEL_SECURE_SEND_COMMAND:
                ack.set_exception(
                    IntelAX201Error(
                        "Expected HCI_INTEL_SECURE_SEND_COMMAND completion "
                        f"(0xFC09), received opcode 0x{event.command_opcode:04X}"
                    )
                )
                return
            status = getattr(event.return_parameters, "status", None)
            if status != hci.HCI_SUCCESS:
                ack.set_exception(
                    IntelAX201Error(
                        "HCI_INTEL_SECURE_SEND_COMMAND (opcode 0xFC09) failed with "
                        f"{_status_name(status)}"
                    )
                )
                return
            logger.debug(
                "HCI_INTEL_SECURE_SEND_COMMAND (opcode 0xFC09) acknowledged"
            )
            ack.set_result(event)
            return

        self.host.on_hci_event_packet(event)

    def _on_vendor_event(self, event: hci.HCI_Vendor_Event) -> None:
        if not event.parameters:
            self._firmware_load_error = "AX201 sent an empty Intel vendor event"
            self._firmware_load_event.set()
            return

        event_type = event.parameters[0]
        if event_type == 0x06:
            if len(event.parameters) < 2:
                self._firmware_load_error = (
                    "AX201 firmware-load-complete event omitted its status"
                )
            elif event.parameters[1] != 0:
                self._firmware_load_error = (
                    "AX201 firmware load failed with controller status "
                    f"0x{event.parameters[1]:02X}"
                )
            self._firmware_load_event.set()
        elif event_type == 0x02:
            self._boot_event.set()


def install_ax201_driver_factory(
    host: Any,
    bulk_event_demux: IntelAX201BulkEventDemux | None = None,
) -> None:
    """Route 8087:0026 to the legacy loader while preserving other drivers."""
    original_reset = host.reset

    async def driver_factory(candidate: Any):
        metadata = getattr(candidate, "hci_metadata", {})
        requested_driver = metadata.get("driver")
        base_driver = requested_driver.split("/", 1)[0] if requested_driver else None
        if (
            metadata.get("vendor_id") == AX201_VENDOR_ID
            and metadata.get("product_id") == AX201_PRODUCT_ID
            and base_driver in (None, "intel")
        ):
            logger.debug("Using the Intel AX201 legacy firmware driver for 8087:0026")
            return IntelAX201Driver(candidate, bulk_event_demux)
        return await drivers.get_driver_for_host(candidate)

    host.reset = functools.partial(original_reset, driver_factory=driver_factory)


def _status_name(status: int | None) -> str:
    if status is None:
        return "an invalid HCI status"
    try:
        return hci.HCI_Error(status).error_name
    except (AttributeError, TypeError, ValueError):
        return f"HCI status 0x{int(status):02X}"


def _parse_intel_version_tlvs(data: bytes) -> dict[int, bytes | int]:
    """Parse the bounded Intel version TLVs needed to recognize operational mode."""
    result: dict[int, bytes | int] = {}
    offset = 0
    while offset < len(data):
        if len(data) - offset < 2:
            raise IntelAX201Error("Intel version TLV ends with a partial header")
        value_type, value_length = data[offset], data[offset + 1]
        offset += 2
        if value_type == 0:
            break
        if offset + value_length > len(data):
            raise IntelAX201Error(
                f"Intel version TLV 0x{value_type:02X} exceeds its response boundary"
            )
        value = data[offset : offset + value_length]
        offset += value_length
        if value_type in (0x17, 0x18):
            if len(value) != 2:
                raise IntelAX201Error(
                    f"Intel version TLV 0x{value_type:02X} has invalid length {len(value)}"
                )
            result[value_type] = int.from_bytes(value, "little")
        elif value_type == 0x1C:
            if len(value) != 1:
                raise IntelAX201Error("Intel mode-of-operation TLV has invalid length")
            result[value_type] = value[0]
        else:
            result[value_type] = value
    return result
