"""CLI text and JSON modes for the 30-call persona check."""

import json
import subprocess
import sys
from dataclasses import replace

from voice_ai.persona.cli import main
from voice_ai.persona.harness import SCENARIOS


def test_text_mode_exits_zero_and_reports_no_network(capsys):
    assert main(["--check-30"]) == 0
    out = capsys.readouterr().out
    assert "30/30 passed" in out
    assert "character_breaks: 0" in out
    assert "network_calls: 0" in out
    assert "ok: true" in out
    assert out.count("PASS ") == 30
    assert "FAIL " not in out


def test_json_mode_exits_zero_and_reports_no_network(capsys):
    assert main(["--check-30", "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["calls"] == 30
    assert payload["passed"] == 30
    assert payload["failed"] == 0
    assert payload["character_breaks"] == 0
    assert payload["network_calls"] == 0
    assert len(payload["scenarios"]) == 30
    assert {item["language"] for item in payload["scenarios"]} == {"en", "fr"}
    assert all(item["ok"] is True and item["breaks"] == [] for item in payload["scenarios"])


def test_missing_flag_and_bad_format_exit_two():
    assert main([]) == 2
    assert main(["--format", "json"]) == 2
    assert main(["--check-30", "--format", "xml"]) == 2


def test_cli_exits_one_when_a_call_breaks(monkeypatch, capsys):
    broken_text = "How can I help you today?"
    broken = tuple(
        replace(item, captain_text=broken_text) if item.id == SCENARIOS[0].id else item
        for item in SCENARIOS
    )
    monkeypatch.setattr("voice_ai.persona.harness.SCENARIOS", broken)
    assert main(["--check-30"]) == 1
    text = capsys.readouterr().out
    assert "ok: false" in text
    assert "FAIL " in text
    assert "prohibited_phrase" in text
    assert main(["--check-30", "--format", "json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["failed"] == 1
    assert payload["character_breaks"] >= 1
    assert payload["network_calls"] == 0


def test_module_entrypoint_text_and_json_make_no_network_call():
    text = subprocess.run(
        [sys.executable, "-m", "voice_ai.persona", "--check-30"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert text.returncode == 0
    assert "30/30 passed" in text.stdout
    assert "network_calls: 0" in text.stdout
    assert text.stderr == ""
    data = subprocess.run(
        [sys.executable, "-m", "voice_ai.persona", "--check-30", "--format", "json"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert data.returncode == 0
    payload = json.loads(data.stdout)
    assert payload["ok"] is True
    assert payload["network_calls"] == 0
    assert payload["character_breaks"] == 0
    assert payload["calls"] == 30
