"""The speech-quality package does not call the network or name a submitted host."""

from __future__ import annotations

import ast
import socket
from pathlib import Path

from voice_ai.speech_qa import sanitize_for_tts
from voice_ai.speech_qa.corpus import audit_repository
from voice_ai.speech_qa.lint import SpeechQualityLinter

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "voice_ai" / "speech_qa"
DOC = ROOT / "docs" / "VA-24-SPEECH-QUALITY.md"
HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)
BANNED_ROOTS = {
    "httpx",
    "requests",
    "urllib3",
    "aiohttp",
    "socket",
    "websockets",
    "twilio",
    "elevenlabs",
    "http",
    "urllib",
}


def test_sources_and_doc_do_not_name_forbidden_hosts() -> None:
    files = [path for path in PACKAGE.rglob("*.py") if "__pycache__" not in path.parts]
    assert files
    doc = DOC.read_text(encoding="utf-8").lower()
    for host in HOSTS:
        assert host not in doc
    for path in files:
        lowered = path.read_text(encoding="utf-8").lower()
        assert "http://" not in lowered
        assert "https://" not in lowered
        for host in HOSTS:
            assert host not in lowered, f"{host} appears in {path.name}"


def test_sources_do_not_import_network_clients() -> None:
    files = [path for path in PACKAGE.rglob("*.py") if "__pycache__" not in path.parts]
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
                assert root not in BANNED_ROOTS, f"{path.name} imports {module}"


def test_lint_sanitize_and_audit_open_no_socket(monkeypatch) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network call")

    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    host = HOSTS[0]
    text = f"Wind 12 kn beside https://{host}/voyage and 1 819 nm."
    lint = SpeechQualityLinter().lint(text, "en")
    assert host not in " ".join(issue.message for issue in lint.issues)
    spoken = sanitize_for_tts(text, "fr")
    assert host not in spoken
    assert "1 819" in spoken
    assert "https" not in spoken
    report = audit_repository()
    assert report.network_calls == 0
    assert report.failed == 0


def test_doc_lists_every_hint_and_the_cli() -> None:
    from voice_ai.speech_qa import LEXICON

    doc = DOC.read_text(encoding="utf-8")
    for hint in LEXICON:
        assert hint.grapheme in doc
        assert hint.alias in doc
        assert hint.ipa in doc
    assert "SpeechQualityLinter" in doc
    assert "sanitize_for_tts" in doc
    assert "python -m voice_ai.speech_qa" in doc
    assert "eleven_v4" in doc
    assert "ConversationRelay" in doc
    assert "80" in doc
    assert "420" in doc
