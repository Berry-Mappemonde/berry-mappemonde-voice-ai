"""Offline CLI for the VA-29 quiz. No phone number and no network."""

from __future__ import annotations

import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

import httpx
import pytest

from voice_ai.outreach.cli import demo_caller_hash, main, run_demo

ROOT = Path(__file__).resolve().parents[2]


def _refuse(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("outreach demo opened a network connection")


def test_demo_caller_is_a_hash_not_a_phone_number() -> None:
    digest = demo_caller_hash()
    assert len(digest) == 64
    assert digest.islower()
    assert int(digest, 16) >= 0
    assert "+" not in digest


def test_english_and_french_demos_speak_the_official_facts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(socket, "create_connection", _refuse)
    monkeypatch.setattr(socket.socket, "connect", _refuse)
    monkeypatch.setattr(urllib.request, "urlopen", _refuse)
    monkeypatch.setattr(httpx.Client, "send", _refuse)
    english = run_demo("en")
    french = run_demo("fr")
    assert "15 May 2027" in english
    assert "38747 nautical miles" in english
    assert "The crew is 6." in english
    assert "Your score is 3 out of 3." in english
    assert "2026 virtual simulation" in english
    assert "not that departure" in english
    assert "15 mai 2027" in french
    assert "38747 milles nautiques" in french
    assert "L'équipage compte 6 personnes." in french
    assert "Votre score est 3 sur 3." in french
    assert "simulation virtuelle de 2026" in french
    assert "pas ce départ" in french
    for speech in (english, french):
        assert "http://" not in speech
        assert "https://" not in speech
        assert "www." not in speech
        assert "+" not in speech
        assert "39384" not in speech


def test_cli_requires_demo_and_rejects_an_unknown_language(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([]) == 2
    captured = capsys.readouterr()
    assert "demo" in captured.err.lower()
    assert main(["--lang", "de", "--demo"]) == 2
    assert main(["--lang", "en"]) == 2


def test_module_cli_exits_zero_offline() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "voice_ai.outreach", "--lang", "en", "--demo"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stderr == ""
    assert "15 May 2027" in completed.stdout
    assert "38747" in completed.stdout
    assert "3 out of 3" in completed.stdout
    assert "virtual simulation" in completed.stdout
    assert "http" not in completed.stdout.lower()
