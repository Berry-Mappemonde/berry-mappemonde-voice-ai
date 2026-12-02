"""Speakable lines and the on-disk envelope shared with the voice plane.

The spoken strings match ``voice_ai.worker.snapshot`` so a file written here
is the same ``sea_state`` / ``grib`` shape the Captain already reads.
"""

from __future__ import annotations

from typing import Any

from voice_ai.naviguide.spoken_guard import expand_spoken_units
from voice_ai.upstream.allowlist import assert_allowed_url
from voice_ai.upstream.units import KMH_PER_KNOT

SEA_STATE_NAME = "sea_state.json"
GRIB_SUMMARY_NAME = "grib_summary.json"
SNAPSHOT_NAMES = (SEA_STATE_NAME, GRIB_SUMMARY_NAME)

MARINE_PROVIDER = "open-meteo-marine"
FORECAST_PROVIDER = "open-meteo-forecast"

USER_AGENT = "berry-mappemonde-voice-ai/0.1"

SEA_PAYLOAD_KEYS = frozenset(
    {"provider", "position", "wave", "current", "spoken", "time"}
)
GRIB_PAYLOAD_KEYS = frozenset(
    {
        "provider",
        "position",
        "wind",
        "pressure_hpa",
        "precipitation_mm",
        "spoken",
        "time",
    }
)
ERROR_KEYS = frozenset({"where", "type", "status_code", "message", "previous_fetched_at"})


def figure(value: float) -> str:
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return format(number, ".4f").rstrip("0").rstrip(".")


def sea_spoken(
    height_m: float,
    period_s: float,
    direction_deg: float,
    speed_kmh: float,
    current_direction_deg: float,
) -> dict[str, str]:
    """Speakable sea state. ``nm`` is expanded before the text is stored."""

    knots = f"{float(speed_kmh) / KMH_PER_KNOT:.1f}"
    english = (
        f"Wave height {figure(height_m)} metres, period {figure(period_s)} seconds, "
        f"direction {figure(direction_deg)} degrees. "
        f"Current {knots} nm per hour toward {figure(current_direction_deg)} degrees."
    )
    french = (
        f"Hauteur de vague {figure(height_m)} mètres, période {figure(period_s)} secondes, "
        f"direction {figure(direction_deg)} degrés. "
        f"Courant {knots} nm par heure vers {figure(current_direction_deg)} degrés."
    )
    return {
        "en": expand_spoken_units(english, "en"),
        "fr": expand_spoken_units(french, "fr"),
    }


def wind_spoken(
    speed_kn: float,
    direction_deg: float,
    gusts_kn: float,
    pressure_hpa: float,
    precipitation_mm: float,
) -> dict[str, str]:
    """Speakable wind, pressure, and precipitation."""

    english = (
        f"Wind {figure(speed_kn)} knots from {figure(direction_deg)} degrees, "
        f"gusts {figure(gusts_kn)} knots. "
        f"Pressure {figure(pressure_hpa)} hPa. "
        f"Precipitation {figure(precipitation_mm)} millimetres."
    )
    french = (
        f"Vent {figure(speed_kn)} nœuds depuis {figure(direction_deg)} degrés, "
        f"rafales {figure(gusts_kn)} nœuds. "
        f"Pression {figure(pressure_hpa)} hPa. "
        f"Précipitations {figure(precipitation_mm)} millimètres."
    )
    return {
        "en": expand_spoken_units(english, "en"),
        "fr": expand_spoken_units(french, "fr"),
    }


def envelope(
    *,
    source: str,
    fetched_at: str,
    cycle: str,
    payload: Any,
    stale: bool,
    error: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One snapshot document. ``source`` must already be an allowlisted GET."""

    assert_allowed_url("GET", source)
    document: dict[str, Any] = {
        "source": source,
        "fetched_at": fetched_at,
        "naviguide_cycle": cycle,
        "cycle": cycle,
        "stale": stale,
        "payload": payload,
    }
    if error is not None:
        document["error"] = error
    return document
