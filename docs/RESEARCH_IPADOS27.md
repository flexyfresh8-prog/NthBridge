# iPadOS 27+ Bluetooth HID — research findings and changes

Research date 2026-12-08. Scope includes BLE HID and Classic HID on iPadOS 27.
**Confirmed** refers to published specifications or attributed observations.
**Hypothesis** refers to behavior still to be tested on a physical iPad.

## What the iPadOS 27 release notes actually say

The iOS & iPadOS 27 release notes contain **no HID / BLE-peripheral acceptance
change**. The only Core Bluetooth entry is a Channel Sounding ranging fix.
So there is no documented iPadOS 27-specific HID regression to target.
Source: https://developer.apple.com/documentation/ios-ipados-release-notes/ios-ipados-27-release-notes

## Confirmed specification guidance

- **BLE discovery and security.** Service and characteristic discovery stays
  open. Bumble requires encryption to read the Report Map and each input or
  output Report Reference. The central initiates pairing after an ATT security
  error. Both BLE backends publish Battery and Device Information alongside HID
  and advertise the HID UUID. [Apple ADG §§57.4, 57.9–57.10](https://developer.apple.com/accessories/Accessory-Design-Guidelines.pdf#page=343) · [HOGP 1.0 §§4.8, 6](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/HOGP_v1.0/out/en/index-en.html)
- **BLE discovery and connection timing.** Advertising starts at 20 ms and
  switches to 152.5 ms after 30 seconds if still unconnected. The legacy
  payload includes a nominal 0 dBm TX Power field. The requested interval ladder
  is 11.25, 15, and 30 ms with low latency enabled, or 15 and 30 ms otherwise.
  Requests use latency zero and a 6 s supervision timeout. Apple's general
  min/max rule calls for a 15 ms spread or a fixed 15 ms request. The fixed
  30 ms fallback is part of the requested NthBridge ladder and remains subject
  to host acceptance. [Apple ADG §§57.4–57.6](https://developer.apple.com/accessories/Accessory-Design-Guidelines.pdf#page=343)
- **DLE and MTU.** Bumble requests Data Length Extension as soon as the link
  connects, responds to the central's ATT MTU request, and starts connection
  parameter tuning after about one second. Capture the LL and ATT exchanges
  to verify ordering on the AX201. [Apple ADG §§57.7, 57.11](https://developer.apple.com/accessories/Accessory-Design-Guidelines.pdf#page=345)
- **GAP name and GATT cache.** The GAP name supports reads and writes.
  Bumble supplies a Core Database Hash with the specified all-zero AES-CMAC
  key. NthBridge stores the hash key, a profile fingerprint, and each bonded
  client's Service Changed subscription and acknowledged fingerprint in
  `bonds.gatt.json` beside the bond settings. After encryption, a subscribed
  client with a stale fingerprint receives an indication covering
  `0x0001–0xFFFF`, including any old and new HID handles. [Apple ADG §§57.12.1–57.12.2](https://developer.apple.com/accessories/Accessory-Design-Guidelines.pdf#page=347) · [Bluetooth Core Vol 3, Part G §§2.5.2, 7.1, 7.3](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-60/out/en/host/generic-attribute-profile--gatt-.html)
- **Device identity and Classic SDP.** BLE PnP ID and Classic DID use source
  `0x02` and VID `0x1209`. The bridge uses PID `0x0001` and the mouse
  probe uses `0x0002`. Product version encodes the package major and minor
  numbers. Classic sets CoD `0x002580`, publishes DID 1.3, and exposes
  ServiceDatabaseState on the SDP server record. That value tracks the contents
  of the published HID and DID records. HID SDP includes SSR values 720/72.
  Classic reports retain their in-band Report ID and fit within 22 bytes.
  [Apple ADG §§56.8, 56.11.1–56.11.2](https://developer.apple.com/accessories/Accessory-Design-Guidelines.pdf#page=334) · [Apple ADG §56.13](https://developer.apple.com/accessories/Accessory-Design-Guidelines.pdf#page=342) · [Bluetooth Core Vol 3, Part B §5.2](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-60/out/en/host/service-discovery-protocol--sdp--specification.html) · [Bluetooth Assigned Numbers §5.1.6](https://www.bluetooth.com/wp-content/uploads/Files/Specification/Assigned_Numbers.pdf)

## Confirmed observations from other implementations

1. **HOGP requires an encrypted link; hosts ignore input over an unencrypted
   link.** The windows-ble-hid owner states this directly, and its `--plain`
   (unencrypted) diagnostic reproduces exactly "iPad reads + subscribes but no
   input arrives". Confirmed on iPadOS 27.2.1 (M4 Pro iPad).
   Source: https://github.com/abhishek-raj/windows-ble-hid/issues/15
2. **Composite report-map ordering matters on iPadOS.** Nordic's verified answer
   for nRF Desktop on iPad: placing the HID keyboard report before the mouse
   report fixes iPad input; a problematic mouse report can break the whole
   composite device. (iPadOS 16.3.1; treated as a strong, still-relevant signal.)
   Source: https://devzone.nordicsemi.com/f/nordic-q-a/110754/problem-with-some-keys-using-nrf-desktop-with-ipad-apple-products/483315
3. **Working Windows BLE-HID descriptors use a 16-bit relative mouse** (3 buttons,
   int16 X/Y, int8 wheel), keyboard-first, with the LED output block between the
   reserved byte and the key array. Both windows-ble-hid and Universal Bridge
   (verified on real iPads) use this layout.
   Sources: https://raw.githubusercontent.com/abhishek-raj/windows-ble-hid/main/src/BleHid.Core/HidDescriptors.cs
   and https://raw.githubusercontent.com/noppy3325-droid/universal-bridge/main/src/UniversalControl.Core/HidDescriptors.cs
4. **Bumble identity/IRK must be stable and match the advertised identity.**
   windows-ble-hid's Bumble control work found: advertising a static random
   identity while distributing a public identity breaks reconnect; a responder
   that does not distribute its IRK is rejected; Bumble loses CCCD subscriptions
   on restart and must restore them after encryption.
   Source: https://raw.githubusercontent.com/abhishek-raj/windows-ble-hid/main/DEVELOPMENT.md

## Falsified hypotheses — do NOT repeat (windows-ble-hid, measured)

- Missing PnP ID / Device Information Service prevents bind/reconnect: **falsified**
  (Bumble binds and reconnects without them).
- Missing Battery Service causes failure: **falsified** (`--no-battery` works).
- GAP Appearance controls reconnect: **falsified**.
- RPA / accept-list / directed advertising required: **falsified**.
Source: DEVELOPMENT.md "Reconnect hypotheses already tested" (URL above).

Battery and DIS remain part of both Bumble BLE profiles. The cited tests did
not establish that their absence causes an iPadOS binding failure.

## Hypotheses (not yet verified on iPadOS 27 hardware)

- The 8-bit 5-button mouse report in NthBridge's old composite descriptor is the
  divergence from a working mouse; aligning to the 16-bit 3-button layout resolves
  it. (Strongly supported by sources 2/3, but not yet measured on this iPad.)
- iPhone needs AssistiveTouch for a pointer; iPad has native pointer support since
  iPadOS 13.4, so AssistiveTouch is not expected to be required on iPad.
  Source: https://github.com/abhishek-raj/windows-ble-hid (Host compatibility).

## Changes applied to NthBridge (evidence-driven)

- Report Map: keyboard-first with LED block in boot position (Logical/Usage Max
  101); mouse now 3 buttons + int16 X/Y + int8 wheel + int8 AC pan (7-byte report).
  Encoders, pipeline chunking (16-bit axes, 8-bit wheel) and all backends updated.
- Persistent IRK + `identity_address_type = RANDOM` to match the static random
  identity (fixes the Bumble identity mismatch).
- New **protocol trace** (`nthbridge/bt/trace.py`): logs connected / encrypted /
  Report Map read / HID Info read / CCCD subscribe (handle) / notification (handle)
  / TX completion, surfaced in the dashboard diagnostics panel.
- **Mouse-only probe** (`bumble_ble_mouse`): one 16-bit mouse report (ID 1),
  Mouse appearance, Battery and Device Information. **Test mouse** submits a
  seven-byte +30 X movement through the real notification path. The virtual
  controller test verifies delivery to a Bumble client.

## How to find the exact failing stage on the iPad

1. Select **Bumble BLE - mouse-only probe**, Connect, pair from the iPad.
2. Open **Show live diagnostics** and read the Protocol trace:
   - Report Map reads = 0 -> iPadOS never read the descriptor (recognition/security).
   - CCCD writes = 0 -> never subscribed (descriptor/permission problem).
   - encrypted = no -> input is ignored (security negotiation problem).
   - notifications > 0 but no movement -> report-format/acceptance problem.
3. Press **Test mouse (->30)**. A genuine movement on the iPad confirms the mouse
   path; then switch back to the composite backend for keyboard + mouse.
4. With AssistiveTouch off, check for pointer movement, **Settings → General →
   Trackpad & Mouse**, and detection and input through `GCMouse` in a test app.
   Use an over-the-air sniffer to check DLE before ATT MTU, then encryption, HID
   values and Report References, input CCCD writes, and the seven-byte mouse
   notification. Repeat after reconnecting and after switching report maps.
   [Apple GCMouse documentation](https://developer.apple.com/documentation/gamecontroller/gcmouse)

If an older bond has no recorded Service Changed subscription or rediscovery
fails, choose **Forget This Device** on the iPad, use **Forget paired devices**
in NthBridge, then pair again. Physical pointer acceptance, the settings pane,
`GCMouse`, and the sniffer sequence remain unverified.
