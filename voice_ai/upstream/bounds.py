"""Numeric sanity bounds for a marine/weather snapshot.

The same table is used when a payload is parsed and when a directory is
checked, so a value that cannot be stored is also a value that cannot pass
the verifier.
"""

from __future__ import annotations

# Inclusive limits. Directions may be 0 or 360. Speeds and heights may be 0.
BOUNDS: dict[str, tuple[float, float]] = {
    "latitude": (-90.0, 90.0),
    "longitude": (-180.0, 180.0),
    "wave.height_m": (0.0, 30.0),
    "wave.period_s": (0.0, 40.0),
    "wave.direction_deg": (0.0, 360.0),
    "current.speed_kmh": (0.0, 20.0),
    "current.speed_knots": (0.0, 12.0),
    "current.direction_deg": (0.0, 360.0),
    "wind.speed_kn": (0.0, 120.0),
    "wind.gusts_kn": (0.0, 160.0),
    "wind.direction_deg": (0.0, 360.0),
    "pressure_hpa": (870.0, 1084.0),
    "precipitation_mm": (0.0, 500.0),
}

# ``speed_knots`` is rounded to 0.1, so a stored pair may differ slightly.
KNOTS_TOLERANCE = 0.15
GUST_TOLERANCE_KN = 0.05


def out_of_bounds(field: str, value: float) -> bool:
    low, high = BOUNDS[field]
    return value < low or value > high
