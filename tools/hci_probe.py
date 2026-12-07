"""Probe the Intel controller over the WinUSB transport, without pairing.

START.bat runs this before launching the app so a driver or permission problem
is reported in plain language instead of surfacing later as a failed pairing.
It is the same HCI path the application uses: ``usb:8087:0026`` through
Google Bumble.

Usage:
    python tools/hci_probe.py [--transport usb:8087:0026] [--json]
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEFAULT_TRANSPORT = "usb:8087:0026"


class ProbeError(RuntimeError):
    """The controller could not be reached: transport, binding or permission."""


class ProbeApiError(RuntimeError):
    """The installed Bumble does not match the API this probe calls.

    Deliberately not a ``ProbeError``: the radio and driver were never the
    problem, so the caller must not print WinUSB/Zadig advice for this.
    """


class ProbeInitializationError(RuntimeError):
    """The transport opened, but controller firmware initialization failed."""


async def probe(transport_name: str, timeout: float = 10.0) -> dict:
    try:
        from bumble.transport import open_transport
        from bumble.hci import (
            Address,
            HCI_LE_READ_BUFFER_SIZE_V2_COMMAND,
            HCI_LE_READ_MAXIMUM_DATA_LENGTH_COMMAND,
            HCI_LE_READ_MINIMUM_SUPPORTED_CONNECTION_INTERVAL_COMMAND,
            HCI_READ_BD_ADDR_COMMAND,
            HCI_READ_LOCAL_VERSION_INFORMATION_COMMAND,
            HCI_LE_Read_Buffer_Size_V2_Command,
            HCI_LE_Read_Maximum_Data_Length_Command,
            HCI_LE_Read_Minimum_Supported_Connection_Interval_Command,
            HCI_Read_BD_ADDR_Command,
            HCI_Read_Local_Version_Information_Command,
            LeFeature,
        )
        from bumble.device import Device
        from nthbridge.bt.intel_ax201 import (
            IntelAX201Error,
            install_ax201_bulk_event_demux,
            install_ax201_driver_factory,
        )
    except ImportError as exc:
        raise ProbeError(
            "Bumble is not installed in this environment. Run START.bat, which "
            "creates the virtual environment and installs requirements.txt."
        ) from exc

    try:
        transport = await open_transport(transport_name)
    except Exception as exc:  # noqa: BLE001 - driver errors arrive in many shapes
        raise ProbeError(
            f"Could not open {transport_name}: {exc}\n"
            "  - Confirm the Intel Bluetooth controller is bound to WinUSB (Zadig).\n"
            "  - Confirm no other program (including Windows Bluetooth settings) is using it.\n"
            "  - Re-run `bumble-controller-info usb:8087:0026` to compare."
        ) from exc

    # Host and controller are created together, the way Google's examples do
    # it: Device.with_hci() builds the Host around the transport source/sink.
    # There is no Device.create() in Bumble 0.0.236, and Host() takes the
    # transport pair, not a Device.
    device = None
    try:
        try:
            bulk_event_demux = install_ax201_bulk_event_demux(transport.source)
            device = Device.with_hci(
                "NthBridgeProbe",
                Address.generate_static_address(),
                transport.source,
                transport.sink,
            )
            install_ax201_driver_factory(device.host, bulk_event_demux)
            host = device.host
            await device.power_on()
        except (AttributeError, TypeError, NameError) as exc:
            raise ProbeApiError(
                f"The installed Bumble does not provide the API this probe calls: "
                f"{type(exc).__name__}: {exc}\n"
                "  This is a Python package mismatch, not a Bluetooth driver fault.\n"
                "  The HCI transport itself opened fine. Run START.bat setup to install\n"
                "  the pinned Bumble version from requirements.txt."
            ) from exc
        except IntelAX201Error as exc:
            raise ProbeInitializationError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - controller refused a command
            raise ProbeError(
                f"Controller initialization failed over {transport_name}: "
                f"{type(exc).__name__}: {exc}\n"
                "  The HCI transport opened successfully. Check the controller's "
                "initialization state, not the WinUSB binding."
            ) from exc

        result: dict = {"transport": transport_name, "reachable": True}
        try:
            info = await asyncio.wait_for(
                host.send_sync_command(HCI_Read_Local_Version_Information_Command()),
                timeout,
            )
            result["manufacturer"] = getattr(info, "company_identifier", None)
            result["hci_version"] = int(getattr(info, "hci_version", 0))
            result["firmware"] = f"{getattr(info, 'hci_subversion', 0):#06x}"

            address = await asyncio.wait_for(
                host.send_sync_command(HCI_Read_BD_ADDR_Command()), timeout
            )
            result["bd_addr"] = address.bd_addr.to_string(False)

            features = host.local_le_features if hasattr(host, "local_le_features") else None
            support = {
                "le_2m_phy": bool(features & LeFeature.LE_2M_PHY)
                if features is not None
                else None,
                "le_coded_phy": bool(features & LeFeature.LE_CODED_PHY)
                if features is not None
                else None,
                "le_extended_advertising": bool(features & LeFeature.LE_EXTENDED_ADVERTISING)
                if features is not None
                else None,
                "le_encryption": bool(features & LeFeature.LE_ENCRYPTION)
                if features is not None
                else None,
                "connection_parameters_request": bool(
                    features & LeFeature.CONNECTION_PARAMETERS_REQUEST_PROCEDURE
                )
                if features is not None
                else None,
            }
            result["le_features"] = support

            if host.supports_command(HCI_LE_READ_BUFFER_SIZE_V2_COMMAND):
                buffers = await asyncio.wait_for(
                    host.send_sync_command(HCI_LE_Read_Buffer_Size_V2_Command()), timeout
                )
                result["acl_mtu"] = int(
                    getattr(buffers, "le_acl_data_packet_length", 0)
                )
                result["acl_packets"] = int(
                    getattr(buffers, "total_num_le_acl_data_packets", 0)
                )

            if host.supports_command(HCI_LE_READ_MAXIMUM_DATA_LENGTH_COMMAND):
                length = await asyncio.wait_for(
                    host.send_sync_command(HCI_LE_Read_Maximum_Data_Length_Command()),
                    timeout,
                )
                result["max_tx_octets"] = int(
                    getattr(length, "supported_max_tx_octets", 0)
                )

            if host.supports_command(HCI_LE_READ_MINIMUM_SUPPORTED_CONNECTION_INTERVAL_COMMAND):
                interval = await asyncio.wait_for(
                    host.send_sync_command(
                        HCI_LE_Read_Minimum_Supported_Connection_Interval_Command()
                    ),
                    timeout,
                )
                # Reported in 125 us units.
                result["min_interval_ms"] = (
                    int(
                        getattr(
                            interval,
                            "minimum_supported_connection_interval",
                            0,
                        )
                    )
                    * 0.125
                )
        except (AttributeError, TypeError, NameError) as exc:
            raise ProbeApiError(
                f"Bumble answered, but this probe called an API it does not have: "
                f"{type(exc).__name__}: {exc}\n"
                "  This is a Python package mismatch, not a Bluetooth driver fault.\n"
                "  Run START.bat setup to install the pinned Bumble version."
            ) from exc
        return result
    finally:
        if device is not None:
            with contextlib.suppress(Exception):
                await device.power_off()
        with contextlib.suppress(Exception):
            await transport.close()


def _vendor_name(identifier) -> str:
    if identifier is None:
        return "-"
    try:
        from bumble.company_ids import COMPANY_IDENTIFIERS

        return COMPANY_IDENTIFIERS.get(int(identifier), f"Company 0x{int(identifier):04X}")
    except (ImportError, TypeError, ValueError):
        return str(identifier)


def _version_name(value) -> str:
    try:
        from bumble import hci

        name = hci.SpecificationVersion(int(value)).name
    except (ImportError, TypeError, ValueError):
        return str(value)
    return "Bluetooth " + name.removeprefix("BLUETOOTH_CORE_").replace("_", ".")


def _print(result: dict) -> None:
    print("Controller reachable over HCI")
    print(f"  transport      {result['transport']}")
    print(f"  address        {result.get('bd_addr', '-')}")
    print(f"  manufacturer   {_vendor_name(result.get('manufacturer'))}")
    print(f"  hci version    {_version_name(result.get('hci_version', '-'))}")
    print(f"  firmware       {result.get('firmware', '-')}")
    print(f"  acl mtu        {result.get('acl_mtu', '-')}")
    print(f"  max tx octets  {result.get('max_tx_octets', '-')}")
    interval = result.get("min_interval_ms")
    print(f"  min interval   {'-' if interval is None else f'{interval:g} ms'}")
    features = result.get("le_features") or {}
    labels = {
        "le_2m_phy": "LE 2M PHY",
        "le_coded_phy": "LE Coded PHY",
        "le_extended_advertising": "LE extended advertising",
        "le_encryption": "LE encryption",
        "connection_parameters_request": "connection parameter request",
    }
    for key, label in labels.items():
        value = features.get(key)
        state = "unknown" if value is None else ("yes" if value else "no")
        print(f"  {label:28s} {state}")

    if features.get("le_2m_phy") is False:
        print("\nNote: 2M PHY is unavailable, so NthBridge will stay on 1M PHY.")
    print("\nReady for NthBridge. This probe pairs with nothing and changes no state.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Probe the Intel controller over WinUSB")
    parser.add_argument("--transport", default=DEFAULT_TRANSPORT)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--verbose", action="store_true", help="log HCI commands and events")
    args = parser.parse_args(argv)

    if args.verbose:
        logging.basicConfig(
            level=logging.DEBUG,
            format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        )
        # The AX201 secure-send trace is intentionally summarized by the
        # adapter so debug mode never dumps megabytes of firmware bytes.
        logging.getLogger("bumble.host").setLevel(logging.INFO)
        logging.getLogger("bumble.transport.usb").setLevel(logging.INFO)

    try:
        result = asyncio.run(probe(args.transport, args.timeout))
    except ProbeApiError as exc:
        # Exit code 4 tells START.bat not to print driver advice: the radio was
        # reachable, the Python library is not the one this code targets.
        print(f"HCI probe failed: {exc}", file=sys.stderr)
        if args.json:
            print(json.dumps({"reachable": None, "error": str(exc), "kind": "api"}))
        return 4
    except ProbeInitializationError as exc:
        print(f"HCI controller initialization failed: {exc}", file=sys.stderr)
        if args.json:
            print(
                json.dumps(
                    {"reachable": False, "error": str(exc), "kind": "initialization"}
                )
            )
        return 5
    except ProbeError as exc:
        print(f"HCI probe failed: {exc}", file=sys.stderr)
        if args.json:
            print(json.dumps({"reachable": False, "error": str(exc), "kind": "transport"}))
        return 2
    except (AttributeError, TypeError, NameError) as exc:
        print(
            "HCI probe failed: the installed Bumble does not match this code "
            f"({type(exc).__name__}: {exc}). This is a Python API mismatch, not "
            "a Bluetooth driver problem. Run START.bat setup.",
            file=sys.stderr,
        )
        return 4
    except Exception as exc:  # noqa: BLE001 - last-resort reporting
        print(f"HCI probe failed unexpectedly: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        _print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
