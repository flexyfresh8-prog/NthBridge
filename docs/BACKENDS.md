
# NthBridge connection methods (backends)

NthBridge V2 ships several **independent** Bluetooth HID backends. Pick one from
the **Connection Method** dropdown, press **Connect**, pair from the iPad, then use
**Test keyboard / Test mouse / Test click** to verify the backend itself before
forwarding real input. Those buttons bypass the capture engine, native DLL and ring
buffer entirely. Nothing is simulated; unsupported methods are documented and
experimental ones are marked.

| Method | Protocol | Driver needed | Status |
| --- | --- | --- | --- |
| Bumble BLE (HOGP) | BLE HID over GATT | **WinUSB** | supported (virtual-controller verified) |
| Windows WinRT BLE | BLE HID over GATT | **BTHUSB / inbox** | experimental |
| Bumble Classic HID | Classic HID (SDP + L2CAP) | **WinUSB** | experimental |
| Custom direct HCI BLE | BLE HID over GATT | **WinUSB** | experimental |
| Windows native Classic HID | Classic HID | — | unsupported |
| Custom direct HCI Classic | Classic HID | — | unsupported in this build |

## Driver requirements (read first)

The Intel Wireless Bluetooth controller (USB `VID 8087 / PID 0026`) binds to **one**
driver at a time. NthBridge **never changes drivers silently**; the dashboard shows
the active driver and which backends it allows.

- **WinUSB bound** → Bumble BLE, Bumble Classic and Custom raw HCI open the radio
  directly. The Windows stack (and the WinRT backend) cannot use it meanwhile.
- **BTHUSB / inbox bound** → the **WinRT BLE** backend publishes HID through the
  Windows stack — the path used by the proven *Universal Bridge* / *windows-ble-hid*
  projects, needing **no WinUSB and no driver change**. Raw-HCI backends need WinUSB
  restored (e.g. Zadig) first; only do that if you intend to use them.

## Why input might still not arrive

The **live diagnostics** panel shows each stage independently (controller →
advertising → connected → authenticated → encrypted → HID discovered → subscribed →
input captured → report built → report submitted → HCI TX) with the exact failing
stage and error. A *submitted* report is **not** proof it reached iPadOS — use the
independent test buttons to confirm the backend.

For BLE HOGP, iPadOS needs the full profile (HID + Battery + Device Information with
PnP ID) and an **encrypted, subscribed** link. The WinRT backend relies on the
Windows stack for system services; the Bumble backend adds Battery + DIS itself.

## Performance

The low-latency architecture is preserved: native C++ Raw Input, shared-memory ring,
preallocated binary reports, no JSON/polling on the hot path, no smoothing.
`python tools/bench_backends.py` benchmarks the software path; radio latency depends
on the negotiated interval and is shown live, never invented.
