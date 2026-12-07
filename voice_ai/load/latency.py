"""Percentiles for local latency samples.

Samples are milliseconds. The helpers do not read the clock themselves.
"""

from __future__ import annotations


def percentile(values: list[float], pct: float) -> float:
    """Linear percentile. ``pct`` is in the inclusive range 0 to 100."""

    if not values:
        raise ValueError("percentile requires at least one sample")
    if isinstance(pct, bool) or not isinstance(pct, (int, float)):
        raise TypeError("percentile must be a number")
    if pct < 0 or pct > 100:
        raise ValueError("percentile must be between 0 and 100")
    ordered = sorted(float(value) for value in values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * (float(pct) / 100.0)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    weight = rank - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def summarize(values: list[float]) -> dict[str, float | int]:
    """Return p50, p95, p99, max, and the sample count."""

    return {
        "p50": percentile(values, 50),
        "p95": percentile(values, 95),
        "p99": percentile(values, 99),
        "max": max(values) if values else 0.0,
        "samples": len(values),
    }
