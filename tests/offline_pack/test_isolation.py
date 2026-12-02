"""The offline pack never opens a socket and never names a forbidden host."""

from __future__ import annotations

import ast
import re
import socket
import urllib.request
from pathlib import Path

import httpx

from voice_ai.offline_pack.dataset import load_knowledge

PACK = Path(__file__).resolve().parents[2] / "voice_ai" / "offline_pack"
FORBIDDEN_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)
NETWORK_MODULES = {
    "httpx",
    "requests",
    "urllib",
    "urllib3",
    "http",
    "socket",
    "aiohttp",
    "websockets",
    "ftplib",
    "smtplib",
    "telnetlib",
}
_EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
_SECRET = re.compile(
    r"(?i)(api[_-]?key|secret[_-]?key|password\s*=|BEGIN (?:RSA |OPENSSH )?PRIVATE|"
    r"sk_live_|AKIA[0-9A-Z]{16})"
)


def _sources() -> list[Path]:
    files = [
        path
        for path in PACK.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix in {".py", ".json"}
    ]
    assert files
    return files


def test_sources_name_no_forbidden_host_or_url():
    for path in _sources():
        text = path.read_text(encoding="utf-8")
        lowered = text.lower()
        for host in FORBIDDEN_HOSTS:
            assert host not in lowered, f"{host} appears in {path.name}"
        assert "http://" not in lowered
        assert "https://" not in lowered
        assert _EMAIL.search(text) is None
        assert _SECRET.search(text) is None


def test_sources_do_not_import_network_modules():
    for path in PACK.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for module in modules:
                assert module.split(".", 1)[0] not in NETWORK_MODULES
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = node.name.lower()
                assert "checkout" not in name
                assert "collect_payment" not in name
                assert not name.startswith("charge")
                assert not name.startswith("donate")


def test_retrieve_does_not_open_a_socket_or_client(monkeypatch, retriever):
    def refuse(*args, **kwargs):
        raise AssertionError("network call")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(httpx, "get", refuse)
    monkeypatch.setattr(httpx, "post", refuse)
    monkeypatch.setattr(httpx, "request", refuse)
    monkeypatch.setattr(httpx.Client, "__init__", refuse)
    monkeypatch.setattr(httpx.AsyncClient, "__init__", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    found = retriever.retrieve("official route", k=1, language="en")
    assert found.passages[0].id == "official-route"
    assert found.facts["route_nm"] == 38747


def test_search_does_not_read_or_write_files(monkeypatch, tmp_path, retriever):
    def refuse_open(*args, **kwargs):
        raise AssertionError("file opened during search")

    monkeypatch.setattr("builtins.open", refuse_open)
    found = retriever.retrieve("Papeete", k=1, language="fr")
    assert found.passages[0].id == "stop-papeete"
    monkeypatch.chdir(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_load_uses_the_bundled_file_from_any_directory(monkeypatch, tmp_path):
    load_knowledge.cache_clear()
    monkeypatch.chdir(tmp_path)
    pack = load_knowledge()
    assert pack.copied_from == "voice_ai/tools/data/expedition.json"
    assert pack.passage("official-route").facts["route_nm"] == 38747
    assert pack.passage("official-route").facts["simulated_approach_nm"] == 39384
    assert list(tmp_path.iterdir()) == []
