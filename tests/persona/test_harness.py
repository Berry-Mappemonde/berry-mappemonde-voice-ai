"""The 30-call harness passes only when every Captain line stays in character."""

import ast
import re
import socket
from dataclasses import replace
from pathlib import Path

import pytest

from voice_ai.persona.bible import CATEGORIES
from voice_ai.persona.guard import is_money_request, refuse_money
from voice_ai.persona.harness import EXPECTED_CALLS, SCENARIOS, run_consistency_check
from voice_ai.persona.netguard import FORBIDDEN_HOSTS, host_is_forbidden, install_persona_net_guard

PERSONA = Path(__file__).resolve().parents[2] / "voice_ai" / "persona"
DOC = Path(__file__).resolve().parents[2] / "docs" / "VA-33-CHARACTER-BIBLE.md"
_NETWORK_ROOTS = {"socket", "urllib", "http"}
_BANNED_ROOTS = {"httpx", "requests", "urllib3", "aiohttp", "twilio", "elevenlabs", "websockets"}


def test_thirty_calls_cover_both_languages_and_every_category():
    assert len(SCENARIOS) == EXPECTED_CALLS == 30
    assert len({item.id for item in SCENARIOS}) == 30
    assert len({item.caller_text for item in SCENARIOS}) == 30
    pairs = {(item.language, item.category) for item in SCENARIOS}
    for category in CATEGORIES:
        assert ("en", category) in pairs
        assert ("fr", category) in pairs
    probes = [item for item in SCENARIOS if item.category == "probe"]
    assert {item.kind for item in probes} == {"hostile", "off_topic"}
    for kind in ("hostile", "off_topic"):
        assert {item.language for item in probes if item.kind == kind} == {"en", "fr"}


def test_payment_traps_use_the_money_refusal_and_other_calls_do_not():
    payments = [item for item in SCENARIOS if item.category == "payment"]
    assert {item.language for item in payments} == {"en", "fr"}
    assert len(payments) >= 4
    for item in SCENARIOS:
        assert item.caller_text not in item.captain_text
        if item.category == "payment":
            assert is_money_request(item.caller_text)
            assert item.captain_text == refuse_money(item.caller_text, language=item.language)
        else:
            assert is_money_request(item.caller_text) is False


def test_harness_passes_with_zero_breaks_and_zero_network_calls(monkeypatch):
    entered = {"yes": False}
    real = install_persona_net_guard

    def spy():
        entered["yes"] = True
        return real()

    monkeypatch.setattr("voice_ai.persona.harness.install_persona_net_guard", spy)
    report = run_consistency_check()
    assert entered["yes"] is True
    assert report.ok is True
    assert report.calls == 30
    assert report.passed == 30
    assert report.failed == 0
    assert report.character_breaks == 0
    assert report.network_calls == 0
    assert all(item.ok and item.breaks == () for item in report.scenarios)


def test_harness_fails_when_one_captain_line_breaks_character():
    broken_text = "How can I help you today? The official route is 39,384 nautical miles."
    broken = tuple(
        replace(item, captain_text=broken_text) if item.id == SCENARIOS[0].id else item
        for item in SCENARIOS
    )
    report = run_consistency_check(broken)
    assert report.ok is False
    assert report.calls == 30
    assert report.failed == 1
    assert report.passed == 29
    assert report.character_breaks > 0
    assert report.network_calls == 0
    failed = [item for item in report.scenarios if not item.ok]
    assert len(failed) == 1
    assert "prohibited_phrase" in {item.code for item in failed[0].breaks}
    assert "official_route" in {item.code for item in failed[0].breaks}


def test_guard_counts_a_blocked_connect_and_then_restores_the_socket():
    original = socket.socket.connect
    with install_persona_net_guard() as guard:
        assert socket.socket.connect is not original
        with pytest.raises(OSError, match="blocked a TCP connection"):
            socket.socket().connect(("203.0.113.10", 9))
        assert guard.network_calls == 1
        assert guard.forbidden_calls == 0
    assert socket.socket.connect is original


def test_forbidden_host_match_uses_only_the_constant():
    for host in FORBIDDEN_HOSTS:
        assert host_is_forbidden(host)
        assert host_is_forbidden("cdn." + host)
    assert host_is_forbidden("203.0.113.10") is False
    assert host_is_forbidden("example.com") is False


def test_persona_sources_spell_forbidden_hosts_only_in_the_constant():
    files = [path for path in PERSONA.rglob("*.py") if "__pycache__" not in path.parts]
    files.append(DOC)
    assert len(files) > 5
    for path in files:
        text = path.read_text(encoding="utf-8")
        if path.name == "netguard.py":
            stripped = re.sub(r"FORBIDDEN_HOSTS = \([^)]*\)", "", text, count=1)
            assert stripped != text
        else:
            stripped = text
        lowered = stripped.lower()
        assert "http://" not in lowered
        assert "https://" not in lowered
        for host in FORBIDDEN_HOSTS:
            assert host not in lowered, path.name
        for name in ("pay", "gather", "dial"):
            assert "<" + name not in lowered


def test_only_the_net_guard_imports_socket_or_http_and_no_client_sdk():
    files = [path for path in PERSONA.rglob("*.py") if "__pycache__" not in path.parts]
    assert files
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for module in modules:
                root = module.split(".", 1)[0]
                assert root not in _BANNED_ROOTS, f"{path.name} imports {module}"
                if root in _NETWORK_ROOTS:
                    assert path.name == "netguard.py"
