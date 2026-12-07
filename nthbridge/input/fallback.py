"""Pure-ctypes Raw Input backend.

This is the safety net: it needs no C++ toolchain, no DLL, and no
administrator rights, and it exposes exactly the same event stream as the
native module.  It is slower - every event crosses the GIL and is decoded by
ctypes - but it is fast enough to play with, and it keeps the application
functional on a machine where the native module could not be compiled.

It uses a hidden message-only window created on its own thread, because Raw
Input is delivered to a window and only that window's thread may drain it.
"""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes
from typing import Callable

from .events import (
    CaptureState,
    EventKind,
    InputEvent,
    key_event,
    mouse_button_event,
    mouse_move_event,
    mouse_wheel_event,
)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = wintypes.LPARAM
UINT_PTR = ctypes.c_size_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

WM_INPUT = 0x00FF
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_TIMER = 0x0113
WM_ENDSESSION = 0x0016

RID_INPUT = 0x10000003
RIM_TYPEKEYBOARD = 1
RIM_TYPEMOUSE = 0

RIDEV_INPUTSINK = 0x00000100
RIDEV_NOLEGACY = 0x00000030
RIDEV_REMOVE = 0x00000001

RI_KEY_BREAK = 0x01
RI_KEY_E0 = 0x02
RI_KEY_E1 = 0x04

MOUSE_MOVE_ABSOLUTE = 0x0001
RI_MOUSE_WHEEL = 0x0400

HOTKEY_CTRL = 0x01
HOTKEY_ALT = 0x02
HOTKEY_SHIFT = 0x04
HOTKEY_WIN = 0x08

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5

HARDWARE_USAGE_PAGE = 0x01
MOUSE_USAGE = 0x02
KEYBOARD_USAGE = 0x06

_TIMER_ID = 0xB1D6
_HEARTBEAT_MS = 1000


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
        ("dwFlags", wintypes.DWORD),
        ("hwndTarget", wintypes.HWND),
    ]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSize", wintypes.DWORD),
        ("hDevice", wintypes.HANDLE),
        ("wParam", wintypes.WPARAM),
    ]


class RAWKEYBOARD(ctypes.Structure):
    _fields_ = [
        ("MakeCode", wintypes.USHORT),
        ("Flags", wintypes.USHORT),
        ("Reserved", wintypes.USHORT),
        ("VKey", wintypes.USHORT),
        ("Message", wintypes.UINT),
        ("ExtraInformation", wintypes.ULONG),
    ]


class _RAWMOUSEBUTTONS(ctypes.Structure):
    _fields_ = [
        ("usButtonFlags", wintypes.USHORT),
        ("usButtonData", wintypes.USHORT),
    ]


class _RAWMOUSEUNION(ctypes.Union):
    _fields_ = [
        ("ulButtons", wintypes.ULONG),
        ("buttons", _RAWMOUSEBUTTONS),
    ]


class RAWMOUSE(ctypes.Structure):
    # Win32 RAWMOUSE puts the button flags/data in a ULONG-aligned union, so two
    # padding bytes follow usFlags. A flat struct reads usButtonFlags from that
    # padding (always 0), so clicks and the wheel never arrived on the ctypes
    # backend. Modelling the union keeps every field at its real offset.
    _anonymous_ = ("u",)
    _fields_ = [
        ("usFlags", wintypes.USHORT),
        ("u", _RAWMOUSEUNION),
        ("ulRawButtons", wintypes.ULONG),
        ("lLastX", wintypes.LONG),
        ("lLastY", wintypes.LONG),
        ("ulExtraInformation", wintypes.ULONG),
    ]


class _RAWINPUTUNION(ctypes.Union):
    _fields_ = [("keyboard", RAWKEYBOARD), ("mouse", RAWMOUSE)]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("data", _RAWINPUTUNION)]


#: Raw Input button flag -> normalised index (matches the native module)
_BUTTON_FLAGS: tuple[tuple[int, int], ...] = (
    (0x0001, 0),  # left down
    (0x0002, 0),  # left up
    (0x0004, 1),  # right down
    (0x0008, 1),  # right up
    (0x0010, 2),  # middle down
    (0x0020, 2),  # middle up
    (0x0040, 3),  # button 4 down
    (0x0080, 3),  # button 4 up
    (0x0100, 4),  # button 5 down
    (0x0200, 4),  # button 5 up
)
_DOWN_FLAGS = frozenset({0x0001, 0x0004, 0x0010, 0x0040, 0x0100})

user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.RegisterClassW.restype = wintypes.ATOM
user32.RegisterClassW.argtypes = [ctypes.c_void_p]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.RegisterRawInputDevices.argtypes = [
    ctypes.POINTER(RAWINPUTDEVICE), wintypes.UINT, wintypes.UINT
]
user32.RegisterRawInputDevices.restype = wintypes.BOOL
user32.GetRawInputData.argtypes = [
    wintypes.HANDLE, wintypes.UINT, wintypes.LPVOID,
    ctypes.POINTER(wintypes.UINT), wintypes.UINT,
]
user32.GetRawInputData.restype = wintypes.UINT
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.SetTimer.argtypes = [wintypes.HWND, UINT_PTR, wintypes.UINT, wintypes.LPVOID]
user32.SetTimer.restype = UINT_PTR
user32.KillTimer.argtypes = [wintypes.HWND, UINT_PTR]
user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
user32.GetKeyState.argtypes = [ctypes.c_int]
user32.GetKeyState.restype = ctypes.c_short
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]


class _WNDCLASS(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class FallbackCapture:
    """Raw Input through ctypes only.

    Same contract as :class:`nthbridge.input.native.NativeCapture`: pass a
    callback to :meth:`start`, call :meth:`stop` when forwarding ends.  The
    callback runs on the capture thread - it must not block.
    """

    name = "fallback"

    def __init__(
        self,
        *,
        hotkey_vk: int = 0x51,
        hotkey_modifiers: int = HOTKEY_CTRL | HOTKEY_ALT,
        exclusive: bool = False,
    ) -> None:
        self.hotkey_vk = int(hotkey_vk)
        self.hotkey_modifiers = int(hotkey_modifiers)
        self.exclusive = bool(exclusive)
        self.dropped = 0

        self._callback: Callable[[InputEvent], None] | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stop_requested = threading.Event()
        self._state = CaptureState.STOPPED
        self._hwnd: int | None = None
        self._class_name = f"NthBridgeRawInput{id(self):x}"
        self._wndproc = WNDPROC(self._window_proc)  # keep a reference alive
        self._start_error: str | None = None
        self._registered = False

    # -- public API --------------------------------------------------------

    @property
    def running(self) -> bool:
        return self._state is CaptureState.STARTED

    @property
    def state(self) -> CaptureState:
        return self._state

    def start(self, callback: Callable[[InputEvent], None]) -> None:
        if self._thread is not None:
            return
        self._callback = callback
        self._ready.clear()
        self._stop_requested.clear()
        self._start_error = None
        self._thread = threading.Thread(
            target=self._thread_main, name="nthbridge-capture-fallback", daemon=True
        )
        self._thread.start()
        if not self._ready.wait(timeout=3.0):
            raise RuntimeError("capture thread did not start")
        if self._start_error:
            raise RuntimeError(self._start_error)

    def stop(self) -> None:
        self._stop_requested.set()
        hwnd = self._hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3.0)
        self._thread = None
        self._hwnd = None
        self._state = CaptureState.STOPPED

    # -- internals ---------------------------------------------------------

    def _emit(self, event: InputEvent) -> None:
        callback = self._callback
        if callback is not None:
            callback(event)

    def _thread_main(self) -> None:
        instance = kernel32.GetModuleHandleW(None)
        wndclass = _WNDCLASS()
        wndclass.lpfnWndProc = self._wndproc
        wndclass.hInstance = instance
        wndclass.lpszClassName = self._class_name
        atom = user32.RegisterClassW(ctypes.byref(wndclass))
        if not atom:
            error = ctypes.get_last_error()
            if error not in (1410,):  # ERROR_CLASS_ALREADY_EXISTS
                self._start_error = f"RegisterClassW failed ({error})"
                self._ready.set()
                return
        hwnd = user32.CreateWindowExW(
            0, self._class_name, "NthBridge Input", 0, 0, 0, 0, 0,
            None, None, instance, None,
        )
        if not hwnd:
            self._start_error = f"CreateWindowExW failed ({ctypes.get_last_error()})"
            self._ready.set()
            return
        self._hwnd = hwnd
        if not self._register_raw_input(hwnd):
            self._start_error = f"RegisterRawInputDevices failed ({ctypes.get_last_error()})"
            self._ready.set()
            user32.DestroyWindow(hwnd)
            return
        self._state = CaptureState.STARTED
        user32.SetTimer(hwnd, _TIMER_ID, _HEARTBEAT_MS, None)
        self._emit(InputEvent(time.perf_counter_ns(), EventKind.CAPTURE_STATE, 0, int(CaptureState.STARTED), 0))
        self._ready.set()

        msg = wintypes.MSG()
        try:
            while not self._stop_requested.is_set():
                result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result == 0 or result == -1:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            self._restore(hwnd)

    def _register_raw_input(self, hwnd: int) -> bool:
        flags = RIDEV_INPUTSINK
        devices = (RAWINPUTDEVICE * 2)()
        devices[0].usUsagePage = HARDWARE_USAGE_PAGE
        devices[0].usUsage = KEYBOARD_USAGE
        devices[0].dwFlags = flags | (RIDEV_NOLEGACY if self.exclusive else 0)
        devices[0].hwndTarget = hwnd
        devices[1].usUsagePage = HARDWARE_USAGE_PAGE
        devices[1].usUsage = MOUSE_USAGE
        devices[1].dwFlags = flags
        devices[1].hwndTarget = hwnd
        ok = bool(user32.RegisterRawInputDevices(devices, 2, ctypes.sizeof(RAWINPUTDEVICE)))
        self._registered = ok
        return ok

    def _restore(self, hwnd: int) -> None:
        # Dropping RIDEV_NOLEGACY gives local input back immediately; this is
        # the fallback's equivalent of the native RestoreLegacyInput().
        if self._registered:
            devices = (RAWINPUTDEVICE * 2)()
            for index, usage in enumerate((KEYBOARD_USAGE, MOUSE_USAGE)):
                devices[index].usUsagePage = HARDWARE_USAGE_PAGE
                devices[index].usUsage = usage
                devices[index].dwFlags = RIDEV_INPUTSINK
                devices[index].hwndTarget = hwnd
            user32.RegisterRawInputDevices(devices, 2, ctypes.sizeof(RAWINPUTDEVICE))
            self._registered = False
        user32.KillTimer(hwnd, _TIMER_ID)
        self._state = CaptureState.STOPPED
        self._emit(InputEvent(time.perf_counter_ns(), EventKind.CAPTURE_STATE, 0, int(CaptureState.STOPPED), 0))
        user32.DestroyWindow(hwnd)
        user32.UnregisterClassW(self._class_name, kernel32.GetModuleHandleW(None))

    # -- window procedure --------------------------------------------------

    def _window_proc(self, hwnd, message, wparam, lparam) -> int:
        try:
            if message == WM_INPUT:
                self._handle_raw_input(lparam)
                return 0
            if message == WM_TIMER and wparam == _TIMER_ID:
                self._emit(InputEvent(time.perf_counter_ns(), EventKind.HEARTBEAT, 0, 0, 0))
                return 0
            if message in (WM_CLOSE, WM_DESTROY):
                self._stop_requested.set()
                user32.PostQuitMessage(0)
                return 0
            if message == WM_ENDSESSION:
                self._state = CaptureState.RESTORED_BY_WATCHDOG
                self._emit(InputEvent(time.perf_counter_ns(), EventKind.CAPTURE_STATE, 0, int(CaptureState.RESTORED_BY_WATCHDOG), 0))
                return 0
        except Exception:  # pragma: no cover - never crash the message loop
            return 0
        return int(user32.DefWindowProcW(hwnd, message, wparam, lparam))

    def _handle_raw_input(self, lparam: int) -> None:
        size = wintypes.UINT(ctypes.sizeof(RAWINPUT))
        buffer = RAWINPUT()
        written = user32.GetRawInputData(
            lparam, RID_INPUT, ctypes.byref(buffer), ctypes.byref(size), ctypes.sizeof(RAWINPUTHEADER)
        )
        if written in (0, 0xFFFFFFFF):
            return
        stamp = time.perf_counter_ns()
        if buffer.header.dwType == RIM_TYPEKEYBOARD:
            self._handle_key(buffer.data.keyboard, stamp)
        elif buffer.header.dwType == RIM_TYPEMOUSE:
            self._handle_mouse(buffer.data.mouse, stamp)

    def _handle_key(self, key: RAWKEYBOARD, stamp: int) -> None:
        if self._is_panic_hotkey(key):
            self._state = CaptureState.RESTORED_BY_PANIC
            self._emit(InputEvent(stamp, EventKind.CAPTURE_STATE, 0, int(CaptureState.RESTORED_BY_PANIC), 0))
            return
        if self._state is not CaptureState.STARTED:
            return
        down = not (key.Flags & RI_KEY_BREAK)
        extended = bool(key.Flags & RI_KEY_E0)
        self._emit(key_event(stamp, key.MakeCode, down, extended, key.VKey))

    def _handle_mouse(self, mouse: RAWMOUSE, stamp: int) -> None:
        if self._state is not CaptureState.STARTED:
            return
        if not (mouse.usFlags & MOUSE_MOVE_ABSOLUTE):
            if mouse.lLastX or mouse.lLastY:
                self._emit(mouse_move_event(stamp, mouse.lLastX, mouse.lLastY))
        flags = mouse.usButtonFlags
        for flag, index in _BUTTON_FLAGS:
            if flags & flag:
                self._emit(mouse_button_event(stamp, index, flag in _DOWN_FLAGS))
        if flags & RI_MOUSE_WHEEL:
            delta = ctypes.c_short(mouse.usButtonData).value
            if delta:
                self._emit(mouse_wheel_event(stamp, delta))

    def _is_panic_hotkey(self, key: RAWKEYBOARD) -> bool:
        if key.VKey != self.hotkey_vk or (key.Flags & RI_KEY_BREAK):
            return False
        ctrl = bool(user32.GetKeyState(VK_CONTROL) & 0x8000) or bool(
            user32.GetKeyState(VK_LCONTROL) & 0x8000
        ) or bool(user32.GetKeyState(VK_RCONTROL) & 0x8000)
        alt = bool(user32.GetKeyState(VK_MENU) & 0x8000) or bool(
            user32.GetKeyState(VK_LMENU) & 0x8000
        ) or bool(user32.GetKeyState(VK_RMENU) & 0x8000)
        shift = bool(user32.GetKeyState(VK_SHIFT) & 0x8000) or bool(
            user32.GetKeyState(VK_LSHIFT) & 0x8000
        ) or bool(user32.GetKeyState(VK_RSHIFT) & 0x8000)
        win = bool(user32.GetKeyState(VK_LWIN) & 0x8000) or bool(
            user32.GetKeyState(VK_RWIN) & 0x8000
        )
        actual = (
            (HOTKEY_CTRL if ctrl else 0)
            | (HOTKEY_ALT if alt else 0)
            | (HOTKEY_SHIFT if shift else 0)
            | (HOTKEY_WIN if win else 0)
        )
        return actual == self.hotkey_modifiers
