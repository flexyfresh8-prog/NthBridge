"""Metrics must be honest: no invented numbers, unavailable stays unavailable."""

from __future__ import annotations

import pytest

from nthbridge.metrics.latency import LatencyHistogram, RateMeter, Stats, format_ns


class TestLatencyHistogram:
    def test_empty_histogram_reports_unavailable_not_zero(self):
        stats = LatencyHistogram().stats()
        assert stats.count == 0
        assert stats.median_ns is None
        assert stats.p95_ns is None
        assert stats.p99_ns is None
        assert stats.maximum_ns is None
        assert stats.mean_ns is None

    def test_single_sample(self):
        histogram = LatencyHistogram()
        histogram.record(1_500_000)
        stats = histogram.stats()
        assert stats.count == 1
        assert stats.median_ns == 1_500_000
        assert stats.p95_ns == 1_500_000

    def test_percentiles_are_ordered_and_monotonic(self):
        histogram = LatencyHistogram()
        for value in range(1, 1001):
            histogram.record(value * 1_000)
        stats = histogram.stats()
        assert stats.median_ns <= stats.p95_ns <= stats.p99_ns <= stats.maximum_ns
        # Samples are 1 us .. 1 ms; the median must land near the middle.
        assert 495_000 <= stats.median_ns <= 505_000

    def test_p95_is_tail_not_mean(self):
        histogram = LatencyHistogram()
        for _ in range(900):
            histogram.record(1_000_000)
        for _ in range(100):
            histogram.record(20_000_000)
        stats = histogram.stats()
        assert stats.median_ns == 1_000_000
        assert stats.p95_ns >= 20_000_000

    def test_reset_clears_everything(self):
        histogram = LatencyHistogram()
        histogram.record(5)
        histogram.reset()
        assert histogram.stats() == Stats(0, None, None, None, None, None)
        assert histogram.count == 0

    def test_negative_sample_is_clamped_not_counted_against_the_median(self):
        # A clock that steps backwards must not poison the distribution.
        histogram = LatencyHistogram()
        histogram.record(-5_000_000)
        stats = histogram.stats()
        assert stats.count == 1
        assert stats.maximum_ns == 0


class TestRateMeter:
    def test_exactly_sixty_per_second(self):
        meter = RateMeter(window=5)
        # 60 reports spread evenly across one second.
        for index in range(60):
            meter.record(1, index * 16_000_000)
        assert meter.rate(1_000_000_000) == pytest.approx(60.0)

    def test_rate_is_zero_without_samples(self):
        assert RateMeter().rate(5_000_000_000) == 0.0

    def test_rate_averages_over_live_slots_only(self):
        meter = RateMeter(window=5)
        meter.record(125, 0)
        meter.record(125, 1_000_000_000)
        assert meter.rate(1_000_000_000) == pytest.approx(125.0)

    def test_old_slots_fall_out_of_the_window(self):
        meter = RateMeter(window=3)
        meter.record(1000, 0)
        # Six seconds later the burst must no longer influence the average.
        assert meter.rate(6_000_000_000) == 0.0


class TestFormatNs:
    def test_unavailable_is_dashes(self):
        assert format_ns(None) == "--"
        assert format_ns(None, "us") == "--"

    @pytest.mark.parametrize(
        "value,unit,expected",
        [
            (1_234_567, "ms", "1.23"),
            (1_234_567, "us", "1234.6"),
            (1_234_567_890, "s", "1.235"),
            (0, "ms", "0.00"),
        ],
    )
    def test_units(self, value, unit, expected):
        assert format_ns(value, unit) == expected
