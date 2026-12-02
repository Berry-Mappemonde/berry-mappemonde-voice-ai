"""The outreach quiz stays local: no network clients, hosts, or payment paths."""

from __future__ import annotations

import ast
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

import httpx
import pytest

from voice_ai.outreach.cli import run_demo

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "voice_ai" / "outreach"
DOC = ROOT / "docs" / "VA-29-SCHOOL-OUTREACH.md"
_NETWORK_MODULES = {"httpx", "urllib", "requests", "aiohttp", "socket", "http"}
_FORBIDDEN_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)
_MONEY_TOKENS = ("paypal", "stripe", "donation", "pledge", "credit card")


def _sources() -> list[Path]:
    files = sorted(PACKAGE.glob("*.py"))
    assert files
    assert DOC.is_file()
    return [*files, DOC]


def test_sources_do_not_name_hosts_urls_or_payment_paths() -> None:
    for path in _sources():
        text = path.read_text(encoding="utf-8").lower()
        assert "http://" not in text
        assert "https://" not in text
        for host in _FORBIDDEN_HOSTS:
            assert host not in text, path.name
        if path.suffix == ".py":
            for token in _MONEY_TOKENS:
                assert token not in text, path.name


def test_package_does_not_import_a_network_client() -> None:
    for path in PACKAGE.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for module in modules:
                assert module.split(".", 1)[0] not in _NETWORK_MODULES, path.name


def test_importing_the_quiz_does_not_load_a_network_client() -> None:
    # pathlib imports urllib.parse. That is not a connection. The package
    # source is still forbidden from importing urllib itself.
    script = (
        "import sys\n"
        "from voice_ai.outreach.quiz import ExpeditionQuizEngine\n"
        "ExpeditionQuizEngine()\n"
        "banned = {'httpx', 'requests', 'aiohttp', 'socket'}\n"
        "found = sorted(banned & set(sys.modules))\n"
        "raise SystemExit(0 if not found else 'imported ' + ','.join(found))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout


def test_running_the_demo_does_not_open_a_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("outreach opened a network connection")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(httpx.Client, "send", refuse)
    monkeypatch.setattr(httpx, "get", refuse)
    speech = run_demo("en")
    assert "38747" in speech
    assert "15 May 2027" in speech
