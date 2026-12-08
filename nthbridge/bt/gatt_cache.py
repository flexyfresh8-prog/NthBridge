"""Persist Service Changed subscriptions and acknowledgements across LE bonds."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import struct
from pathlib import Path

from bumble import device, gatt

from nthbridge.config import save_json_settings

logger = logging.getLogger(__name__)

# Core Vol 3, Part G, §7.3.1 requires the all-zero AES-CMAC key used by Bumble.
DATABASE_HASH_KEY = bytes(16)
_INDICATIONS_ENABLED = b"\x02\x00"
_FULL_HANDLE_RANGE = struct.pack("<HH", 0x0001, 0xFFFF)
_PROFILE_VALUES = (
    gatt.GATT_REPORT_MAP_CHARACTERISTIC,
    gatt.GATT_REPORT_REFERENCE_DESCRIPTOR,
    gatt.GATT_HID_INFORMATION_CHARACTERISTIC,
    gatt.GATT_PNP_ID_CHARACTERISTIC,
)


class GattCache:
    def __init__(self, peripheral: device.Device, keystore_path: str) -> None:
        self.device = peripheral
        self.server = peripheral.gatt_server
        self.changed = peripheral.gatt_service.service_changed_characteristic
        self.path = Path(keystore_path).with_suffix(".gatt.json") if keystore_path else None
        self.identity = str(peripheral.static_address)
        self._lock = asyncio.Lock()
        self._peers: dict[str, str] = {}
        self.fingerprint = self._fingerprint()
        if self.path is not None:
            try:
                previous = json.loads(self.path.read_text(encoding="utf-8"))
                if previous["identity"] == self.identity:
                    self._peers = dict(previous["subscribed_peers"])
            except FileNotFoundError:
                pass
            except (OSError, ValueError, KeyError, TypeError):
                logger.warning("Could not read GATT cache settings", exc_info=True)
            self._save()
        self.changed.on(self.changed.EVENT_SUBSCRIPTION, self._on_subscription)

    def _fingerprint(self) -> str:
        digest = hashlib.sha256()
        for attribute in self.server.attributes:
            # Include permission and HID metadata changes omitted by the Core hash.
            value = self.device.gatt_service.get_attribute_data(attribute)
            if attribute.type in _PROFILE_VALUES:
                value += attribute.value
            uuid = attribute.type.to_pdu_bytes()
            digest.update(struct.pack("<HHBB", attribute.handle, len(value),
                                      int(attribute.permissions), len(uuid)))
            digest.update(uuid)
            digest.update(value)
        return digest.hexdigest()

    def _save(self) -> None:
        if self.path is not None:
            try:
                save_json_settings(self.path, {
                    "identity": self.identity,
                    "hash_key": DATABASE_HASH_KEY.hex(),
                    "fingerprint": self.fingerprint,
                    "subscribed_peers": self._peers,
                })
            except OSError:
                logger.warning("Could not save GATT cache settings", exc_info=True)

    def forget_bonds(self) -> None:
        self._peers.clear()
        self._save()

    def _on_subscription(self, connection: device.Connection, _notify: bool, _indicate: bool) -> None:
        self.on_encryption(connection)

    def on_encryption(self, connection: device.Connection) -> None:
        if connection.is_encrypted and self.device.keystore:
            connection.cancel_on_disconnection(self._sync(connection))

    async def _sync(self, connection: device.Connection) -> None:
        async with self._lock:
            peer = str(connection.peer_address)
            try:
                if not connection.is_encrypted or not await self.device.keystore.get(peer):
                    return
                previous = self._peers.get(peer)
                cccds = self.server.subscribers.setdefault(connection, {})
                if previous is not None:
                    # Bumble clears CCCDs on disconnect. Restore the bonded value
                    # unless the peer has already written a new one on this link.
                    cccds.setdefault(self.changed.handle, _INDICATIONS_ENABLED)
                if not self.server.read_cccd(connection, self.changed)[0] & 0x02:
                    if previous is not None:
                        del self._peers[peer]
                        self._save()
                    return
                if previous is not None and previous != self.fingerprint:
                    # The full range also covers handles removed by a profile change.
                    await self.device.indicate_subscriber(connection, self.changed, _FULL_HANDLE_RANGE)
                    if self._peers.get(peer) != previous:
                        return
                if previous != self.fingerprint:
                    self._peers[peer] = self.fingerprint
                    self._save()
            except (OSError, ValueError, TimeoutError):
                logger.warning("Could not synchronize Service Changed for %s", peer, exc_info=True)
