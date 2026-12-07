"""Latency histograms and rate meters.

Everything here reports what was actually observed. There is no synthesis of
"transport latency" from connection parameters; the estimator lives in
:mod:`nthbridge.engine` and is labelled as an estimate wherever it appears.
"""

from __future__ import annotations

from dataclasses import dataclass

#: 1 microsecond buckets up to 20 ms; anything slower lands in the overflow bin.
BUCKET_NS = 1_000
BUCKET_COUNT = 20_000


@dataclass(frozen=True)
class Stats:
    count: int
    median_ns: int | None
    p95_ns: int | None
    p99_ns: int | None
    maximum_ns: int | None
    mean_ns: int | None


class LatencyHistogram:
    """Fixed-bucket histogram with exact percentile extraction.

    The forwarding path only increments a single integer per sample, so the
    measurement itself costs tens of nanoseconds and never allocates.
    """

    __slots__ = ("buckets", "count", "total_ns", "maximum_ns", "overflow")

    def __init__(self) -> None:
        self.buckets = [0] * BUCKET_COUNT
        self.count = 0
        self.total_ns = 0
        self.maximum_ns = 0
        self.overflow = 0

    def record(self, value_ns: int) -> None:
        if value_ns < 0:
            value_ns = 0
        self.count += 1
        self.total_ns += value_ns
        if value_ns > self.maximum_ns:
            self.maximum_ns = value_ns
        index = value_ns // BUCKET_NS
        if index >= BUCKET_COUNT:
            self.overflow += 1
        else:
            self.buckets[index] += 1

    def reset(self) -> None:
        self.buckets = [0] * BUCKET_COUNT
        self.count = 0
        self.total_ns = 0
        self.maximum_ns = 0
        self.overflow = 0

    def _percentile(self, fraction: float) -> int | None:
        if not self.count:
            return None
        target = max(1, int(self.count * fraction))
        seen = 0
        for index, value in enumerate(self.buckets):
            seen += value
            if seen >= target:
                return index * BUCKET_NS
        return BUCKET_COUNT * BUCKET_NS

    def stats(self) -> Stats:
        if not self.count:
            return Stats(0, None, None, None, None, None)
        return Stats(
            count=self.count,
            median_ns=self._percentile(0.50),
            p95_ns=self._percentile(0.95),
            p99_ns=self._percentile(0.99),
            maximum_ns=self.maximum_ns,
            mean_ns=self.total_ns // self.count,
        )


class RateMeter:
    """Per-second rate over a sliding window of one-second slots."""

    __slots__ = ("_slots", "_stamps", "window")

    def __init__(self, window: int = 5) -> None:
        self.window = window
        self._slots = [0] * window
        self._stamps = [-1] * window

    def record(self, count: int, now_ns: int) -> None:
        second = now_ns // 1_000_000_000
        slot = second % self.window
        if self._stamps[slot] != second:
            self._stamps[slot] = second
            self._slots[slot] = 0
        self._slots[slot] += count

    def rate(self, now_ns: int) -> float:
        second = now_ns // 1_000_000_000
        total = 0
        span = 0
        for offset in range(self.window):
            index = (second - offset) % self.window
            if second - offset >= 0 and self._stamps[index] == second - offset:
                total += self._slots[index]
                span += 1
        if not span:
            return 0.0
        return total / span


def format_ns(value: int | None, unit: str = "ms") -> str:
    """Format a nanosecond value for display, or ``--`` when unavailable."""
    if value is None:
        return "--"
    if unit == "us":
        return f"{value / 1_000:.1f}"
    if unit == "ms":
        return f"{value / 1_000_000:.2f}"
    return f"{value / 1_000_000_000:.3f}"
