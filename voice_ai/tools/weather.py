"""Boat position and weather from local sea and wind snapshots."""

from __future__ import annotations

from typing import Any

from voice_ai.tools.grounding import ToolResult, json_number, make_result, number_token
from voice_ai.tools.snapshots import SnapshotRecord, read_local_snapshot, resolve_snapshot_dir
from voice_ai.tools.speech import snapshot_status
from voice_ai.worker.snapshot import GRIB_SUMMARY_NAME, SEA_STATE_NAME

_TOOL = "get_boat_position_and_weather"


def get_boat_position_and_weather(
    *,
    snapshot_dir: str | Any = None,
) -> ToolResult:
    """Read ``sea_state`` and ``grib`` and say whether each one is stale.

    Position and weather figures come only from those files. A missing
    directory, a missing file, or an unreadable file is not described as fresh.
    The combined ``stale`` flag is false only when both snapshots are readable
    and both are marked fresh.
    """

    directory = resolve_snapshot_dir(snapshot_dir)
    if directory is None:
        return _unavailable(snapshot_dir_set=False)
    sea = read_local_snapshot(directory, SEA_STATE_NAME)
    wind = read_local_snapshot(directory, GRIB_SUMMARY_NAME)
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
    position, position_source = _choose_position(sea_position, wind_position)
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
        position=position,
        positions_differ=_positions_differ(sea_position, wind_position),
        wave=wave,
        wind_block=wind_block,
        pressure=pressure,
    )
    return make_result(_TOOL, ok=True, facts=facts, en=en, fr=fr)


def _unavailable(
    *,
    snapshot_dir_set: bool,
    sea: SnapshotRecord | None = None,
    wind: SnapshotRecord | None = None,
) -> ToolResult:
    sea_record = sea if sea is not None else _blank(SEA_STATE_NAME)
    wind_record = wind if wind is not None else _blank(GRIB_SUMMARY_NAME)
    facts = {
        "source": "local-snapshot",
        "snapshot_dir_set": snapshot_dir_set,
        "stale": True,
        "position": None,
        "position_source": None,
        "wave": None,
        "current": None,
        "wind": None,
        "pressure_hpa": None,
        "precipitation_mm": None,
        "sea_state": sea_record.to_dict(),
        "grib": wind_record.to_dict(),
    }
    if snapshot_dir_set:
        sea_en, sea_fr = snapshot_status(sea_record, "sea")
        wind_en, wind_fr = snapshot_status(wind_record, "wind")
        en = [sea_en, wind_en]
        fr = [sea_fr, wind_fr]
    else:
        en = ["I have no local snapshot directory, so I cannot read the sea or the wind."]
        fr = [
            "Je n'ai pas de dossier de relevés local, donc je ne peux pas lire la mer ni le vent."
        ]
    return make_result(_TOOL, ok=False, facts=facts, en=en, fr=fr)


def _blank(name: str) -> SnapshotRecord:
    return SnapshotRecord(
        name=name,
        present=False,
        readable=False,
        stale=None,
        fetched_at=None,
        cycle=None,
        payload=None,
        error_type=None,
    )


def _side(
    record: SnapshotRecord,
    position: dict[str, int | float] | None,
    fields: dict[str, Any],
) -> dict[str, Any]:
    payload = record.to_dict()
    payload["position"] = position
    payload.update(fields)
    return payload


def _speech(
    sea: SnapshotRecord,
    wind: SnapshotRecord,
    *,
    position: dict[str, int | float] | None,
    positions_differ: bool,
    wave: dict[str, int | float] | None,
    wind_block: dict[str, int | float] | None,
    pressure: float | None,
) -> tuple[list[str], list[str]]:
    sea_en, sea_fr = snapshot_status(sea, "sea")
    wind_en, wind_fr = snapshot_status(wind, "wind")
    en = [sea_en, wind_en]
    fr = [sea_fr, wind_fr]
    if position is None:
        en.append("I do not have a boat position in the local snapshots.")
        fr.append("Je n'ai pas la position du bateau dans les relevés locaux.")
    else:
        latitude = number_token(position["latitude"])
        longitude = number_token(position["longitude"])
        en.append(f"The boat is at latitude {latitude} and longitude {longitude}.")
        fr.append(
            f"Le bateau est à la latitude {latitude} et à la longitude {longitude}."
        )
    if positions_differ:
        en.append("The wind snapshot position differs from the sea snapshot.")
        fr.append("La position du relevé de vent diffère du relevé de mer.")
    if wave is not None and "height_m" in wave:
        token = number_token(wave["height_m"])
        en.append(f"Wave height {token} metres.")
        fr.append(f"Hauteur de vague {token} mètres.")
    if wave is not None and "period_s" in wave:
        token = number_token(wave["period_s"])
        en.append(f"Wave period {token} seconds.")
        fr.append(f"Période de vague {token} secondes.")
    if wind_block is not None and "speed_kn" in wind_block:
        token = number_token(wind_block["speed_kn"])
        en.append(f"Wind {token} knots.")
        fr.append(f"Vent {token} nœuds.")
    if pressure is not None:
        token = number_token(pressure)
        en.append(f"Pressure {token} hectopascals.")
        fr.append(f"Pression {token} hectopascals.")
    return en, fr


def _choose_position(
    sea: dict[str, int | float] | None,
    wind: dict[str, int | float] | None,
) -> tuple[dict[str, int | float] | None, str | None]:
    if sea is not None:
        return sea, "sea_state"
    if wind is not None:
        return wind, "grib"
    return None, None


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
