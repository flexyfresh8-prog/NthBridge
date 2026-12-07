# NthBridge

Your Windows laptop becomes a native Bluetooth keyboard and mouse for your iPad.
The iPad sees a standard Bluetooth LE HID device called **NthBridge**. There is
no app to install on the iPad, no remote desktop, no screen streaming and no
extra hardware: the laptop's own Intel Bluetooth controller talks directly to
the tablet through [Google Bumble](https://google.github.io/bumble/).

![Dashboard](docs/screens/dashboard.png)

## What it does

- Composite HID over GATT peripheral: keyboard, five-button mouse and consumer
  media keys in one bonded device, with a correct report descriptor.
- Paired, encrypted, bonded and auto-reconnecting link to iPadOS.
- 8-byte keyboard reports with modifiers, six-key rollover and held keys; 4-byte
  relative mouse reports with buttons, X/Y and wheel.
- Native Windows Raw Input capture through a small C++ module, with a pure
  Python fallback when no compiler is present.
- Live latency measurement: capture-to-consume, processing, HCI submission and
  controller TX completion. Every number is measured or shown as unavailable.
- Ctrl + Alt + Q restores local input immediately, from either the native layer
  or the engine.

## Requirements

| Item | Requirement |
| --- | --- |
| Laptop OS | Windows 10/11 x64 |
| Python | 3.11 – 3.13, 64-bit (3.12 recommended; START.bat installs it) |
| Bluetooth | Intel controller reachable over HCI, LE 4.0+ with encryption |
| Driver | WinUSB bound to the controller (already configured on this machine) |
| iPad | iPadOS 15 or newer, Bluetooth on |

The controller is used through WinUSB so Bumble can speak HCI directly instead
of going through the Windows Bluetooth stack. This is why Windows' own Bluetooth
radio must be released while NthBridge is forwarding.

## Quick start

1. Double-click `START.bat`. It prepares the machine by itself: it installs
   Python if it is missing, builds the isolated environment, installs the pinned
   packages and checks the controller. The first run takes a few minutes, later
   runs take seconds.
2. On the iPad: **Settings → Bluetooth**, then select **NthBridge**.
3. Accept the pairing prompt on both devices.
4. Wait for the dashboard to say *hardened link* and *iPad … subscribed*, then
   press **Start forwarding**.
5. Play. Press **Ctrl + Alt + Q** any time to get the laptop keyboard back.

After the first pairing the iPad reconnects on its own. NthBridge always waits
for an explicit *Start forwarding* click: input capture never starts by itself.

### What START.bat does

In order, each stage printing what it found:

| Stage | Work |
| --- | --- |
| 1 | Preflight: Windows version, 64-bit, folder writable, free space, `curl`, `powershell`, `winget`, Bluetooth service |
| 2 | Find a 64-bit Python 3.11–3.13; if none, install 3.12 via `winget`, else the official installer |
| 3 | Create `.venv`, rebuilding it automatically if it is broken or stale |
| 4 | Install the pinned packages, retry once without the cache, then verify them with `tools/check_deps.py` |
| 5 | Report whether a compiled capture module exists; compiles nothing |
| 6 | Validate the report descriptor, then probe the controller over HCI |
| 7 | Run `main.py` |

Nothing is ever packaged into an executable. `START.bat` runs `main.py` from
`.venv` directly, every time, so there is no build step to wait for and no stale
binary to explain behaviour.

`START.bat setup` prepares everything and stops without opening the window.
`START.bat build` compiles the optional native capture DLL; that is the only
path that compiles anything, and it is never required — the app runs on the
ctypes backend without it.

The module is plain Win32 C++17 with no MSVC-only code, so any of these build it:

| Toolchain | Size | Notes |
| --- | --- | --- |
| MinGW-w64 via winget | about 250 MB | `winget install BrechtSanders.WinLibs.POSIX.UCRT`, no admin rights; what `START.bat build` offers |
| Visual Studio Build Tools, VCTools workload | about 3 GB | Only worth it if you already have Visual Studio |
| Nothing | 0 | The ctypes backend runs everything; slower per event, still far inside budget | Prompts time out on their own, so both also work unattended. The driver is
never installed, replaced or removed: stage 6 only opens the WinUSB handle that
is already bound.

### Manual start

```powershell
.venv\Scripts\activate
python main.py
```

Useful flags: `--mode minimal`, `--mode overlay`, `--no-engine` (interface only),
`--verbose`.

## The interface

| Mode | Purpose |
| --- | --- |
| Full | Dashboard, settings and diagnostics, with the sidebar |
| Minimal | No sidebar, compact cards; everything still visible |
| Overlay | 380×150 always-on-top strip with p95, report rate and interval |

The interface runs in the Qt main thread and the engine in its own asyncio
thread; they exchange one immutable snapshot per 100 ms. Nothing the interface
does — animations, graph redraws, resizing — can block the input path.

## Settings worth knowing

- **Sensitivity** multiplies raw relative deltas; sub-pixel residue is carried,
  never rounded away.
- **Report rate limit** caps how often coalesced mouse motion is sent. `off`
  sends every delta as it arrives. Motion is deferred, never dropped.
- **Optimise for latency** asks for the 7.5 ms interval ladder and 2M PHY. These
  are requests: the iPad decides what it grants, and the dashboard shows what was
  actually negotiated.
- **Remapped keys** accepts names such as `caps_lock → escape`.
- **Emergency shortcut** must include Ctrl and Alt.

## Measurements, honestly

| Number | What it means |
| --- | --- |
| Capture → consume | Native event timestamp to the engine reading it, one QPC clock |
| Processing | Decode, key lookup, report construction, hand-off to Bumble |
| HCI submission | Event timestamp to the ACL packet being handed to the stack |
| Controller TX | Number-of-Completed-Packets events; delivery to the radio |
| Transport (model) | `interval × (0.5 + peripheral latency)`; queuing only |
| End-to-end | Unavailable: it needs a sensor on the iPad, so it is never invented |

HCI submission is **not** total input latency and is never labelled as such.
Radio airtime, the connection interval wait and iPadOS handling are outside what
this process can observe.

## Measuring it yourself

```powershell
python tools\bench_pipeline.py --events 60000 --repeat 3
python tools\validate_hid.py --verbose
python tools\hci_probe.py
```

`bench_pipeline.py` reports software-path timings only, `validate_hid.py` checks
the descriptor against the encoders and the GATT wiring, and `hci_probe.py`
confirms the controller answers over HCI without pairing anything.

Indicative result from the development machine (Linux, software path only):

- report construction: median **2.7 µs**, p99 **4.1 µs** per flush
- engine hot path: median **8 µs**, p99 **12 µs** per batch
- measured CPU share of the input path: **0.027 %**

See `docs/benchmark.json` for the full run. These are software costs; the ~10 ms
transport target depends on the interval iPadOS grants, which is measured live
on the dashboard rather than promised here.

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `HCI probe failed` (transport) | Windows Bluetooth still owns the radio, or another NthBridge is running. Turn Windows Bluetooth off and retry. The probe only mentions WinUSB when the transport itself would not open. |
| `HCI probe failed` mentioning a missing API | The installed Bumble is not the pinned `0.0.236`, so the code and the library disagree. This is a Python package mismatch, not a driver fault: run `START.bat setup`. Do not reinstall the driver. |
| iPad pairs but nothing types | The iPad has not subscribed to reports yet. Toggle Bluetooth on the iPad and reconnect; the dashboard says *subscribed* when ready. |
| Keys arrive late or stutter | Check the negotiated interval and PHY on the dashboard. Edit the iPad's Wi-Fi/BT coexistence by disabling Low Power Mode; keep the laptop close. |
| Mouse feels too slow | Raise sensitivity; `1.00x` means raw deltas unchanged. |
| Fallback capture shown | No MSVC/MinGW found, so the ctypes backend is in use. Run `START.bat build` to add the native module; a 250 MB MinGW is enough. |

Logs live in `%APPDATA%\NthBridge\logs\nthbridge.log`.

## Privacy

No telemetry, no keystroke logging, no network sockets during runtime, no
background service, no elevated privileges. Only the bonded iPad receives input,
and only while forwarding is on.

## Tests

```powershell
.venv\Scripts\python -m pytest
```

132 tests cover descriptor parsing, report encoding, key mapping, rollover,
mouse chunking, rate limiting, settings persistence, hotkey parsing, capture
backends, and the safety guarantees (gated start, panic swallowing, release on
stop, heartbeat and watchdog handling). Three of them exercise the real GATT
server over Bumble's virtual controller link; the API-compatibility tests drive the
HCI probe and the peripheral against that same virtual controller and assert that
a missing Bumble attribute is reported as an API mismatch rather than a driver
fault.

## Layout

```
START.bat                 preflight, Python install, env, deps, build, probe, launch
main.py                   entry point and window setup
native/src/               C++ Raw Input capture module (shared-memory ring)
nthbridge/bt/             HID descriptors, HOGP service, peripheral, link
nthbridge/input/          capture backends, key mapping, report pipeline
nthbridge/metrics/        histograms and rate meters
nthbridge/ui/             Qt bridge and QML interface
tests/                    automated tests
tools/                    build, probe, validate, benchmark, UI preview
docs/                     driver restore guide, screenshots, benchmark data
```

## Driver, bonds and restoring Windows Bluetooth

NthBridge never installs or replaces a driver. WinUSB is already bound to the
controller; the app only opens it. To hand the controller back to Windows, or to
re-check the WinUSB binding, see [docs/DRIVER_RESTORE.md](docs/DRIVER_RESTORE.md).

Architecture notes and the current state of the work are in
[HANDOFF.md](HANDOFF.md).
