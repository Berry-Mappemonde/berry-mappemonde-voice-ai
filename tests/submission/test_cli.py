"""VA-35 CLI: text and JSON for validate and manifest, with no network call."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from voice_ai.submission.cli import main
from voice_ai.submission.content import TAGLINE
from voice_ai.submission.render import render_json, render_markdown

ROOT = Path(__file__).resolve().parents[2]


def test_validate_text_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--validate"]) == 0
    text = capsys.readouterr().out
    assert text.startswith("VA-35 submission pack: PASS\n")
    assert "network_calls: 0\n" in text
    assert "[PASS] p0-3 - Official expedition facts" in text
    assert "[PASS] forbidden-words - Forbidden words" in text
    assert text.endswith("findings: 0\n")

    assert main(["--validate", "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["passed"] is True
    assert payload["exit_code"] == 0
    assert payload["network_calls"] == 0
    assert payload["version"] == "va-35"
    assert [gate["gate"] for gate in payload["gates"]][1] == "p0-3"
    assert all(gate["passed"] is True for gate in payload["gates"])


def test_manifest_markdown_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--manifest"]) == 0
    assert capsys.readouterr().out == render_markdown()

    assert main(["--manifest", "--format", "json"]) == 0
    raw = capsys.readouterr().out
    assert raw == render_json()
    payload = json.loads(raw)
    assert payload["tagline"] == TAGLINE
    assert payload["facts"]["route_nm"] == 38747
    assert payload["facts"]["simulated_approach_nm"] == 39384
    assert payload["network_calls"] == 0

    assert main(["--manifest", "--format", "text"]) == 0
    assert capsys.readouterr().out == render_markdown()


def test_rejected_commands_exit_2(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert main([]) == 2
    assert main(["--validate", "--format", "markdown"]) == 2
    captured = capsys.readouterr()
    assert "validate accepts --format text or json" in captured.err
    assert main(["--validate", "--root", str(tmp_path / "missing")]) == 2


def test_module_cli_validate_and_manifest() -> None:
    validated = subprocess.run(
        [sys.executable, "-m", "voice_ai.submission", "--validate", "--format", "json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert validated.returncode == 0, validated.stderr
    payload = json.loads(validated.stdout)
    assert payload["passed"] is True
    assert payload["network_calls"] == 0

    manifest = subprocess.run(
        [sys.executable, "-m", "voice_ai.submission", "--manifest", "--format", "json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert manifest.returncode == 0, manifest.stderr
    document = json.loads(manifest.stdout)
    assert document["version"] == "va-35"
    assert document["facts"]["departure_iso"] == "2027-05-15"
    assert document["network_calls"] == 0


def test_cli_does_not_open_a_socket(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network call")

    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket, "getaddrinfo", boom)
    assert main(["--validate", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["network_calls"] == 0
    assert main(["--manifest"]) == 0
