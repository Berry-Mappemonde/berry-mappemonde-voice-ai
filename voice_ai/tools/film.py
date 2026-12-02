"""Film chapter facts from the local film snapshot."""

from __future__ import annotations

import re
from typing import Any

from voice_ai.tools.catalog import DEPARTURE_DATE, SIMULATION_YEAR
from voice_ai.tools.grounding import ToolResult, json_number, make_result, number_token
from voice_ai.tools.snapshots import SnapshotRecord, read_local_snapshot, resolve_snapshot_dir
from voice_ai.tools.speech import snapshot_status
from voice_ai.worker.snapshot import FILM_EN_NAME, FILM_FR_NAME

_TOOL = "get_film_chapter_info"
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_FILES = {"en": FILM_EN_NAME, "fr": FILM_FR_NAME}


def get_film_chapter_info(
    *,
    snapshot_dir: str | Any = None,
    language: str = "en",
    chapter_id: str | None = None,
) -> ToolResult:
    """Describe the local film snapshot, or one chapter inside it.

    ``language`` selects ``film_chapters.en.json`` or ``film_chapters.fr.json``.
    The spoken summary is returned in both English and French. Figures in that
    summary come from the chapter record.
    """

    lang = _language(language)
    requested = _chapter_id(chapter_id)
    directory = resolve_snapshot_dir(snapshot_dir)
    if directory is None:
        return _closed(lang, directory_set=False, record=None, requested=requested)
    record = read_local_snapshot(directory, _FILES[lang])
    if not record.readable:
        return _closed(lang, directory_set=True, record=record, requested=requested)

    chapters = [_chapter_facts(item) for item in _raw_chapters(record.payload)]
    chapters = [item for item in chapters if item is not None]
    selected = None
    found = requested is None
    if requested is not None:
        for item in chapters:
            if item["id"] == requested:
                selected = item
                found = True
                break
    stale = record.stale is not False
    facts: dict[str, Any] = {
        "source": "local-snapshot",
        "snapshot_dir_set": True,
        "language": lang,
        "stale": stale,
        "found": found,
        "film": _film_meta(record),
        "chapter_count": len(chapters),
        "chapters": chapters,
        "chapter": selected,
        "requested_chapter_id": requested,
    }
    en_status, fr_status = snapshot_status(record, "film")
    en = [en_status]
    fr = [fr_status]
    if requested is None:
        count = number_token(len(chapters))
        en.append(f"The local film has {count} chapters.")
        fr.append(f"Le film local compte {count} chapitres.")
        if chapters:
            first = chapters[0]["id"]
            en.append(f"The first chapter is {first}.")
            fr.append(f"Le premier chapitre est {first}.")
    elif selected is None:
        en.append("I do not have that chapter in the local film snapshot.")
        fr.append("Je n'ai pas ce chapitre dans le relevé local du film.")
    else:
        _describe(selected, en, fr)
    _stamp_simulation(facts)
    sim_en, sim_fr = _simulation_lines()
    en.extend(sim_en)
    fr.extend(sim_fr)
    return make_result(_TOOL, ok=True, facts=facts, en=en, fr=fr)


def _stamp_simulation(facts: dict[str, Any]) -> None:
    day_text, year_text = _official_clock()
    facts["film_role"] = "2026_virtual_simulation"
    facts["simulation_year"] = SIMULATION_YEAR
    facts["official_departure_day"] = day_text
    facts["official_departure_year"] = year_text


def _simulation_lines() -> tuple[list[str], list[str]]:
    day_text, year_text = _official_clock()
    day = number_token(day_text)
    year = number_token(year_text)
    simulation = number_token(SIMULATION_YEAR)
    en = [
        f"This film is the {simulation} virtual simulation, not the live voyage.",
        f"The official departure is {day} May {year}.",
    ]
    fr = [
        f"Ce film est la simulation virtuelle de {simulation}, pas le voyage en cours.",
        f"Le départ officiel est le {day} mai {year}.",
    ]
    return en, fr


def _official_clock() -> tuple[int, int]:
    year_text, _month_text, day_text = DEPARTURE_DATE.split("-")
    return int(day_text), int(year_text)


def _describe(chapter: dict[str, Any], en: list[str], fr: list[str]) -> None:
    chapter_id = chapter["id"]
    origin = chapter.get("from_name")
    destination = chapter.get("to_name")
    if isinstance(origin, str) and isinstance(destination, str):
        en.append(f"Chapter {chapter_id} runs from {origin} to {destination}.")
        fr.append(f"Le chapitre {chapter_id} va de {origin} à {destination}.")
    else:
        en.append(f"Chapter {chapter_id} is in the local film snapshot.")
        fr.append(f"Le chapitre {chapter_id} est dans le relevé local du film.")
    distance = chapter.get("distance_nm")
    if isinstance(distance, (int, float)) and not isinstance(distance, bool):
        token = number_token(distance)
        en.append(f"The leg is {token} nautical miles.")
        fr.append(f"L'étape fait {token} milles nautiques.")


def _closed(
    language: str,
    *,
    directory_set: bool,
    record: SnapshotRecord | None,
    requested: str | None,
) -> ToolResult:
    if record is None:
        blank = SnapshotRecord(
            name=_FILES[language],
            present=False,
            readable=False,
            stale=None,
            fetched_at=None,
            cycle=None,
            payload=None,
            error_type=None,
        )
        en = ["I have no local snapshot directory, so I cannot read the film."]
        fr = ["Je n'ai pas de dossier de relevés local, donc je ne peux pas lire le film."]
        film = blank.to_dict()
    else:
        en_status, fr_status = snapshot_status(record, "film")
        en = [en_status]
        fr = [fr_status]
        film = record.to_dict()
    facts = {
        "source": "local-snapshot",
        "snapshot_dir_set": directory_set,
        "language": language,
        "stale": True,
        "found": False,
        "film": film,
        "chapter_count": None,
        "chapters": [],
        "chapter": None,
        "requested_chapter_id": requested,
    }
    return make_result(_TOOL, ok=False, facts=facts, en=en, fr=fr)


def _film_meta(record: SnapshotRecord) -> dict[str, Any]:
    meta = record.to_dict()
    payload = record.payload if isinstance(record.payload, dict) else {}
    for key in ("lang", "style"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip() and "://" not in value and len(value) <= 40:
            meta[key] = value.strip()
    return meta


def _raw_chapters(payload: dict[str, Any] | None) -> list[Any]:
    if not isinstance(payload, dict):
        return []
    raw = payload.get("chapters")
    if not isinstance(raw, list):
        return []
    return list(raw)


def _chapter_facts(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    chapter_id = _plain(raw.get("id"))
    if chapter_id is None:
        return None
    facts: dict[str, Any] = {"id": chapter_id}
    origin = _plain(raw.get("fromName"))
    destination = _plain(raw.get("toName"))
    text = _plain(raw.get("text"))
    if origin is not None:
        facts["from_name"] = origin
    if destination is not None:
        facts["to_name"] = destination
    if text is not None:
        facts["text"] = text
    start = _timestamp(raw.get("tA"))
    end = _timestamp(raw.get("tB"))
    if start is not None:
        facts["t_start"] = start
    if end is not None:
        facts["t_end"] = end
    distance = json_number(raw.get("distanceNm", raw.get("distance_nm")))
    if distance is not None:
        facts["distance_nm"] = distance
    return facts


def _plain(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text or "://" in text:
        return None
    return text


def _timestamp(value: Any) -> str | None:
    if isinstance(value, str) and _TIMESTAMP.fullmatch(value):
        return value
    return None


def _language(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("language must be a string")
    token = value.strip().lower().replace("_", "-")
    if token.startswith("en"):
        return "en"
    if token.startswith("fr"):
        return "fr"
    raise ValueError(f"unsupported language: {value!r}")


def _chapter_id(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError("chapter_id must be a string")
    text = value.strip()
    if not text:
        raise ValueError("chapter_id is empty")
    if "://" in text:
        raise ValueError("chapter_id is not a local id")
    return text
