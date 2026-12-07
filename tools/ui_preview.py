"""Render the interface headlessly and save PNGs for review.

Used during development to inspect layout, contrast and typography without a
display, and to keep the screenshots in docs/ in sync with the QML.

    python tools/ui_preview.py --out docs/screens
"""

from __future__ import annotations

import argparse
import math
import random
import sys
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from shiboken6 import Shiboken

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import nthbridge  # noqa: E402
from nthbridge.config import Settings  # noqa: E402
from nthbridge.engine import Snapshot  # noqa: E402
from nthbridge.metrics.latency import Stats  # noqa: E402
from nthbridge.bt.peripheral import ControllerStatus, LinkStatus  # noqa: E402
from nthbridge.ui.bridge import Bridge  # noqa: E402
from main import apply_dark_palette  # noqa: E402

QML_ROOT = Path(nthbridge.__file__).resolve().parent / "ui" / "qml"


def demo_snapshot(forwarding: bool = True) -> Snapshot:
    rng = random.Random(7)
    history = []
    value = 0.42
    for _ in range(120):
        value += rng.uniform(-0.06, 0.06)
        value = max(0.18, min(0.92, value))
        history.append(value)
    stats = Stats(
        count=48213,
        median_ns=310_000,
        p95_ns=520_000,
        p99_ns=790_000,
        maximum_ns=1_640_000,
        mean_ns=352_000,
    )
    return Snapshot(
        status="forwarding" if forwarding else "connected",
        status_detail="iPad Pro · hardened link · four reports queued in the last second",
        controller=ControllerStatus(
            available=True,
            transport="usb:8087:0026",
            hci_version="5.2",
            manufacturer="Intel",
            address="3C:58:C2:1A:7E:44",
            le_2m_phy=True,
            extended_advertising=True,
            data_length_extension=True,
            connection_parameters_request=True,
            le_encryption=True,
        ),
        link=LinkStatus(
            connected=True,
            peer_name="iPad Pro",
            peer_address="F4:2B:7D:91:0C:55",
            peer_bonded=True,
            connection_interval_ms=7.5,
            peripheral_latency=0,
            supervision_timeout_ms=5000.0,
            tx_phy="2M",
            rx_phy="2M",
            mtu=247,
            rssi_dbm=-48,
            encrypted=True,
            subscribed=True,
            parameters_granted=(7.5, 15.0),
        ),
        forwarding=forwarding,
        capture_backend="native",
        capture_healthy=True,
        advertising=False,
        bonded_peers=("iPad Pro",),
        report_rate_hz=498.0,
        capture_to_consume=Stats(48213, 90_000, 180_000, 260_000, 610_000, 104_000),
        processing=stats,
        hci_submission=Stats(48213, 340_000, 610_000, 880_000, 1_900_000, 402_000),
        tx_completion=Stats(48213, 390_000, 700_000, 980_000, 2_100_000, 455_000),
        estimated_transport_ms=3.75,
        estimated_end_to_end_ms=None,
        cpu_percent=3.1,
        rss_mb=118.0,
        keys_held=2,
        keyboard_active=True,
        mouse_active=True,
        last_key="W",
        dropped_events=0,
        history=tuple(history),
        last_error="",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "docs" / "screens"))
    parser.add_argument("--width", type=int, default=1200)
    parser.add_argument("--height", type=int, default=800)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    app = QGuiApplication(sys.argv[:1])
    apply_dark_palette(app)

    settings = Settings()
    bridge = Bridge(settings)

    engine = QQmlApplicationEngine()
    engine.warnings.connect(
        lambda msgs: [print("QML:", m.toString(), file=sys.stderr) for m in msgs]
    )
    engine.addImportPath(str(QML_ROOT))
    engine.load(str(QML_ROOT / "NthBridge" / "Main.qml"))
    if not engine.rootObjects():
        print("QML failed to load", file=sys.stderr)
        return 1
    window = engine.rootObjects()[0]
    window.setProperty("bridge", bridge)
    window.resize(args.width, args.height)

    # QQmlApplicationEngine hands back a QWindow wrapper; the item tree (and
    # grabToImage) lives on QQuickWindow, so re-wrap the same C++ object.
    quick = Shiboken.wrapInstance(Shiboken.getCppPointer(window)[0], QQuickWindow)

    bridge._snapshot = demo_snapshot(True)
    bridge._publish()

    shots = [
        ("dashboard", "dashboard", "full"),
        ("settings", "settings", "full"),
        ("diagnostics", "diagnostics", "full"),
        ("minimal", "dashboard", "minimal"),
        ("overlay", "dashboard", "overlay"),
    ]

    def capture(index: int) -> None:
        if index >= len(shots):
            app.quit()
            return
        name, page, mode = shots[index]
        window.setProperty("page", page)
        bridge.setMode(mode)
        window.setProperty("mode", mode)
        # Each presentation mode has its own real window size; rendering them all
        # at the full size would hide clipping that only appears when narrow.
        width, height = {
            "full": (args.width, args.height),
            "minimal": (760, 620),
            "overlay": (380, 150),
        }[mode]
        window.resize(width, height)

        def grab() -> None:
            # The root QML object is a Window; grab its content item rather than
            # the native window, which is what works on the offscreen platform.
            result = quick.contentItem().grabToImage()

            def saved() -> None:
                path = out / f"{name}.png"
                result.saveToFile(str(path))
                print(f"wrote {path}  {result.image().width()}x{result.image().height()}",
                      flush=True)
                QTimer.singleShot(60, lambda: capture(index + 1))

            result.ready.connect(saved)

        QTimer.singleShot(320, grab)

    QTimer.singleShot(600, lambda: capture(0))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
