"""Verified v2 guards: exact stops, Corsica order, equator R3, sea days, air insert.

The suite is local. It does not read another repository and it does not call out.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re

import pytest

import voice_ai.narrative.film_script as fs
from voice_ai.narrative.equator import EQUATOR_BAND_DEG, place_phrase
from voice_ai.narrative.film_script import (
    _coast_is_arrival,
    build_raw_from_moments,
    spoken_sea_days,
)


def _coast(title: str, **extra: object) -> dict:
    row = {"kind": "coast", "title": title, "fact": title}
    row.update(extra)
    return row


def test_equator_only_near_the_line() -> None:
    assert EQUATOR_BAND_DEG <= 2.0
    assert place_phrase(0.4, -50.0, "fr") == "près de l'équateur"
    assert place_phrase(0.4, -50.0, "fr", prev_lat=-1.0) == "à l'équateur"
    assert place_phrase(-1.9, -30.0, "en") == "near the equator"
    for lat, lon in ((4.95, -52.35), (5.0, -86.33), (-4.9, -100.0), (3.0, -40.0)):
        assert "équateur" not in place_phrase(lat, lon, "fr"), (lat, lon)
        assert "equator" not in place_phrase(lat, lon, "en"), (lat, lon)


def test_other_coasts_are_kept() -> None:
    assert not _coast_is_arrival(_coast("Saint-Denis"), "Saint-Gilles (La Réunion)", [], None, "fr")


def test_arrival_coasts_match_the_harbor_exactly() -> None:
    assert _coast_is_arrival(_coast("Mata-Utu"), "Mata-Utu (Wallis-et-Futuna)", [], None, "fr")
    items = [{"kind": "marina", "title": "Marina de Dégrad des Cannes"}]
    assert _coast_is_arrival(
        _coast("Dégrad des Cannes"),
        "Cayenne (Guyane)",
        items,
        {"name": "Cayenne (Guyane)"},
        "fr",
    )
    assert not _coast_is_arrival(
        _coast("Cannes"),
        "Cayenne (Guyane)",
        items,
        {"name": "Cayenne (Guyane)"},
        "fr",
    )


def test_w11_pierre_is_not_saint_pierre_arrival_echo() -> None:
    """W11 : « Pierre » (côte) is not the arrival at Saint-Pierre."""

    dest = {"name": "Saint-Pierre (Saint-Pierre-et-Miquelon)", "lat": 46.78, "lon": -56.18}
    assert not _coast_is_arrival(
        _coast("Pierre", lat=46.5, lon=-56.0),
        "Saint-Pierre (Saint-Pierre-et-Miquelon)",
        [],
        dest,
        "fr",
    )


def test_w11_spoken_sea_days_zero_is_empty() -> None:
    assert spoken_sea_days(0, "fr") == ""
    assert spoken_sea_days(0, "en") == ""
    assert spoken_sea_days(float("nan"), "fr") == ""
    assert spoken_sea_days(float("inf"), "en") == ""
    assert spoken_sea_days(-3, "fr") == ""


def test_w10_build_raw_oct29_no_longe_arrival_or_equator_outside_band() -> None:
    """Raw sample for 29 Oct 2026: no arrival-coast echo and no off-band equator."""

    journal = {
        "moments": [
            {
                "kind": "coast",
                "title": "Mata-Utu",
                "toName": "Mata-Utu (Wallis-et-Futuna)",
                "dest": {"name": "Mata-Utu (Wallis-et-Futuna)"},
            },
            {
                "kind": "coast",
                "title": "Dégrad des Cannes",
                "toName": "Cayenne (Guyane)",
                "dest": {"name": "Cayenne (Guyane)"},
            },
            {"kind": "marina", "title": "Marina de Dégrad des Cannes"},
            {
                "kind": "coast",
                "title": "Saint-Denis",
                "toName": "Saint-Gilles (La Réunion)",
                "dest": {"name": "Saint-Gilles (La Réunion)"},
            },
            {"kind": "climo", "lat": 5.0, "lon": -52.0, "equator": True},
        ]
    }
    for lang in ("fr", "en"):
        plan = build_raw_from_moments(
            {},
            [],
            {},
            journal,
            lang=lang,
            seconds=0,
            now_ms=0,
            review=None,
        )
        blob = "\n".join(str(chapter.get("text") or "") for chapter in plan.get("chapters") or [])
        assert blob.strip(), lang
        assert re.search(r"longe\s+Mata[- ]Utu", blob, re.IGNORECASE) is None
        assert re.search(r"longe\s+D[ée]grad", blob, re.IGNORECASE) is None
        assert re.search(r"longe\s+Pierre\b", blob, re.IGNORECASE) is None
        assert re.search(r"along\s+Pierre\b", blob, re.IGNORECASE) is None
        assert "à l'équateur" not in blob.casefold()
        assert "at the equator" not in blob.casefold()


def test_short_hop_is_not_a_day_at_sea() -> None:
    assert spoken_sea_days(0.2, "fr") == "moins d'un jour de mer"
    assert spoken_sea_days(0.2, "en") == "less than a day at sea"
    assert spoken_sea_days(1, "fr") == "un jour de mer"
    assert spoken_sea_days(2.5, "fr") == "trois jours de mer"
    assert spoken_sea_days(2.5, "en") == "three days at sea"
    assert spoken_sea_days(9, "fr") == "une dizaine de jours de mer"


def test_same_stop_exact_match_no_substring() -> None:
    assert fs.same_stop("Ajaccio", "Ajaccio (Corse)") is True
    assert fs.same_stop("Nouméa", "Noumea") is True
    assert fs.same_stop("Saint-Maur", "Saint-Maur (Berry, Indre)") is True
    assert fs.same_stop("Port", "Porto Vecchio") is False
    assert fs.same_stop("York", "New York") is False
    assert fs.same_stop("Mont", "Montréal") is False
    assert fs.same_stop("Scotia", "Nova Scotia") is False
    assert fs.same_stop("Ecosse", "Nouvelle-Écosse") is False
    assert fs.same_stop("AJACCIO", "ajaccio") is True
    assert fs.same_stop("port", "PORT") is True
    assert fs.same_stop("", "Ajaccio") is False
    assert fs.same_stop("Ajaccio", "") is False
    assert fs.same_stop(None, "Ajaccio") is False
    assert fs.same_stop("Ajaccio", None) is False


def test_corsica_trace_order_and_ile_rousse() -> None:
    assert fs._coast_port_short("Ile Rousse") == "L'Île-Rousse"
    assert fs._coast_port_short("L'Île-Rousse") == "L'Île-Rousse"
    ordered = fs._prefer_coast_ports(
        ["Bonifacio", "Porto-Vecchio", "Bastia", "L'Île-Rousse", "Calvi"],
        {"fr": "la Corse"},
    )
    assert ordered == ["Calvi", "L'Île-Rousse"]


def test_nova_scotia_row() -> None:
    row = fs.nova_scotia()
    assert row["en"] == "Nova Scotia"
    assert row["fr"] == "Nouvelle-Écosse"
    assert "nova scotia" in row["aliases"]


def test_r2_arrival_harbor_failure_is_logged_not_silent(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _boom(*_args: object, **_kwargs: object) -> str:
        raise ValueError("simulated harbor lookup failure")

    caplog.set_level(logging.WARNING)
    monkeypatch.setattr(fs, "_arrival_harbor", _boom)
    dest = {"name": "Mata-Utu", "lat": -13.2, "lon": -176.2}
    assert (
        fs._coast_is_arrival(
            {"kind": "coast", "title": "Pago Pago", "fact": "Pago Pago"},
            "Mata-Utu (Wallis-et-Futuna)",
            [],
            dest,
            "fr",
        )
        is False
    )
    assert any("_arrival_harbor failed" in record.message for record in caplog.records)


def test_r4_insert_missing_air_at_head_when_no_anchor() -> None:
    rows = [{"name": "La Rochelle"}, {"name": "Ajaccio (Corse)"}]
    clock = [{"name": "Halifax (Nouvelle-Écosse)", "filmNm": 8780.0}]
    out = fs._insert_missing_air(rows, clock)
    assert out[0]["name"] == "Halifax (Nouvelle-Écosse)"
    assert [row["name"] for row in out[1:]] == ["La Rochelle", "Ajaccio (Corse)"]
    assert out[0]["nm"] == 8780.0


def test_legs_from_clock_uses_the_odometer_gap() -> None:
    clock = {
        "marks": [
            {"name": "Halifax (Nouvelle-Écosse)", "filmNm": 1000.0},
            {"name": "Saint-Pierre (Saint-Pierre-et-Miquelon)", "filmNm": 1497.0},
        ]
    }
    legs = fs.legs_from_clock(clock)
    assert len(legs) == 1
    assert legs[0]["legNm"] == 497.0
    assert math.isclose(legs[0]["legNm"], 497.0)


def test_write_film_chain_never_calls_translate_written_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _trap(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("translate_written_plan must not run")

    def _cascade(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("cascade must not run")

    monkeypatch.setattr(fs, "translate_written_plan", _trap)
    monkeypatch.setattr(fs, "film_ultra_open", lambda: False)

    async def _fake_write(_plan: dict, *, lang: str, cascade: object, seconds: object) -> tuple:
        del lang, cascade, seconds
        text = (_plan.get("chapters") or [{}])[0].get("text") or "x"
        chapter = {"id": "a", "text": text, "source": fs.WRITTEN_SOURCE}
        return (
            {"chapters": [chapter], "source": fs.WRITTEN_SOURCE, "targetSeconds": 150},
            {"rewritten": 1, "source": fs.WRITTEN_SOURCE},
        )

    async def _ok_reread(*_args: object, **_kwargs: object) -> tuple[bool, dict]:
        return True, {"source": "rules"}

    monkeypatch.setattr(fs, "write_stored_plan", _fake_write)
    monkeypatch.setattr(fs, "reread_before_store", _ok_reread)

    fr_raw = {"targetSeconds": 150, "chapters": [{"id": "a", "text": "Le 1er juin, départ vers Ajaccio."}]}
    en_raw = {"targetSeconds": 150, "chapters": [{"id": "a", "text": "On June 1, departure for Ajaccio."}]}
    fr_plan, en_plan, stats = asyncio.run(
        fs.write_film_chain(fr_raw, seconds=150, en_raw=en_raw, cascade=_cascade)
    )
    assert fr_plan and en_plan
    assert stats.get("lightning") == 1
