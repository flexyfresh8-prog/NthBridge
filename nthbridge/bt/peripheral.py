"""Bumble-based HID peripheral: controller, advertising, pairing, link tuning.

This module owns everything that is not the input hot path: opening the WinUSB
HCI transport, exposing the HID service, advertising as ``NthBridge``, bonding,
and asking for the lowest connection interval the iPad will accept.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import secrets
import struct
from dataclasses import dataclass
from importlib import metadata
from typing import Any

from bumble import att, company_ids, core, data_types, device, gatt, hci, pairing
from bumble.transport import open_transport

from nthbridge import __version__, product_version
from nthbridge.bt import hid_descriptors as hid
from nthbridge.bt.gatt_cache import GattCache
from nthbridge.bt.hogp import HidService
from nthbridge.bt.intel_ax201 import (
    install_ax201_bulk_event_demux,
    install_ax201_driver_factory,
)

logger = logging.getLogger(__name__)

# Apple ADG §57.6 permits a shorter interval for HID. The central decides.
NORMAL_INTERVAL_LADDER = ((15.0, 15.0), (30.0, 30.0))
INTERVAL_LADDER = ((11.25, 11.25), *NORMAL_INTERVAL_LADDER)
SUPERVISION_TIMEOUT_MS = 6000.0

FAST_ADVERTISING_SECONDS = 30.0
SLOW_ADVERTISING_INTERVAL_MS = 152.5


class _BatteryService(gatt.TemplateService):
    UUID = core.UUID(0x180F)


class _DeviceInformationService(gatt.TemplateService):
    UUID = core.UUID(0x180A)


class PeripheralError(RuntimeError):
    """Fatal, user-actionable failure while bringing up the controller."""


class BumbleApiError(PeripheralError):
    """The installed Bumble does not expose the API this code calls.

    Kept separate from transport failures on purpose: an ``AttributeError`` on a
    Bumble class means the library and this code disagree, and telling the user
    to touch the WinUSB driver would send them after the wrong problem.
    """


@dataclass
class ControllerStatus:
    """Facts read back from the controller - never guessed."""

    available: bool = False
    transport: str = ""
    hci_version: str = ""
    manufacturer: str = ""
    address: str = ""
    le_2m_phy: bool = False
    extended_advertising: bool = False
    data_length_extension: bool = False
    connection_parameters_request: bool = False
    le_encryption: bool = False
    le_coded_phy: bool = False
    error: str = ""


@dataclass
class LinkStatus:
    """Negotiated link facts, refreshed from the controller."""

    connected: bool = False
    peer_name: str = ""
    peer_address: str = ""
    peer_bonded: bool = False
    connection_interval_ms: float | None = None
    peripheral_latency: int | None = None
    supervision_timeout_ms: float | None = None
    tx_phy: str | None = None
    rx_phy: str | None = None
    mtu: int | None = None
    rssi_dbm: int | None = None
    encrypted: bool = False
    subscribed: bool = False
    parameters_granted: tuple[float, float] | None = None


@dataclass
class PeripheralSettings:
    transport: str = "usb:8087:0026"
    name: str = "NthBridge"
    address: str = ""  # static random address, persisted by the caller
    irk: str = ""  # identity resolving key, persisted by the caller
    mouse_only: bool = False  # minimal single-mouse diagnostic peripheral
    keystore: str = ""
    auto_reconnect: bool = True
    request_2m_phy: bool = True
    request_data_length: bool = True
    interval_ladder: tuple[tuple[float, float], ...] = INTERVAL_LADDER
    advertising_interval_min_ms: float = 20.0
    advertising_interval_max_ms: float = 20.0


class HciPeripheral:
    """Owns the Bumble Device and the HID service instance."""

    def __init__(self, settings: PeripheralSettings) -> None:
        self.settings = settings
        self.device: device.Device | None = None
        self.service: HidService | None = None
        self.connection: device.Connection | None = None
        self.status = ControllerStatus(transport=settings.transport)
        self.link = LinkStatus()

        self._stack: contextlib.AsyncExitStack | None = None
        self._gatt_cache: GattCache | None = None
        self._advertising = False
        self._advertising_enabled = False
        self._advertising_lock = asyncio.Lock()
        self._slow_advertising_task: asyncio.Task | None = None
        self._connect_event = asyncio.Event()
        self._disconnect_event = asyncio.Event()

        #: Set by the engine: called with the Connection on connect/disconnect.
        self.on_connection: Any = None
        self.on_disconnection: Any = None
        self.on_subscription: Any = None

    # -- lifecycle ---------------------------------------------------------

    async def open(self) -> ControllerStatus:
        """Open the HCI transport and power on the controller."""
        try:
            self._stack = contextlib.AsyncExitStack()
            transport = await open_transport(self.settings.transport)
            hci_source, hci_sink = await self._stack.enter_async_context(transport)
            bulk_event_demux = install_ax201_bulk_event_demux(hci_source)
        except Exception as error:  # noqa: BLE001 - surfaced to the UI verbatim
            # This branch really is the transport: the radio was not opened at
            # all, so the driver/binding advice below is the right advice.
            self.status.error = (
                f"Could not open HCI transport '{self.settings.transport}': {error}. "
                "Check that the Intel Bluetooth controller is bound to WinUSB."
            )
            raise PeripheralError(self.status.error) from error

        config = device.DeviceConfiguration(
            name=self.settings.name,
            address=self._static_address(),
            irk=self._persistent_irk(),
            identity_address_type=pairing.PairingConfig.AddressType.RANDOM,
            keystore=f"JsonKeyStore:{self.settings.keystore}" if self.settings.keystore else None,
            io_capability=pairing.PairingDelegate.IoCapability.NO_OUTPUT_NO_INPUT,
            le_enabled=True,
            classic_enabled=False,
            connectable=True,
            discoverable=True,
            advertising_interval_min=self.settings.advertising_interval_min_ms,
            advertising_interval_max=self.settings.advertising_interval_max_ms,
        )

        # The radio is open. From here on a failure is either the controller
        # refusing a command or this code calling a Bumble API that does not
        # exist in the installed release - never a driver problem.
        try:
            self.device = device.Device.from_config_with_hci(config, hci_source, hci_sink)
            install_ax201_driver_factory(self.device.host, bulk_event_demux)
            await self.device.power_on()
            self._read_controller_status()
        except (AttributeError, TypeError, NameError) as error:
            self.status.error = (
                f"Bumble {_bumble_version()} does not provide "
                f"{_api_target(error)} ({type(error).__name__}: {error}). "
                "This is a Python API mismatch, not a Bluetooth driver fault: the "
                "HCI transport opened successfully and the radio was not at fault. "
                "Run START.bat setup to install the pinned Bumble version."
            )
            raise BumbleApiError(self.status.error) from error
        except Exception as error:  # noqa: BLE001 - controller refused a command
            self.status.error = (
                f"The controller did not complete initialisation: {error}. "
                "The HCI transport opened, so this is a controller or HCI state "
                "problem rather than a missing driver."
            )
            raise PeripheralError(self.status.error) from error

        self._make_device_name_writable()
        self.service = HidService(
            on_output_report=self._on_output_report,
            mouse_only=self.settings.mouse_only,
        )
        self.device.add_service(self.service)
        self.service.bind()
        self._add_hid_companion_services()
        self._gatt_cache = GattCache(self.device, self.settings.keystore)

        self.device.on(self.device.EVENT_CONNECTION, self._handle_connection)
        self.device.on(self.device.EVENT_CONNECTION_FAILURE, self._handle_connection_failure)
        self.status.available = True
        logger.info(
            "Controller ready: %s (%s), address %s",
            self.status.hci_version,
            self.status.manufacturer,
            self.status.address,
        )
        return self.status

    async def close(self) -> None:
        await self.stop_advertising()
        if self.device and self.device.connections:
            for connection in list(self.device.connections.values()):
                with contextlib.suppress(Exception):
                    # Device.disconnect requires an HCI reason code.
                    await self.device.disconnect(
                        connection,
                        hci.HCI_ErrorCode.CONNECTION_TERMINATED_BY_LOCAL_HOST_ERROR,
                    )
        if self._stack:
            with contextlib.suppress(Exception):
                await self._stack.aclose()
            self._stack = None
        self.device = None
        self.status.available = False

    def _make_device_name_writable(self) -> None:
        assert self.device is not None
        declaration, characteristic = self.device.gatt_server.get_characteristic_attributes(
            gatt.GATT_GENERIC_ACCESS_SERVICE, gatt.GATT_DEVICE_NAME_CHARACTERISTIC
        )
        characteristic.properties |= gatt.Characteristic.Properties.WRITE
        characteristic.permissions |= gatt.Attribute.WRITEABLE
        # Bumble serializes the declaration when it registers the service.
        declaration.value = gatt.CharacteristicDeclaration(
            characteristic, characteristic.handle
        ).value
        characteristic.value = gatt.CharacteristicValue(
            read=lambda _connection: self.settings.name.encode("utf-8"),
            write=self._write_device_name,
        )

    def _write_device_name(self, _connection: device.Connection, value: bytes) -> None:
        if not 1 <= len(value) <= 248:
            raise att.ATT_Error(att.ATT_INVALID_ATTRIBUTE_LENGTH_ERROR)
        try:
            name = value.decode("utf-8")
        except UnicodeDecodeError as error:
            raise att.ATT_Error(att.ErrorCode.VALUE_NOT_ALLOWED) from error
        self.settings.name = name
        self.device.name = name

    def _add_hid_companion_services(self) -> None:
        # Expose the companion services for both HID report maps.
        assert self.device is not None
        def u16(value: int) -> core.UUID:
            return core.UUID(value)
        battery_level = gatt.Characteristic(
            u16(0x2A19),
            properties=(gatt.Characteristic.Properties.READ | gatt.Characteristic.Properties.NOTIFY),
            permissions=gatt.Characteristic.READABLE,
            value=bytes([100]),
        )
        self.device.add_service(_BatteryService([battery_level]))
        serial = self.status.address or self.settings.address or "NthBridge"
        product_id = 0x0002 if self.settings.mouse_only else 0x0001
        pnp_id = struct.pack("<BHHH", 0x02, 0x1209, product_id, product_version())
        def text_char(uuid_value: int, text: str) -> gatt.Characteristic:
            return gatt.Characteristic(u16(uuid_value), properties=gatt.Characteristic.Properties.READ, permissions=gatt.Characteristic.READABLE, value=text.encode("utf-8"))
        dis_characteristics = [
            text_char(0x2A29, "NthBridge"),
            text_char(0x2A24, "NthBridge HID Bridge"),
            text_char(0x2A25, serial),
            text_char(0x2A26, __version__),
            text_char(0x2A27, "1.0"),
            text_char(0x2A28, __version__),
            gatt.Characteristic(u16(0x2A50), properties=gatt.Characteristic.Properties.READ, permissions=gatt.Characteristic.READABLE, value=pnp_id),
        ]
        self.device.add_service(_DeviceInformationService(dis_characteristics))
        logger.info("HOGP companion services added: Battery + Device Information (PnP ID)")

    def _static_address(self) -> hci.Address:
        value = self.settings.address
        if not value:
            value = ":".join(f"{secrets.randbits(8):02X}" for _ in range(6))
            # Static random addresses need the two most significant bits of the
            # first octet set to 0b11.
            first = int(value.split(":")[0], 16) | 0xC0
            value = ":".join([f"{first:02X}", *value.split(":")[1:]])
            self.settings.address = value
        return hci.Address(value, hci.Address.RANDOM_DEVICE_ADDRESS)

    def _persistent_irk(self) -> bytes:
        # IRK is part of our distributed identity; it must be stable across
        # restarts or a bonded host's stored identity no longer matches us.
        value = getattr(self.settings, "irk", "") or ""
        if value:
            try:
                return bytes.fromhex(value)
            except ValueError:
                pass
        irk = secrets.token_bytes(16)
        try:
            self.settings.irk = irk.hex()
        except Exception:
            pass
        return irk

    def _read_controller_status(self) -> None:
        assert self.device is not None
        host = self.device.host
        version = host.local_version
        features = host.local_le_features
        if version is not None:
            # ``local_version`` is HCI_Read_Local_Version_Information_ReturnParameters:
            # it carries ``company_identifier`` and an integer ``hci_version``,
            # not a ready-made manufacturer name or specification string.
            self.status.hci_version = _hci_version_name(version.hci_version)
            self.status.manufacturer = company_ids.COMPANY_IDENTIFIERS.get(
                version.company_identifier, f"Company 0x{version.company_identifier:04X}"
            )
        self.status.address = self.device.public_address.to_string(False)
        self.status.le_2m_phy = bool(features & hci.LeFeatureMask.LE_2M_PHY)
        self.status.extended_advertising = bool(
            features & hci.LeFeatureMask.LE_EXTENDED_ADVERTISING
        )
        self.status.data_length_extension = bool(
            features & hci.LeFeatureMask.LE_DATA_PACKET_LENGTH_EXTENSION
        )
        self.status.connection_parameters_request = bool(
            features & hci.LeFeatureMask.CONNECTION_PARAMETERS_REQUEST_PROCEDURE
        )
        self.status.le_encryption = bool(features & hci.LeFeatureMask.LE_ENCRYPTION)
        self.status.le_coded_phy = bool(features & hci.LeFeatureMask.LE_CODED_PHY)

    # -- advertising -------------------------------------------------------

    def _advertising_data(self) -> bytes:
        # Flags, UUID, appearance and TX power take 14 bytes. Include a full
        # name when it fits, and keep UTF-8 intact when shortening the name.
        name = self.settings.name.encode("utf-8")
        local_name = (
            data_types.CompleteLocalName(self.settings.name) if len(name) <= 15
            else data_types.ShortenedLocalName(name[:15].decode("utf-8", "ignore"))
        )
        return bytes(
            core.AdvertisingData(
                [
                    data_types.Flags(
                        core.AdvertisingData.Flags.LE_GENERAL_DISCOVERABLE_MODE
                        | core.AdvertisingData.Flags.BR_EDR_NOT_SUPPORTED
                    ),
                    data_types.CompleteListOf16BitServiceUUIDs(
                        [gatt.GATT_HUMAN_INTERFACE_DEVICE_SERVICE]
                    ),
                    # Appearance takes (category, subcategory); 0x03C1 is
                    # HUMAN_INTERFACE_DEVICE / KEYBOARD.
                    data_types.Appearance.from_int(
                        hid.APPEARANCE_HID_MOUSE if self.settings.mouse_only
                        else hid.APPEARANCE_HID_KEYBOARD
                    ),
                    data_types.TxPowerLevel(0),
                    local_name,
                ]
            )
        )

    async def start_advertising(self) -> None:
        """Advertise as a connectable, scannable HID peripheral."""
        self._advertising_enabled = True
        await self._start_fast_advertising()

    async def _start_fast_advertising(self) -> None:
        async with self._advertising_lock:
            if not self._advertising_enabled or self._advertising or self.connection:
                return
            await self._apply_advertising_interval(
                self.settings.advertising_interval_min_ms,
                self.settings.advertising_interval_max_ms,
            )
            if self._advertising:
                if self._slow_advertising_task:
                    self._slow_advertising_task.cancel()
                self._slow_advertising_task = asyncio.create_task(self._slow_advertising())
                logger.info("Advertising as %s", self.settings.name)

    async def _apply_advertising_interval(self, minimum: float, maximum: float) -> None:
        assert self.device is not None
        # The peripheral owns reconnects so they always start at the fast interval.
        name = self.settings.name.encode("utf-8")
        scan_response = (
            bytes(core.AdvertisingData([data_types.CompleteLocalName(self.settings.name)]))
            if 15 < len(name) <= 29 else b""
        )
        await self.device.start_advertising(
            advertising_type=device.AdvertisingType.UNDIRECTED_CONNECTABLE_SCANNABLE,
            own_address_type=hci.OwnAddressType.RANDOM,
            advertising_data=self._advertising_data(),
            scan_response_data=scan_response,
            advertising_interval_min=minimum,
            advertising_interval_max=maximum,
        )
        if self.connection is not None and self.device.is_advertising:
            await self.device.stop_advertising()
        self._advertising = self.connection is None and self.device.is_advertising

    async def _slow_advertising(self) -> None:
        await asyncio.sleep(FAST_ADVERTISING_SECONDS)
        async with self._advertising_lock:
            if not (self._advertising_enabled and self._advertising and self.device
                    and self.device.is_advertising and self.connection is None):
                return
            try:
                await self._apply_advertising_interval(
                    SLOW_ADVERTISING_INTERVAL_MS, SLOW_ADVERTISING_INTERVAL_MS
                )
            except Exception:  # noqa: BLE001 - controller can reject the transition
                logger.exception("Could not switch to the slow advertising interval")
                self._advertising = self.connection is None and self.device.is_advertising
                if not self._advertising and self.connection is None and self._advertising_enabled:
                    try:
                        await self._apply_advertising_interval(
                            self.settings.advertising_interval_min_ms,
                            self.settings.advertising_interval_max_ms,
                        )
                    except Exception:  # noqa: BLE001
                        logger.exception("Could not restore fast advertising")

    async def stop_advertising(self) -> None:
        self._advertising_enabled = False
        async with self._advertising_lock:
            if self._slow_advertising_task:
                self._slow_advertising_task.cancel()
                self._slow_advertising_task = None
            if self.device:
                with contextlib.suppress(Exception):
                    await self.device.stop_advertising()
            self._advertising = False

    # -- connection handling ----------------------------------------------

    def _handle_connection(self, connection: device.Connection) -> None:
        logger.info("Connected: %s", connection.peer_address)
        self.connection = connection
        self.link = LinkStatus(
            connected=True,
            peer_address=str(connection.peer_address),
            encrypted=connection.is_encrypted,
            mtu=connection.att_mtu,
        )
        self._advertising = False
        self._connect_event.set()
        self._disconnect_event.clear()
        connection.on(connection.EVENT_DISCONNECTION, self._handle_disconnection)
        connection.on(
            connection.EVENT_CONNECTION_PARAMETERS_UPDATE,
            self._handle_parameter_update,
        )
        connection.on(connection.EVENT_CONNECTION_PHY_UPDATE, self._handle_phy_update)
        connection.on(
            connection.EVENT_CONNECTION_ENCRYPTION_CHANGE,
            self._handle_encryption_change,
        )
        if self._gatt_cache is not None:
            connection.on(
                connection.EVENT_PAIRING,
                lambda _keys: self._gatt_cache.on_encryption(connection),
            )
            self._gatt_cache.on_encryption(connection)
        if self.settings.request_data_length and self.status.data_length_extension:
            connection.cancel_on_disconnection(self._request_data_length(connection))
        connection.cancel_on_disconnection(self._configure_link(connection))
        if self.on_connection:
            self.on_connection(connection)

    def _handle_connection_failure(self, error: core.ConnectionError) -> None:
        logger.warning("Connection failed: %s", error)

    def _handle_disconnection(self, reason: int) -> None:
        logger.info("Disconnected (reason 0x%02X)", reason)
        self.connection = None
        self.link = LinkStatus()
        self._disconnect_event.set()
        if self.on_disconnection:
            self.on_disconnection(reason)
        if self.settings.auto_reconnect and self._advertising_enabled:
            asyncio.create_task(self._restart_advertising())

    async def _restart_advertising(self) -> None:
        await asyncio.sleep(0.2)
        try:
            await self._start_fast_advertising()
        except Exception:  # noqa: BLE001
            logger.exception("could not restart advertising")

    async def _request_data_length(self, connection: device.Connection) -> None:
        try:
            await self.device.set_data_length(connection, 251, 0x0848)
        except Exception as error:  # noqa: BLE001 - optional optimisation
            logger.info("data length request failed: %s", error)

    async def _configure_link(self, connection: device.Connection) -> None:
        """Request PHY and connection parameters after giving discovery time."""
        # Give the peer a moment to finish service discovery so that a
        # parameter update request is not interpreted as a failed procedure.
        await asyncio.sleep(1.0)
        if self.connection is not connection:
            return

        if self.settings.request_2m_phy and self.status.le_2m_phy:
            try:
                await self.device.set_connection_phy(
                    connection, [hci.Phy.LE_2M], [hci.Phy.LE_2M]
                )
            except Exception as error:  # noqa: BLE001 - optional optimisation
                logger.info("2M PHY request not granted: %s", error)

        use_l2cap = connection.role == hci.Role.PERIPHERAL
        if use_l2cap and self.status.connection_parameters_request:
            try:
                features = await connection.get_remote_le_features()
                use_l2cap = not bool(features & hci.LeFeatureMask.CONNECTION_PARAMETERS_REQUEST_PROCEDURE)
            except Exception as error:  # noqa: BLE001 - L2CAP is the peripheral fallback
                logger.info("Could not read peer LE features: %s", error)

        for minimum, maximum in self.settings.interval_ladder:
            if self.connection is not connection:
                return
            try:
                await self.device.update_connection_parameters(
                    connection,
                    connection_interval_min=minimum,
                    connection_interval_max=maximum,
                    max_latency=0,
                    supervision_timeout=SUPERVISION_TIMEOUT_MS,
                    use_l2cap=use_l2cap,
                )
                self.link.parameters_granted = (minimum, maximum)
                logger.info("Connection interval granted: %.1f-%.1f ms", minimum, maximum)
                break
            except Exception as error:  # noqa: BLE001 - ladder continues
                logger.info("interval %.1f ms rejected: %s", minimum, error)
                await asyncio.sleep(0.2)

        await self.refresh_link_status()

    def _handle_parameter_update(self) -> None:
        asyncio.create_task(self.refresh_link_status())

    def _handle_phy_update(self, phy: Any) -> None:
        asyncio.create_task(self.refresh_link_status())

    def _handle_encryption_change(self) -> None:
        assert self.connection is not None
        self.link.encrypted = self.connection.is_encrypted
        if self.connection.is_encrypted:
            self.link.peer_bonded = True
            if self._gatt_cache is not None:
                self._gatt_cache.on_encryption(self.connection)
            self.connection.cancel_on_disconnection(self._read_peer_name(self.connection))

    async def _read_peer_name(self, connection: device.Connection) -> None:
        """Best-effort read of the peer's GAP Device Name.

        iPadOS exposes it in the Generic Access service; if the read fails the
        UI shows the address instead of inventing a name.
        """
        try:
            client = connection.gatt_client
            name = await asyncio.wait_for(
                client.read_characteristics_by_uuid(core.UUID("2A00"), None),
                timeout=4.0,
            )
            if name and name[0]:
                self.link.peer_name = name[0].decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - cosmetic only
            logger.debug("peer name read failed", exc_info=True)

    async def refresh_link_status(self) -> LinkStatus:
        """Read negotiated parameters back from the controller."""
        connection = self.connection
        if connection is None:
            return self.link
        params = connection.parameters
        self.link.connection_interval_ms = round(params.connection_interval, 3)
        self.link.peripheral_latency = params.peripheral_latency
        self.link.supervision_timeout_ms = round(params.supervision_timeout, 1)
        self.link.mtu = connection.att_mtu
        self.link.encrypted = connection.is_encrypted
        try:
            phy = await self.device.get_connection_phy(connection)
            self.link.tx_phy = _phy_name(phy.tx_phy)
            self.link.rx_phy = _phy_name(phy.rx_phy)
        except Exception:  # noqa: BLE001
            pass
        try:
            rssi = await self.device.get_connection_rssi(connection)
            self.link.rssi_dbm = rssi
        except Exception:  # noqa: BLE001
            self.link.rssi_dbm = None
        return self.link

    # -- misc --------------------------------------------------------------

    def _on_output_report(self, report_id: int, value: bytes) -> None:
        logger.debug("keyboard LED state: %s", value.hex())

    async def forget_bonds(self) -> None:
        """Delete every stored bond (used by 'Forget paired devices')."""
        assert self.device is not None
        if not self.device.keystore:
            return
        for address, _keys in await self.device.keystore.get_all():
            await self.device.keystore.delete(address)
        if self._gatt_cache is not None:
            self._gatt_cache.forget_bonds()
        self.link.peer_bonded = False

    async def bonded_peers(self) -> list[str]:
        assert self.device is not None
        if not self.device.keystore:
            return []
        return [address for address, _keys in await self.device.keystore.get_all()]


def _bumble_version() -> str:
    try:
        return metadata.version("bumble")
    except metadata.PackageNotFoundError:
        return "unknown"


def _api_target(error: BaseException) -> str:
    """Name the attribute the failed call asked for, for an honest message."""
    name = getattr(error, "name", None)
    obj = getattr(error, "obj", None)
    if name and obj is not None:
        return f"{type(obj).__name__}.{name}"
    if name:
        return str(name)
    # AttributeError raised without .name (some wrappers) still carries the
    # attribute in its text: "type object 'Device' has no attribute 'x'".
    match = re.search(r"has no attribute ['\"](\w+)['\"]", str(error))
    if match:
        return match.group(1)
    return str(error) or "the requested attribute"


def _hci_version_name(value: Any) -> str:
    """Render an HCI specification version integer as 'Bluetooth 5.4'."""
    try:
        name = hci.SpecificationVersion(int(value)).name
    except (TypeError, ValueError):
        return str(value)
    version = name.removeprefix("BLUETOOTH_CORE_").replace("_", ".")
    return f"Bluetooth {version}"


def _phy_name(phy: Any) -> str:
    try:
        value = int(phy)
    except (TypeError, ValueError):
        return str(phy)
    return {1: "LE 1M", 2: "LE 2M", 3: "LE Coded"}.get(value, f"0x{value:X}")


__all__ = [
    "HciPeripheral",
    "PeripheralSettings",
    "PeripheralError",
    "ControllerStatus",
    "LinkStatus",
]
