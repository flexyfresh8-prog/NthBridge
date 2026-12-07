"""Binding for the optional native Windows capture module (``nthbridge_input.dll``).

Why a native module at all: Raw Input must be drained on the thread that owns
the window that receives ``WM_INPUT``, and the drain must not be scheduled by
the CPython interpreter.  Doing it in C++ keeps capture-to-consume latency at
single-digit microseconds and makes it independent of whatever the Qt event
loop is doing.

The DLL publishes events into a named shared-memory ring.  This module maps
that ring read-only, waits on the producer's auto-reset event, and decodes
records in place with :class:`ctypes.Structure` - no unpacking, no copying.

If the DLL is missing or fails to load the caller falls back to
:mod:`nthbridge.input.fallback`, which is pure ctypes and slower but needs no
toolchain.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from dataclasses import dataclass
from typing import Callable

from .events import CaptureState, EventKind, InputEvent, RawEvent

#: Must match NB_RING_MAGIC in native/src/nthbridge_input.h
RING_MAGIC = 0x4E425231
RING_VERSION = 1
RING_HEADER_SIZE = 48
EVENT_SIZE = 24
MAX_CAPACITY = 1 << 20

#: Camera-ready default: 8192 events is ~65 s of sustained 125 Hz mouse
#: movement; the consumer drains far faster than that, so drops should be zero.
DEFAULT_CAPACITY = 8192

FLAG_KEYBOARD = 1 << 0
FLAG_MOUSE = 1 << 1
FLAG_EXCLUSIVE_KEYBOARD = 1 << 2
FLAG_EXCLUSIVE_MOUSE = 1 << 3

HOTKEY_CTRL = 1 << 0
HOTKEY_ALT = 1 << 1
HOTKEY_SHIFT = 1 << 2
HOTKEY_WIN = 1 << 3


class NativeUnavailable(RuntimeError):
    """The capture DLL is absent, stale, or refused to start."""


class _RingHeader(ctypes.Structure):
    _fields_ = [
        ("magic", ctypes.c_uint32),
        ("version", ctypes.c_uint32),
        ("capacity", ctypes.c_uint32),
        ("dropped", ctypes.c_uint32),
        ("head", ctypes.c_int64),
        ("tail", ctypes.c_int64),
        ("qpc_frequency", ctypes.c_uint64),
        ("running", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
    ]


assert ctypes.sizeof(_RingHeader) == RING_HEADER_SIZE


class _Config(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("hotkey_vk", ctypes.c_uint32),
        ("hotkey_modifiers", ctypes.c_uint32),
        ("ring_capacity", ctypes.c_uint32),
        ("mapping_name", ctypes.c_wchar_p),
        ("event_name", ctypes.c_wchar_p),
    ]


def _default_dll_name() -> str:
    return "nthbridge_input.dll"


def candidate_library_paths() -> list[str]:
    """Where START.bat may have put the compiled module, most specific first."""
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(os.path.dirname(here))
    names = [_default_dll_name()]
    paths: list[str] = []
    for base in (
        os.path.join(root, ".build", "native"),
        os.path.join(root, "native", "build"),
        os.path.join(root, "native"),
        root,
        here,
    ):
        for name in names:
            paths.append(os.path.join(base, name))
    env = os.environ.get("NTHBRIDGE_NATIVE_DLL")
    if env:
        paths.insert(0, env)
    return paths


def find_library() -> str | None:
    for path in candidate_library_paths():
        if os.path.isfile(path):
            return path
    return None


def _bind(lib: ctypes.CDLL) -> None:
    lib.nb_start.argtypes = [ctypes.POINTER(_Config)]
    lib.nb_start.restype = ctypes.c_int
    lib.nb_stop.argtypes = []
    lib.nb_stop.restype = ctypes.c_int
    lib.nb_is_running.argtypes = []
    lib.nb_is_running.restype = ctypes.c_int
    lib.nb_qpc_frequency.argtypes = []
    lib.nb_qpc_frequency.restype = ctypes.c_uint64
    lib.nb_last_error.argtypes = []
    lib.nb_last_error.restype = ctypes.c_char_p
    lib.nb_event_size.argtypes = []
    lib.nb_event_size.restype = ctypes.c_uint32
    lib.nb_header_size.argtypes = []
    lib.nb_header_size.restype = ctypes.c_uint32


def load_library(path: str | None = None) -> ctypes.CDLL:
    """Load and ABI-check the capture DLL.

    Raises :class:`NativeUnavailable` with an actionable message rather than
    letting a raw ``OSError`` escape into the UI.
    """
    if sys.platform != "win32":
        raise NativeUnavailable("native capture requires Windows")
    resolved = path or find_library()
    if resolved is None:
        raise NativeUnavailable(
            "nthbridge_input.dll was not found; run tools/build_native.py "
            "or START.bat, or keep the pure-Python fallback capture"
        )
    try:
        # ``winmode=0`` keeps the DLL's own directory search rules, which is
        # what lets it sit next to the Python package without a manifest.
        lib = ctypes.CDLL(resolved)
    except OSError as exc:  # pragma: no cover - Windows only
        raise NativeUnavailable(f"could not load {resolved}: {exc}") from exc
    _bind(lib)
    event_size = int(lib.nb_event_size())
    header_size = int(lib.nb_header_size())
    if event_size != EVENT_SIZE or header_size != RING_HEADER_SIZE:
        raise NativeUnavailable(
            f"ABI mismatch: module reports {event_size}-byte events and a "
            f"{header_size}-byte header, expected {EVENT_SIZE} and "
            f"{RING_HEADER_SIZE}; rebuild the module"
        )
    return lib


@dataclass(frozen=True)
class NativeStatus:
    available: bool
    path: str | None
    error: str | None = None


class NativeCapture:
    """Raw Input capture through the native module.

    The object is intentionally thin: start, stop, and a blocking ``run`` loop
    that hands decoded events to ``callback``.  Every event carries the
    producer's QPC timestamp, so latency is measured from the instant the HID
    packet arrived in Windows, not from when Python noticed it.
    """

    name = "native"

    def __init__(
        self,
        *,
        capacity: int = DEFAULT_CAPACITY,
        hotkey_vk: int = 0x51,
        hotkey_modifiers: int = HOTKEY_CTRL | HOTKEY_ALT,
        library_path: str | None = None,
        exclusive: bool = False,
    ) -> None:
        self.capacity = max(64, min(int(capacity), MAX_CAPACITY))
        self.hotkey_vk = int(hotkey_vk)
        self.hotkey_modifiers = int(hotkey_modifiers)
        self.exclusive = bool(exclusive)

        self._lib = load_library(library_path)
        self._library_path = library_path or find_library()
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        self._mapping_name = f"Local\\NthBridgeInput-{os.getpid()}-{id(self):x}"
        self._event_name = f"Local\\NthBridgeInputEvt-{os.getpid()}-{id(self):x}"

        self._mapping = None
        self._view = None
        self._header: _RingHeader | None = None
        self._event_base: int = 0
        self._signal = None  # producer -> consumer auto-reset event
        self._running = threading.Event()
        self._reader_exited = threading.Event()
        self._lock = threading.Lock()
        self._reader: threading.Thread | None = None
        self.last_dropped = 0

    # -- lifecycle ---------------------------------------------------------

    @property
    def library_path(self) -> str | None:
        return self._library_path

    @property
    def running(self) -> bool:
        return self._running.is_set()

    def start(self, callback: Callable[[InputEvent], None]) -> None:
        with self._lock:
            if self._running.is_set():
                return
            config = _Config(
                struct_size=ctypes.sizeof(_Config),
                flags=FLAG_KEYBOARD
                | FLAG_MOUSE
                | (FLAG_EXCLUSIVE_KEYBOARD | FLAG_EXCLUSIVE_MOUSE if self.exclusive else 0),
                hotkey_vk=self.hotkey_vk,
                hotkey_modifiers=self.hotkey_modifiers,
                ring_capacity=self.capacity,
                mapping_name=self._mapping_name,
                event_name=self._event_name,
            )
            rc = int(self._lib.nb_start(ctypes.byref(config)))
            if rc != 0:
                error = self._lib.nb_last_error()
                detail = error.decode("utf-8", "replace") if error else f"code {rc}"
                raise NativeUnavailable(f"capture start failed: {detail}")
            try:
                self._map_ring()
            except Exception:
                self._lib.nb_stop()
                raise
            self._running.set()
            self._reader = threading.Thread(
                target=self.run,
                args=(callback,),
                name="nthbridge-capture",
                daemon=True,
            )
            self._reader.start()

    def stop(self) -> None:
        with self._lock:
            if not self._running.is_set():
                return
            self._running.clear()
        # nb_stop posts WM_CLOSE, which restores local input on the capture
        # thread and signals our event so the reader wakes immediately.
        self._lib.nb_stop()
        if self._signal is not None:
            # Wake the consumer so it can observe ``running == False``.
            self._kernel32.SetEvent(self._signal)
        reader = self._reader
        if reader is not None and reader is not threading.current_thread():
            if not self._reader_exited.wait(timeout=2.0):
                reader.join(timeout=0.5)
        self._reader = None
        # Only now is it safe to tear down the mapping the reader was using.
        self._unmap()

    # -- shared memory -----------------------------------------------------

    def _map_ring(self) -> None:
        kernel32 = self._kernel32
        kernel32.OpenFileMappingW.restype = ctypes.c_void_p
        kernel32.OpenFileMappingW.argtypes = [
            ctypes.c_uint32,
            ctypes.c_int,
            ctypes.c_wchar_p,
        ]
        kernel32.MapViewOfFile.restype = ctypes.c_void_p
        kernel32.MapViewOfFile.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_size_t,
        ]
        kernel32.OpenEventW.restype = ctypes.c_void_p
        kernel32.OpenEventW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.WaitForSingleObject.restype = ctypes.c_uint32
        kernel32.SetEvent.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]

        FILE_MAP_ALL_ACCESS = 0xF001F
        SYNCHRONIZE = 0x00100000
        EVENT_MODIFY_STATE = 0x0002

        mapping = kernel32.OpenFileMappingW(FILE_MAP_ALL_ACCESS, False, self._mapping_name)
        if not mapping:
            raise NativeUnavailable(
                f"could not open capture ring: {ctypes.get_last_error()}"
            )
        view = kernel32.MapViewOfFile(mapping, FILE_MAP_ALL_ACCESS, 0, 0, 0)
        if not view:
            kernel32.CloseHandle(mapping)
            raise NativeUnavailable(
                f"could not map capture ring: {ctypes.get_last_error()}"
            )
        header = _RingHeader.from_address(view)
        if header.magic != RING_MAGIC or header.version != RING_VERSION:
            kernel32.UnmapViewOfFile(view)
            kernel32.CloseHandle(mapping)
            raise NativeUnavailable(
                "capture ring header is invalid; the native module is out of date"
            )
        if header.capacity != self.capacity:
            kernel32.UnmapViewOfFile(view)
            kernel32.CloseHandle(mapping)
            raise NativeUnavailable(
                f"ring capacity mismatch: module uses {header.capacity}, "
                f"expected {self.capacity}"
            )
        signal = kernel32.OpenEventW(SYNCHRONIZE | EVENT_MODIFY_STATE, False, self._event_name)
        if not signal:
            kernel32.UnmapViewOfFile(view)
            kernel32.CloseHandle(mapping)
            raise NativeUnavailable(
                f"could not open capture signal: {ctypes.get_last_error()}"
            )
        self._mapping = mapping
        self._view = view
        self._header = header
        self._event_base = view + RING_HEADER_SIZE
        self._signal = signal

    def _unmap(self) -> None:
        kernel32 = self._kernel32
        if self._signal:
            kernel32.CloseHandle(self._signal)
            self._signal = None
        if self._view:
            kernel32.UnmapViewOfFile(self._view)
            self._view = None
        if self._mapping:
            kernel32.CloseHandle(self._mapping)
            self._mapping = None
        self._header = None
        self._event_base = 0

    # -- consumer ----------------------------------------------------------

    def drain(self, callback: Callable[[InputEvent], None], *, limit: int = 4096) -> int:
        """Hand up to ``limit`` queued events to ``callback``. Returns the count.

        Uses a snapshot of ``head`` so the producer can keep writing while we
        read; a half-written slot is never read because the producer only
        publishes ``head`` after the record is complete.
        """
        header = self._header
        if header is None:
            return 0
        head = header.head
        tail = header.tail
        available = head - tail
        if available <= 0:
            return 0
        count = min(available, limit)
        base = self._event_base
        delivered = 0
        for index in range(count):
            address = base + ((tail + index) % self.capacity) * EVENT_SIZE
            record = RawEvent.from_address(address)
            try:
                kind = EventKind(record.kind)
            except ValueError:
                continue
            callback(
                InputEvent(
                    timestamp_ns=record.timestamp_ns,
                    kind=kind,
                    code=record.code,
                    value1=record.value1,
                    value2=record.value2,
                )
            )
            delivered += 1
        header.tail = tail + count
        self.last_dropped = int(header.dropped)
        return delivered

    def run(self, callback: Callable[[InputEvent], None]) -> None:
        """Blocking consume loop; returns once :meth:`stop` has been called.

        The producer signals only on empty -> non-empty, and the ring is
        re-checked before every wait, so a wakeup cannot be lost.  The 50 ms
        cap on the wait is a watchdog, not the normal path: in practice the
        thread sleeps in the kernel until the next HID packet arrives.
        """
        kernel32 = self._kernel32
        WAIT_FAILED = 0xFFFFFFFF
        try:
            while self._running.is_set():
                if self.drain(callback) == 0:
                    if kernel32.WaitForSingleObject(self._signal, 50) == WAIT_FAILED:
                        break
        finally:
            self._running.clear()
            self._reader_exited.set()

    @property
    def dropped(self) -> int:
        header = self._header
        return int(header.dropped) if header is not None else 0

    @property
    def state(self) -> CaptureState:
        header = self._header
        if header is None or not self._running.is_set():
            return CaptureState.STOPPED
        return CaptureState.STARTED


def probe() -> NativeStatus:
    """Cheap availability check used by START.bat and the diagnostics page."""
    try:
        lib = load_library()
    except NativeUnavailable as exc:
        return NativeStatus(available=False, path=find_library(), error=str(exc))
    return NativeStatus(available=True, path=find_library(), error=None)
