"""Corpus audit and the offline CLI."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from voice_ai.speech_qa.cli import main, render_report
from voice_ai.speech_qa.corpus import (
    audit_repository,
    extract_film_chapters,
    load_samples,
)

ROOT = Path(__file__).resolve().parents[2]


def _codes(report, source: str, sample_id: str, language: str) -> tuple[str, ...]:
    matches = [
        item
        for item in report.results
        if item.sample.source == source
        and item.sample.sample_id == sample_id
        and item.sample.language == language
    ]
    assert len(matches) == 1
    return tuple(issue.code for issue in matches[0].lint.issues)


def test_bilingual_fixture_keeps_branch_language() -> None:
    payload = {
        "fr": {"chapters": [{"id": "a", "text": "Bonjour."}]},
        "en": {"chapters": [{"id": "a", "text": "Hello."}]},
    }
    chapters = extract_film_chapters(payload)
    assert [(item.language, item.sample_id, item.text) for item in chapters] == [
        ("fr", "a", "Bonjour."),
        ("en", "a", "Hello."),
    ]


def test_repository_corpus_is_stable() -> None:
    samples = load_samples()
    assert [(item.language, item.sample_id) for item in samples[:2]] == [
        ("en", "money-refusal"),
        ("fr", "money-refusal"),
    ]
    film_150 = [
        item
        for item in samples
        if item.source == "tests/fixtures/naviguide/film_150_raw_2026-10-29.json"
    ]
    assert len(film_150) == 18
    assert {item.language for item in film_150} == {"fr"}
    integral = [
        item
        for item in samples
        if item.source.endswith("film_integral_written_2026-10-29.json")
    ]
    assert len(integral) == 36
    assert {item.language for item in integral} == {"en", "fr"}
    first = audit_repository()
    second = audit_repository()
    assert render_report(first) == render_report(second)
    assert len(first.results) == 79
    assert first.passed == 50
    assert first.failed == 29
    assert first.exit_code == 1
    assert first.network_calls == 0
    assert _codes(first, "voice_ai/persona/guard.py", "money-refusal", "en") == ()
    assert _codes(first, "voice_ai/persona/guard.py", "money-refusal", "fr") == ()
    harness = "voice_ai/harness/fixtures/film_chapters.en.json"
    assert _codes(first, harness, "leg-1", "en") == ("unit",)
    integral_fr = "tests/fixtures/naviguide/film_integral_written_2026-10-29.json"
    assert "length" in _codes(first, integral_fr, "leg-0", "fr")


def test_cli_prints_summary_without_spoken_text(capsys: pytest.CaptureFixture[str]) -> None:
    code = main([])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.err == ""
    assert "network_calls: 0" in captured.out
    assert "lexicon_entries: 18" in captured.out
    assert "| pass | persona | en | voice_ai/persona/guard.py | money-refusal | - |" in captured.out
    assert (
        "| fail | film | en | voice_ai/harness/fixtures/film_chapters.en.json | leg-1 | unit |"
        in captured.out
    )
    assert "One or more samples failed." in captured.out
    assert "5153" not in captured.out
    assert "https://" not in captured.out
    assert "http://" not in captured.out


def test_cli_root_and_bad_arguments(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    clean = tmp_path / "film_chapters.en.json"
    clean.write_text(
        json.dumps({"chapters": [{"id": "leg-1", "text": "The boat left Brest."}]}),
        encoding="utf-8",
    )
    assert main(["--root", str(tmp_path)]) == 0
    clean_out = capsys.readouterr().out
    assert "All samples passed." in clean_out

    dirty = {
        "chapters": [
            {
                "id": "leg-9",
                "text": "See https://example.com/hidden for the **12 kn** leg.",
            }
        ]
    }
    clean.write_text(json.dumps(dirty), encoding="utf-8")
    assert main(["--root", str(tmp_path)]) == 1
    dirty_out = capsys.readouterr().out
    assert "example.com" not in dirty_out
    assert "hidden" not in dirty_out
    assert "https://" not in dirty_out
    assert "url" in dirty_out
    assert "markdown" in dirty_out
    assert "unit" in dirty_out

    assert main(["--max-words", "0"]) == 2
    assert main(["--root", str(tmp_path / "missing")]) == 2
    assert main(["--nope"]) == 2


def test_module_cli_exits_when_the_audit_fails() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "voice_ai.speech_qa"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 1, completed.stderr
    assert completed.stderr == ""
    assert "samples: 79" in completed.stdout
    assert "passed: 50" in completed.stdout
    assert "failed: 29" in completed.stdout
    assert "network_calls: 0" in completed.stdout
