# iPadOS 27+ Bluetooth HID — research findings and changes

Research date: 2026-12-08. Scope: iPadOS 27 / iOS 27 BLE HID acceptance. Every
claim below cites a source and is labelled **confirmed** (documented/measured by
a referenced source) or **hypothesis** (plausible, not yet verified on iPadOS 27).

## What the iPadOS 27 release notes actually say

The iOS & iPadOS 27 release notes contain **no HID / BLE-peripheral acceptance
change**. The only Core Bluetooth entry is a Channel Sounding ranging fix.
So there is no documented iPadOS 27-specific HID regression to target.
Source: https://developer.apple.com/documentation/ios-ipados-release-notes/ios-ipados-27-release-notes

## Confirmed requirements (from working implementations + specs)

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

These directly contradict the earlier V1 assumption that Battery + DIS were the
missing acceptance requirement. They are retained as harmless, but they are not
the fix.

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
- New **mouse-only probe backend** (`bumble_ble_mouse`): minimal single 16-bit
  mouse report (ID 1), appearance Mouse, sends one known-valid +30 X movement via
  Test mouse, bypassing Windows capture entirely.

## How to find the exact failing stage on the iPad

1. Select **Bumble BLE - mouse-only probe**, Connect, pair from the iPad.
2. Open **Show live diagnostics** and read the Protocol trace:
   - Report Map reads = 0 -> iPadOS never read the descriptor (recognition/security).
   - CCCD writes = 0 -> never subscribed (descriptor/permission problem).
   - encrypted = no -> input is ignored (security negotiation problem).
   - notifications > 0 but no movement -> report-format/acceptance problem.
3. Press **Test mouse (->30)**. A genuine movement on the iPad confirms the mouse
   path; then switch back to the composite backend for keyboard + mouse.

A submitted report is never treated as proof of delivery.
