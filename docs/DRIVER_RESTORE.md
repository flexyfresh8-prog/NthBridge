# Restoring the original Intel Bluetooth driver

NthBridge talks to the Intel Wireless Bluetooth controller through **WinUSB**,
which was bound with Zadig before this project started. NthBridge itself never
installs, replaces, updates or unloads a driver: `START.bat` only opens the
existing WinUSB device path (`usb:8087:0026`) through Google Bumble.

That said, while WinUSB is bound, Windows' own Bluetooth stack cannot use the
radio, so the laptop's built-in Bluetooth features are unavailable. This guide
restores normal Windows behaviour whenever you want it back.

## When you need this

- You want Windows Bluetooth (headphones, file transfer, Windows peripherals).
- The WinUSB device disappears and the app cannot open the controller.
- You are uninstalling NthBridge and want the machine exactly as it was.

## Restore the Windows driver

1. Close NthBridge and confirm no Python process from it is still running
   (Task Manager → Details → look for `python.exe`).
2. Open **Device Manager** (`Win + X` → Device Manager).
3. Find the controller. In Zadig it appears as `Intel(R) Wireless Bluetooth(R)`
   under **Universal Serial Bus devices** once WinUSB is bound; before that it
   sits under **Bluetooth**.
4. Right-click it → **Uninstall device**. If a *Delete the driver software for
   this device* checkbox appears, leave it **unchecked** — we want the Intel
   driver to stay installed.
5. In Device Manager, choose **Action → Scan for hardware changes**.
6. Windows re-enumerates the device and binds the Intel Bluetooth driver again.
   The controller reappears under **Bluetooth** as
   `Intel(R) Wireless Bluetooth(R)`.
7. If it does not reappear, restart the laptop; Windows re-installs the Intel
   driver from its driver store on boot.

Verify: Settings → Bluetooth & devices. The Bluetooth toggle should work and
nearby devices should be discoverable again.

## Re-binding WinUSB (to use NthBridge again)

1. Download [Zadig](https://zadig.akeo.ie/) and run it.
2. **Options → List All Devices**.
3. Select `Intel(R) Wireless Bluetooth(R)`.
4. Target driver: **WinUSB**. Confirm the USB ID reads `8087 0026`.
5. **Replace Driver**, wait for completion, then re-run `START.bat`.

Windows Bluetooth stops working again at this point. That is expected: the radio
is being used directly.

## Re-checking the WinUSB binding without changing anything

If `START.bat` reports that HCI is unavailable, first check whether the binding
is actually still in place, rather than assuming it broke. Note that a *Python
API mismatch* is a different failure with a different message: if the probe says
the installed Bumble does not provide an attribute, the radio was reachable and
this page does not apply — run `START.bat setup` instead, and change no driver.

```powershell
.venv\Scripts\bumble-controller-info usb:8087:0026
```

- **It prints controller information** — the binding is fine. Something else is
  holding the radio (usually Windows Bluetooth turned on, or a second NthBridge).
- **It fails with `LIBUSB_ERROR_ACCESS`** — Windows Bluetooth is enabled. Turn it
  off in Settings and retry.
- **It fails with `LIBUSB_ERROR_NOT_FOUND`** — the WinUSB binding was replaced by
  a Windows update. Re-bind with Zadig as above.
- **It fails with `LIBUSB_ERROR_BUSY`** — another process owns the device. Close
  other Bluetooth tools, VPN clients that probe radios, and stray Python
  processes.

## Removing NthBridge completely

1. Close the app; confirm `python.exe` is gone.
2. Delete the project folder (including `.venv` and `.build`).
3. Delete `%APPDATA%\NthBridge` — this holds settings, bonds, logs and the
   native module cache. Deleting it also removes the stored bond, so the iPad
   should be told to **Forget This Device** in its Bluetooth settings.
4. Optionally restore the Intel driver with the steps above.

Nothing is written to the registry, no service is installed and no scheduled
task is created, so there is nothing else to clean up.

## Notes and limits

- Do not run `pnputil /delete-driver` on the Intel Bluetooth driver unless you
  have the installer package ready; removing it from the driver store requires a
  download from Intel or your laptop vendor to restore.
- Windows Update may occasionally re-bind the Intel driver. The symptom is
  simply that `START.bat` cannot open the controller; re-binding with Zadig is
  the fix and takes about a minute.
- If the laptop has a hardware Bluetooth kill switch or a BIOS setting, it must
  be on: WinUSB is a software binding, not a substitute for the radio being
  enabled in firmware.
