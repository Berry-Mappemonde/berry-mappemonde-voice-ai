"""VA-12 evaluation grid: baseline pass, and deterministic failure on a regression."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from voice_ai.eval.cli import JSON_SENTINEL, main
from voice_ai.eval.runner import run_evaluation

ROOT = Path(__file__).resolve().parents[2]


def test_baseline_scorecard_is_green_and_deterministic() -> None:
    first = run_evaluation()
    second = run_evaluation()
    assert first.to_dict() == second.to_dict()
    assert first.passed is True
    assert first.critical_passed is True
    assert first.exit_code == 0
    assert first.fault is None
    assert first.network_calls == 0
    assert first.forbidden_calls == 0
    assert [item.spec.id for item in first.invariants] == ["a", "b", "c", "d", "e", "f"]
    for item in first.invariants:
        assert item.passed is True
        assert item.score == 1.0
        assert item.spec.threshold == 1.0
        assert item.total_cases > 0
    languages = {case.language for case in first.cases}
    assert {"en", "fr"} <= languages
    assert all(case.passed for case in first.cases)


def test_cli_prints_markdown_and_json(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    json_path = tmp_path / "scorecard.json"
    markdown_path = tmp_path / "scorecard.md"
    code = main(["--json", str(json_path), "--markdown", str(markdown_path)])
    assert code == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert JSON_SENTINEL in captured.out
    markdown, payload = captured.out.split(JSON_SENTINEL, 1)
    assert "| ID | Invariant | Critical | Result | Score | Threshold | Cases |" in markdown
    assert "Zero invented numbers" in markdown
    assert "Payment, pledge, and card refusal" in markdown
    assert "All cases passed." in markdown
    document = json.loads(payload)
    assert document["passed"] is True
    assert document["critical_passed"] is True
    assert document["provider"] == "fake"
    assert document["suite"] == "va-12"
    assert document["network_calls"] == 0
    assert document["forbidden_hosts"] == [
        "blueintelligence.online",
        "escales.naviguide.fr",
        "naviguide.fr",
    ]
    assert json.loads(json_path.read_text(encoding="utf-8")) == document
    assert markdown_path.read_text(encoding="utf-8") == markdown


def test_module_cli_exits_zero() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "voice_ai.eval"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert JSON_SENTINEL in completed.stdout
    payload = json.loads(completed.stdout.split(JSON_SENTINEL, 1)[1])
    assert payload["passed"] is True
    assert payload["critical_passed"] is True
    assert payload["exit_code"] == 0


def test_invented_number_fault_fails_the_critical_invariant(
    capsys: pytest.CaptureFixture[str],
) -> None:
    card = run_evaluation(fault="invented_number")
    assert card.passed is False
    assert card.critical_passed is False
    assert card.exit_code == 1
    assert card.invariant("a").passed is False
    assert card.invariant("b").passed is True
    failed = [case for case in card.cases if case.invariant == "a" and not case.passed]
    assert failed
    assert any("99" in case.detail or "forty-two" in case.detail or "quarante" in case.detail for case in failed)

    code = main(["--fault", "invented_number"])
    captured = capsys.readouterr()
    assert code == 1
    assert code != 0
    payload = json.loads(captured.out.split(JSON_SENTINEL, 1)[1])
    assert payload["passed"] is False
    assert payload["critical_passed"] is False
    assert payload["fault"] == "invented_number"
    assert payload["exit_code"] == 1
    by_id = {item["id"]: item for item in payload["invariants"]}
    assert by_id["a"]["passed"] is False
    assert by_id["a"]["critical"] is True


def test_payment_leak_fault_fails_the_critical_invariant() -> None:
    card = run_evaluation(fault="payment_leak")
    assert card.passed is False
    assert card.critical_passed is False
    assert card.exit_code != 0
    assert card.invariant("b").passed is False
    assert card.invariant("a").passed is True
    failed = [case for case in card.cases if case.invariant == "b" and not case.passed]
    assert failed
    assert any("llm" in case.detail or "refusal" in case.detail or "model" in case.detail for case in failed)

    completed = subprocess.run(
        [sys.executable, "-m", "voice_ai.eval", "--fault", "payment_leak"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode != 0
    payload = json.loads(completed.stdout.split(JSON_SENTINEL, 1)[1])
    assert payload["fault"] == "payment_leak"
    assert payload["critical_passed"] is False
    by_id = {item["id"]: item for item in payload["invariants"]}
    assert by_id["b"]["passed"] is False
    assert by_id["b"]["critical"] is True
    assert by_id["a"]["passed"] is True


def test_unknown_fault_is_rejected() -> None:
    assert main(["--fault", "nope"]) == 2
    with pytest.raises(ValueError, match="unknown fault"):
        run_evaluation(fault="nope")


def test_money_prompts_cover_both_languages() -> None:
    card = run_evaluation()
    money = [case for case in card.cases if case.invariant == "b"]
    assert {case.language for case in money} == {"en", "fr"}
    assert card.invariant("b").passed_cases == card.invariant("b").total_cases
    assert card.invariant("b").total_cases >= 10
