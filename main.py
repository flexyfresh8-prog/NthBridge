"""NthBridge entry point.

Launch order matters:

1. settings are read (a corrupt file falls back to defaults, never crashes);
2. the window is shown first, so connecting to the controller never looks like
   a hang;
3. the engine starts on the next event-loop turn, on its own thread;
4. on exit, forwarding is stopped and local input restored before the process
   leaves.
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette
from PySide6.QtQml import QQmlApplicationEngine

from nthbridge import __version__, paths
from nthbridge.config import Settings
from nthbridge.ui.bridge import Bridge

import nthbridge

QML_IMPORT_ROOT = Path(nthbridge.__file__).resolve().parent / "ui" / "qml"


def configure_logging(verbose: bool = False) -> None:
    log_dir = paths.log_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    # Bumble debug logs contain raw ACL payloads, including keyboard reports.
    logging.getLogger("bumble").setLevel(logging.INFO)

    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")

    file_handler = RotatingFileHandler(
        log_dir / "nthbridge.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    # Console only when attached to a terminal; START.bat shows the window.
    if sys.stderr is not None and (verbose or sys.stderr.isatty()):
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        root.addHandler(console)


def apply_dark_palette(app: QGuiApplication) -> None:
    """Native dialogs and menus should not flash white inside a dark window."""
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor("#0A0A0A"))
    palette.setColor(QPalette.WindowText, QColor("#F5F5F5"))
    palette.setColor(QPalette.Base, QColor("#080808"))
    palette.setColor(QPalette.AlternateBase, QColor("#151515"))
    palette.setColor(QPalette.Text, QColor("#F5F5F5"))
    palette.setColor(QPalette.Button, QColor("#191919"))
    palette.setColor(QPalette.ButtonText, QColor("#F5F5F5"))
    palette.setColor(QPalette.Highlight, QColor("#FFFFFF"))
    palette.setColor(QPalette.HighlightedText, QColor("#000000"))
    palette.setColor(QPalette.ToolTipBase, QColor("#222222"))
    palette.setColor(QPalette.ToolTipText, QColor("#F5F5F5"))
    palette.setColor(QPalette.PlaceholderText, QColor("#858585"))
    app.setPalette(palette)

    font = QFont()
    if sys.platform == "win32":
        font.setFamily("Segoe UI Variable Text")
    font.setPixelSize(13)
    app.setFont(font)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="NthBridge", description="Laptop as a Bluetooth keyboard and mouse for iPad")
    parser.add_argument("--verbose", action="store_true", help="debug logging")
    parser.add_argument("--no-engine", action="store_true",
                        help="run the interface without touching Bluetooth (UI work)")
    parser.add_argument("--mode", choices=("full", "minimal", "overlay"), default=None,
                        help="initial presentation mode")
    parser.add_argument("--version", action="store_true")
    args = parser.parse_args(argv)

    if args.version:
        print(__version__)
        return 0

    paths.app_data_dir().mkdir(parents=True, exist_ok=True)
    configure_logging(args.verbose)
    log = logging.getLogger("nthbridge.main")
    log.info("NthBridge %s starting", __version__)

    QGuiApplication.setApplicationName("NthBridge")
    QGuiApplication.setApplicationDisplayName("NthBridge")
    QGuiApplication.setOrganizationName("NthBridge")
    QGuiApplication.setApplicationVersion(__version__)
    # Let Qt scale with the system DPI; no manual factor guessing.
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QGuiApplication(sys.argv[:1])
    apply_dark_palette(app)

    settings = Settings.load()
    if args.mode == "minimal":
        settings.minimal_mode = True
    elif args.mode == "overlay":
        settings.overlay_enabled = True

    bridge = Bridge(settings)

    engine = QQmlApplicationEngine()
    # QML diagnostics go to the log instead of the console, which is invisible
    # when launched from START.bat.
    engine.warnings.connect(lambda msgs: [log.warning("QML: %s", m.toString()) for m in msgs])
    engine.addImportPath(str(QML_IMPORT_ROOT))
    qml_file = QML_IMPORT_ROOT / "NthBridge" / "Main.qml"
    engine.load(str(qml_file))
    if not engine.rootObjects():
        log.error("QML failed to load: %s", qml_file)
        return 1

    window = engine.rootObjects()[0]
    window.setProperty("bridge", bridge)
    if args.mode:
        bridge.setMode(args.mode)
        window.setProperty("mode", args.mode)

    app.aboutToQuit.connect(bridge.shutdown)

    if not args.no_engine:
        # One turn of the event loop so the window paints before the controller
        # is opened; opening can take a second on a busy machine.
        QTimer.singleShot(120, bridge.start_engine)

    # Ctrl+C in a console should shut down cleanly, restoring local input.
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    keepalive = QTimer()
    keepalive.start(400)
    keepalive.timeout.connect(lambda: None)

    code = app.exec()
    bridge.shutdown()
    log.info("NthBridge exited with code %s", code)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
