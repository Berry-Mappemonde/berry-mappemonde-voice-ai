"""CLI smoke tests. The process stays on the machine."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

from voice_ai.twilio_config import cli as twilio_cli
from voice_ai.twilio_config.cli import main
from voice_ai.twilio_config.config import WELCOME_EN
from voice_ai.twilio_config.validate import validate_twiml

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "voice_ai" / "twilio_config"
DOC = ROOT / "docs" / "VA-26-TWILIO-SETUP.md"


@pytest.mark.parametrize("mode", ["cr", "tac"])
@pytest.mark.parametrize("language", ["en", "fr"])
@pytest.mark.parametrize("output_format", ["twiml", "json"])
def test_valid_dry_run_exits_zero(
    mode: str,
    language: str,
    output_format: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main(["--mode", mode, "--lang", language, "--format", output_format, "--validate"])
    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""
    if output_format == "json":
        payload = json.loads(captured.out)
        assert payload["selected_mode"] == mode
        assert payload["offline"] is True
        assert payload["network_calls"] == 0
        assert payload["shared"]["session_language"].startswith(language)
        assert validate_twiml(payload["twiml"]).ok
    else:
        assert captured.out.startswith("<?xml")
        assert validate_twiml(captured.out).ok


def test_invalid_dry_run_exits_one(capsys: pytest.CaptureFixture[str]) -> None:
    scheme = main(
        [
            "--mode",
            "cr",
            "--lang",
            "en",
            "--validate",
            "--websocket-url",
            "ws://voice-ai.example.invalid/ws",
        ]
    )
    scheme_err = capsys.readouterr().err
    assert scheme == 1
    assert "websocket-scheme" in scheme_err

    secret = main(
        [
            "--mode",
            "tac",
            "--lang",
            "en",
            "--format",
            "json",
            "--validate",
            "--greeting",
            WELCOME_EN + " " + ("AC" + ("ab" * 16)),
        ]
    )
    secret_err = capsys.readouterr().err
    assert secret == 1
    assert "secret:twilio-account-sid" in secret_err

    domain = main(
        [
            "--mode",
            "cr",
            "--lang",
            "fr",
            "--validate",
            "--status-url",
            "https://blueintelligence.online/status",
        ]
    )
    domain_err = capsys.readouterr().err
    assert domain == 1
    assert "forbidden-domain:blueintelligence.online" in domain_err


def test_usage_error_exits_two() -> None:
    assert main(["--mode", "nope", "--lang", "en"]) == 2


def test_module_entrypoint_exits_zero_and_ignores_env_secrets() -> None:
    env = dict(os.environ)
    env["TWILIO_AUTH_TOKEN"] = "should-not-leak"
    env["ELEVENLABS_VOICE_ID"] = "should-not-leak"
    env["TWILIO_ACCOUNT_SID"] = "should-not-leak"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "voice_ai.twilio_config",
            "--mode",
            "tac",
            "--lang",
            "fr",
            "--validate",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert completed.returncode == 0
    assert completed.stderr == ""
    assert "should-not-leak" not in completed.stdout
    assert completed.stdout.startswith("<?xml")
    json_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "voice_ai.twilio_config",
            "--mode",
            "cr",
            "--lang",
            "en",
            "--format",
            "json",
            "--validate",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert json_run.returncode == 0
    payload = json.loads(json_run.stdout)
    assert payload["selected_mode"] == "cr"
    assert payload["decision"]["recommendation"] == "cr"


def test_dry_run_does_not_open_a_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network")

    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(socket, "getaddrinfo", boom)
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    assert main(["--mode", "tac", "--lang", "en", "--format", "json", "--validate"]) == 0


def test_package_source_imports_no_network_client() -> None:
    text = "\n".join(path.read_text(encoding="utf-8") for path in PACKAGE.glob("*.py"))
    for banned in ("httpx", "import requests", "urllib.request", "import socket", "aiohttp"):
        assert banned not in text
    assert twilio_cli.main is main


def test_setup_note_covers_the_blockers_and_the_cli() -> None:
    text = DOC.read_text(encoding="utf-8")
    for marker in (
        "[BLOCKED_ON_CLEMENT Q1]",
        "[BLOCKED_ON_CLEMENT Q2]",
        "[BLOCKED_ON_CLEMENT Q3]",
        "TWILIO_INTEGRATION_MODE",
        "X-Twilio-Signature",
        "python -m voice_ai.twilio_config",
        "2027-05-15",
        "38,747",
        "38747",
        "virtual simulation",
        "ELEVENLABS_VOICE_ID_PLACEHOLDER",
        "wss://voice-ai.example.invalid/ws",
    ):
        assert marker in text
    assert "naviguide.fr" in text.casefold()
    assert "escales.naviguide.fr" in text.casefold()
    assert "blueintelligence.online" in text.casefold()
    assert re.search(r"\bAC[0-9a-fA-F]{32}\b", text) is None
    assert re.search(r"\bSK[0-9a-fA-F]{32}\b", text) is None
