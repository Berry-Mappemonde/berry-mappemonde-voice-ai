"""The integrator stays local: no sockets, no forbidden hosts, no secrets."""

from __future__ import annotations

import ast
import socket
import urllib.request
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from voice_ai.integrator import KNOWN_EXTENSIONS, mount_available_extensions
from voice_ai.integrator.audit import SubpackageAudit
from voice_ai.integrator.cli import main

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "voice_ai" / "integrator"
GUIDE = ROOT / "docs" / "VA-30-INTEGRATION-GUIDE.md"
FORBIDDEN_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)
_BANNED_ROOTS = {
    "aiohttp",
    "http",
    "httpx",
    "requests",
    "socket",
    "urllib",
    "urllib3",
    "websockets",
}


def test_sources_and_guide_stay_offline() -> None:
    files = [path for path in PACKAGE.rglob("*.py") if "__pycache__" not in path.parts]
    assert files
    guide = GUIDE.read_text(encoding="utf-8")
    assert "python -m voice_ai.integrator --audit --snippet" in guide
    assert "mount_available_extensions" in guide
    assert "create_captain_app" in guide
    for name in KNOWN_EXTENSIONS:
        assert name in guide
    for path in [*files, GUIDE]:
        text = path.read_text(encoding="utf-8")
        lowered = text.lower()
        assert "http://" not in lowered
        assert "https://" not in lowered
        for host in FORBIDDEN_HOSTS:
            assert host not in lowered, f"{host} appears in {path.name}"
        assert "paypal" not in lowered
        assert "sk_live_" not in lowered
        assert "begin private key" not in lowered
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


def test_audit_and_mount_do_not_open_a_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network call")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(httpx.Client, "__init__", refuse)
    monkeypatch.setattr(httpx.AsyncClient, "__init__", refuse)
    monkeypatch.setattr(httpx, "get", refuse)
    monkeypatch.setattr(httpx, "request", refuse)

    audit = SubpackageAudit(ROOT)
    assert audit.undeclared_packages == ()
    app = FastAPI()
    report = mount_available_extensions(app)
    assert report.errors == ()
    assert [item.module for item in report.mounted] == [
        "voice_ai.demo_ui",
        "voice_ai.observability",
    ]
    assert main(["--audit", "--format", "json"]) == 0
