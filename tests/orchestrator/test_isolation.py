"""The orchestrator package stays on the voice plane."""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[2] / "voice_ai" / "orchestrator"
FORBIDDEN_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)
_BANNED_ROOTS = {
    "httpx",
    "requests",
    "urllib3",
    "aiohttp",
    "socket",
    "websockets",
    "twilio",
    "elevenlabs",
    "http",
}


def test_orchestrator_sources_do_not_name_forbidden_hosts() -> None:
    files = [path for path in PACKAGE.rglob("*.py") if "__pycache__" not in path.parts]
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        lowered = text.lower()
        assert "http://" not in lowered
        assert "https://" not in lowered
        for host in FORBIDDEN_HOSTS:
            assert host not in lowered, f"{host} appears in {path.name}"


def test_orchestrator_sources_do_not_import_network_clients() -> None:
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
                assert root not in _BANNED_ROOTS, f"{path.name} imports {module}"
                assert not module.startswith("urllib.request")
