
"""Protocol-level acceptance trace for the BLE HOGP link.

Records the exact sequence iPadOS must complete before it accepts input:
connected -> encrypted -> host reads HID Information -> host reads Report Map
-> host writes report CCCD (subscribe, with handle) -> notification submitted
(with handle) -> controller TX completion.  A submitted report is NOT proof of
delivery; only the iPad can confirm that.
"""
from __future__ import annotations

import logging
import time
from collections import deque

from bumble import att, gatt

logger = logging.getLogger(__name__)


class ProtocolTrace:
    def __init__(self, capacity: int = 400) -> None:
        self.events: deque = deque(maxlen=capacity)
        self.report_map_reads = 0
        self.hid_info_reads = 0
        self.cccd_writes: list = []
        self.notifications = 0
        self.tx_completions = 0
        self.encrypted = False
        self._service = None

    def record(self, kind: str, detail: str) -> None:
        self.events.append({"t": time.time(), "kind": kind, "detail": detail})
        logger.info("[trace] %s: %s", kind, detail)

    def recent(self, n: int = 60) -> list:
        return list(self.events)[-n:]

    def attach(self, device, service) -> None:
        self._service = service
        device.on(device.Device.EVENT_CONNECTION, self._on_connection)
        try:
            device.gatt_server.on(device.gatt_server.EVENT_CHARACTERISTIC_SUBSCRIPTION, self._on_subscription)
        except Exception:
            pass
        self._wrap_read(service.report_map_characteristic, "Report Map", "report_map")
        self._wrap_read(service.information_characteristic, "HID Information", "hid_info")

    def _wrap_read(self, characteristic, label, counter) -> None:
        try:
            def read(connection, _label=label, _counter=counter):
                if _counter == "report_map":
                    self.report_map_reads += 1
                    self.record("read", f"host read {_label}")
                    return self._service.report_map
                self.hid_info_reads += 1
                self.record("read", f"host read {_label}")
                return bytes([0x11, 0x01, 0x00, 0x02])
            characteristic.value = gatt.AttributeValue(read=read)
        except Exception as exc:
            logger.debug("trace read wrap failed: %s", exc)

    def _on_connection(self, connection) -> None:
        self.record("connected", f"handle=0x{connection.handle:04X}")
        try:
            connection.on(connection.EVENT_CONNECTION_ENCRYPTION_CHANGE, lambda *a: self._on_encryption(connection))
        except Exception:
            pass
        orig = connection.send_l2cap_pdu
        def traced(cid, pdu, _orig=orig):
            if cid == att.ATT_CID and pdu and pdu[0] == att.Opcode.ATT_HANDLE_VALUE_NOTIFICATION:
                handle = int.from_bytes(pdu[1:3], "little")
                self.notifications += 1
                self.record("notify", f"handle=0x{handle:04X} value={bytes(pdu[3:]).hex()}")
            return _orig(cid, pdu)
        try:
            connection.send_l2cap_pdu = traced
        except Exception:
            pass

    def _on_encryption(self, connection) -> None:
        self.encrypted = bool(getattr(connection, "is_encrypted", False))
        self.record("encrypted" if self.encrypted else "encryption_lost", f"is_encrypted={self.encrypted}")

    def _on_subscription(self, bearer, characteristic, notify, indicate) -> None:
        handle = getattr(characteristic, "handle", 0)
        self.cccd_writes.append({"handle": handle, "notify": bool(notify)})
        self.record("subscribe", f"handle=0x{handle:04X} notify={bool(notify)} indicate={bool(indicate)}")

    def note_tx(self, count: int) -> None:
        self.tx_completions = count

    def summary(self) -> dict:
        return {"encrypted": self.encrypted, "reportMapReads": self.report_map_reads,
                "hidInfoReads": self.hid_info_reads, "cccdWrites": self.cccd_writes[-8:],
                "notifications": self.notifications, "txCompletions": self.tx_completions,
                "recent": self.recent(40)}
