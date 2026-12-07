"""Unit and timestamp normalization for Open-Meteo payloads.

Stored snapshots always use knots, metres, degrees, hectopascals,
millimetres, and UTC timestamps of the form ``YYYY-MM-DDTHH:MM:SSZ``.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime, timedelta
from typing import Any

KMH_PER_KNOT = 1.852
METERS_PER_FOOT = 0.3048
MM_PER_INCH = 25.4
KMH_TO_KNOTS = 1.0 / KMH_PER_KNOT
MS_TO_KNOTS = 3600.0 / 1852.0
MPH_TO_KNOTS = 1609.344 / 1852.0

_STRICT_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_UTC_ZONES = frozenset({"gmt", "utc", "etc/utc", "etc/gmt"})

_WIND_TO_KNOTS = {
    "km/h": KMH_TO_KNOTS,
    "kmh": KMH_TO_KNOTS,
    "m/s": MS_TO_KNOTS,
    "ms": MS_TO_KNOTS,
    "mph": MPH_TO_KNOTS,
    "mp/h": MPH_TO_KNOTS,
}
_KNOT_UNITS = frozenset({"kn", "kt", "knots"})
_KMH_UNITS = frozenset({"km/h", "kmh"})
_MS_UNITS = frozenset({"m/s", "ms"})
_METER_UNITS = frozenset({"m", "meter", "meters"})
_DEGREE_UNITS = frozenset({"°", "deg", "degree", "degrees"})
_SECOND_UNITS = frozenset({"s", "sec", "seconds"})
_HPA_UNITS = frozenset({"hpa", "mbar", "mb"})
_MM_UNITS = frozenset({"mm"})
_INCH_UNITS = frozenset({"inch", "in"})


class PayloadError(ValueError):
    """The Open-Meteo JSON cannot be turned into a snapshot payload."""


def as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def format_utc(moment: datetime) -> str:
    """UTC timestamp with seconds and a ``Z`` suffix."""

    return as_utc(moment).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_strict_utc(value: str) -> datetime:
    """Accept only ``YYYY-MM-DDTHH:MM:SSZ``."""

    if not isinstance(value, str) or _STRICT_UTC.fullmatch(value) is None:
        raise ValueError("timestamp is not UTC")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise ValueError("timestamp is not UTC") from exc
    return parsed.replace(tzinfo=UTC)


def parse_timestamp(value: str, *, utc_offset_seconds: int = 0) -> datetime:
    """Parse an Open-Meteo time. Naive values are local to ``utc_offset_seconds``."""

    if not isinstance(value, str):
        raise TypeError("timestamp is not ISO-8601")
    text = value.strip()
    if "T" not in text:
        raise ValueError("timestamp is not ISO-8601")
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("timestamp is not ISO-8601") from exc
    if moment.tzinfo is None:
        shifted = moment - timedelta(seconds=utc_offset_seconds)
        return shifted.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def resolve_now(now: datetime | str | None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    if isinstance(now, datetime):
        return as_utc(now)
    if isinstance(now, str):
        return as_utc(parse_timestamp(now))
    raise TypeError("now must be a datetime or an ISO-8601 string")


def utc_offset_seconds(body: dict[str, Any]) -> int:
    """Return the payload offset, or reject a non-UTC zone that claims offset 0."""

    raw = body.get("utc_offset_seconds", 0)
    if raw is None:
        raw = 0
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise PayloadError("unexpected upstream timezone")
    if abs(raw) > 18 * 3600:
        raise PayloadError("unexpected upstream timezone")
    for key in ("timezone", "timezone_abbreviation"):
        zone = body.get(key)
        if not isinstance(zone, str) or not zone.strip():
            continue
        if zone.strip().casefold() in _UTC_ZONES:
            continue
        if raw == 0:
            raise PayloadError("unexpected upstream timezone")
    return raw


def finite_number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PayloadError("upstream value is not a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise PayloadError("upstream value is not a finite number")
    return number


def required_number(current: dict[str, Any], key: str) -> float:
    if key not in current or current[key] is None:
        raise PayloadError("upstream value missing")
    return finite_number(current[key])


def unit_name(units: dict[str, Any], key: str, default: str) -> str:
    if key not in units or units[key] is None:
        return default
    raw = units[key]
    if not isinstance(raw, str) or not raw.strip():
        raise PayloadError("unexpected upstream units")
    return raw.strip()


def wind_knots(current: dict[str, Any], units: dict[str, Any], key: str) -> float:
    """Normalize a wind speed to knots. Open-Meteo's own default is km/h."""

    unit = unit_name(units, key, "km/h")
    value = required_number(current, key)
    folded = unit.casefold()
    if folded in _KNOT_UNITS:
        return value
    factor = _WIND_TO_KNOTS.get(folded)
    if factor is None:
        raise PayloadError("unexpected upstream units")
    return round(value * factor, 1)


def current_speeds(current: dict[str, Any], units: dict[str, Any]) -> tuple[float, float]:
    """Return ``(speed_kmh, speed_knots)`` for an ocean current."""

    unit = unit_name(units, "ocean_current_velocity", "km/h")
    value = required_number(current, "ocean_current_velocity")
    folded = unit.casefold()
    if folded in _KMH_UNITS:
        return value, round(value / KMH_PER_KNOT, 1)
    if folded in _KNOT_UNITS:
        return round(value * KMH_PER_KNOT, 2), value
    if folded in _MS_UNITS:
        speed_kmh = round(value * 3.6, 2)
        return speed_kmh, round(speed_kmh / KMH_PER_KNOT, 1)
    raise PayloadError("unexpected upstream units")


def length_meters(current: dict[str, Any], units: dict[str, Any], key: str) -> float:
    unit = unit_name(units, key, "m")
    value = required_number(current, key)
    folded = unit.casefold()
    if folded in _METER_UNITS:
        return value
    if folded in {"ft", "feet"}:
        return round(value * METERS_PER_FOOT, 3)
    if folded == "cm":
        return round(value / 100.0, 3)
    if folded == "mm":
        return round(value / 1000.0, 3)
    raise PayloadError("unexpected upstream units")


def degrees(current: dict[str, Any], units: dict[str, Any], key: str) -> float:
    unit = unit_name(units, key, "°")
    value = required_number(current, key)
    folded = unit.casefold()
    if unit in _DEGREE_UNITS or folded in _DEGREE_UNITS:
        turned = value
    elif folded == "rad":
        turned = round(value * (180.0 / math.pi), 3)
    else:
        raise PayloadError("unexpected upstream units")
    wrapped = turned % 360.0
    if wrapped == 0:
        return 0.0
    return wrapped


def seconds(current: dict[str, Any], units: dict[str, Any], key: str) -> float:
    unit = unit_name(units, key, "s")
    value = required_number(current, key)
    if unit.casefold() not in _SECOND_UNITS:
        raise PayloadError("unexpected upstream units")
    return value


def pressure_hpa(current: dict[str, Any], units: dict[str, Any], key: str) -> float:
    unit = unit_name(units, key, "hPa").casefold()
    value = required_number(current, key)
    if unit in _HPA_UNITS:
        return value
    if unit == "pa":
        return round(value / 100.0, 2)
    if unit == "kpa":
        return round(value * 10.0, 2)
    raise PayloadError("unexpected upstream units")


def precipitation_mm(current: dict[str, Any], units: dict[str, Any], key: str) -> float:
    unit = unit_name(units, key, "mm").casefold()
    value = required_number(current, key)
    if unit in _MM_UNITS:
        return value
    if unit in _INCH_UNITS:
        return round(value * MM_PER_INCH, 3)
    raise PayloadError("unexpected upstream units")


def observation_time(value: Any, offset_seconds: int, units: dict[str, Any]) -> str | None:
    """Normalize ``current.time`` to UTC. Missing time is omitted, bad time is an error."""

    declared = units.get("time")
    if declared is not None and declared not in {"iso8601", "ISO8601"}:
        raise PayloadError("unexpected upstream time")
    if value is None:
        return None
    if not isinstance(value, str):
        raise PayloadError("unexpected upstream time")
    try:
        moment = parse_timestamp(value, utc_offset_seconds=offset_seconds)
    except ValueError as exc:
        raise PayloadError("unexpected upstream time") from exc
    return format_utc(moment)
