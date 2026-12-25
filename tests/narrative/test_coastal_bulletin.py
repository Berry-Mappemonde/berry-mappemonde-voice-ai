"""Coastal bulletin in French, English, and Spanish, from local snapshots."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from voice_ai.narrative.coast import coast_geo
from voice_ai.narrative.coastal_bulletin import (
    build_coastal_bulletin,
    bulletin_language,
    coast_name_in_utterance,
    coastal_bulletin_for_snapshot,
    wants_coastal_bulletin,
)
from voice_ai.tools.grounding import ToolResult
from voice_ai.tools.weather import get_boat_position_and_weather
from voice_ai.worker.snapshot import sea_spoken, wind_spoken

_FRESH = Path(__file__).resolve().parents[1] / "tools" / "fixtures" / "fresh"
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _payload(name: str) -> dict:
    return json.loads((_FRESH / name).read_text(encoding="utf-8"))


def test_fresh_snapshot_reuses_worker_speech_and_the_snapshot_time() -> None:
    sea = _payload("sea_state.json")
    wind = _payload("grib_summary.json")
    bulletin = coastal_bulletin_for_snapshot(_FRESH, coast_name="Calvi")
    sea_lines = sea_spoken(
        sea["payload"]["wave"]["height_m"],
        sea["payload"]["wave"]["period_s"],
        sea["payload"]["wave"]["direction_deg"],
        sea["payload"]["current"]["speed_kmh"],
        sea["payload"]["current"]["direction_deg"],
    )
    wind_lines = wind_spoken(
        wind["payload"]["wind"]["speed_kn"],
        wind["payload"]["wind"]["direction_deg"],
        wind["payload"]["wind"]["gusts_kn"],
        wind["payload"]["pressure_hpa"],
        wind["payload"]["precipitation_mm"],
    )
    assert sea["fetched_at"] == wind["fetched_at"]
    assert bulletin.observed_at == sea["fetched_at"]
    assert sea_lines["en"] in bulletin.en
    assert sea_lines["fr"] in bulletin.fr
    assert wind_lines["en"] in bulletin.en
    assert wind_lines["fr"] in bulletin.fr
    assert "Corsica" in bulletin.en
    assert "la Corse" in bulletin.fr
    assert "Córcega" in bulletin.es
    assert bulletin.observed_at in bulletin.en
    assert bulletin.observed_at in bulletin.fr
    assert bulletin.observed_at in bulletin.es
    assert "Altura de ola" in bulletin.es
    assert "Viento" in bulletin.es


def test_missing_snapshot_has_no_date_and_no_invented_coast(tmp_path: Path) -> None:
    bulletin = coastal_bulletin_for_snapshot(tmp_path, coast_name="Atlantis")
    assert bulletin.observed_at is None
    for text in (bulletin.fr, bulletin.en, bulletin.es):
        assert _DATE.search(text) is None
        assert "Atlantis" not in text
    assert "I have no local sea snapshot." in bulletin.en
    assert "Je n'ai pas de relevé de mer en local." in bulletin.fr
    assert "No tengo un relevo de mar en local." in bulletin.es
    assert bulletin.fr != bulletin.en != bulletin.es


def test_a_timestamp_that_is_not_a_snapshot_time_is_omitted() -> None:
    weather = get_boat_position_and_weather(snapshot_dir=None)
    facts = dict(weather.facts)
    sea = dict(facts["sea_state"])
    sea["fetched_at"] = "tomorrow"
    facts["sea_state"] = sea
    result = ToolResult(
        name=weather.name,
        ok=weather.ok,
        spoken=dict(weather.spoken),
        facts=facts,
    )
    bulletin = build_coastal_bulletin(result)
    assert bulletin.observed_at is None
    assert _DATE.search(bulletin.en) is None


def test_a_sentence_keeps_an_anchored_port() -> None:
    place = coast_name_in_utterance("Bulletin côtier pour Calvi, s'il vous plaît.")
    assert place == "calvi"
    assert coast_geo(place) == ("la Corse", "Corsica", "island")
    bulletin = coastal_bulletin_for_snapshot(_FRESH, coast_name=place)
    assert "la Corse" in bulletin.fr
    assert "Corsica" in bulletin.en
    assert "Córcega" in bulletin.es
    spaced = coast_name_in_utterance("Coastal bulletin for Porto Vecchio.")
    assert spaced == "porto-vecchio"
    assert coast_geo(spaced)[0] == "la Corse"
    assert coast_name_in_utterance("Coastal bulletin, please.") is None
    assert coast_name_in_utterance("Bulletin côtier pour Atlantis.") is None


def test_the_module_imports_on_its_own() -> None:
    completed = subprocess.run(
        [sys.executable, "-c", "import voice_ai.narrative.coastal_bulletin"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_phrase_language() -> None:
    assert wants_coastal_bulletin("Bulletin côtier, s'il vous plaît.")
    assert wants_coastal_bulletin("Coastal bulletin, please.")
    assert wants_coastal_bulletin("Quiero el boletín costero.")
    assert not wants_coastal_bulletin("Where is the boat?")
    assert bulletin_language("Boletín costero", "en-US") == "es"
    assert bulletin_language("Coastal bulletin", "fr-FR") == "en"
    assert bulletin_language("Bulletin côtier", "en-US") == "fr"
