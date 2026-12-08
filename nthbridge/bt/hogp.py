"""HID over GATT (HOGP) peripheral service.

Implements the HID Service (0x1812) as an iPadOS client expects it:

  HID Information     0x2A4A  read
  Report Map          0x2A4B  read (encryption required)
  HID Control Point   0x2A4C  write without response
  HID Protocol Mode   0x2A4E  read / write without response
  Report (input)      0x2A4D  read / notify, one per report ID
  Report (output)     0x2A4D  read / write, keyboard LEDs

Each input Report carries a Report Reference descriptor (0x2908) since iPadOS
uses it to map notifications to the composite report descriptor; without it the
device pairs but never produces keystrokes.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from bumble import att, gatt, hci

from nthbridge.bt import hid_descriptors as hid

logger = logging.getLogger(__name__)


class HidService(gatt.TemplateService):
    """Composite keyboard/mouse HID service."""

    UUID = gatt.GATT_HUMAN_INTERFACE_DEVICE_SERVICE

    # HID Control Point opcodes
    CONTROL_POINT_SUSPEND = 0x00
    CONTROL_POINT_EXIT_SUSPEND = 0x01

    PROTOCOL_BOOT = 0x00
    PROTOCOL_REPORT = 0x01

    def __init__(
        self,
        *,
        report_map: bytes | None = None,
        on_output_report: Callable[[int, bytes], None] | None = None,
        on_control_point: Callable[[int], None] | None = None,
        mouse_only: bool = False,
    ) -> None:
        self._mouse_only = mouse_only
        if report_map is not None:
            self.report_map = report_map
        elif mouse_only:
            self.report_map = hid.build_mouse_only_descriptor()
        else:
            self.report_map = hid.build_report_descriptor()
        if mouse_only:
            hid.parse_report_descriptor(self.report_map)
        else:
            hid.validate_report_descriptor(self.report_map)

        self._on_output_report = on_output_report
        self._on_control_point = on_control_point
        self._protocol_mode = self.PROTOCOL_REPORT
        self._last_report: dict[int, bytes] = {}

        self.information_characteristic = gatt.Characteristic(
            gatt.GATT_HID_INFORMATION_CHARACTERISTIC,
            properties=gatt.Characteristic.Properties.READ,
            permissions=gatt.Characteristic.READABLE,
            value=hid.HID_INFORMATION,
        )

        self.report_map_characteristic = gatt.Characteristic(
            gatt.GATT_REPORT_MAP_CHARACTERISTIC,
            properties=gatt.Characteristic.Properties.READ,
            permissions=(
                gatt.Characteristic.READABLE
                | gatt.Characteristic.READ_REQUIRES_ENCRYPTION
            ),
            value=self.report_map,
        )

        self.control_point_characteristic = gatt.Characteristic(
            gatt.GATT_HID_CONTROL_POINT_CHARACTERISTIC,
            properties=gatt.Characteristic.Properties.WRITE_WITHOUT_RESPONSE,
            permissions=(
                gatt.Characteristic.WRITEABLE
                | gatt.Characteristic.WRITE_REQUIRES_ENCRYPTION
            ),
            value=gatt.AttributeValue(write=self._write_control_point),
        )

        self.protocol_mode_characteristic = gatt.Characteristic(
            gatt.GATT_PROTOCOL_MODE_CHARACTERISTIC,
            properties=(
                gatt.Characteristic.Properties.READ
                | gatt.Characteristic.Properties.WRITE_WITHOUT_RESPONSE
            ),
            permissions=(
                gatt.Characteristic.READABLE
                | gatt.Characteristic.WRITEABLE
                | gatt.Characteristic.WRITE_REQUIRES_ENCRYPTION
            ),
            value=gatt.AttributeValue(read=self._read_protocol_mode, write=self._write_protocol_mode),
        )

        self.input_reports: dict[int, gatt.Characteristic] = {}
        self.output_reports: dict[int, gatt.Characteristic] = {}

        characteristics: list[gatt.Characteristic] = [
            self.information_characteristic,
            self.report_map_characteristic,
            self.control_point_characteristic,
            self.protocol_mode_characteristic,
        ]

        if mouse_only:
            self.input_reports[0x01] = self._make_input_report(0x01)
            characteristics.append(self.input_reports[0x01])
        else:
            for report_id in (
                hid.REPORT_ID_KEYBOARD,
                hid.REPORT_ID_MOUSE,
                hid.REPORT_ID_CONSUMER,
            ):
                self.input_reports[report_id] = self._make_input_report(report_id)
                characteristics.append(self.input_reports[report_id])

            self.output_reports[hid.REPORT_ID_KEYBOARD] = self._make_output_report(
                hid.REPORT_ID_KEYBOARD
            )
            characteristics.append(self.output_reports[hid.REPORT_ID_KEYBOARD])

        super().__init__(characteristics)

    # -- construction ------------------------------------------------------

    def _make_input_report(self, report_id: int) -> gatt.Characteristic:
        if getattr(self, "_mouse_only", False):
            size = hid.MOUSE_REPORT_SIZE
        else:
            size = {
                hid.REPORT_ID_KEYBOARD: hid.KEYBOARD_REPORT_SIZE,
                hid.REPORT_ID_MOUSE: hid.MOUSE_REPORT_SIZE,
                hid.REPORT_ID_CONSUMER: hid.CONSUMER_REPORT_SIZE,
            }[report_id]
        self._last_report[report_id] = bytes(size)
        return gatt.Characteristic(
            gatt.GATT_REPORT_CHARACTERISTIC,
            properties=(
                gatt.Characteristic.Properties.READ
                | gatt.Characteristic.Properties.NOTIFY
            ),
            permissions=(
                gatt.Characteristic.READABLE
                | gatt.Characteristic.READ_REQUIRES_ENCRYPTION
            ),
            value=gatt.AttributeValue(
                read=lambda _connection, rid=report_id: self._last_report[rid]
            ),
            descriptors=[
                gatt.Descriptor(
                    gatt.GATT_REPORT_REFERENCE_DESCRIPTOR,
                    gatt.Attribute.READABLE | gatt.Attribute.READ_REQUIRES_ENCRYPTION,
                    bytes([report_id, 0x01]),  # (report ID, input report)
                )
            ],
        )

    def _make_output_report(self, report_id: int) -> gatt.Characteristic:
        return gatt.Characteristic(
            gatt.GATT_REPORT_CHARACTERISTIC,
            properties=(
                gatt.Characteristic.Properties.READ
                | gatt.Characteristic.Properties.WRITE
                | gatt.Characteristic.Properties.WRITE_WITHOUT_RESPONSE
            ),
            permissions=(
                gatt.Characteristic.READABLE
                | gatt.Characteristic.WRITEABLE
                | gatt.Characteristic.WRITE_REQUIRES_ENCRYPTION
            ),
            value=gatt.AttributeValue(
                read=lambda _connection: bytes(1),
                write=lambda _connection, value, rid=report_id: self._write_output(rid, value),
            ),
            descriptors=[
                gatt.Descriptor(
                    gatt.GATT_REPORT_REFERENCE_DESCRIPTOR,
                    gatt.Attribute.READABLE | gatt.Attribute.READ_REQUIRES_ENCRYPTION,
                    bytes([report_id, 0x02]),  # (report ID, output report)
                )
            ],
        )

    # -- callbacks ---------------------------------------------------------

    def _write_output(self, report_id: int, value: bytes) -> None:
        logger.debug("output report %d: %s", report_id, value.hex())
        if self._on_output_report:
            self._on_output_report(report_id, bytes(value))

    def _write_control_point(self, _connection, value: bytes) -> None:
        if not value:
            return
        opcode = value[0]
        self.suspended = opcode == self.CONTROL_POINT_SUSPEND
        logger.debug("HID control point: 0x%02X", opcode)
        if self._on_control_point:
            self._on_control_point(opcode)

    def _read_protocol_mode(self, _connection) -> bytes:
        return bytes([self._protocol_mode])

    def _write_protocol_mode(self, _connection, value: bytes) -> None:
        if value:
            self._protocol_mode = value[0]
            logger.debug("protocol mode: %d", self._protocol_mode)

    # -- runtime -----------------------------------------------------------

    @property
    def suspended(self) -> bool:
        return getattr(self, "_suspended", False)

    @suspended.setter
    def suspended(self, value: bool) -> None:
        self._suspended = bool(value)

    def bind(self) -> None:
        """Cache attribute handles once the server has assigned them."""
        self._input_handles = {
            report_id: characteristic.handle
            for report_id, characteristic in self.input_reports.items()
        }
        self._output_handle = (
            self.output_reports[hid.REPORT_ID_KEYBOARD].handle
            if hid.REPORT_ID_KEYBOARD in self.output_reports else None
        )
        logger.info(
            "HID service bound: %s",
            ", ".join(f"id{rid}=0x{handle:04X}" for rid, handle in self._input_handles.items()),
        )

    def input_handle(self, report_id: int) -> int | None:
        return getattr(self, "_input_handles", {}).get(report_id)

    def notification_pdu(self, report_id: int, payload: bytes) -> bytes | None:
        """Build the ATT Handle Value Notification for one report.

        This bypasses ``gatt_server.notify_subscribers`` on purpose: that path
        creates an asyncio task per notification, which shows up directly in
        p99 submission latency.  Here the caller already knows the connection
        is subscribed, so the PDU is assembled and handed to L2CAP inline.
        """
        handle = self.input_handle(report_id)
        if handle is None:
            return None
        self._last_report[report_id] = payload
        return bytes(
            att.ATT_Handle_Value_Notification(
                attribute_handle=handle,
                attribute_value=payload,
            )
        )


def send_notification(connection, pdu: bytes) -> None:
    """Submit an ATT notification PDU to a connection's ATT channel."""
    connection.send_l2cap_pdu(att.ATT_CID, pdu)


def connection_handle_of(bearer) -> int | None:
    """Extract a connection handle from a GATT bearer (connection or EATT)."""
    handle = getattr(bearer, "handle", None)
    if handle is not None:
        return handle
    connection = getattr(bearer, "connection", None)
    return getattr(connection, "handle", None)


# Re-exported for callers that only need the type
__all__ = ["HidService", "send_notification", "connection_handle_of", "hci"]
