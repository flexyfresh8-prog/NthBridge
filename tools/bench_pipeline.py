"""Benchmark the input path from capture to HCI submission.

This measures the software side only, and is explicit about it:

  * capture-to-consume - native timestamp to the moment the engine starts
    processing that batch (ring buffer wake-up + scheduling)
  * processing         - engine bookkeeping plus report construction
  * submit             - capture timestamp to the HCI submission call returning

Radio time, connection interval queuing and iPadOS handling are not measurable
from this process and are never invented here.

Usage:
    python tools/bench_pipeline.py [--events 60000] [--repeat 3] [--json report.json]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nthbridge.bt import hid_descriptors as hid  # noqa: E402
from nthbridge.input.capture import interleave, synthetic_mouse_track  # noqa: E402
from nthbridge.input.events import key_event, mouse_wheel_event  # noqa: E402
from nthbridge.input.pipeline import InputPipeline  # noqa: E402


def _stats(samples: list[float]) -> dict:
    if not samples:
        return {"count": 0}
    ordered = sorted(samples)
    count = len(ordered)

    def pct(fraction: float) -> float:
        index = min(count - 1, max(0, int(count * fraction)))
        return ordered[index]

    return {
        "count": count,
        "mean": round(statistics.fmean(ordered), 3),
        "median": round(pct(0.50), 3),
        "p95": round(pct(0.95), 3),
        "p99": round(pct(0.99), 3),
        "max": round(ordered[-1], 3),
    }


def bench_pipeline(events: int, sensitivity: float = 1.0, rate_hz: int = 0) -> dict:
    """Measure report construction in isolation (no asyncio, no Bluetooth)."""
    pipeline = InputPipeline(sensitivity=sensitivity, mouse_rate_limit_hz=rate_hz)
    timings: list[float] = []
    busy_ns = 0
    reports_total = 0

    clock = 0
    step = 8_000_000  # 125 Hz arrival cadence
    for index in range(events):
        clock += step
        kind = index % 4
        if kind == 0:
            pipeline.key(0x1A + (index % 40), 0x00, True)
        elif kind == 1:
            pipeline.mouse_move(7, -4)
        elif kind == 2:
            pipeline.key(0x1A + ((index - 2) % 40), 0x00, False)
        else:
            pipeline.mouse_button(hid.MOUSE_BUTTON_LEFT, bool(index % 8 == 3))

        started = _now()
        produced = pipeline.take_reports(clock)
        elapsed = _now() - started
        busy_ns += elapsed
        reports_total += len(produced)
        if kind == 1:
            timings.append(elapsed / 1_000)  # microseconds

    span_s = (events * step) / 1e9
    return {
        "events": events,
        "reports": reports_total,
        "simulated_seconds": round(span_s, 2),
        "report_rate_hz": round(reports_total / span_s, 1),
        "per_call_us": _stats(timings),
        "cpu_share_percent": round(busy_ns / (events * step) * 100, 4),
    }


async def bench_engine(events: int) -> dict:
    """Feed a real engine with a fake link, as close to production as it gets."""
    from nthbridge.bt.hogp import HidService
    from nthbridge.bt.link import HidLink
    from nthbridge.config import Settings
    from nthbridge.engine import BridgeEngine

    class Sink:
        handle = 0x40
        is_encrypted = True

        class parameters:
            connection_interval = 15.0
            peripheral_latency = 0

        def __init__(self) -> None:
            self.count = 0

        def send_l2cap_pdu(self, cid: int, pdu: bytes) -> None:  # noqa: ARG002
            self.count += 1

    service = HidService()
    service.bind()
    engine = BridgeEngine(Settings(), lambda snapshot: None)
    sink = Sink()
    engine.link = HidLink(service)
    engine.link.attach(sink)
    engine.link.subscribed = True
    engine._loop = asyncio.get_running_loop()
    engine._capture = type("BenchCapture", (), {"name": "bench", "stop": lambda self: None})()

    stream = interleave(
        synthetic_mouse_track(count=events // 2, interval_ns=8_000_000),
        [key_event(i * 16_000_000, 0x11, True, False, 0x57) for i in range(events // 64)],
        [mouse_wheel_event(i * 400_000_000, 120) for i in range(events // 512)],
    )
    started = _now()
    for event in stream:
        engine._on_events([event])
        engine._drain()
        await asyncio.sleep(0)
    elapsed_s = (_now() - started) / 1e9

    # The replay stream carries synthetic timestamps, so capture-to-consume and
    # submit latency (both measured from the event timestamp) would be
    # meaningless here. Only the processing histogram is time-based enough to
    # report, and it is still software-only.
    processing = engine.processing_hist.stats()
    return {
        "events": len(stream),
        "pdus_submitted": sink.count,
        "wall_seconds": round(elapsed_s, 3),
        "throughput_events_per_s": round(len(stream) / elapsed_s, 0) if elapsed_s else None,
        "processing_us": _from_stats(processing),
        "note": (
            "software path only; synthetic event timestamps, so capture-to-consume "
            "and submit latency are deliberately not reported here"
        ),
    }


def _from_stats(stats) -> dict:
    def us(value):
        return None if value is None else round(value / 1_000, 2)

    return {
        "median": us(stats.median_ns),
        "p95": us(stats.p95_ns),
        "p99": us(stats.p99_ns),
        "max": us(stats.maximum_ns),
    }


def _now() -> int:
    import time

    return time.perf_counter_ns()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark the NthBridge input path")
    parser.add_argument("--events", type=int, default=60_000)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--json", type=Path, default=None)
    parser.add_argument("--skip-engine", action="store_true")
    args = parser.parse_args(argv)

    report: dict = {"pipeline": [], "engine": []}
    for run in range(args.repeat):
        print(f"pipeline run {run + 1}/{args.repeat} ...", flush=True)
        report["pipeline"].append(bench_pipeline(args.events))

    if not args.skip_engine:
        for run in range(args.repeat):
            print(f"engine run {run + 1}/{args.repeat} ...", flush=True)
            report["engine"].append(asyncio.run(bench_engine(max(2_000, args.events // 10))))

    print("\nReport construction (isolated):")
    for index, entry in enumerate(report["pipeline"], start=1):
        per = entry["per_call_us"]
        print(
            f"  run {index}: {entry['reports']} reports, "
            f"median {per['median']:.2f} us, p99 {per['p99']:.2f} us, "
            f"max {per['max']:.2f} us, cpu {entry['cpu_share_percent']:.4f}%"
        )

    if report["engine"]:
        print("\nEngine hot path (fake link, software only):")
        for index, entry in enumerate(report["engine"], start=1):
            print(
                f"  run {index}: {entry['events']} events, {entry['pdus_submitted']} PDUs, "
                f"processing median {entry['processing_us']['median']} us, "
                f"p99 {entry['processing_us']['p99']} us"
            )
        print("\nThese numbers exclude radio, connection-interval queuing and iPadOS.")
        print("NthBridge never reports a total input latency it cannot measure.")

    if args.json:
        args.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\nWrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
