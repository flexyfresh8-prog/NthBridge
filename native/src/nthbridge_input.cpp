/*
 * NthBridge native input capture.
 *
 * Design notes
 * ------------
 * - One dedicated thread owns a hidden top-level window. Raw Input is
 *   registered with RIDEV_INPUTSINK so keys arrive even when another window
 *   (the game) is focused.
 * - Events are published into a named shared-memory ring buffer with a named
 *   auto-reset event for wake-ups. The producer never blocks, never allocates
 *   and never calls into Python, so a stalled consumer cannot add latency to
 *   the capture thread; it can only cause drops, which are counted.
 * - "Exclusive" capture sets RIDEV_NOLEGACY, which suppresses local input.
 *   Every exit path (stop, panic hotkey, session end, thread failure) restores
 *   legacy input before returning, and the restore is idempotent.
 * - This file never calls SendInput or any injection API. There is no code
 *   path that could feed synthetic events back into the ring.
 */

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include <atomic>
#include <cstdio>
#include <cstring>
#include <string>

#include "nthbridge_input.h"

namespace {

constexpr wchar_t kWindowClass[] = L"NthBridgeRawInputWindow";
constexpr UINT_PTR kHeartbeatTimerId = 1;
constexpr UINT kHeartbeatIntervalMs = 500;

struct CaptureState {
    HANDLE thread = nullptr;
    DWORD thread_id = 0;
    HWND window = nullptr;

    HANDLE mapping = nullptr;
    HANDLE wake_event = nullptr;
    nb_ring_header* ring = nullptr;
    size_t ring_bytes = 0;
    uint32_t capacity = 0;

    uint64_t qpc_frequency = 0;
    std::atomic<bool> running{false};
    std::atomic<bool> stop_requested{false};

    uint32_t flags = 0;
    uint32_t hotkey_vk = 0;
    uint32_t hotkey_modifiers = 0;
    bool paused = false;

    // Modifier state tracked from the raw stream (VirtualKey codes).
    bool ctrl_down = false;
    bool alt_down = false;
    bool shift_down = false;
    bool win_down = false;
};

CaptureState g_state;
char g_last_error[512] = {0};
CRITICAL_SECTION g_error_lock;
bool g_error_lock_ready = false;

void SetLastError(const char* message) {
    if (g_error_lock_ready) {
        EnterCriticalSection(&g_error_lock);
    }
    std::snprintf(g_last_error, sizeof(g_last_error), "%s", message ? message : "");
    if (g_error_lock_ready) {
        LeaveCriticalSection(&g_error_lock);
    }
}

void SetLastErrorFromCode(const char* prefix, DWORD code) {
    char buffer[512];
    char* system_message = nullptr;
    DWORD length = FormatMessageA(
        FORMAT_MESSAGE_ALLOCATE_BUFFER | FORMAT_MESSAGE_FROM_SYSTEM |
            FORMAT_MESSAGE_IGNORE_INSERTS,
        nullptr, code, MAKELANGID(LANG_NEUTRAL, SUBLANG_DEFAULT),
        reinterpret_cast<char*>(&system_message), 0, nullptr);
    if (length && system_message) {
        // Strip trailing CR/LF that FormatMessage includes.
        while (length > 0 && (system_message[length - 1] == '\r' ||
                              system_message[length - 1] == '\n')) {
            system_message[--length] = '\0';
        }
        std::snprintf(buffer, sizeof(buffer), "%s: %s", prefix, system_message);
        LocalFree(system_message);
    } else {
        std::snprintf(buffer, sizeof(buffer), "%s (error %lu)", prefix,
                      static_cast<unsigned long>(code));
    }
    SetLastError(buffer);
}

inline uint64_t TicksToNs(uint64_t ticks) {
    const uint64_t frequency = g_state.qpc_frequency ? g_state.qpc_frequency : 1;
    return (ticks / frequency) * 1000000000ull +
           ((ticks % frequency) * 1000000000ull) / frequency;
}

inline uint64_t NowNs() {
    LARGE_INTEGER counter;
    QueryPerformanceCounter(&counter);
    return TicksToNs(static_cast<uint64_t>(counter.QuadPart));
}

inline void Emit(uint32_t kind, uint32_t code, int32_t value1, int32_t value2) {
    nb_ring_header* ring = g_state.ring;
    if (!ring) {
        return;
    }
    const int64_t head = ring->head;
    const int64_t tail = ring->tail;
    if (head - tail >= static_cast<int64_t>(g_state.capacity)) {
        InterlockedIncrement(reinterpret_cast<volatile LONG*>(&ring->dropped));
        return;
    }
    nb_event* events = reinterpret_cast<nb_event*>(
        reinterpret_cast<char*>(ring) + NB_RING_HEADER_SIZE);
    nb_event* slot = &events[head % g_state.capacity];
    slot->timestamp_ns = NowNs();
    slot->kind = kind;
    slot->code = code;
    slot->value1 = value1;
    slot->value2 = value2;

    const bool was_empty = (head == tail);
    // Release store: the event body must be visible before the index advances.
    InterlockedExchange64(reinterpret_cast<volatile LONG64*>(const_cast<int64_t*>(&ring->head)),
                          head + 1);
    if (was_empty && g_state.wake_event) {
        SetEvent(g_state.wake_event);
    }
}

void EmitState(int state) {
    Emit(NB_EVENT_CAPTURE_STATE, 0, state, 0);
}

/* Re-enable normal (legacy) keyboard and mouse input for the window. */
void RestoreLegacyInput() {
    if (g_state.window == nullptr) {
        return;
    }
    RAWINPUTDEVICE devices[2];
    devices[0].usUsagePage = 0x01;  // Generic Desktop
    devices[0].usUsage = 0x06;      // Keyboard
    devices[0].dwFlags = RIDEV_INPUTSINK;
    devices[0].hwndTarget = g_state.window;
    devices[1].usUsagePage = 0x01;
    devices[1].usUsage = 0x02;      // Mouse
    devices[1].dwFlags = RIDEV_INPUTSINK;
    devices[1].hwndTarget = g_state.window;
    RegisterRawInputDevices(devices, 2, sizeof(RAWINPUTDEVICE));
}

void RegisterCaptureDevices() {
    RAWINPUTDEVICE devices[2];
    UINT count = 0;
    if (g_state.flags & NB_FLAG_KEYBOARD) {
        devices[count].usUsagePage = 0x01;
        devices[count].usUsage = 0x06;
        devices[count].dwFlags =
            RIDEV_INPUTSINK |
            ((g_state.flags & NB_FLAG_EXCLUSIVE_KEYBOARD) ? RIDEV_NOLEGACY : 0);
        devices[count].hwndTarget = g_state.window;
        ++count;
    }
    if (g_state.flags & NB_FLAG_MOUSE) {
        devices[count].usUsagePage = 0x01;
        devices[count].usUsage = 0x02;
        devices[count].dwFlags =
            RIDEV_INPUTSINK |
            ((g_state.flags & NB_FLAG_EXCLUSIVE_MOUSE) ? RIDEV_NOLEGACY : 0);
        devices[count].hwndTarget = g_state.window;
        ++count;
    }
    if (count == 0) {
        return;
    }
    if (!RegisterRawInputDevices(devices, count, sizeof(RAWINPUTDEVICE))) {
        SetLastErrorFromCode("RegisterRawInputDevices failed", GetLastError());
    }
}

void HandleHotkeyCheck(uint32_t vk, bool down) {
    if (!down || g_state.paused || g_state.hotkey_vk == 0) {
        return;
    }
    if (vk != g_state.hotkey_vk) {
        return;
    }
    bool ctrl_ok = ((g_state.hotkey_modifiers & NB_HOTKEY_CTRL) != 0) == g_state.ctrl_down;
    bool alt_ok = ((g_state.hotkey_modifiers & NB_HOTKEY_ALT) != 0) == g_state.alt_down;
    bool shift_ok = ((g_state.hotkey_modifiers & NB_HOTKEY_SHIFT) != 0) == g_state.shift_down;
    bool win_ok = ((g_state.hotkey_modifiers & NB_HOTKEY_WIN) != 0) == g_state.win_down;
    if (ctrl_ok && alt_ok && shift_ok && win_ok) {
        // Restore local input first, then tell the host. Any further events
        // are suppressed until the host restarts capture.
        RestoreLegacyInput();
        g_state.paused = true;
        EmitState(NB_STATE_RESTORED_BY_PANIC);
    }
}

void HandleKeyboard(const RAWKEYBOARD& keyboard) {
    const uint32_t vk = keyboard.VKey;
    if (vk == 0xFF) {
        return;  // fake key used to announce lost keys
    }
    const bool down = (keyboard.Flags & RI_KEY_BREAK) == 0;
    const bool extended = (keyboard.Flags & RI_KEY_E0) != 0;

    switch (vk) {
        case VK_CONTROL:
        case VK_LCONTROL:
        case VK_RCONTROL:
            g_state.ctrl_down = down;
            break;
        case VK_MENU:
        case VK_LMENU:
        case VK_RMENU:
            g_state.alt_down = down;
            break;
        case VK_SHIFT:
        case VK_LSHIFT:
        case VK_RSHIFT:
            g_state.shift_down = down;
            break;
        case VK_LWIN:
        case VK_RWIN:
            g_state.win_down = down;
            break;
        default:
            break;
    }

    if (g_state.paused) {
        return;
    }
    HandleHotkeyCheck(vk, down);
    if (g_state.paused) {
        return;  // the triggering key never reaches the host
    }

    const uint32_t code = (keyboard.MakeCode & 0xFF) | ((vk & 0xFF) << 8);
    Emit(NB_EVENT_KEY, code, down ? 1 : 0, extended ? 1 : 0);
}

void HandleMouse(const RAWMOUSE& mouse) {
    if (g_state.paused) {
        return;
    }
    // Relative movement only: absolute devices (drawing tablets) are ignored
    // rather than converted, because a wrong conversion would look like drift.
    if ((mouse.usFlags & MOUSE_MOVE_ABSOLUTE) == 0) {
        if (mouse.lLastX != 0 || mouse.lLastY != 0) {
            Emit(NB_EVENT_MOUSE_MOVE, 0, mouse.lLastX, mouse.lLastY);
        }
    }

    const USHORT flags = mouse.usButtonFlags;
    struct ButtonPair {
        USHORT down_flag;
        USHORT up_flag;
        uint32_t index;
    };
    static constexpr ButtonPair kButtons[] = {
        {RI_MOUSE_LEFT_BUTTON_DOWN, RI_MOUSE_LEFT_BUTTON_UP, 0},
        {RI_MOUSE_RIGHT_BUTTON_DOWN, RI_MOUSE_RIGHT_BUTTON_UP, 1},
        {RI_MOUSE_MIDDLE_BUTTON_DOWN, RI_MOUSE_MIDDLE_BUTTON_UP, 2},
        {RI_MOUSE_BUTTON_4_DOWN, RI_MOUSE_BUTTON_4_UP, 3},
        {RI_MOUSE_BUTTON_5_DOWN, RI_MOUSE_BUTTON_5_UP, 4},
    };
    for (const auto& button : kButtons) {
        if (flags & button.down_flag) {
            Emit(NB_EVENT_MOUSE_BUTTON, button.index, 1, 0);
        } else if (flags & button.up_flag) {
            Emit(NB_EVENT_MOUSE_BUTTON, button.index, 0, 0);
        }
    }
    if (flags & RI_MOUSE_WHEEL) {
        const int delta = static_cast<SHORT>(mouse.usButtonData);
        if (delta != 0) {
            Emit(NB_EVENT_MOUSE_WHEEL, 0, delta, 0);
        }
    }
}

LRESULT CALLBACK WindowProc(HWND window, UINT message, WPARAM wparam, LPARAM lparam) {
    switch (message) {
        case WM_INPUT: {
            BYTE buffer[sizeof(RAWINPUT) + 16];
            UINT size = sizeof(buffer);
            if (GetRawInputData(reinterpret_cast<HRAWINPUT>(lparam), RID_INPUT,
                                buffer, &size, sizeof(RAWINPUTHEADER)) == UINT_MAX) {
                return 0;
            }
            const RAWINPUT* input = reinterpret_cast<const RAWINPUT*>(buffer);
            if (input->header.dwType == RIM_TYPEKEYBOARD) {
                HandleKeyboard(input->data.keyboard);
            } else if (input->header.dwType == RIM_TYPEMOUSE) {
                HandleMouse(input->data.mouse);
            }
            return 0;
        }
        case WM_TIMER:
            if (wparam == kHeartbeatTimerId) {
                Emit(NB_EVENT_HEARTBEAT, 0, 0, 0);
                return 0;
            }
            break;
        case WM_ENDSESSION:
            // Logging off or shutting down: never leave the user without input.
            RestoreLegacyInput();
            g_state.paused = true;
            return 0;
        case WM_CLOSE:
            KillTimer(window, kHeartbeatTimerId);
            RestoreLegacyInput();
            if (!g_state.paused) {
                EmitState(NB_STATE_STOPPED);
            }
            DestroyWindow(window);
            return 0;
        case WM_DESTROY:
            PostQuitMessage(0);
            return 0;
        default:
            break;
    }
    return DefWindowProcW(window, message, wparam, lparam);
}

DWORD WINAPI CaptureThread(LPVOID) {
    WNDCLASSEXW window_class = {};
    window_class.cbSize = sizeof(window_class);
    window_class.lpfnWndProc = WindowProc;
    window_class.hInstance = GetModuleHandleW(nullptr);
    window_class.lpszClassName = kWindowClass;
    if (!RegisterClassExW(&window_class) &&
        GetLastError() != ERROR_CLASS_ALREADY_EXISTS) {
        SetLastErrorFromCode("RegisterClassExW failed", GetLastError());
        return 1;
    }

    // A hidden top-level window (not HWND_MESSAGE) is used because message-only
    // windows are not a supported target for RIDEV_INPUTSINK.
    HWND window = CreateWindowExW(0, kWindowClass, L"NthBridge Input", 0, 0, 0, 0, 0,
                                  nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
    if (!window) {
        SetLastErrorFromCode("CreateWindowExW failed", GetLastError());
        UnregisterClassW(kWindowClass, GetModuleHandleW(nullptr));
        return 1;
    }
    g_state.window = window;

    RegisterCaptureDevices();
    SetTimer(window, kHeartbeatTimerId, kHeartbeatIntervalMs, nullptr);
    EmitState(NB_STATE_STARTED);

    MSG message;
    while (GetMessageW(&message, nullptr, 0, 0) > 0) {
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }

    RestoreLegacyInput();
    g_state.window = nullptr;
    UnregisterClassW(kWindowClass, GetModuleHandleW(nullptr));
    return 0;
}

}  // namespace

extern "C" {

int nb_start(const nb_config* config) {
    if (config == nullptr || config->struct_size != sizeof(nb_config)) {
        SetLastError("nb_start: configuration structure mismatch");
        return -1;
    }
    if (g_state.running.load()) {
        SetLastError("nb_start: capture already running");
        return -2;
    }
    if (config->ring_capacity == 0 || config->ring_capacity > NB_MAX_CAPACITY) {
        SetLastError("nb_start: invalid ring capacity");
        return -3;
    }
    if (!g_error_lock_ready) {
        InitializeCriticalSection(&g_error_lock);
        g_error_lock_ready = true;
    }

    LARGE_INTEGER frequency;
    QueryPerformanceFrequency(&frequency);
    g_state.qpc_frequency = static_cast<uint64_t>(frequency.QuadPart);

    g_state.capacity = config->ring_capacity;
    g_state.ring_bytes =
        NB_RING_HEADER_SIZE + static_cast<size_t>(config->ring_capacity) * sizeof(nb_event);

    g_state.mapping = CreateFileMappingW(
        INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE,
        static_cast<DWORD>(g_state.ring_bytes >> 32),
        static_cast<DWORD>(g_state.ring_bytes & 0xFFFFFFFF), config->mapping_name);
    if (!g_state.mapping) {
        SetLastErrorFromCode("CreateFileMappingW failed", GetLastError());
        return -4;
    }
    g_state.ring = static_cast<nb_ring_header*>(
        MapViewOfFile(g_state.mapping, FILE_MAP_ALL_ACCESS, 0, 0, g_state.ring_bytes));
    if (!g_state.ring) {
        SetLastErrorFromCode("MapViewOfFile failed", GetLastError());
        CloseHandle(g_state.mapping);
        g_state.mapping = nullptr;
        return -5;
    }
    std::memset(g_state.ring, 0, NB_RING_HEADER_SIZE);
    g_state.ring->magic = NB_RING_MAGIC;
    g_state.ring->version = NB_RING_VERSION;
    g_state.ring->capacity = g_state.capacity;
    g_state.ring->qpc_frequency = g_state.qpc_frequency;
    g_state.ring->flags = config->flags;

    g_state.wake_event = CreateEventW(nullptr, FALSE, FALSE, config->event_name);
    if (!g_state.wake_event) {
        SetLastErrorFromCode("CreateEventW failed", GetLastError());
        return -6;
    }

    g_state.flags = config->flags;
    g_state.hotkey_vk = config->hotkey_vk;
    g_state.hotkey_modifiers = config->hotkey_modifiers;
    g_state.paused = false;
    g_state.ctrl_down = g_state.alt_down = g_state.shift_down = g_state.win_down = false;

    g_state.thread = CreateThread(nullptr, 0, CaptureThread, nullptr, 0, &g_state.thread_id);
    if (!g_state.thread) {
        SetLastErrorFromCode("CreateThread failed", GetLastError());
        return -7;
    }
    if (SetThreadPriority(g_state.thread, THREAD_PRIORITY_TIME_CRITICAL) == 0) {
        SetThreadPriority(g_state.thread, THREAD_PRIORITY_HIGHEST);
    }
    g_state.running = true;
    g_state.ring->running = 1;
    return 0;
}

int nb_stop(void) {
    if (!g_state.running.load()) {
        return 0;
    }
    // The window is created asynchronously by the capture thread.
    for (int attempt = 0; attempt < 200 && g_state.window == nullptr; ++attempt) {
        Sleep(1);
    }
    if (g_state.window != nullptr) {
        PostMessageW(g_state.window, WM_CLOSE, 0, 0);
    }
    if (g_state.thread) {
        WaitForSingleObject(g_state.thread, 3000);
        CloseHandle(g_state.thread);
        g_state.thread = nullptr;
    }
    // Local input is restored by the capture thread (WM_CLOSE and thread exit
    // both call RestoreLegacyInput); Raw Input registration must not be touched
    // from this thread, which does not own the window.
    g_state.running = false;
    if (g_state.ring) {
        g_state.ring->running = 0;
    }
    if (g_state.wake_event) {
        SetEvent(g_state.wake_event);
        CloseHandle(g_state.wake_event);
        g_state.wake_event = nullptr;
    }
    if (g_state.ring) {
        UnmapViewOfFile(g_state.ring);
        g_state.ring = nullptr;
    }
    if (g_state.mapping) {
        CloseHandle(g_state.mapping);
        g_state.mapping = nullptr;
    }
    return 0;
}

int nb_is_running(void) { return g_state.running.load() ? 1 : 0; }

uint64_t nb_qpc_frequency(void) {
    if (!g_state.qpc_frequency) {
        LARGE_INTEGER frequency;
        QueryPerformanceFrequency(&frequency);
        g_state.qpc_frequency = static_cast<uint64_t>(frequency.QuadPart);
    }
    return g_state.qpc_frequency;
}

const char* nb_last_error(void) { return g_last_error; }

uint32_t nb_event_size(void) { return static_cast<uint32_t>(sizeof(nb_event)); }

uint32_t nb_header_size(void) { return NB_RING_HEADER_SIZE; }

}  // extern "C"
