"""Resilience modules stay local: no network clients and no forbidden hosts."""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[2] / "voice_ai" / "resilience"
_BANNED_MODULES = {"httpx", "urllib", "requests", "aiohttp", "socket", "http"}
_BANNED_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)


def test_resilience_sources_do_not_call_the_network():
    files = sorted(PACKAGE.glob("*.py"))
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        for host in _BANNED_HOSTS:
            assert host not in text
        tree = ast.parse(text, filename=str(path))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for module in modules:
                assert module.split(".")[0] not in _BANNED_MODULES
