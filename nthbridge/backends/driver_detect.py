
"""Detect which driver owns the Intel Bluetooth controller (read-only, never changes it)."""
from __future__ import annotations

import sys
from dataclasses import dataclass, field

INTEL_VID = 0x8087
INTEL_PID = 0x0026


@dataclass
class DriverInfo:
    present: bool = False
    service: str = ""
    description: str = ""
    vid: int = INTEL_VID
    pid: int = INTEL_PID
    raw_hci: bool = False
    windows_stack: bool = False
    detail: str = ""
    compatible: list = field(default_factory=list)

    def as_dict(self):
        return {"present": self.present, "service": self.service,
                "description": self.description, "vid": f"{self.vid:04X}",
                "pid": f"{self.pid:04X}", "rawHci": self.raw_hci,
                "windowsStack": self.windows_stack, "detail": self.detail,
                "compatible": list(self.compatible)}


def _classify(service):
    info = DriverInfo(present=True, service=service)
    s = service.lower()
    if s == "winusb":
        info.raw_hci = True
        info.description = "WinUSB (raw HCI access)"
        info.detail = ("WinUSB is bound: Bumble BLE, Bumble Classic and the custom raw-HCI "
                       "backend can open the controller. The Windows stack (and the WinRT "
                       "backend) cannot use it.")
        info.compatible = ["bumble_ble", "bumble_classic", "raw_hci_ble"]
    elif s in ("bthusb", "ibtusb", "bthport", "intelbt"):
        info.windows_stack = True
        info.description = f"{service} (Windows Bluetooth stack)"
        info.detail = ("The inbox Windows driver is bound: the WinRT BLE backend can publish "
                       "HID through the Windows stack. Raw-HCI backends need WinUSB instead; "
                       "restore it with Zadig only if you intend to use them.")
        info.compatible = ["winrt_ble"]
    else:
        info.description = service or "unknown"
        info.detail = f"Unrecognised driver service '{service}'."
    return info


def detect_driver():
    if sys.platform != "win32":
        return DriverInfo(present=False, detail="Driver detection requires Windows.")
    try:
        import winreg
    except ImportError:
        return DriverInfo(present=False, detail="winreg unavailable.")
    key_path = rf"SYSTEM\CurrentControlSet\Enum\USB\VID_{INTEL_VID:04X}&PID_{INTEL_PID:04X}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as root:
            count = winreg.QueryInfoKey(root)[0]
            for i in range(count):
                instance = winreg.EnumKey(root, i)
                try:
                    with winreg.OpenKey(root, instance) as dev:
                        try:
                            service, _ = winreg.QueryValueEx(dev, "Service")
                        except FileNotFoundError:
                            continue
                        return _classify(str(service))
                except OSError:
                    continue
    except FileNotFoundError:
        return DriverInfo(present=False, detail="Intel Bluetooth USB device not found.")
    except OSError as exc:
        return DriverInfo(present=False, detail=f"Registry read failed: {exc}")
    return DriverInfo(present=False, detail="No driver service found for the controller.")


__all__ = ["detect_driver", "DriverInfo", "INTEL_VID", "INTEL_PID"]
