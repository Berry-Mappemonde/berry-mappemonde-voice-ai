"""Read-only expedition document for the live map.

The route and the official figures come from the vendored plan in
``voice_ai.tools``. Harbor coordinates are the local table in
``data/stopovers.json``. Film chapters come from the Captain snapshot
directory when it holds ``film_chapters.{en,fr}.json`` (tests point that
directory at ``tests/fixtures``). Otherwise the embedded film shipped with
the worker is used. Spoken lines are framed as the 2026 virtual simulation.
Nothing here opens a socket.
"""

from __future__ import annotations

import itertools
import json
import re
from pathlib import Path
from typing import Any

from voice_ai.persona.film import _split_spoken_sentences
from voice_ai.persona.framing import frame_spoken_film
from voice_ai.tools.catalog import (
    APPROACH_ROLE,
    CREW_COUNT,
    DEPARTURE_DATE,
    ROUTE_NM,
    ROUTE_ROLE,
    SIMULATED_APPROACH_NM,
    SIMULATION_YEAR,
    load_expedition,
)
from voice_ai.web.geo import normalize_coordinate, split_antimeridian
from voice_ai.worker.film_data import chapters as embedded_chapters

_DATA_PATH = Path(__file__).resolve().parent / "data" / "stopovers.json"
_LEG = re.compile(r"^leg-(\d+)$")
_SCHEME = "http" + "://"
_SECURE_SCHEME = "https" + "://"
_WWW = "www" + "."
_URL_RE = re.compile(r"(?i)\b(?:https?" + r"://|" + r"www\." + r")\S+")
_HOST_RE = re.compile(r"(?i)\b(?:[a-z0-9-]+\.)+(?:fr|online|com|org|net)\b")

FILM_ROLE = "2026_virtual_simulation"
FILM_LABEL_EN = (
    "The film on this chart is the 2026 virtual simulation. "
    "It is not live boat telemetry."
)
FILM_LABEL_FR = (
    "Le film de cette carte est la simulation virtuelle de 2026. "
    "Ce n'est pas la télémétrie du bateau en direct."
)
PAYMENT_FOOTER_EN = (
    "The Captain never takes a payment by phone. "
    "This screen does not accept a pledge, a card, or a PayPal payment."
)
PAYMENT_FOOTER_FR = (
    "Le capitaine n'accepte aucun paiement par téléphone. "
    "Cet écran n'accepte ni promesse de don, ni carte, ni paiement PayPal."
)


def build_expedition_payload(snapshot_dir: str | Path | None = None) -> dict[str, Any]:
    """Assemble the local route, harbors, and framed film chapters."""

    plan = load_expedition()
    coordinates = _load_coordinates()
    known = {stop.id for stop in plan.stops}
    if set(coordinates) != known:
        raise ValueError("stopover coordinates do not match the vendored route")
    directory = _directory(snapshot_dir)
    films, source = _load_films(directory)
    stopovers = [_stopover(stop, coordinates[stop.id]) for stop in plan.stops]
    chapters = _merge_chapters(films, stopovers)
    payload: dict[str, Any] = {
        "source": "local",
        "network": False,
        "facts": {
            "boat": plan.boat,
            "vessel": plan.vessel,
            "departure_date": DEPARTURE_DATE,
            "departure_utc": plan.departure_utc,
            "route_nm": ROUTE_NM,
            "route_role": ROUTE_ROLE,
            "distance_unit": "nautical_miles",
            "crew_count": CREW_COUNT,
            "simulated_approach_nm": SIMULATED_APPROACH_NM,
            "approach_role": APPROACH_ROLE,
            "simulation_year": SIMULATION_YEAR,
            "stop_count": len(stopovers),
        },
        "film": {
            "role": FILM_ROLE,
            "year": SIMULATION_YEAR,
            "live_telemetry": False,
            "chapters_source": source,
            "label_en": FILM_LABEL_EN,
            "label_fr": FILM_LABEL_FR,
        },
        "coordinates": {
            "source": "vendored",
            "live_telemetry": False,
            "note": (
                "Harbor positions for the vendored stopovers. "
                "They are not a live boat fix."
            ),
        },
        "stopovers": stopovers,
        "chapters": chapters,
        "route": {"segments": _route_segments(stopovers)},
        "payment": {
            "accepted": False,
            "channels": [],
            "footer_en": PAYMENT_FOOTER_EN,
            "footer_fr": PAYMENT_FOOTER_FR,
        },
    }
    _assert_local(payload)
    return payload


def _directory(snapshot_dir: str | Path | None) -> Path | None:
    if snapshot_dir is None:
        return None
    if isinstance(snapshot_dir, Path):
        text = str(snapshot_dir).strip()
    elif isinstance(snapshot_dir, str):
        text = snapshot_dir.strip()
    else:
        raise TypeError("snapshot_dir must be a path or None")
    if not text:
        return None
    return Path(text)


def _load_coordinates() -> dict[str, tuple[float, float]]:
    raw = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError("stopover coordinates must be an object")
    stops = raw.get("stops")
    if not isinstance(stops, dict) or not stops:
        raise ValueError("stopover coordinates are empty")
    parsed: dict[str, tuple[float, float]] = {}
    for stop_id, point in stops.items():
        if not isinstance(stop_id, str) or not isinstance(point, dict):
            raise TypeError("each stopover coordinate must be an object")
        latitude = point.get("latitude")
        longitude = point.get("longitude")
        if isinstance(latitude, bool) or not isinstance(latitude, (int, float)):
            raise TypeError(f"{stop_id} latitude")
        if isinstance(longitude, bool) or not isinstance(longitude, (int, float)):
            raise TypeError(f"{stop_id} longitude")
        parsed[stop_id] = normalize_coordinate(float(latitude), float(longitude))
    return parsed


def _load_films(directory: Path | None) -> tuple[dict[str, list[dict[str, Any]]], str]:
    loaded = _read_snapshot(directory)
    if loaded is not None:
        return loaded, "snapshot"
    return {
        "en": [dict(row) for row in embedded_chapters("en")],
        "fr": [dict(row) for row in embedded_chapters("fr")],
    }, "embedded"


def _read_snapshot(directory: Path | None) -> dict[str, list[dict[str, Any]]] | None:
    if directory is None or not directory.is_dir():
        return None
    loaded: dict[str, list[dict[str, Any]]] = {}
    for lang in ("en", "fr"):
        path = directory / f"film_chapters.{lang}.json"
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            loaded[lang] = _chapters_from_document(raw, lang)
        except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
            continue
    if not loaded:
        return None
    return loaded


def _chapters_from_document(raw: Any, language: str) -> list[dict[str, Any]]:
    node = raw
    if isinstance(raw, dict):
        body = raw.get("body")
        payload = raw.get("payload")
        if isinstance(body, (dict, list)):
            node = body
        elif isinstance(payload, (dict, list)):
            node = payload
    if isinstance(node, list):
        rows = node
    elif isinstance(node, dict):
        branch = node.get(language)
        if isinstance(branch, dict) and isinstance(branch.get("chapters"), list):
            rows = branch["chapters"]
        elif isinstance(branch, list):
            rows = branch
        elif isinstance(node.get("chapters"), list):
            rows = node["chapters"]
        else:
            raise TypeError(f"no chapters for {language}")
    else:
        raise TypeError("film document must be an object or a list")
    chapters = [row for row in rows if isinstance(row, dict)]
    if not chapters:
        raise ValueError("film document has no chapters")
    return chapters


def _stopover(stop: Any, coordinate: tuple[float, float]) -> dict[str, Any]:
    order = stop.order
    return {
        "id": stop.id,
        "order": order,
        "name_en": stop.name_en,
        "name_fr": stop.name_fr,
        "role": stop.role,
        "transport": stop.transport,
        "latitude": coordinate[0],
        "longitude": coordinate[1],
        "approach_nm": stop.approach_nm,
        "approach_role": APPROACH_ROLE if stop.approach_nm is not None else None,
        "arriving_chapter_id": f"leg-{order - 1}" if order else None,
    }


def _merge_chapters(
    films: dict[str, list[dict[str, Any]]],
    stopovers: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    order: list[str] = []
    by_id: dict[str, dict[str, dict[str, Any]]] = {}
    for lang in ("en", "fr"):
        for index, chapter in enumerate(films.get(lang, ())):
            chapter_id = chapter.get("id")
            if not isinstance(chapter_id, str) or not _safe_token(chapter_id):
                chapter_id = f"chapter-{index}"
            slot = by_id.setdefault(chapter_id, {})
            if chapter_id not in order:
                order.append(chapter_id)
            slot[lang] = chapter
    merged: list[dict[str, Any]] = []
    for index, chapter_id in enumerate(order):
        merged.append(_public_chapter(chapter_id, index, by_id[chapter_id], stopovers))
    return merged


def _public_chapter(
    chapter_id: str,
    index: int,
    by_lang: dict[str, dict[str, Any]],
    stopovers: list[dict[str, Any]],
) -> dict[str, Any]:
    sentences: dict[str, list[str]] = {}
    names_from: dict[str, str] = {}
    names_to: dict[str, str] = {}
    t_start: str | None = None
    t_end: str | None = None
    for lang, chapter in by_lang.items():
        text = _clean(chapter.get("text"))
        spoken = [frame_spoken_film(line, lang) for line in _split_spoken_sentences(text)]
        sentences[lang] = spoken
        origin = _clean(chapter.get("fromName"))
        destination = _clean(chapter.get("toName"))
        if origin:
            names_from[lang] = origin
        if destination:
            names_to[lang] = destination
        if t_start is None:
            t_start = _timestamp(chapter.get("tA"))
        if t_end is None:
            t_end = _timestamp(chapter.get("tB"))
    origin_id, destination_id = _leg_stops(chapter_id, stopovers)
    return {
        "id": chapter_id,
        "index": index,
        "origin_stop_id": origin_id,
        "stop_id": destination_id,
        "from_name": names_from,
        "to_name": names_to,
        "t_start": t_start,
        "t_end": t_end,
        "sentences": sentences,
        "sentence_count": {lang: len(lines) for lang, lines in sentences.items()},
        "simulation_year": SIMULATION_YEAR,
        "role": FILM_ROLE,
        "live_telemetry": False,
    }


def _leg_stops(
    chapter_id: str,
    stopovers: list[dict[str, Any]],
) -> tuple[str | None, str | None]:
    match = _LEG.fullmatch(chapter_id)
    if match is None:
        return None, None
    index = int(match.group(1))
    origin = stopovers[index]["id"] if index < len(stopovers) else None
    destination = stopovers[index + 1]["id"] if index + 1 < len(stopovers) else None
    return origin, destination


def _route_segments(stopovers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = []
    for origin, destination in itertools.pairwise(stopovers):
        pieces = split_antimeridian(
            [
                (origin["latitude"], origin["longitude"]),
                (destination["latitude"], destination["longitude"]),
            ]
        )
        dashed = destination["transport"] == "flight"
        for piece in pieces:
            segments.append(
                {
                    "from_id": origin["id"],
                    "to_id": destination["id"],
                    "transport": destination["transport"],
                    "dashed": dashed,
                    "points": [
                        {"latitude": lat, "longitude": lon}
                        for lat, lon in piece
                    ],
                }
            )
    return segments


def _clean(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = _URL_RE.sub("", value)
    cleaned = _HOST_RE.sub("", cleaned)
    return " ".join(cleaned.split())


def _timestamp(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if "://" in text or _HOST_RE.search(text):
        return None
    if len(text) < 20 or "T" not in text:
        return None
    return text


def _safe_token(value: str) -> bool:
    if not value or value != value.strip():
        return False
    if "://" in value or _HOST_RE.search(value):
        return False
    return not any(char.isspace() for char in value)


def _assert_local(value: Any) -> None:
    if isinstance(value, str):
        lowered = value.lower()
        if _SCHEME in lowered or _SECURE_SCHEME in lowered or _WWW in lowered:
            raise ValueError("expedition payload contains an external address")
        return
    if isinstance(value, dict):
        for item in value.values():
            _assert_local(item)
    elif isinstance(value, list):
        for item in value:
            _assert_local(item)
