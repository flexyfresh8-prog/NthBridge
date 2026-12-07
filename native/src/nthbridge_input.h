/*
 * NthBridge native input capture - public C interface.
 *
 * The module owns a thread with a hidden window that receives WM_INPUT from
 * Raw Input and publishes fixed-size events into a named shared-memory ring.
 * Nothing is ever injected back into the system, so a synthetic-input feedback
 * loop cannot occur.
 */
#ifndef NTHBRIDGE_INPUT_H
#define NTHBRIDGE_INPUT_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#if defined(_WIN32)
#  define NB_EXPORT __declspec(dllexport)
#else
#  define NB_EXPORT
#endif

/* Event kinds - must match nthbridge/input/events.py */
enum {
    NB_EVENT_KEY = 1,
    NB_EVENT_MOUSE_BUTTON = 2,
    NB_EVENT_MOUSE_MOVE = 3,
    NB_EVENT_MOUSE_WHEEL = 4,
    NB_EVENT_CAPTURE_STATE = 5,
    NB_EVENT_HEARTBEAT = 6
};

/* Capture states - must match CaptureState in events.py */
enum {
    NB_STATE_STOPPED = 0,
    NB_STATE_STARTED = 1,
    NB_STATE_RESTORED_BY_PANIC = 2,
    NB_STATE_RESTORED_BY_WATCHDOG = 3,
    NB_STATE_DEVICE_ERROR = 4
};

/* Configuration flags */
enum {
    NB_FLAG_KEYBOARD = 1u << 0,
    NB_FLAG_MOUSE = 1u << 1,
    NB_FLAG_EXCLUSIVE_KEYBOARD = 1u << 2, /* suppress local keyboard input */
    NB_FLAG_EXCLUSIVE_MOUSE = 1u << 3     /* suppress local mouse input   */
};

/* Hotkey modifier mask */
enum {
    NB_HOTKEY_CTRL = 1u << 0,
    NB_HOTKEY_ALT = 1u << 1,
    NB_HOTKEY_SHIFT = 1u << 2,
    NB_HOTKEY_WIN = 1u << 3
};

#pragma pack(push, 8)

typedef struct nb_event {
    uint64_t timestamp_ns; /* QueryPerformanceCounter, nanoseconds */
    uint32_t kind;
    uint32_t code;
    int32_t value1;
    int32_t value2;
} nb_event;

typedef struct nb_ring_header {
    uint32_t magic;
    uint32_t version;
    uint32_t capacity;   /* entries */
    uint32_t dropped;
    volatile int64_t head; /* producer index, total events written */
    volatile int64_t tail; /* consumer index, total events read    */
    uint64_t qpc_frequency;
    uint32_t running;
    uint32_t flags;
    /* nb_event events[capacity] follows immediately */
} nb_ring_header;

#pragma pack(pop)

#define NB_RING_MAGIC 0x4E425231u /* 'NBR1' */
#define NB_RING_VERSION 1u
#define NB_RING_HEADER_SIZE 48u
#define NB_MAX_CAPACITY (1u << 20)

typedef struct nb_config {
    uint32_t struct_size;
    uint32_t flags;
    uint32_t hotkey_vk;
    uint32_t hotkey_modifiers;
    uint32_t ring_capacity;
    const wchar_t* mapping_name;
    const wchar_t* event_name;
} nb_config;

/* Start capturing. Returns 0 on success, negative on failure. */
NB_EXPORT int nb_start(const nb_config* config);

/* Stop capturing and restore local input. Idempotent. */
NB_EXPORT int nb_stop(void);

/* 1 while the capture thread is running. */
NB_EXPORT int nb_is_running(void);

/* QueryPerformanceFrequency, cached at first use. */
NB_EXPORT uint64_t nb_qpc_frequency(void);

/* Human-readable description of the last failure. */
NB_EXPORT const char* nb_last_error(void);

/* Size of nb_event / nb_ring_header as compiled, for ABI validation. */
NB_EXPORT uint32_t nb_event_size(void);
NB_EXPORT uint32_t nb_header_size(void);

#ifdef __cplusplus
}
#endif

#endif /* NTHBRIDGE_INPUT_H */
