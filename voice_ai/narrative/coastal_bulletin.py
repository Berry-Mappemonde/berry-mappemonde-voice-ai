"""Coastal bulletin in French, English, and Spanish.

English and French figures come from the weather tool, or from
``sea_spoken`` and ``wind_spoken`` when those functions have every number
they require. Spanish uses the same numbers. Coast names come from
``coast_geo``. A snapshot ``fetched_at`` is copied through; this module
never creates a clock time.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from voice_ai.narrative.coast import coast_geo
from voice_ai.orchestrator.routing import _contains, normalize_utterance
from voice_ai.tools.grounding import ToolResult, join_sentences, number_token
from voice_ai.tools.snapshots import SnapshotRecord, _timestamp
from voice_ai.tools.speech import snapshot_status
from voice_ai.tools.weather import get_boat_position_and_weather
from voice_ai.worker.snapshot import (
    GRIB_SUMMARY_NAME,
    KMH_PER_KNOT,
    SEA_STATE_NAME,
    _figure,
    sea_spoken,
    wind_spoken,
)

_BULLETIN_PHRASES = (
    "bulletin côtier",
    "bulletin cotier",
    "coastal bulletin",
    "boletín costero",
    "boletin costero",
)
_ES_STATUS = {
    "sea": {
        "missing": "No tengo un relevo de mar en local.",
        "unreadable": "El relevo de mar no se puede leer.",
        "stale": "El relevo de mar está desactualizado.",
        "fresh": "El relevo de mar está al día.",
    },
    "wind": {
        "missing": "No tengo un relevo de viento en local.",
        "unreadable": "El relevo de viento no se puede leer.",
        "stale": "El relevo de viento está desactualizado.",
        "fresh": "El relevo de viento está al día.",
    },
}
_COAST_ES = {
    "la Galice": "Galicia",
    "le Portugal": "Portugal",
    "le détroit de Gibraltar": "el estrecho de Gibraltar",
    "la Sardaigne": "Cerdeña",
    "la Corse": "Córcega",
    "l'Andalousie": "Andalucía",
    "les Baléares": "las Islas Baleares",
}


@dataclass(frozen=True, slots=True)
class CoastalBulletin:
    """One bulletin. ``observed_at`` is a snapshot timestamp, or None."""

    fr: str
    en: str
    es: str
    observed_at: str | None

    def text(self, language: str) -> str:
        code = str(language or "").split("-", 1)[0].casefold()
        if code == "fr":
            return self.fr
        if code == "es":
            return self.es
        return self.en


def wants_coastal_bulletin(text: str) -> bool:
    """True when the caller asks for the coastal bulletin."""

    return _contains(normalize_utterance(text), _BULLETIN_PHRASES)


def bulletin_language(text: str, call_language: str) -> str:
    """Language of the bulletin sentence: the phrase, otherwise the call."""

    folded = normalize_utterance(text)
    if _contains(folded, ("boletín costero", "boletin costero")):
        return "es"
    if _contains(folded, ("coastal bulletin",)):
        return "en"
    if _contains(folded, ("bulletin côtier", "bulletin cotier")):
        return "fr"
    if str(call_language or "").casefold().startswith("fr"):
        return "fr"
    return "en"


def coast_name_in_utterance(text: str) -> str | None:
    """Return a place ``coast_geo`` already recognizes, or None.

    Anchored names such as Calvi match only their own token. Words are tried
    from one word up to a short window, and the smallest window wins, so a
    neighbor does not ride along on an unanchored port. A hyphen joins a
    window as well as a space, because some ports are stored that way.
    Nothing here adds a coast.
    """

    folded = normalize_utterance(text or "")
    if not folded:
        return None
    tokens = folded.split()
    for size in range(1, min(3, len(tokens)) + 1):
        for start in range(len(tokens) - size + 1):
            words = tokens[start : start + size]
            candidates = [" ".join(words)]
            if size > 1:
                candidates.append("-".join(words))
            for candidate in candidates:
                if coast_geo(candidate) is not None:
                    return candidate
    return None


def coastal_bulletin_for_snapshot(
    snapshot_dir: object = None,
    *,
    coast_name: str | None = None,
) -> CoastalBulletin:
    """Read the local weather snapshots and build the bulletin. No socket."""

    weather = get_boat_position_and_weather(snapshot_dir=snapshot_dir)
    return build_coastal_bulletin(weather, coast_name=coast_name)


def build_coastal_bulletin(
    weather: ToolResult,
    *,
    coast_name: str | None = None,
) -> CoastalBulletin:
    """Build the three languages from one weather-tool result."""

    facts = weather.facts
    observed = _observed_at(facts)
    worker = _worker_lines(facts)
    if worker is None:
        body_en = weather.spoken["en"]
        body_fr = weather.spoken["fr"]
        body_es = _partial_es(facts)
    else:
        body_en, body_fr, body_es = _complete_body(facts, worker)
    coast = _coast_lines(coast_name)
    return CoastalBulletin(
        fr=_assemble(coast[0] if coast else None, body_fr, observed, "fr"),
        en=_assemble(coast[1] if coast else None, body_en, observed, "en"),
        es=_assemble(coast[2] if coast else None, body_es, observed, "es"),
        observed_at=observed,
    )


def _assemble(coast: str | None, body: str, observed: str | None, language: str) -> str:
    parts = [coast or _label(language), body]
    if observed is not None:
        parts.append(_stamp(observed, language))
    return join_sentences(parts)


def _label(language: str) -> str:
    if language == "fr":
        return "Bulletin côtier."
    if language == "es":
        return "Boletín costero."
    return "Coastal bulletin."


def _stamp(observed: str, language: str) -> str:
    if language == "fr":
        return f"Heure du relevé {observed}."
    if language == "es":
        return f"Hora del parte {observed}."
    return f"Snapshot time {observed}."


def _observed_at(facts: Mapping[str, Any]) -> str | None:
    for key in ("sea_state", "grib"):
        side = facts.get(key)
        if not isinstance(side, dict):
            continue
        stamped = _timestamp(side.get("fetched_at"))
        if stamped is not None:
            return stamped
    return None


def _coast_lines(name: str | None) -> tuple[str, str, str] | None:
    if not name:
        return None
    geo = coast_geo(name)
    if geo is None:
        return None
    french, english, _kind = geo
    spanish = _COAST_ES.get(french)
    if spanish is None:
        return None
    return (
        f"Bulletin côtier pour {french}.",
        f"Coastal bulletin for {english}.",
        f"Boletín costero para {spanish}.",
    )


def _worker_lines(facts: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, str]] | None:
    sea = _sea_lines(facts)
    wind = _wind_lines(facts)
    if sea is None or wind is None:
        return None
    return sea, wind


def _sea_lines(facts: Mapping[str, Any]) -> dict[str, str] | None:
    wave = facts.get("wave")
    current = facts.get("current")
    if not isinstance(wave, dict) or not isinstance(current, dict):
        return None
    if any(key not in wave for key in ("height_m", "period_s", "direction_deg")):
        return None
    if any(key not in current for key in ("speed_kmh", "direction_deg")):
        return None
    height = float(wave["height_m"])
    period = float(wave["period_s"])
    direction = float(wave["direction_deg"])
    speed = float(current["speed_kmh"])
    current_direction = float(current["direction_deg"])
    spoken = sea_spoken(height, period, direction, speed, current_direction)
    knots = f"{speed / KMH_PER_KNOT:.1f}"
    spoken["es"] = (
        f"Altura de ola {_figure(height)} metros, período {_figure(period)} segundos, "
        f"dirección {_figure(direction)} grados. "
        f"Corriente {knots} millas náuticas por hora hacia {_figure(current_direction)} grados."
    )
    return spoken


def _wind_lines(facts: Mapping[str, Any]) -> dict[str, str] | None:
    wind = facts.get("wind")
    if not isinstance(wind, dict):
        return None
    if any(key not in wind for key in ("speed_kn", "direction_deg", "gusts_kn")):
        return None
    pressure = facts.get("pressure_hpa")
    rain = facts.get("precipitation_mm")
    if isinstance(pressure, bool) or not isinstance(pressure, (int, float)):
        return None
    if isinstance(rain, bool) or not isinstance(rain, (int, float)):
        return None
    speed = float(wind["speed_kn"])
    direction = float(wind["direction_deg"])
    gusts = float(wind["gusts_kn"])
    spoken = wind_spoken(speed, direction, gusts, float(pressure), float(rain))
    spoken["es"] = (
        f"Viento {_figure(speed)} nudos desde {_figure(direction)} grados, "
        f"ráfagas {_figure(gusts)} nudos. "
        f"Presión {_figure(float(pressure))} hPa. "
        f"Precipitación {_figure(float(rain))} milímetros."
    )
    return spoken


def _complete_body(
    facts: Mapping[str, Any],
    worker: tuple[dict[str, str], dict[str, str]],
) -> tuple[str, str, str]:
    sea, wind = worker
    en, fr, es = _status_and_position(facts)
    en.extend((sea["en"], wind["en"]))
    fr.extend((sea["fr"], wind["fr"]))
    es.extend((sea["es"], wind["es"]))
    return join_sentences(en), join_sentences(fr), join_sentences(es)


def _partial_es(facts: Mapping[str, Any]) -> str:
    _en, _fr, es = _status_and_position(facts)
    wave = facts.get("wave") if isinstance(facts.get("wave"), dict) else {}
    wind = facts.get("wind") if isinstance(facts.get("wind"), dict) else {}
    if "height_m" in wave:
        es.append(f"Altura de ola {number_token(wave['height_m'])} metros.")
    if "period_s" in wave:
        es.append(f"Período de ola {number_token(wave['period_s'])} segundos.")
    if "speed_kn" in wind:
        es.append(f"Viento {number_token(wind['speed_kn'])} nudos.")
    pressure = facts.get("pressure_hpa")
    if not isinstance(pressure, bool) and isinstance(pressure, (int, float)):
        es.append(f"Presión {number_token(pressure)} hectopascales.")
    return join_sentences(es)


def _status_and_position(
    facts: Mapping[str, Any],
) -> tuple[list[str], list[str], list[str]]:
    sea = _record(facts.get("sea_state"), SEA_STATE_NAME)
    wind = _record(facts.get("grib"), GRIB_SUMMARY_NAME)
    sea_en, sea_fr = snapshot_status(sea, "sea")
    wind_en, wind_fr = snapshot_status(wind, "wind")
    en = [sea_en, wind_en]
    fr = [sea_fr, wind_fr]
    es = [_status_es(sea, "sea"), _status_es(wind, "wind")]
    position = facts.get("position")
    if not isinstance(position, dict) or "latitude" not in position or "longitude" not in position:
        en.append("I do not have a boat position in the local snapshots.")
        fr.append("Je n'ai pas la position du bateau dans les relevés locaux.")
        es.append("No tengo la posición del barco en los relevos locales.")
    else:
        latitude = number_token(position["latitude"])
        longitude = number_token(position["longitude"])
        en.append(f"The boat is at latitude {latitude} and longitude {longitude}.")
        fr.append(f"Le bateau est à la latitude {latitude} et à la longitude {longitude}.")
        es.append(
            f"El barco está en la latitud {latitude} y en la longitud {longitude}."
        )
    if _positions_differ(facts):
        en.append("The wind snapshot position differs from the sea snapshot.")
        fr.append("La position du relevé de vent diffère du relevé de mer.")
        es.append("La posición del relevo de viento difiere del relevo de mar.")
    return en, fr, es


def _status_es(record: SnapshotRecord, subject: str) -> str:
    if not record.present:
        key = "missing"
    elif not record.readable:
        key = "unreadable"
    elif record.stale is False:
        key = "fresh"
    else:
        key = "stale"
    return _ES_STATUS[subject][key]


def _record(side: object, name: str) -> SnapshotRecord:
    if not isinstance(side, dict):
        side = {}
    stale = side.get("stale")
    fetched = side.get("fetched_at")
    cycle = side.get("cycle")
    error = side.get("error_type")
    return SnapshotRecord(
        name=str(side.get("name") or name),
        present=bool(side.get("present")),
        readable=bool(side.get("readable")),
        stale=stale if isinstance(stale, bool) else None,
        fetched_at=fetched if isinstance(fetched, str) else None,
        cycle=cycle if isinstance(cycle, str) else None,
        payload=None,
        error_type=error if isinstance(error, str) else None,
    )


def _positions_differ(facts: Mapping[str, Any]) -> bool:
    sea = _position(facts.get("sea_state"))
    wind = _position(facts.get("grib"))
    if sea is None or wind is None:
        return False
    return sea != wind


def _position(side: object) -> tuple[object, object] | None:
    if not isinstance(side, dict):
        return None
    position = side.get("position")
    if not isinstance(position, dict):
        return None
    if "latitude" not in position or "longitude" not in position:
        return None
    return position["latitude"], position["longitude"]
