"""VA-35 manifest: deterministic Markdown and JSON for the Devpost paste."""

from __future__ import annotations

import json
from pathlib import Path

from voice_ai.app.twiml import WELCOME_GREETING
from voice_ai.submission import content
from voice_ai.submission.content import (
    DEVPOST_ANSWER,
    FEATURE_FREEZE,
    JUDGING_START,
    PHONE_PLACEHOLDER,
    TAGLINE,
    WINDOW_END,
    WINDOW_START,
)
from voice_ai.submission.facts import (
    CREW_PHRASE,
    FILM_SENTENCE,
    OFFICIAL_CREW,
    OFFICIAL_DEPARTURE_EN,
    OFFICIAL_DEPARTURE_ISO,
    OFFICIAL_ROUTE_NM,
    OFFICIAL_SIMULATED_APPROACH_NM,
    SEPARATION_SENTENCE,
)
from voice_ai.submission.policy import FORBIDDEN_HOSTS
from voice_ai.submission.render import build_manifest, render_json, render_markdown

ROOT = Path(__file__).resolve().parents[2]


def test_markdown_and_json_are_deterministic() -> None:
    assert render_markdown() == render_markdown()
    assert render_json() == render_json()
    assert render_json().endswith("\n")
    assert render_markdown().endswith("\n")
    again = json.dumps(build_manifest(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    assert render_json() == again


def test_manifest_carries_the_official_facts_and_keeps_the_simulation_separate() -> None:
    payload = build_manifest()
    facts = payload["facts"]
    assert facts["departure_iso"] == OFFICIAL_DEPARTURE_ISO == "2027-05-15"
    assert facts["departure_en"] == OFFICIAL_DEPARTURE_EN == "15 May 2027"
    assert facts["route_nm"] == OFFICIAL_ROUTE_NM == 38747
    assert facts["route_prose"] == "38,747"
    assert facts["crew"] == OFFICIAL_CREW == 6
    assert facts["crew_phrase"] == CREW_PHRASE == "crew of 6"
    assert facts["simulation_year"] == 2026
    assert facts["film"] == FILM_SENTENCE
    assert facts["simulated_approach_nm"] == OFFICIAL_SIMULATED_APPROACH_NM == 39384
    assert facts["simulated_approach_prose"] == "39,384"
    assert facts["simulated_approach_nm"] != facts["route_nm"]
    assert facts["separation_sentence"] == SEPARATION_SENTENCE
    assert facts["separated_from_official_route"] is True
    assert payload["network_calls"] == 0
    assert payload["license"] == "Apache-2.0"
    assert payload["version"] == "va-35"
    assert payload["tagline"] == TAGLINE


def test_manifest_maps_five_criteria_and_the_freeze_window() -> None:
    payload = build_manifest()
    criteria = payload["judging_criteria"]
    assert [item["name"] for item in criteria] == [
        "Technological Implementation",
        "Design",
        "Potential Impact",
        "Innovation/Idea",
        "Presentation",
    ]
    assert [item["weight_percent"] for item in criteria] == [20, 20, 20, 20, 20]
    assert sum(item["weight_percent"] for item in criteria) == 100
    assert all(item["evidence"].strip() for item in criteria)

    calls = payload["judge_calls"]
    assert calls["window_start"] == WINDOW_START == "25 January 2027, 8:00 PM ET"
    assert calls["window_end"] == WINDOW_END == "16 February 2027, 5:00 PM PT"
    assert calls["feature_freeze"] == FEATURE_FREEZE == "17 January 2027"
    assert calls["judging_start"] == JUDGING_START
    assert calls["phone_placeholder"] == PHONE_PLACEHOLDER == "{JUDGE_PHONE_NUMBER}"
    assert len(calls["lines"]) == 5
    assert payload["transparency"]["devpost_answer"] == DEVPOST_ANSWER == "Existed & Updated"
    assert {row["status"] for row in payload["transparency"]["rows"]} == {
        "Existed",
        "Created for the hackathon",
    }
    assert all(
        row["existed_before"].strip() and row["created_for_hackathon"].strip()
        for row in payload["transparency"]["rows"]
    )
    clocks = [beat["clock"] for beat in payload["video_beats"]]
    assert clocks[0] == "0:00–0:15"
    assert clocks[-1] == "2:55–3:00"


def test_markdown_is_the_copy_paste_and_names_no_forbidden_host() -> None:
    text = render_markdown()
    for heading in (
        "## Tagline",
        "## Story",
        "## Architecture summary",
        "## Video beats",
        "## Judge test calls",
        "## Existed vs Created for Hackathon",
        "## Judging criteria",
        "## Expedition facts",
        "## License",
    ):
        assert heading in text
    assert TAGLINE in text
    assert "Track 1: The Voice AI Agent" in text
    assert "first 15 seconds" in text
    assert "3:00" in text
    assert "without placing a call" in text
    for host in FORBIDDEN_HOSTS:
        assert host not in text
        assert host not in render_json()


def test_the_devpost_text_quotes_the_real_greeting() -> None:
    """The greeting says that the Captain is an AI, so the submission must too."""

    assert content.WELCOME_GREETING == WELCOME_GREETING
    draft = ROOT / "docs" / "DEVPOST-SUBMISSION-DRAFT.md"
    assert f'He answers "{WELCOME_GREETING}"' in render_markdown()
    assert f'He answers "{WELCOME_GREETING}"' in draft.read_text(encoding="utf-8")
