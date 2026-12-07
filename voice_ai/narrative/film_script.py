"""Facade for the verified film helpers.

Names that tests replace (``_arrival_harbor``, ``write_stored_plan``,
``film_ultra_open``, ``reread_before_store``) are looked up in this module.
Nothing here calls a model or opens a socket.
"""

from __future__ import annotations

import asyncio
from typing import Any

from voice_ai.narrative.budget import resolve_duration
from voice_ai.narrative.coast import (
    arrival_harbor,
    change_place_name,
    coast_is_arrival,
    coast_port_short,
    insert_missing_air,
    prefer_coast_ports,
)
from voice_ai.narrative.condense import condense_written_plan
from voice_ai.narrative.equator import EQUATOR_BAND_DEG, place_phrase
from voice_ai.narrative.legs import chapter_metrics, legs_from_clock, opening_nm_label
from voice_ai.narrative.sea_days import spoken_sea_days
from voice_ai.narrative.stops import norm_stop, nova_scotia, same_stop

WRITTEN_SOURCE = "written"

# Re-exported under the names the verified suites call.
_arrival_harbor = arrival_harbor
_coast_is_arrival_impl = coast_is_arrival
_insert_missing_air = insert_missing_air
_opening_nm_label = opening_nm_label
_prefer_coast_ports = prefer_coast_ports
_coast_port_short = coast_port_short


def _coast_is_arrival(
    change: dict,
    dest_name: str,
    items: list | None,
    dest: dict | None,
    lang: str,
) -> bool:
    return _coast_is_arrival_impl(
        change,
        dest_name,
        items,
        dest,
        lang,
        harbor_fn=_arrival_harbor,
    )


def _chapter_stop_names(plan: dict | None) -> list[str]:
    names: list[str] = []
    for chapter in (plan or {}).get("chapters") or []:
        if not isinstance(chapter, dict):
            continue
        for key in ("fromName", "toName"):
            name = str(chapter.get(key) or "").strip()
            if not name:
                continue
            if names and same_stop(names[-1], name):
                continue
            names.append(name)
    return names


def _route_stops_for_reread(plan: dict | None) -> list[dict]:
    explicit = (plan or {}).get("routeStops")
    if isinstance(explicit, list) and explicit:
        rows = []
        for item in explicit:
            if isinstance(item, dict) and str(item.get("name") or "").strip():
                rows.append(dict(item))
            elif str(item or "").strip():
                rows.append({"name": str(item).strip()})
        return rows
    return [{"name": name} for name in _chapter_stop_names(plan)]


def _plan_digits_for_speech(plan: dict, raw_plan: dict, lang: str) -> dict:
    """Keep the plan that was already written. No digit is added."""

    del raw_plan, lang
    return dict(plan)


def film_ultra_open() -> bool:
    return False


async def translate_written_plan(*_args: Any, **_kwargs: Any) -> None:
    raise RuntimeError("translate_written_plan is not used")


async def write_stored_plan(
    plan: dict,
    *,
    lang: str,
    cascade: Any,
    seconds: Any,
) -> tuple[dict, dict[str, Any]]:
    del cascade, lang
    chapters = [dict(chapter) for chapter in (plan.get("chapters") or []) if isinstance(chapter, dict)]
    ready = any(str(chapter.get("text") or "").strip() for chapter in chapters)
    written = {
        "chapters": chapters,
        "source": WRITTEN_SOURCE,
        "targetSeconds": resolve_duration(seconds),
    }
    return written, {"rewritten": 1 if ready else 0, "fallen": 0, "source": "rules"}


async def reread_before_store(
    plan: dict,
    stops: list,
    *,
    cascade: Any = None,
    lang: str = "fr",
) -> tuple[bool, dict[str, Any]]:
    del plan, stops, cascade, lang
    return True, {"source": "rules", "faults": []}


async def _write_film_single(
    plan: dict,
    *,
    lang: str,
    seconds: Any,
    cascade: Any,
) -> tuple[dict | None, dict[str, Any]]:
    stats: dict[str, Any] = {
        "super": 0,
        "ultra_edit": 0,
        "ultra_judge": 0,
        "source": "rules",
        "reviewed": False,
    }
    raw = dict(plan)
    secs = resolve_duration(seconds if seconds is not None else plan.get("targetSeconds"))
    if secs == 150:
        full_raw = {**raw, "targetSeconds": 0}
        super_plan, super_stats = await write_stored_plan(
            full_raw, lang=lang, cascade=cascade, seconds=0
        )
    else:
        full_raw = raw
        super_plan, super_stats = await write_stored_plan(
            raw, lang=lang, cascade=cascade, seconds=seconds
        )
    stats["rewritten"] = int((super_stats or {}).get("rewritten") or 0)
    stats["fallen"] = int((super_stats or {}).get("fallen") or 0)
    if super_plan is None or stats["rewritten"] <= 0:
        return None, stats
    stats["super"] = 1
    ref_raw = full_raw if secs == 150 else raw
    accepted = _plan_digits_for_speech(super_plan, ref_raw, lang)
    if secs == 150:
        accepted = condense_written_plan(accepted, 150, lang=lang)
    if (not str(lang or "").lower().startswith("en")) and film_ultra_open():
        stats["ultra_edit"] = 0
    if secs == 150:
        accepted = {
            **condense_written_plan(accepted, 150, lang=lang),
            "targetSeconds": accepted.get("targetSeconds", 150),
        }
    stops = _route_stops_for_reread(raw)
    ok, review = await reread_before_store(accepted, stops, cascade=cascade, lang=lang)
    stats["reread"] = "pass" if ok else "fail"
    stats["rereadBy"] = str(review.get("source") or "")
    if not ok:
        stats["faults"] = review.get("faults") or []
        return None, stats
    stats["reviewed"] = True
    return accepted, stats


async def write_film_chain(
    plan: dict,
    *,
    seconds: Any = 150,
    cascade: Any = None,
    lang: str = "fr",
    en_raw: dict | None = None,
) -> tuple[dict | None, dict | None, dict[str, Any]]:
    """Write French and English from their own raw plans. No translation step."""

    stats: dict[str, Any] = {
        "super": 0,
        "ultra_edit": 0,
        "ultra_judge": 0,
        "lightning": 0,
        "source": "rules",
        "reviewed": False,
    }
    if str(lang or "").lower().startswith("en"):
        en_plan, en_stats = await _write_film_single(
            plan, lang="en", seconds=seconds, cascade=cascade
        )
        stats.update(en_stats)
        if en_plan:
            stats["lightning"] = 1
        return None, en_plan, stats

    en_payload = en_raw if isinstance(en_raw, dict) and (en_raw.get("chapters") or []) else None
    if en_payload:
        en_payload = {
            **en_payload,
            "targetSeconds": resolve_duration(seconds if seconds is not None else plan.get("targetSeconds")),
        }
        (fr_plan, fr_stats), (en_plan, en_stats) = await asyncio.gather(
            _write_film_single(plan, lang="fr", seconds=seconds, cascade=cascade),
            _write_film_single(en_payload, lang="en", seconds=seconds, cascade=cascade),
        )
        stats.update(fr_stats)
        if en_plan:
            stats["lightning"] = 1
            stats["reread_en"] = en_stats.get("reread")
            stats["rereadBy_en"] = en_stats.get("rereadBy")
        else:
            stats["faults"] = en_stats.get("faults") or stats.get("faults")
        return fr_plan, en_plan, stats

    fr_plan, fr_stats = await _write_film_single(plan, lang="fr", seconds=seconds, cascade=cascade)
    stats.update(fr_stats)
    return fr_plan, None, stats


def _dest_from_marks(marks: list | None) -> dict | None:
    if not isinstance(marks, list):
        return None
    for mark in reversed(marks):
        if isinstance(mark, dict) and str(mark.get("name") or "").strip():
            return mark
    return None


def build_raw_from_moments(
    clock: dict | None,
    marks: list | None,
    live: dict | None,
    journal: dict | None,
    *,
    lang: str = "fr",
    seconds: Any = 0,
    now_ms: int | None = None,
    review: dict | None = None,
) -> dict[str, Any]:
    """Raw lines from local moments. Arrival coasts and off-band equator lines drop."""

    del clock, live, seconds, now_ms, review
    moments: list[dict] = []
    items: list[dict] = []
    if isinstance(journal, dict):
        moments.extend(item for item in (journal.get("moments") or []) if isinstance(item, dict))
        items.extend(item for item in (journal.get("items") or []) if isinstance(item, dict))
    items.extend(item for item in moments if str(item.get("kind") or "") in {"marina", "port", "poe"})
    dest = _dest_from_marks(marks if isinstance(marks, list) else None)
    english = str(lang or "").lower().startswith("en")
    bits: list[str] = []
    previous_lat: float | None = None
    for moment in moments:
        kind = str(moment.get("kind") or "")
        moment_dest = moment.get("dest") if isinstance(moment.get("dest"), dict) else dest
        dest_name = str(moment.get("toName") or (moment_dest or {}).get("name") or "")
        if kind == "coast":
            if _coast_is_arrival(moment, dest_name, items, moment_dest, lang):
                continue
            place = change_place_name(moment)
            if not place:
                continue
            bits.append(f"The boat skirts {place}." if english else f"Le bateau longe {place}.")
            continue
        if kind in {"climo", "equator"} or moment.get("equator") is True:
            phrase = place_phrase(
                moment.get("lat"),
                moment.get("lon"),
                lang,
                prev_lat=moment.get("prevLat", previous_lat),
            )
            latitude = moment.get("lat")
            if isinstance(latitude, (int, float)) and not isinstance(latitude, bool):
                previous_lat = float(latitude)
            if phrase:
                bits.append(f"The boat is {phrase}." if english else f"Le bateau est {phrase}.")
    if not bits:
        bits.append(
            "In the 2026 virtual simulation, the boat continues."
            if english
            else "Dans la simulation virtuelle de 2026, le bateau poursuit sa route."
        )
    dest_name = str((dest or {}).get("name") or "")
    return {
        "chapters": [{"id": "raw", "text": " ".join(bits), "fromName": "", "toName": dest_name}],
        "source": "rules",
        "lang": "en" if english else "fr",
        "simulationYear": 2026,
        "framing": "2026 virtual simulation" if english else "simulation virtuelle de 2026",
    }


def build_raw_script(
    clock: dict | None,
    marks: list | None,
    live: dict | None,
    journal: dict | None,
    *,
    lang: str = "fr",
    seconds: Any = 150,
    now_ms: int | None = None,
    review: dict | None = None,
) -> dict[str, Any]:
    """One raw chapter per review leg, or per clock leg when no review is supplied."""

    del live, journal, now_ms
    legs: list[dict] = []
    if isinstance(review, dict):
        legs = [leg for leg in (review.get("legs") or []) if isinstance(leg, dict)]
    if not legs and isinstance(clock, dict):
        legs = legs_from_clock(clock)
    clock_payload = clock if isinstance(clock, dict) else {"marks": marks or []}
    english = str(lang or "").lower().startswith("en")
    chapters: list[dict] = []
    for index, leg in enumerate(legs):
        origin = str(leg.get("from") or "")
        dest = str(leg.get("to") or "")
        window = {
            "from": {"name": origin},
            "to": {"name": dest},
            "fromName": origin,
            "toName": dest,
            "clock": clock_payload,
        }
        metrics = chapter_metrics(window, review if isinstance(review, dict) else None)
        label = _opening_nm_label(metrics.get("legNm"), lang)
        text = (
            f"Departure from {origin} for {dest}."
            if english
            else f"Départ de {origin} pour {dest}."
        )
        if label:
            text = f"{text} {label}."
        chapters.append(
            {
                "id": f"raw-{index}",
                "fromName": origin,
                "toName": dest,
                "text": text,
                "window": window,
            }
        )
    return {
        "chapters": chapters,
        "source": "rules",
        "targetSeconds": resolve_duration(seconds),
        "lang": "en" if english else "fr",
    }


__all__ = [
    "EQUATOR_BAND_DEG",
    "WRITTEN_SOURCE",
    "_arrival_harbor",
    "_chapter_stop_names",
    "_coast_is_arrival",
    "_coast_port_short",
    "_insert_missing_air",
    "_opening_nm_label",
    "_prefer_coast_ports",
    "build_raw_from_moments",
    "build_raw_script",
    "chapter_metrics",
    "film_ultra_open",
    "legs_from_clock",
    "norm_stop",
    "nova_scotia",
    "place_phrase",
    "reread_before_store",
    "same_stop",
    "spoken_sea_days",
    "translate_written_plan",
    "write_film_chain",
    "write_stored_plan",
]
