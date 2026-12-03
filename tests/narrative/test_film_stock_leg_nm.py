"""L1 / F3 : frozen raw and written stock share the leg-mile labels.

The texts are the verified stock, including the plan-review labels on the
Halifax return and the Papeete opening. Comparison stays local.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

from voice_ai.narrative.film_script import _opening_nm_label, build_raw_script, chapter_metrics

FIX = Path(__file__).resolve().parent / "fixtures"
RAW_150 = FIX / "stock_150_raw_2026-10-29.json"
WRITTEN = FIX / "stock_integral_written_2026-10-29.json"

_FR_NM = re.compile(r"(\d[\d \u00a0]*\d|\d)\s+milles")
_EN_NM = re.compile(r"([\d,]+)\s+miles")


def _first_leg_nm(text: str, *, lang: str) -> str | None:
    if not text:
        return None
    found = (_EN_NM if lang == "en" else _FR_NM).search(text)
    if not found:
        return None
    raw = found.group(1).replace("\u00a0", " ").replace(",", "")
    return re.sub(r"\s+", " ", raw.strip())


def _chapters_by_id(plan: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for chapter in plan.get("chapters") or []:
        if isinstance(chapter, dict) and chapter.get("id"):
            out[str(chapter["id"])] = chapter
    return out


def test_frozen_raw_150_and_written_integral_share_leg_nm_by_chapter() -> None:
    raw = json.loads(RAW_150.read_text(encoding="utf-8"))
    written = json.loads(WRITTEN.read_text(encoding="utf-8"))
    raw_by_id = _chapters_by_id(raw)
    fr_written = _chapters_by_id(written["fr"])

    shared = sorted(set(raw_by_id) & set(fr_written))
    assert shared, "aucun chapitre commun entre brut 150 et rédigé intégral"

    mismatches: list[str] = []
    for chapter_id in shared:
        raw_nm = _first_leg_nm(raw_by_id[chapter_id].get("text") or "", lang="fr")
        written_nm = _first_leg_nm(fr_written[chapter_id].get("text") or "", lang="fr")
        if raw_nm is None and written_nm is None:
            continue
        if raw_nm != written_nm:
            mismatches.append(f"{chapter_id}: brut={raw_nm!r} rédigé={written_nm!r}")
    assert not mismatches, "\n".join(mismatches)


def _norm_digits(label: str | None) -> str:
    return re.sub(r"[\s,\u00a0]", "", label or "")


def test_written_fr_and_en_share_mile_labels_on_halifax_and_papeete_legs() -> None:
    written = json.loads(WRITTEN.read_text(encoding="utf-8"))
    french = _chapters_by_id(written["fr"])
    english = _chapters_by_id(written["en"])
    for chapter_id in ("leg-7", "leg-8", "leg-10"):
        french_nm = _first_leg_nm(french[chapter_id]["text"], lang="fr")
        english_nm = _first_leg_nm(english[chapter_id]["text"], lang="en")
        assert _norm_digits(french_nm) == _norm_digits(english_nm)
        if chapter_id in ("leg-7", "leg-8"):
            assert _norm_digits(french_nm) == "497"
        if chapter_id == "leg-10":
            assert _norm_digits(french_nm) == "6511"


def test_opening_nm_label_matches_chapter_metrics_halifax_hop() -> None:
    """Plan-review legNm is the spoken label. The clock is not asked to invent it."""

    marks = [
        {"name": "Halifax (Nouvelle-Écosse)", "filmNm": 8780.6263},
        {"name": "Saint-Pierre (Saint-Pierre-et-Miquelon)", "filmNm": 9160.2308},
    ]
    clock = {
        "t0": "2026-05-15T08:00:00Z",
        "marks": marks,
        "vertices": [
            {
                "iso": "2026-08-12T03:59:04Z",
                "lat": 44.65,
                "lon": -63.57,
                "vehicle": "plane",
                "filmNm": 8780.6263,
            },
            {
                "iso": "2026-08-15T08:59:54Z",
                "lat": 46.78,
                "lon": -56.18,
                "vehicle": "side",
                "filmNm": 9160.2308,
            },
        ],
    }
    review = {
        "legs": [
            {
                "from": "Halifax (Nouvelle-Écosse)",
                "to": "Saint-Pierre (Saint-Pierre-et-Miquelon)",
                "legNm": 497,
                "daysAtSea": 2.6,
                "plannedKnots": 8,
            }
        ]
    }
    now_ms = int(datetime(2026, 8, 20, tzinfo=UTC).timestamp() * 1000)
    plan = build_raw_script(
        clock,
        marks,
        {"iso": "2026-08-20T00:00:00Z"},
        None,
        lang="fr",
        seconds=150,
        now_ms=now_ms,
        review=review,
    )
    hop = next(
        chapter
        for chapter in plan["chapters"]
        if "Halifax" in (chapter.get("fromName") or "") and "Saint-Pierre" in (chapter.get("toName") or "")
    )
    window = hop.get("window") or {}
    leg_nm = chapter_metrics(
        {**window, "fromName": hop.get("fromName"), "toName": hop.get("toName")},
        review,
    )["legNm"]
    assert leg_nm == 497
    label = _opening_nm_label(leg_nm, "fr")
    assert label in (hop.get("text") or "")
