"""NthBridge - low-latency Bluetooth HID bridge for Windows to iPadOS."""

__version__ = "1.0.0"
APP_NAME = "NthBridge"


def product_version() -> int:
    major, minor, *_ = __version__.split(".")
    return (int(major) << 8) | int(minor)
