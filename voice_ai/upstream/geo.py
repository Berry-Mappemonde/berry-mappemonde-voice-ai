"""Boat position used on an Open-Meteo request.

Longitude goes through ``voice_ai.naviguide.longitude.wrap_lon`` so this
package does not carry a second folding implementation.
"""

from __future__ import annotations

import math

from voice_ai.naviguide.longitude import wrap_lon


class PositionError(ValueError):
    """Latitude or longitude cannot be queried."""


def normalize_position(latitude: float, longitude: float) -> tuple[float, float]:
    """Return finite latitude and longitude. Longitude is folded into [-180, 180]."""

    if isinstance(latitude, bool) or isinstance(longitude, bool):
        raise PositionError("boat position is not a number")
    try:
        lat = float(latitude)
        lon = wrap_lon(float(longitude))
    except (TypeError, ValueError) as exc:
        raise PositionError("boat position is not a number") from exc
    if not math.isfinite(lat) or not math.isfinite(lon):
        raise PositionError("boat position is not finite")
    if not -90.0 <= lat <= 90.0:
        raise PositionError("latitude out of range")
    if not -180.0 <= lon <= 180.0:
        raise PositionError("longitude out of range")
    return lat, lon


def format_coord(value: float) -> str:
    """Stable decimal form for an Open-Meteo query parameter."""

    text = format(float(value), ".8f").rstrip("0").rstrip(".")
    if text in {"", "-", "-0"}:
        return "0"
    return text
