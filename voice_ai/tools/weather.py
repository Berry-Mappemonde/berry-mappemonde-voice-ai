"""Boat position and weather from local sea and wind snapshots."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from voice_ai.narrative.coast import nm_between
from voice_ai.tools.catalog import Stop, load_expedition
from voice_ai.tools.grounding import ToolResult, json_number, make_result, number_token
from voice_ai.tools.route import parse_now
from voice_ai.tools.snapshots import (
    SnapshotRecord,
    _blank_snapshot,
    read_local_snapshot,
    resolve_snapshot_dir,
)
from voice_ai.tools.speech import snapshot_status
from voice_ai.upstream.units import parse_strict_utc
from voice_ai.worker.snapshot import GFS_CYCLE_HOURS, GRIB_SUMMARY_NAME, SEA_STATE_NAME

_TOOL = "get_boat_position_and_weather"
# "Near" a stop on the route. Beyond this the answer gives coordinates instead.
_NEAR_NM = 10.0
# The updater runs when the container starts and then at 00, 06, 12, and 18 UTC
# (scripts/start.sh), so a healthy report is at most six hours old. The margin
# is for the run itself: two requests that may each wait half a minute or more.
MAX_REPORT_AGE = timedelta(hours=GFS_CYCLE_HOURS, minutes=15)
_CLOCK_SKEW = timedelta(minutes=2)
_NO_POSITION = ("I don't have the boat's position.", "Je n'ai pas la position du bateau.")


def get_boat_position_and_weather(
    *,
    snapshot_dir: str | Any = None,
    include_pressure: bool = False,
    now: str | None = None,
) -> ToolResult:
    """Say where the boat is and what the sea and the wind are doing.

    Position and weather figures come only from ``sea_state`` and ``grib``. The
    exact readings stay in the facts, next to the ``rounded`` ones that are
    spoken. A stop is named only when the route data puts it within
    ``_NEAR_NM``. An old, missing, or unreadable file is announced first; a fresh
    one is not mentioned. A file is old when the updater marked it stale, or when
    ``fetched_at`` is missing, invalid, or more than ``MAX_REPORT_AGE`` before
    ``now``, because an updater that has stopped marks nothing. The combined
    ``stale`` flag is false only when both files are readable and fresh. The
    pressure is spoken only with ``include_pressure``. ``now`` is the current
    time unless the data is a packaged sample with its own date.
    """

    directory = resolve_snapshot_dir(snapshot_dir)
    if directory is None:
        return _unavailable(snapshot_dir_set=False)
    moment = parse_now(now)
    sea = _check_age(read_local_snapshot(directory, SEA_STATE_NAME), moment)
    wind = _check_age(read_local_snapshot(directory, GRIB_SUMMARY_NAME), moment)
    if not sea.readable and not wind.readable:
        return _unavailable(snapshot_dir_set=True, sea=sea, wind=wind)

    sea_position = _position(sea.payload)
    wind_position = _position(wind.payload)
    wave = _group(sea.payload, "wave", ("height_m", "period_s", "direction_deg"))
    current = _group(
        sea.payload,
        "current",
        ("speed_kmh", "speed_knots", "direction_deg"),
    )
    wind_block = _group(wind.payload, "wind", ("speed_kn", "direction_deg", "gusts_kn"))
    pressure = _scalar(wind.payload, "pressure_hpa")
    rain = _scalar(wind.payload, "precipitation_mm")
    position, position_source = _choose_position(
        (sea, sea_position, "sea_state"), (wind, wind_position, "grib")
    )
    near = _near_stop(position)
    rounded = _rounded(
        position=position if near is None else None,
        height=(wave or {}).get("height_m"),
        speed=(wind_block or {}).get("speed_kn"),
        pressure=pressure if include_pressure else None,
    )
    stale = not (
        sea.readable
        and wind.readable
        and sea.stale is False
        and wind.stale is False
    )
    facts: dict[str, Any] = {
        "source": "local-snapshot",
        "snapshot_dir_set": True,
        "stale": stale,
        "position": position,
        "position_source": position_source,
        "near_stop": (
            None
            if near is None
            else {"id": near.id, "name_en": near.name_en, "name_fr": near.name_fr}
        ),
        "rounded": rounded,
        "wave": wave,
        "current": current,
        "wind": wind_block,
        "pressure_hpa": pressure,
        "precipitation_mm": rain,
        "sea_state": _side(sea, sea_position, {"wave": wave, "current": current}),
        "grib": _side(
            wind,
            wind_position,
            {
                "wind": wind_block,
                "pressure_hpa": pressure,
                "precipitation_mm": rain,
            },
        ),
    }
    en, fr = _speech(
        sea,
        wind,
        has_position=position is not None,
        near=near,
        elsewhere=(
            None
            if not _positions_differ(sea_position, wind_position)
            else "wind"
            if position_source == "sea_state"
            else "sea"
        ),
        rounded=rounded,
        include_pressure=include_pressure,
    )
    return make_result(_TOOL, ok=True, facts=facts, en=en, fr=fr)


def _check_age(record: SnapshotRecord, moment: datetime) -> SnapshotRecord:
    """Mark a report stale unless its own timestamp proves that it is recent."""

    if not record.readable or record.stale is not False:
        return record
    try:
        age = moment - parse_strict_utc(record.fetched_at or "")
    except ValueError:
        return replace(record, stale=True)
    if -_CLOCK_SKEW <= age <= MAX_REPORT_AGE:
        return record
    return replace(record, stale=True)


def _unavailable(
    *,
    snapshot_dir_set: bool,
    sea: SnapshotRecord | None = None,
    wind: SnapshotRecord | None = None,
) -> ToolResult:
    sea_record = sea if sea is not None else _blank_snapshot(SEA_STATE_NAME, present=False)
    wind_record = wind if wind is not None else _blank_snapshot(GRIB_SUMMARY_NAME, present=False)
    facts = {
        "source": "local-snapshot",
        "snapshot_dir_set": snapshot_dir_set,
        "stale": True,
        "position": None,
        "position_source": None,
        "near_stop": None,
        "rounded": {},
        "wave": None,
        "current": None,
        "wind": None,
        "pressure_hpa": None,
        "precipitation_mm": None,
        "sea_state": sea_record.to_dict(),
        "grib": wind_record.to_dict(),
    }
    en, fr = _status(sea_record, wind_record)
    en.append(_NO_POSITION[0])
    fr.append(_NO_POSITION[1])
    return make_result(_TOOL, ok=False, facts=facts, en=en, fr=fr)


def _side(
    record: SnapshotRecord,
    position: dict[str, int | float] | None,
    fields: dict[str, Any],
) -> dict[str, Any]:
    payload = record.to_dict()
    payload["position"] = position
    payload.update(fields)
    return payload


def _status(sea: SnapshotRecord, wind: SnapshotRecord) -> tuple[list[str], list[str]]:
    """Say what is wrong with the reports, once when both have the same problem."""

    both = snapshot_status(sea, "weather")
    if both == snapshot_status(wind, "weather"):
        return [both[0]], [both[1]]
    sea_en, sea_fr = snapshot_status(sea, "sea")
    wind_en, wind_fr = snapshot_status(wind, "wind")
    return [sea_en, wind_en], [sea_fr, wind_fr]


def _speech(
    sea: SnapshotRecord,
    wind: SnapshotRecord,
    *,
    has_position: bool,
    near: Stop | None,
    elsewhere: str | None,
    rounded: dict[str, int | float],
    include_pressure: bool,
) -> tuple[list[str], list[str]]:
    en, fr = _status(sea, wind)
    if near is not None:
        en.append(f"The boat is near {_short(near.name_en)}.")
        fr.append(f"Le bateau est près {_de(_short(near.name_fr))}.")
    elif has_position:
        latitude, longitude = rounded["latitude"], rounded["longitude"]
        north, east = latitude >= 0, longitude >= 0
        en.append(
            f"The boat is at about {_degrees_en(latitude)} {'north' if north else 'south'}, "
            f"{_degrees_en(longitude)} {'east' if east else 'west'}."
        )
        fr.append(
            f"Le bateau est à environ {_degrees_fr(latitude)} de latitude "
            f"{'nord' if north else 'sud'} et {_degrees_fr(longitude)} de longitude "
            f"{'est' if east else 'ouest'}."
        )
    else:
        en.append(_NO_POSITION[0])
        fr.append(_NO_POSITION[1])
    if elsewhere is not None:
        en.append(f"My {elsewhere} report was taken at a different position.")
        fr.append(
            f"Mon relevé de {'mer' if elsewhere == 'sea' else 'vent'} "
            "a été pris à une autre position."
        )
    waves = _waves(rounded.get("wave_height_m"))
    breeze = _wind(rounded.get("wind_speed_kn"))
    said = [clause for clause in (waves, breeze) if clause is not None]
    if said:
        en.append(_sentence(", and ".join(clause[0] for clause in said)))
        fr.append(_sentence(", et ".join(clause[1] for clause in said)))
    # A missing or unreadable file was already announced.
    if waves is None and sea.readable:
        en.append("I don't have the wave height.")
        fr.append("Je n'ai pas la hauteur des vagues.")
    if breeze is None and wind.readable:
        en.append("I don't have the wind speed.")
        fr.append("Je n'ai pas la vitesse du vent.")
    if include_pressure:
        pressure = rounded.get("pressure_hpa")
        if pressure is None:
            en.append("I don't have the air pressure.")
            fr.append("Je n'ai pas la pression atmosphérique.")
        else:
            token = number_token(pressure)
            en.append(f"The air pressure is about {token} hectopascals.")
            fr.append(f"La pression atmosphérique est d'environ {token} hectopascals.")
    return en, fr


def _waves(height: float | None) -> tuple[str, str] | None:
    if height is None:
        return None
    if height == 0:
        return "there are almost no waves", "il n'y a presque pas de vagues"
    return (
        f"the waves are about {number_token(height)} {'metre' if height == 1 else 'metres'} high",
        # French keeps the singular below two: "1,8 mètre".
        f"les vagues font environ {_french(height)} {'mètre' if height < 2 else 'mètres'}",
    )


def _wind(speed: float | None) -> tuple[str, str] | None:
    if speed is None:
        return None
    if speed == 0:
        return "there is almost no wind", "il n'y a presque pas de vent"
    unit_en, unit_fr = ("knot", "nœud") if speed == 1 else ("knots", "nœuds")
    return (
        f"the wind is about {number_token(speed)} {unit_en}",
        f"le vent souffle à environ {_french(speed)} {unit_fr}",
    )


def _sentence(text: str) -> str:
    return f"{text[0].upper()}{text[1:]}."


def _degrees_en(value: float) -> str:
    size = abs(value)
    return f"{number_token(size)} {'degree' if size == 1 else 'degrees'}"


def _degrees_fr(value: float) -> str:
    size = abs(value)
    return f"{_french(size)} {'degré' if size < 2 else 'degrés'}"


def _french(value: float) -> str:
    return number_token(value).replace(".", ",")


def _short(name: str) -> str:
    """The stop itself, without its region: ``Ajaccio (Corsica)`` is ``Ajaccio``."""

    return name.split(" (", 1)[0]


def _de(name: str) -> str:
    return f"d'{name}" if name[0] in "AEIOU" else f"de {name}"


def _near_stop(position: dict[str, int | float] | None) -> Stop | None:
    """The closest route stop within ``_NEAR_NM``, or ``None``."""

    if position is None:
        return None
    closest, closest_nm = None, _NEAR_NM
    for stop in load_expedition().stops:
        distance = nm_between(
            position["latitude"], position["longitude"], stop.latitude, stop.longitude
        )
        if distance is not None and distance < closest_nm:
            closest, closest_nm = stop, distance
    return closest


def _rounded(
    *,
    position: dict[str, int | float] | None,
    height: float | None,
    speed: float | None,
    pressure: float | None,
) -> dict[str, int | float]:
    """Spoken figures only. The number guard finds them here, beside the readings."""

    figures = {
        "latitude": (position and position["latitude"], 1),
        "longitude": (position and position["longitude"], 1),
        "wave_height_m": (height, 1),
        "wind_speed_kn": (speed, 0),
        "pressure_hpa": (pressure, 0),
    }
    rounded: dict[str, int | float] = {}
    for name, (value, digits) in figures.items():
        number = None if value is None else json_number(round(value, digits))
        if number is not None:
            rounded[name] = number
    return rounded


def _choose_position(
    *reports: tuple[SnapshotRecord, dict[str, int | float] | None, str],
) -> tuple[dict[str, int | float] | None, str | None]:
    """The position from a fresh report, or else from the latest old reading."""

    placed = [report for report in reports if report[1] is not None]
    if not placed:
        return None, None
    fresh = [report for report in placed if report[0].stale is False]
    # A failed fetch overwrites ``fetched_at``, so the reading's own UTC time decides.
    _record, position, source = fresh[0] if fresh else max(placed, key=_reading_time)
    return position, source


def _reading_time(report: tuple[SnapshotRecord, dict[str, int | float] | None, str]) -> str:
    time = (report[0].payload or {}).get("time")
    return time if isinstance(time, str) else ""


def _positions_differ(
    sea: dict[str, int | float] | None,
    wind: dict[str, int | float] | None,
) -> bool:
    if sea is None or wind is None:
        return False
    return sea["latitude"] != wind["latitude"] or sea["longitude"] != wind["longitude"]


def _position(payload: dict[str, Any] | None) -> dict[str, int | float] | None:
    if not isinstance(payload, dict):
        return None
    raw = payload.get("position")
    if not isinstance(raw, dict):
        return None
    latitude = json_number(raw.get("latitude"))
    longitude = json_number(raw.get("longitude"))
    if latitude is None or longitude is None:
        return None
    return {"latitude": latitude, "longitude": longitude}


def _group(
    payload: dict[str, Any] | None,
    key: str,
    fields: tuple[str, ...],
) -> dict[str, int | float] | None:
    if not isinstance(payload, dict):
        return None
    raw = payload.get(key)
    if not isinstance(raw, dict):
        return None
    extracted: dict[str, int | float] = {}
    for field in fields:
        number = json_number(raw.get(field))
        if number is not None:
            extracted[field] = number
    return extracted or None


def _scalar(payload: dict[str, Any] | None, key: str) -> int | float | None:
    if not isinstance(payload, dict):
        return None
    return json_number(payload.get(key))
