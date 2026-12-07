"""The runtime HID link: subscription state, submission and TX accounting."""

from __future__ import annotations

import logging
import time
from collections import deque

from bumble import att, gatt

from nthbridge.bt import hid_descriptors as hid
from nthbridge.bt.hogp import HidService, connection_handle_of
from nthbridge.input.pipeline import Report
from nthbridge.metrics.latency import LatencyHistogram, RateMeter

logger = logging.getLogger(__name__)


class TxCompletionTracker:
    """Measures HCI submission -> controller 'packets completed' handoff.

    This is a genuine measurement taken from the controller's own completion
    events, and it is *not* the same thing as end-to-end input latency: it ends
    when the controller has transmitted the packet, before the iPad's radio,
    stack or HID parser have seen it.  The UI labels it accordingly.
    """

    def __init__(self, capacity: int = 512) -> None:
        self._pending: dict[int, deque[int]] = {}
        self.histogram = LatencyHistogram()
        self.completed_packets = 0
        self.unmatched = 0
        self._original = None
        self._device = None
        self.capacity = capacity

    def install(self, device) -> None:
        """Wrap the host's completion handler to timestamp every event."""
        self._device = device
        host = device.host
        self._original = host.on_hci_number_of_completed_packets_event

        def wrapper(event) -> None:
            now = time.perf_counter_ns()
            try:
                for handle, count in zip(event.connection_handles, event.num_completed_packets):
                    self._on_complete(handle, count, now)
            except Exception:  # noqa: BLE001 - never break the host event loop
                logger.exception("TX accounting failed")
            self._original(event)

        host.on_hci_number_of_completed_packets_event = wrapper

    def uninstall(self) -> None:
        if self._device is not None and self._original is not None:
            self._device.host.on_hci_number_of_completed_packets_event = self._original
        self._device = None
        self._original = None

    def on_submit(self, handle: int, timestamp_ns: int) -> None:
        queue = self._pending.get(handle)
        if queue is None:
            queue = self._pending[handle] = deque(maxlen=self.capacity)
        queue.append(timestamp_ns)

    def _on_complete(self, handle: int, count: int, now_ns: int) -> None:
        queue = self._pending.get(handle)
        if not queue:
            self.unmatched += count
            return
        for _ in range(min(count, len(queue))):
            self.histogram.record(now_ns - queue.popleft())
            self.completed_packets += 1


class HidLink:
    """Routes reports to one subscribed connection with no asyncio overhead."""

    def __init__(self, service: HidService) -> None:
        self.service = service
        self.connection = None
        self.subscribed = False
        self.tx = TxCompletionTracker()
        self.submitted_reports = 0
        self.submit_failures = 0
        self.report_rate = RateMeter(window=3)
        self._subscribed_reports: set[int] = set()
        self._subscription_handlers: dict = {}
        self.on_subscription_changed = None

    # -- lifecycle ---------------------------------------------------------

    def attach(self, connection) -> None:
        self.detach()
        self.connection = connection
        for report_id, characteristic in self.service.input_reports.items():
            handler = lambda _bearer, notify, _indicate, rid=report_id: self._on_subscription(
                rid, notify
            )
            self._subscription_handlers[report_id] = (characteristic, handler)
            characteristic.on(gatt.Characteristic.EVENT_SUBSCRIPTION, handler)
        logger.info("HID link attached")

    def detach(self) -> None:
        for characteristic, handler in self._subscription_handlers.values():
            try:
                characteristic.remove_listener(gatt.Characteristic.EVENT_SUBSCRIPTION, handler)
            except Exception:
                pass
        self._subscription_handlers.clear()
        self.connection = None
        self.subscribed = False
        self._subscribed_reports.clear()
        if self.on_subscription_changed:
            self.on_subscription_changed(False)

    def _on_subscription(self, report_id: int, notify: bool) -> None:
        if notify:
            self._subscribed_reports.add(report_id)
        else:
            self._subscribed_reports.discard(report_id)
        new_state = bool(self._subscribed_reports)
        changed = new_state != self.subscribed
        self.subscribed = new_state
        logger.info(
            "report %d %s (subscribed reports: %s)",
            report_id,
            "subscribed" if notify else "unsubscribed",
            sorted(self._subscribed_reports),
        )
        if changed and self.on_subscription_changed:
            self.on_subscription_changed(new_state)

    @property
    def ready(self) -> bool:
        return self.connection is not None and self.subscribed

    @property
    def handle(self) -> int | None:
        return getattr(self.connection, "handle", None)

    # -- hot path ----------------------------------------------------------

    def submit(self, report: Report, now_ns: int | None = None) -> int | None:
        """Send one report synchronously; returns the submission timestamp."""
        connection = self.connection
        if connection is None:
            return None
        pdu = self.service.notification_pdu(report.report_id, report.payload)
        if pdu is None:
            self.submit_failures += 1
            return None
        submitted_at = time.perf_counter_ns() if now_ns is None else now_ns
        try:
            connection.send_l2cap_pdu(att.ATT_CID, pdu)
        except Exception:  # noqa: BLE001 - link loss must never kill the loop
            self.submit_failures += 1
            logger.debug("submission failed", exc_info=True)
            return None
        handle = connection_handle_of(connection)
        if handle is not None:
            self.tx.on_submit(handle, submitted_at)
        self.submitted_reports += 1
        self.report_rate.record(1, submitted_at)
        return submitted_at


__all__ = ["HidLink", "TxCompletionTracker", "hid"]
