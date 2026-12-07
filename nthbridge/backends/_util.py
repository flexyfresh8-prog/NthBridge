
"""Shared helpers for backends."""
from __future__ import annotations


def report_parts(report):
    """Accept either a pipeline Report object or a (id, payload) tuple."""
    if hasattr(report, "report_id"):
        return report.report_id, report.payload
    return report[0], report[1]
