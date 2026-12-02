"""The cost-guard package stays local: no sockets and no submitted hosts."""

from __future__ import annotations

import ast
import re
import socket
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "voice_ai" / "cost_guard"
DOC = ROOT / "docs" / "VA-32-COST-GUARD-KILLSWITCH.md"
_BANNED_ROOTS = {
    "httpx",
    "requests",
    "urllib3",
    "aiohttp",
    "socket",
    "http",
    "twilio",
    "websockets",
    "ftplib",
    "smtplib",
}
# Pieces stay split so this file does not contain the blocked terms.
_WORD_BAN = re.compile(
    "|".join(
        (
            "pay" + "pal",
            "hello" + "asso",
            "can" + "ada",
            "qué" + "bec",
            "que" + "bec",
            "ple" + "dge",
            r"\b" + "card" + r"\b",
        )
    ),
    re.IGNORECASE,
)


def _sources() -> list[Path]:
    files = [path for path in PACKAGE.rglob("*.py") if "__pycache__" not in path.parts]
    assert files
    return files


def test_sources_do_not_import_network_clients() -> None:
    for path in _sources():
        text = path.read_text(encoding="utf-8")
        lowered = text.lower()
        assert "http://" not in lowered
        assert "https://" not in lowered
        assert "urlopen" not in lowered
        tree = ast.parse(text, filename=str(path))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for module in modules:
                root = module.split(".", 1)[0]
                assert root not in _BANNED_ROOTS, f"{path.name} imports {module}"
                assert module != "urllib.request"


def test_sources_do_not_emit_forbidden_twiml_tags() -> None:
    for path in _sources():
        text = path.read_text(encoding="utf-8")
        for tag in ("Pay", "Gather", "Dial"):
            assert ("<" + tag) not in text
            assert ("</" + tag) not in text


def test_doc_covers_the_operator_contract() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert text.count("[BLOCKED_ON_CLEMENT Q1]") >= 4
    assert "X-Twilio-Signature" in text
    assert "TWILIO_AUTH_TOKEN" in text
    assert "VOICE_AI_COST_CAP_USD" in text
    assert "allow_outbound_dialing" in text
    assert "python -m voice_ai.cost_guard --simulate-cap" in text
    assert "HTTP 403" in text
    assert "/twilio/usage-trigger" in text
    assert "/health/cost-guard" in text
    assert "http://" not in text.lower()
    assert "https://" not in text.lower()
    assert _WORD_BAN.search(text) is None
    from voice_ai.cost_guard.geo import BASE_INBOUND_ALLOWLIST

    for code in sorted(BASE_INBOUND_ALLOWLIST):
        assert f"`{code}`" in text


def test_user_facing_copy_avoids_blocked_terms() -> None:
    for path in _sources():
        assert _WORD_BAN.search(path.read_text(encoding="utf-8")) is None


def test_simulate_cap_makes_no_network_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: object, **kwargs: object) -> None:
        raise AssertionError(f"network call {args!r} {kwargs!r}")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(urllib.request, "urlopen", blocked)
    from voice_ai.cost_guard.cli import main

    assert main(["--simulate-cap"]) == 0
