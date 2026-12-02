"""Equirectangular helpers for the local expedition chart.

Longitudes are folded with the vendored ``wrap_lon`` / ``unwrap_lon``
helpers. A segment that takes the short arc across ±180 is split so a
flat world map does not draw the long way around the globe. This module
does not open a socket.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence

from voice_ai.naviguide.longitude import unwrap_lon, wrap_lon

LatLon = tuple[float, float]


def normalize_coordinate(latitude: float, longitude: float) -> LatLon:
    """Return latitude unchanged and longitude folded into [-180, 180]."""

    lat = float(latitude)
    lon = wrap_lon(float(longitude))
    if not math.isfinite(lat) or not math.isfinite(lon):
        raise ValueError("coordinates must be finite")
    if lat < -90.0 or lat > 90.0:
        raise ValueError("latitude out of range")
    return lat, lon


def split_antimeridian(points: Sequence[LatLon]) -> list[list[LatLon]]:
    """Split ``points`` where the short arc crosses the antimeridian.

    Each returned segment stays on one side of ±180. The input order is
    preserved. A route that never crosses the date line comes back as one
    segment.
    """

    if not points:
        return []
    normalized = [normalize_coordinate(lat, lon) for lat, lon in points]
    segments: list[list[LatLon]] = [[normalized[0]]]
    previous = normalized[0][1]
    for lat, lon in normalized[1:]:
        unwrapped = unwrap_lon(previous, lon)
        if unwrapped > 180.0 or unwrapped < -180.0:
            _split_at_dateline(segments, lat, lon, previous, unwrapped)
        else:
            segments[-1].append((lat, lon))
        previous = lon
    return segments


def max_jump(segment: Sequence[LatLon]) -> float:
    """Largest absolute longitude step inside one segment."""

    jump = 0.0
    for (_, left), (_, right) in itertools.pairwise(segment):
        jump = max(jump, abs(right - left))
    return jump


def _split_at_dateline(
    segments: list[list[LatLon]],
    lat: float,
    lon: float,
    previous: float,
    unwrapped: float,
) -> None:
    boundary = 180.0 if unwrapped > 180.0 else -180.0
    span = unwrapped - previous
    origin_lat = segments[-1][-1][0]
    if span == 0.0:
        segments[-1].append((lat, lon))
        return
    fraction = (boundary - previous) / span
    fraction = min(1.0, max(0.0, fraction))
    cross_lat = origin_lat + (lat - origin_lat) * fraction
    segments[-1].append((cross_lat, boundary))
    other = -180.0 if boundary == 180.0 else 180.0
    segments.append([(cross_lat, other), (lat, lon)])
