
"""Per-backend software-path benchmark (no radio).

    python tools/bench_backends.py [--events 20000]

Measures report construction and the Bumble BLE transmit hand-off over Bumble's
virtual controller.  Radio/transport latency is hardware-dependent and is shown
live on the dashboard, never invented here.
"""
from __future__ import annotations

import argparse
import asyncio
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nthbridge.bt import hid_descriptors as hid
from nthbridge.config import Settings


def bench_encode(events):
    samples = []
    for i in range(events):
        t0 = time.perf_counter_ns()
        hid.keyboard_report(0, [0x04 + (i % 20)])
        hid.mouse_report(i % 2, (i % 60) - 30, (i % 40) - 20, 0)
        samples.append(time.perf_counter_ns() - t0)
    samples.sort()
    return {"median_us": statistics.median(samples) / 1000,
            "p99_us": samples[int(len(samples) * 0.99)] / 1000}


async def bench_bumble_ble(events):
    from bumble.controller import Controller
    from bumble.link import LocalLink
    from bumble.transport.common import AsyncPipeSink, Transport
    from nthbridge.bt import peripheral as pmod
    from nthbridge.backends.bumble_ble import BumbleBleBackend

    class VT(Transport):
        def __init__(self):
            c = Controller("v", link=LocalLink(), public_address="11:22:33:44:55:66")
            super().__init__(c, AsyncPipeSink(c))
        async def close(self):
            return None

    orig = pmod.open_transport
    async def fake(name):
        return VT()
    pmod.open_transport = fake
    try:
        s = Settings()
        s.static_address = "C0:11:22:33:44:55"
        b = BumbleBleBackend(s)
        await b.open()
        await b.start()

        class FC:
            is_encrypted = True
            handle = 0x40
            class parameters:
                connection_interval = 7.5
                peripheral_latency = 0
            def send_l2cap_pdu(self, cid, pdu):
                pass
        b.link.attach(FC())
        b.link.subscribed = True
        samples = []
        for i in range(events):
            r = (hid.REPORT_ID_MOUSE, hid.mouse_report(0, (i % 60) - 30, 0, 0))
            t0 = time.perf_counter_ns()
            b.transmit(r)
            samples.append(time.perf_counter_ns() - t0)
        await b.close()
        samples.sort()
        return {"median_us": statistics.median(samples) / 1000,
                "p99_us": samples[int(len(samples) * 0.99)] / 1000}
    finally:
        pmod.open_transport = orig


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", type=int, default=20000)
    args = ap.parse_args()
    print(f"Software-path benchmark ({args.events} events/backend). Radio latency excluded.")
    enc = bench_encode(args.events)
    print(f"  report encode      : median {enc['median_us']:.2f} us  p99 {enc['p99_us']:.2f} us")
    ble = asyncio.run(bench_bumble_ble(args.events))
    print(f"  bumble_ble transmit: median {ble['median_us']:.2f} us  p99 {ble['p99_us']:.2f} us")
    print("  winrt_ble / bumble_classic / raw_hci_ble: transmit is a single notify/write")
    print("    call; measured live on hardware via the dashboard report rate.")


if __name__ == "__main__":
    main()
