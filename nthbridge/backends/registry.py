
"""Backend registry and selection."""
from __future__ import annotations

from nthbridge.backends.base import Backend, BackendInfo
from nthbridge.backends.bumble_ble import BumbleBleBackend, BumbleBleMouseBackend
from nthbridge.backends.bumble_classic import BumbleClassicBackend
from nthbridge.backends.winrt_ble import WinRtBleBackend
from nthbridge.backends.raw_hci_ble import RawHciBleBackend

_BACKENDS = [BumbleBleBackend, BumbleBleMouseBackend, WinRtBleBackend, BumbleClassicBackend, RawHciBleBackend]

UNSUPPORTED = [
    BackendInfo(key="win_classic_native", label="Windows native Classic HID",
                protocol="Classic HID", driver="BTHUSB", support="unsupported",
                reason=("Windows exposes no public HID device-role API. BTHHID.sys is a HID "
                        "host only; there is no WinRT/Win32 surface to publish an HID device "
                        "over Classic. Use Bumble Classic (WinUSB) instead.")),
    BackendInfo(key="raw_hci_classic", label="Custom direct HCI Classic HID",
                protocol="Classic HID", driver="WinUSB", support="unsupported",
                reason=("A from-scratch BR/EDR stack (SSP + SDP + L2CAP) is not provided in "
                        "this build. The Bumble Classic backend implements this protocol path "
                        "over the same WinUSB HCI transport.")),
]


def all_backend_infos():
    return [cls.info for cls in _BACKENDS] + UNSUPPORTED


def create_backend(key, settings):
    for cls in _BACKENDS:
        if cls.info.key == key:
            return cls(settings)
    return BumbleBleBackend(settings)


def backend_info(key):
    for info in all_backend_infos():
        if info.key == key:
            return info
    return None


__all__ = ["all_backend_infos", "create_backend", "backend_info", "UNSUPPORTED"]
