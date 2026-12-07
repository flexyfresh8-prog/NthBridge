"""Filesystem locations used by NthBridge.

Everything the application writes lives under a single per-user directory so
that removal is trivial and nothing is left behind in system locations.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "NthBridge"


def app_data_dir() -> Path:
    """Return the per-user writable directory for NthBridge state."""
    if sys.platform == "win32":
        root = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        root = os.path.expanduser("~/Library/Application Support")
    else:
        root = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    path = Path(root) / APP_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_path() -> Path:
    return app_data_dir() / "config.json"


def keystore_path() -> Path:
    return app_data_dir() / "bonds.json"


def log_dir() -> Path:
    path = app_data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_dir() -> Path:
    path = app_data_dir() / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return path
