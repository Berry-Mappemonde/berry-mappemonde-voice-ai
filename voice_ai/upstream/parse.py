"""Pure Open-Meteo JSON to ``sea_state`` and ``grib`` payloads."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from voice_ai.upstream.bounds import out_of_bounds
from voice_ai.upstream.geo import normalize_position
from voice_ai.upstream.schema import (
    FORECAST_PROVIDER,
    MARINE_PROVIDER,
    sea_spoken,
    wind_spoken,
)
from voice_ai.upstream.units import (
    PayloadError,
    current_speeds,
    degrees,
    length_meters,
    observation_time,
    precipitation_mm,
    pressure_hpa,
    seconds,
    utc_offset_seconds,
    wind_knots,
)


def parse_marine_payload(
    body: Mapping[str, Any],
    *,
    latitude: float,
    longitude: float,
) -> dict[str, Any]:
    """Marine ``current`` block to the ``sea_state`` payload. No network."""

    current, units, offset = _blocks(body)
    lat, lon = normalize_position(latitude, longitude)
    height = length_meters(current, units, "wave_height")
    direction = degrees(current, units, "wave_direction")
    period = seconds(current, units, "wave_period")
    speed_kmh, speed_knots = current_speeds(current, units)
    current_direction = degrees(current, units, "ocean_current_direction")
    _reject_bounds(
        {
            "latitude": lat,
            "longitude": lon,
            "wave.height_m": height,
            "wave.period_s": period,
            "wave.direction_deg": direction,
            "current.speed_kmh": speed_kmh,
            "current.speed_knots": speed_knots,
            "current.direction_deg": current_direction,
        }
    )
    payload: dict[str, Any] = {
        "provider": MARINE_PROVIDER,
        "position": {"latitude": lat, "longitude": lon},
        "wave": {
            "height_m": height,
            "direction_deg": direction,
            "period_s": period,
        },
        "current": {
            "speed_kmh": speed_kmh,
            "speed_knots": speed_knots,
            "direction_deg": current_direction,
        },
        "spoken": sea_spoken(height, period, direction, speed_kmh, current_direction),
    }
    observed = observation_time(current.get("time"), offset, units)
    if observed is not None:
        payload["time"] = observed
    return payload


def parse_forecast_payload(
    body: Mapping[str, Any],
    *,
    latitude: float,
    longitude: float,
) -> dict[str, Any]:
    """Forecast ``current`` block to the ``grib`` payload. No network."""

    current, units, offset = _blocks(body)
    lat, lon = normalize_position(latitude, longitude)
    speed = wind_knots(current, units, "wind_speed_10m")
    direction = degrees(current, units, "wind_direction_10m")
    gusts = wind_knots(current, units, "wind_gusts_10m")
    pressure = pressure_hpa(current, units, "pressure_msl")
    rain = precipitation_mm(current, units, "precipitation")
    _reject_bounds(
        {
            "latitude": lat,
            "longitude": lon,
            "wind.speed_kn": speed,
            "wind.direction_deg": direction,
            "wind.gusts_kn": gusts,
            "pressure_hpa": pressure,
            "precipitation_mm": rain,
        }
    )
    payload: dict[str, Any] = {
        "provider": FORECAST_PROVIDER,
        "position": {"latitude": lat, "longitude": lon},
        "wind": {
            "speed_kn": speed,
            "direction_deg": direction,
            "gusts_kn": gusts,
        },
        "pressure_hpa": pressure,
        "precipitation_mm": rain,
        "spoken": wind_spoken(speed, direction, gusts, pressure, rain),
    }
    observed = observation_time(current.get("time"), offset, units)
    if observed is not None:
        payload["time"] = observed
    return payload


def _blocks(body: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any], int]:
    if not isinstance(body, Mapping):
        raise PayloadError("upstream payload is not an object")
    current = body.get("current")
    if not isinstance(current, dict):
        raise PayloadError("upstream current block is not an object")
    if not current:
        raise PayloadError("upstream current block is empty")
    units = body.get("current_units", {})
    if units is None:
        units = {}
    if not isinstance(units, dict):
        raise PayloadError("upstream units are not an object")
    offset = utc_offset_seconds(dict(body))
    return current, units, offset


def _reject_bounds(values: Mapping[str, float]) -> None:
    for field, value in values.items():
        if out_of_bounds(field, value):
            raise PayloadError("upstream value is out of range")
