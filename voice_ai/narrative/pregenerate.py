"""Build a French or English plan for 2, 3, 5, 10 minutes, or the full story."""

from __future__ import annotations

import re
from typing import Any

from voice_ai.narrative.budget import resolve_duration
from voice_ai.narrative.cache import NarrativeCache
from voice_ai.narrative.calendar import (
    CREW_COUNT,
    OFFICIAL_LEG_COUNT,
    ROUTE_NM,
    SIMULATED_APPROACH_NM,
    SIMULATION_YEAR,
    load_alignment,
)
from voice_ai.narrative.condense import condense_written_plan

_DIGIT = re.compile(r"\d(?:[\d\u00a0, ]*\d)?")
_FRAMING = {
    "en": "2026 virtual simulation",
    "fr": "simulation virtuelle de 2026",
}


def _groups(text: str) -> list[str]:
    return [re.sub(r"[\s,\u00a0]", "", match.group(0)) for match in _DIGIT.finditer(text or "")]


def _iso_tokens(iso: str) -> set[str]:
    # Dates are taken from the chapter record, which already shifted the vendored clock.
    year, month, day = iso[:10].split("-")
    tokens = {year, month, str(int(month)), day, str(int(day))}
    return tokens


def _chapter_allowed(chapter: dict) -> set[str]:
    allowed = {str(SIMULATION_YEAR)}
    approach = chapter.get("approachNm")
    if isinstance(approach, int) and not isinstance(approach, bool):
        allowed.add(str(approach))
    for key in ("tA", "tB", "tAOfficial", "tBOfficial"):
        value = chapter.get(key)
        if isinstance(value, str) and len(value) >= 10:
            allowed.update(_iso_tokens(value))
    return allowed


def _brief_allowed() -> set[str]:
    return {
        str(SIMULATION_YEAR),
        "2027",
        str(SIMULATED_APPROACH_NM),
        str(ROUTE_NM),
        str(CREW_COUNT),
        "18",
        str(OFFICIAL_LEG_COUNT),
        "15",
        "5",
    }


def assert_no_invented_numbers(plan: dict) -> None:
    """Every digit run in the plan is a vendored date, approach, or official fact."""

    brief_allowed = _brief_allowed()
    for group in _groups(str(plan.get("brief") or "")):
        if group not in brief_allowed:
            raise ValueError(f"brief contains an unlisted number {group}")
    for chapter in plan.get("chapters") or []:
        if not isinstance(chapter, dict):
            continue
        allowed = _chapter_allowed(chapter)
        for group in _groups(str(chapter.get("text") or "")):
            if group not in allowed:
                raise ValueError(f"{chapter.get('id')} contains an unlisted number {group}")


def pregenerate_plan(
    lang: str = "fr",
    seconds: Any = 0,
    *,
    cache: NarrativeCache | None = None,
) -> dict[str, Any]:
    """Return a deterministic plan. A cache hit is returned as stored."""

    selected = "en" if str(lang or "").lower().startswith("en") else "fr"
    length = resolve_duration(seconds)
    store = cache if cache is not None else NarrativeCache()
    key = f"narrative-v1|{selected}|{length}|{SIMULATED_APPROACH_NM}|{ROUTE_NM}|{OFFICIAL_LEG_COUNT}"
    cached = store.get_json(key)
    if isinstance(cached, dict) and cached.get("chapters"):
        return cached
    alignment = load_alignment(selected)
    plan = {
        "lang": selected,
        "targetSeconds": length,
        "source": "rules",
        "simulationYear": alignment["simulation_year"],
        "framing": _FRAMING[selected],
        "brief": alignment["brief"],
        "officialRouteNm": alignment["official_route_nm"],
        "simulatedApproachNm": alignment["simulated_approach_nm"],
        "officialDeparture": alignment["official_departure"],
        "crew": alignment["crew"],
        "officialLegCount": alignment["official_leg_count"],
        "chapterCount": alignment["chapter_count"],
        "officialLegs": alignment["official_legs"],
        "chapters": alignment["chapters"],
        "endsInLaRochelle": True,
    }
    assert_no_invented_numbers(plan)
    condensed = condense_written_plan(plan, length, lang=selected)
    assert_no_invented_numbers(condensed)
    store.put_json(key, condensed)
    return condensed
