"""Demo CLI: deterministic trace, redacted summary, exit 0."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from voice_ai.dtmf_menu.cli import build_demo, demo_secrets, main, render_demo

ROOT = Path(__file__).resolve().parents[2]


def _assert_clean(text: str) -> None:
    email, phone, card = demo_secrets()
    assert email not in text
    assert phone not in text
    assert card not in text
    assert "example.com" not in text
    assert "555" not in text
    assert "@" not in text


def test_demo_summary_is_deterministic_and_redacted() -> None:
    first = render_demo("en")
    second = render_demo("en")
    assert first == second
    _assert_clean(first)
    assert first.startswith("# DTMF routing trace\nlanguage: en\n")
    assert "key=1 action=expedition_briefing accepted=true" in first
    assert "key=2 action=film_narration accepted=true" in first
    assert "key=3 action=stops_milestones accepted=true" in first
    assert "key=0 action=crew_handoff accepted=true" in first
    assert 'reason="multi_digit_rejected" digit_count=16' in first
    assert "15 May 2027" in first
    assert "2027-05-15" not in first
    assert "once the boat is financed" in first
    assert "38747" in first
    assert "38,747" in first
    assert "2026 virtual simulation" in first
    assert "## JSON\n" in first
    assert "## Markdown\n" in first
    payload = first.split("## JSON\n", 1)[1].split("## Markdown\n", 1)[0]
    document = json.loads(payload)
    assert document["topics_covered"] == [
        "expedition_briefing",
        "film_narration",
        "stops_milestones",
        "crew_handoff",
    ]
    assert document["languages_used"] == ["en"]
    assert document["stops_discussed"] == ["la-rochelle", "ajaccio", "fort-de-france"]
    assert document["film_chapter_reached"] == "leg-0"
    assert document["sms_sent"] is False
    assert document["handoff_requested"] is True
    assert document["refusal_count"] == 1
    assert any("[redacted]" in line for line in document["highlights"])
    routes, summary = build_demo("en")
    assert len(routes) == 5
    assert summary.to_dict() == document


def test_french_demo_speaks_french() -> None:
    text = render_demo("fr")
    _assert_clean(text)
    assert "language: fr\n" in text
    assert "Briefing de l'expédition." in text
    assert "simulation virtuelle de 2026" in text
    assert "38 747" in text
    assert "Séquence au clavier refusée" in text
    payload = text.split("## JSON\n", 1)[1].split("## Markdown\n", 1)[0]
    document = json.loads(payload)
    assert document["languages_used"] == ["fr"]
    assert "# Post-call summary" in text.split("## Markdown\n", 1)[1]


def test_main_prints_the_demo_and_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--demo-summary"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out == render_demo("en")
    _assert_clean(captured.out)


def test_main_lang_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--lang", "fr", "--demo-summary"]) == 0
    captured = capsys.readouterr()
    assert captured.out == render_demo("fr")
    assert main(["--demo-summary", "--lang=en"]) == 0


def test_main_requires_the_demo_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 2
    captured = capsys.readouterr()
    assert "error: --demo-summary is required" in captured.err
    assert captured.out == ""
    assert main(["--lang", "fr"]) == 2


def test_main_rejects_unknown_language(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--demo-summary", "--lang", "de"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err


def test_module_cli_exits_zero_and_stays_clean() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "voice_ai.dtmf_menu", "--demo-summary", "--lang", "en"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stderr == ""
    assert completed.stdout == render_demo("en")
    _assert_clean(completed.stdout)
