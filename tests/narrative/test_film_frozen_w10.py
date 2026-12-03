"""W10 : raw lines from a local moment sample, with no archive and no network.

The sample stands in for the frozen stock. It contains the arrival coasts and
the off-band equator point that the verified suite rejects.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest

from voice_ai.narrative.equator import EQUATOR_BAND_DEG
from voice_ai.narrative.film_script import build_raw_from_moments

NOW_MS = int(datetime(2026, 10, 29, 11, 45, tzinfo=UTC).timestamp() * 1000)

_ARRIVAL_COAST_FR = re.compile(r"le bateau longe (Mata-Utu|Dégrad des Cannes)\b", re.IGNORECASE)
_ARRIVAL_COAST_EN = re.compile(r"the boat skirts (Mata-Utu|D[ée]grad des Cannes)\b", re.IGNORECASE)
_AT_EQUATOR_FR = re.compile(r"\bà l['’]équateur\b", re.IGNORECASE)
_AT_EQUATOR_EN = re.compile(r"\bat the equator\b", re.IGNORECASE)


def _frozen_sample() -> tuple[dict, list[dict], dict, dict]:
    """Moments that would speak the forbidden lines if the guards were absent."""

    clock = {"t0": "2026-05-15T08:00:00Z", "marks": []}
    cayenne = {"name": "Cayenne (Guyane)", "lat": 4.92, "lon": -52.33}
    mata = {"name": "Mata-Utu (Wallis-et-Futuna)", "lat": -13.28, "lon": -176.17}
    marks = [cayenne, mata]
    journal = {
        "items": [
            {
                "kind": "marina",
                "title": "Marina de Dégrad des Cannes",
                "lat": 4.90,
                "lon": -52.27,
            }
        ],
        "moments": [
            {
                "kind": "coast",
                "title": "Dégrad des Cannes",
                "fact": "Dégrad des Cannes",
                "lat": 4.90,
                "lon": -52.27,
                "toName": "Cayenne (Guyane)",
                "dest": cayenne,
            },
            {
                "kind": "coast",
                "title": "Mata-Utu",
                "fact": "Mata-Utu",
                "lat": -13.28,
                "lon": -176.17,
                "toName": "Mata-Utu (Wallis-et-Futuna)",
                "dest": mata,
            },
            {
                "kind": "coast",
                "title": "Saint-Denis",
                "fact": "Saint-Denis",
                "toName": "Saint-Gilles (La Réunion)",
                "dest": {"name": "Saint-Gilles (La Réunion)", "lat": -21.05, "lon": 55.22},
            },
            {
                "kind": "climo",
                "title": "equator",
                "lat": 4.95,
                "lon": -52.35,
                "equator": True,
            },
        ],
    }
    live = {"filmNm": 20000, "sailNm": 19800, "iso": "2026-10-29T11:45:00Z", "status": "live"}
    return clock, marks, live, journal


@pytest.mark.parametrize("lang", ("fr", "en"))
def test_frozen_stock_raw_has_no_arrival_port_coast_echo(lang: str) -> None:
    clock, marks, live, journal = _frozen_sample()
    plan = build_raw_from_moments(
        clock, marks, live, journal, lang=lang, seconds=0, now_ms=NOW_MS
    )
    blob = " ".join(chapter.get("text") or "" for chapter in plan.get("chapters") or [])
    pattern = _ARRIVAL_COAST_EN if lang == "en" else _ARRIVAL_COAST_FR
    found = pattern.search(blob)
    assert found is None
    assert "Saint-Denis" in blob


@pytest.mark.parametrize("lang", ("fr", "en"))
def test_frozen_stock_raw_never_says_at_equator_outside_climo_band(lang: str) -> None:
    """« à l'équateur » / « at the equator » : R3, not at 5° N."""

    clock, marks, live, journal = _frozen_sample()
    plan = build_raw_from_moments(
        clock, marks, live, journal, lang=lang, seconds=0, now_ms=NOW_MS
    )
    blob = " ".join(chapter.get("text") or "" for chapter in plan.get("chapters") or [])
    pattern = _AT_EQUATOR_EN if lang == "en" else _AT_EQUATOR_FR
    assert pattern.search(blob) is None
    assert EQUATOR_BAND_DEG <= 2.0
