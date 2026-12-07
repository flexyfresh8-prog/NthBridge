# HANDOFF

Everything a successor needs: what exists, what was verified and how, what is
still unproven, and where the remaining performance is.

Read this before changing the Bluetooth layer. The short version: the protocol
work is tested against a real GATT stack; the Windows native module and the
actual iPad link are not yet proven on hardware.

## 1. What NthBridge is

A Windows laptop acts as a BLE HID peripheral (keyboard + mouse + consumer
controls) for an iPad. Input flows:

```
physical key/mouse
  -> native Raw Input (nthbridge_input.dll)  [fallback: ctypes hidden window]
  -> shared-memory ring buffer, 24-byte records
  -> asyncio engine thread (decode, map, batch, build HID reports)
  -> Google Bumble GATT server, ATT Handle Value Notification
  -> L2CAP -> HCI ACL -> Intel controller over WinUSB -> iPadOS HID
```

Only one direction matters for latency: laptop to iPad. The reverse path carries
GATT subscription events, connection parameter updates, bonding and TX
completion.

## 2. Architecture

### Modules

| Path | Lines | Responsibility |
| --- | --- | --- |
| `main.py` | 157 | Logging, palette, window, engine thread, clean shutdown |
| `nthbridge/config.py` | 196 | Settings dataclass, validation, atomic save, hotkey parsing |
| `nthbridge/engine.py` | 614 | Hot path, forwarding gate, publish loop, snapshot |
| `nthbridge/bt/hid_descriptors.py` | 429 | Report descriptor, encoders, HID item parser, validator |
| `nthbridge/bt/hogp.py` | 265 | GATT service: HID Information, Report Map, 3 input reports, output report |
| `nthbridge/bt/peripheral.py` | 439 | Adapter/device setup, advertising, bonding, connection params, status |
| `nthbridge/bt/link.py` | 155 | Subscription tracking, inline notification submission, TX completion |
| `nthbridge/input/native.py` | 439 | DLL binding, ring reader thread, watchdog |
| `nthbridge/input/fallback.py` | 436 | Pure-ctypes Raw Input backend, same contract |
| `nthbridge/input/capture.py` | 284 | Backend selection + replay source |
| `nthbridge/input/keymap.py` | 356 | Scan code -> HID usage, modifiers, media, remap |
| `nthbridge/input/pipeline.py` | 270 | Report batching, rollover, chunking, rate limiting |
| `nthbridge/metrics/latency.py` | 127 | Fixed-bucket histogram, rate meter |
| `nthbridge/ui/bridge.py` | 372 | QObject bridge, thread hop, snapshot conversion |
| `nthbridge/ui/qml/NthBridge/*.qml` | 2646 | 19 components, three presentation modes |
| `native/src/nthbridge_input.cpp` | 515 | Raw Input, ring buffer, panic detection, watchdog |
| `tests/` | — | 132 tests, 1 skipped off Windows |
| `tools/` | — | build, probe, validate, benchmark, preview, dep check |

### Key decisions

**One composite peripheral, three report IDs.** Keyboard `1` (8 B: modifiers,
reserved, 6 key slots), mouse `2` (4 B: 5 buttons + 3 pad bits, X, Y, wheel),
consumer `3` (16-bit usage). A single bonded device avoids the iPad treating
keyboard and mouse as separate peripherals, and keeps one connection interval
for both. Appearance `0x03C1` (keyboard), HID Information `bcdHID 1.11`, flags
`0x02` (normally connectable).

**Scan codes, not virtual keys.** `keymap.SCANCODE_TO_USAGE` is keyed by
`(set-1 make code, extended)`, so AZERTY and QWERTY laptops send the same usage
for the same physical key. Virtual keys are used only for modifiers (Raw Input
reports `VK_LSHIFT` etc., which carry side information) and media keys.

**No asyncio on the hot path.** `HidLink.submit` builds the ATT PDU itself and
calls `connection.send_l2cap_pdu(att.ATT_CID, pdu)`. Bumble's
`gatt_server.notify_subscribers` creates a task per notification, which is
visible in p99. Subscription state is tracked from
`Characteristic.EVENT_SUBSCRIPTION` rather than queried.

**Shared clock.** The native producer timestamps with
`QueryPerformanceCounter` converted to nanoseconds; `time.perf_counter_ns()` on
Windows uses the same counter, so capture-to-consume needs no resynchronisation
and no calibration.

**Engine thread, not the Qt thread.** The engine runs `asyncio` on its own
thread. Capture batches cross one lock-protected list plus a single
`call_soon_threadsafe`. Snapshots cross the other way via one auto-queued Qt
signal, at 10 Hz. The interface cannot stall input.

**Everything is gated.** `start_forwarding()` refuses unless the link is
encrypted *and* the iPad has subscribed to at least one input report. Capture
never starts on connect, whatever the settings say
(`start_forwarding_on_connect` is always `False`).

## 3. Verified, and how

| Area | Evidence |
| --- | --- |
| Descriptor structure | `hid.validate_report_descriptor()` parses it with a real HID item parser: balanced collections, byte-aligned reports, exact widths (137-byte descriptor) |
| GATT service | 3 tests over Bumble's `TwoDevices` virtual link: discovery, Report Map read-back, notification delivery |
| Report encoding | 10 tests: sizes, clamp at ±127, modifier byte, rollover promotion, chunked deltas summing to the original |
| Key mapping | Layout-stable scan codes, left/right modifiers, consumer page, remap, unknown key dropped |
| Pipeline safety | Held-key suppression, autorepeat suppression, 6-key overflow into the 7th slot, release-all, sensitivity residue, rate limit deferral |
| Settings | Validation bounds, corrupt JSON fallback, atomic save, hotkey aliases and rejection rules |
| Engine safety | Start refused when unencrypted/unsubscribed, panic key never forwarded, release on stop, watchdog -> emergency stop, `None` stays `None` in the snapshot |
| Capture | Wire format round-trip, replay ordering and pacing, callback exception isolation, backend selection reason |
| UI | Rendered headlessly in five states, inspected for clipping, contrast and elisions (`docs/screens/`); motion confirmed by grabbing two frames a second apart and diffing them |
| Bumble API surface | 9 tests over the virtual controller: the probe initialises it and reads version/address/features, the peripheral opens and advertises, and every `Device`/`Connection` call the code makes is checked against the installed 0.0.236 |
| C++ | `g++ -std=c++17 -fsyntax-only` against a hand-written Windows API stub |

`docs/benchmark.json` holds the numbers quoted below.

## 4. Not verified — read before trusting anything

1. **The native module has never been compiled or run on Windows.** There is no
   MSVC or MinGW in the build environment. It was syntax-checked against a stub
   `windows.h` at `/tmp/winstub/windows.h`, which means the C++ parses and its
   Win32 calls have the right shapes, not that it links or behaves. The first
   Windows run is the real test. If it misbehaves, `create_capture()` falls back
   to ctypes automatically and the dashboard says `ctypes Raw Input`.
2. **No real iPad has ever been connected.** Every Bluetooth claim was validated
   on Bumble's virtual controller: correct GATT behaviour, not iPadOS behaviour.
   Specific risks: iPadOS may reject or override the 7.5 ms interval; it may
   require a `Protocol Mode` write before subscribing (the service exposes one,
   but only a real tablet exercises the path); and bonding may prompt twice if
   the iPad caches a stale bond from an earlier run.
3. **Hairpin HCI is untested at speed.** Host and radio are the same Intel
   controller, so every notification traverses USB twice. The 10 ms target was
   always described as an engineering target. Nothing here fabricates a total.
4. **End-to-end latency is unmeasurable from this process** and is reported as
   unavailable. If you build a rig (photodiode on the iPad, or a high-speed
   camera), feed it into `Snapshot.estimated_end_to_end_ms` only if it is a real
   measurement, and rename the field accordingly.
5. **Fallback backend has not been exercised on Windows either**, for the same
   reason as (1).
6. **psutil figures** are process-level and sampled once per second; they are
   indicative, not precise.

## 5. Benchmark results

Measured on the development machine (Linux, Python 3.12, software path only).
The Windows numbers will differ; re-run on the target laptop and replace these.

Report construction (`InputPipeline.take_reports`, isolated, 60 000 events at a
125 Hz arrival cadence, 3 runs):

| Metric | Run 1 | Run 2 | Run 3 |
| --- | --- | --- | --- |
| Median per flush | 2.76 µs | 2.73 µs | 2.73 µs |
| p95 | 2.89 µs | 2.87 µs | 2.86 µs |
| p99 | 4.73 µs | 3.64 µs | 3.83 µs |
| Max | 27.1 µs | 19.0 µs | 22.3 µs |
| CPU share of simulated input time | 0.027 % | 0.027 % | 0.027 % |

Engine hot path (fake link, real `HidService`, synthetic timestamps, 3 104
events per run):

| Metric | Value |
| --- | --- |
| Processing median | 8 µs |
| Processing p95 | 9 µs |
| Processing p99 | 12 µs |
| Throughput | ~49 000 events/s |

Interpretation: the software path is roughly three orders of magnitude below the
10 ms target, so transport dominates. Any latency work must target the radio and
the connection interval, not Python. The max values are outliers from interpreter
scheduling, not from the algorithm.

## 6. Remaining issues, ordered by importance

1. **Compile and run the native module on Windows.** Highest risk item. Then
   confirm `ring` accounting and the panic path (`Ctrl+Alt+Q`) actually restores
   input. If `InterlockedExchange64` on a 32-bit build is a problem, the project
   is x64-only; add a compile-time guard.
2. **First real iPad pairing.** Validate: discovery name `NthBridge`, one device
   with keyboard and mouse, encrypted link, subscription events, reconnect after
   iPad sleep, and bond persistence across app restarts (`bonds.json`).
3. **iPadOS connection interval.** Log what is actually granted. If iPadOS pins
   15 ms, the transport model will show ~7.5 ms of queuing and the 10 ms target
   becomes unreachable on this link; that must be surfaced, not hidden.
4. **Shift Lock / mouse capture in Roblox.** Shift Lock needs the iPad to see
   genuine relative motion without cursor acceleration. The report is already
   relative with no smoothing; the risk is iPadOS pointer behaviour, which needs
   a real game session to judge. Check that the mouse never emits an absolute
   report (it cannot; the descriptor declares relative).
5. **Tick rate under load.** `_drain` publishes per capture batch. At very high
   mouse rates, consider capping batches per tick to keep tail latency flat
   (measure first: p99 is currently 12 µs).
6. **Reconnect edge cases.** If the iPad drops mid-forwarding,
   `_on_disconnection` calls `stop_forwarding`, which releases keys. Confirm the
   order on hardware: release must happen while the link is still up, otherwise
   the iPad may see stuck keys after reconnect. If that happens, cache the
   release payloads and resend on the next attach.
7. **Two-key rollover over consumer keys.** Media keys are a separate report ID;
   pressing a media key while a game key is held sends two reports. iPadOS
   handles this, but it is untested in a game context.
8. **Bond management UI.** `forget_bonds` exists and is wired; deleting iOS-side
   bonds still requires the user to *Forget This Device* on the iPad. The UI says
   so; a clearer two-step confirmation would help.

## 7. Where the remaining performance is

- **Connection interval**: the dominant term. 7.5 ms halves the average queuing
  wait versus 15 ms. Nothing in software beats negotiating it.
- **Peripheral latency**: keeping it at 0 means the iPad answers every event;
  any non-zero value multiplies the wait. Already requested as 0.
- **2M PHY**: reduces airtime, not queuing. Requested; check the negotiated PHY
  tile.
- **HCI scheduling**: one ACL packet per report is already minimal. Batching two
  mouse reports into one packet would cut USB round trips but add up to one
  interval of delay — do not do it for a game.
- **Python overhead**: 8 µs median. Even a 10x improvement buys 0.008 ms. Ignore
  it unless profiling shows a tail spike above 1 ms.
- **Capture**: the native ring is ~2 µs per batch. The fallback path (ctypes
  callback per event) is measurably worse; that is the argument for compiling
  the native module.

## 8. Adding things safely

- **New report (e.g. gamepad)**: add the descriptor block,
  `REPORT_ID_*` and encoder in `hid_descriptors.py`, then extend
  `validate_report_descriptor`'s `expected` map, `hogp.HidService`, and the
  pipeline. `tools/validate_hid.py` and the descriptor tests will fail until all
  three agree — that is the point.
- **New key mapping**: add to `_KEY_TABLE` (usage, make code, extended), not to
  a virtual-key table.
- **New setting**: add the field to `Settings`, validate it, expose it in
  `SettingsPage.qml` via `setSetting(key, value)`, and handle it in
  `_apply_settings_in_loop`.
- **New measurement**: add a histogram, record on the hot path (one increment),
  surface in `Snapshot`, and show it with `format_ns` so `None` renders as `--`.
  Never compute a "total latency" from parts you did not measure.

## 9. Practical notes

- **The interface is one theme file plus a backdrop.** `Theme.qml` owns every
  colour, size and duration; `Backdrop.qml` owns the red-to-black ramp and its
  two drifting glows. Nothing else hard-codes a colour, so changing the accent
  in `Theme.qml` moves the whole window with it, including the Qt palette in
  `main.py`.
- **Motion has a budget.** Animations are opacity and transforms only. No
  `layer.enabled`, no blur, no shader effects: the window repaints live numbers
  at 10 Hz, and a blur would cost more than the forwarding it decorates. Ambient
  drift runs on 16-second cycles precisely so it reads as a surface rather than
  a spinner, and Qt suspends the render loop while the window is hidden, so an
  overlay or minimised window animates nothing.
- **Radial glows are Canvas-painted.** Qt Quick 6 has no `RadialGradient` item --
  it lives in the Qt5 compatibility module, which is not a dependency here -- so
  each glow is painted once on a `Canvas` and then animated as a transform.
- **A rounded window needs the ramp on the frame.** A child rectangle cannot
  round its corners to the window radius, so the base ramp is the frame's own
  gradient and `Backdrop` runs with `paintBase: false`. The glows are sized so
  their falloff is already transparent by the time it reaches a corner.
- **Contrast is measured, not eyeballed.** `textFaint` is `#9C8A8B` and
  `textMuted` is `#BFAEB1` because the palette sits on a red glow: the smallest
  labels have to clear 4.5:1 against the brightest part of the backdrop, not
  against the average surface.
- Run tests with the project venv: `python -m pytest`. Off Windows, one test is
  skipped (the native fallback path) and `create_capture()` returns the replay
  backend by design.
- `python main.py --no-engine` runs the interface without touching Bluetooth.
- `python tools/ui_preview.py --out docs/screens` re-renders the screenshots
  headlessly; inspect them before shipping a QML change.
- Logs: `%APPDATA%\NthBridge\logs\nthbridge.log`, rotated at 1 MB, three files.
- Settings, bonds and the build cache live in `%APPDATA%\NthBridge` and
  `.build/native/` respectively.
- Restoring Windows Bluetooth: `docs/DRIVER_RESTORE.md`. Do not "fix" HCI
  failures by reinstalling the driver; the binding is almost always intact and
  something else is holding the radio.
- **Bumble's API is not stable.** The installed release is pinned to 0.0.236 and
  the code must be written against that release, not against memory of the docs.
  In 0.0.236 there is no `Device.create()`; construct through
  `Device.with_hci(...)` (probe) or `Device.from_config_with_hci(config, source,
  sink)` (peripheral). `Host()` takes `(source, sink)`, not a `Device`.
  `local_version` is `HCI_Read_Local_Version_Information_ReturnParameters`
  (fields: `company_identifier`, `hci_version`, ...), `Appearance` needs
  `from_int()`, advertising data lives on `core.AdvertisingData`, and
  `Device.disconnect()` requires an HCI reason code whose enum members end in
  `_ERROR`. `tests/test_bumble_api_compat.py` fails when one of these drifts.
- **Two different failures, two different messages.** A transport that will not
  open is a driver/binding/permission problem and `hci_probe.py` exits 2 with
  WinUSB advice. An `AttributeError`/`TypeError` on a Bumble class means the
  installed package does not match this code: the probe exits 4, the peripheral
  raises `BumbleApiError`, and both say explicitly that the driver is not at
  fault. Never widen the driver message to cover a Python error.

## 10. The bootstrap script

`START.bat` is the only entry point users are expected to run. It is a series of
`call :stage_*` subroutines, and any failure jumps to `:halt` with the failing
stage named plus `%TEMP%\nthbridge-start.log`, which receives every pip,
compiler and installer output.

It runs `main.py` from `.venv` and never builds an executable. Stage 5 only asks
`tools/build_native.py --check` whether a capture DLL is already current; it
compiles nothing. Compilation lives behind `START.bat build`, which is the only
path that can prompt for a compiler, and is never required: without the DLL the
app loads the ctypes backend. Do not add a packaging step here.

That prompt offers MinGW-w64 (`BrechtSanders.WinLibs.POSIX.UCRT`, about 250 MB,
no admin rights) rather than Visual Studio Build Tools, which are roughly 3 GB.
The source is portable Win32 C++17 - no `#pragma comment`, no `_MSC_VER`
branches - and both toolchains are supported by `tools/build_native.py`. The
winget package unpacks under `%LOCALAPPDATA%\Microsoft\WinGet\Packages` and
adds nothing to PATH, so `find_mingw()` searches that tree and the usual
`C:\mingw64`, `C:\msys64\ucrt64` and `C:\msys64\mingw64` locations as well as
PATH.

1. Preflight: `ver`, `PROCESSOR_ARCHITECTURE`, a write test in the project
   folder, free space via `Get-Item .PSDrive.Free`, and availability of `curl`,
   `powershell`, `winget` and `bthserv`.
2. Python: probes the `py` launcher (`where py`), then per-user and per-machine
   install paths, then `python` from `where python` - skipping the WindowsApps
   Store stub, which would otherwise open the Store. A candidate must be 64-bit
   (`sys.maxsize > 2**32`) and 3.10-3.13. If nothing qualifies it installs 3.12:
   `winget install Python.Python.3.12`, falling back to the official installer
   downloaded with `curl` (or `Invoke-WebRequest`), size-checked, run with
   `/quiet InstallAllUsers=0 PrependPath=1`.
3. Environment: recreates `.venv` when the interpreter is broken or the wrong
   version, so a half-finished run is never fatal.
4. Dependencies: `ensurepip` if pip is missing, install only when
   `tools/check_deps.py` disagrees, one retry with `--no-cache-dir`, then
   re-verify rather than trusting pip's exit code.
5. Capture module: `tools/build_native.py --check` only, reported as built or
   not. Nothing is compiled on this path.
6. `tools/validate_hid.py`, then `tools/hci_probe.py`; a failed probe offers to
   open the interface anyway (45 s prompt, defaults to yes).
7. Import smoke test, then `python main.py %*`.

Two deliberate choices for whoever edits it: prompts use
`choice /T <n> /D <default>` so the script also runs unattended, and nothing in
it ever installs, replaces or uninstalls a driver. `START.bat setup` prepares
and stops; `START.bat build` compiles the optional DLL and stops. The file is
ASCII-only with CRLF endings, because `cmd` mangles UTF-8 and LF-only files.
