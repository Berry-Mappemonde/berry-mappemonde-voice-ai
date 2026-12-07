"""The observability package stays local: no clients, no hosts, no secrets."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from voice_ai.observability.registry import METRIC_NAMES

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "voice_ai" / "observability"
RUNBOOK = ROOT / "docs" / "VA-28-OBSERVABILITY.md"
_BANNED_MODULES = {"httpx", "urllib", "requests", "aiohttp", "socket", "http", "twilio"}
_BANNED_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)
_BANNED_WORDS = ("paypal", "stripe", "braintree")
_SECRET_RES = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"\bsk_live_[0-9A-Za-z]+\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bAC[0-9a-fA-F]{32}\b"),
)


def test_package_sources_do_not_call_the_network_or_name_hosts() -> None:
    files = sorted(PACKAGE.glob("*.py"))
    assert {path.name for path in files} >= {
        "__init__.py",
        "__main__.py",
        "cli.py",
        "diagnostics.py",
        "labels.py",
        "registry.py",
        "render.py",
        "router.py",
    }
    for path in files:
        text = path.read_text(encoding="utf-8")
        lowered = text.casefold()
        for host in _BANNED_HOSTS:
            assert host not in lowered
        for word in _BANNED_WORDS:
            assert word not in lowered
        assert "os.environ" not in text
        assert "getenv" not in text
        assert "http://" not in lowered
        assert "https://" not in lowered
        tree = ast.parse(text, filename=str(path))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for module in modules:
                assert module.split(".")[0] not in _BANNED_MODULES


def test_runbook_names_metrics_routes_and_the_offline_command() -> None:
    text = RUNBOOK.read_text(encoding="utf-8")
    for name in METRIC_NAMES:
        assert name in text
    assert "python -m voice_ai.observability --sample-report" in text
    assert "/metrics.json" in text
    assert "text/plain; version=0.0.4" in text
    assert "p50" in text
    assert "p95" in text
    assert "4096" in text
    assert "800" in text
    assert "1500" in text
    for host in _BANNED_HOSTS:
        assert host in text
    for path in (*PACKAGE.glob("*.py"), RUNBOOK):
        body = path.read_text(encoding="utf-8")
        for pattern in _SECRET_RES:
            match = pattern.search(body)
            assert match is None, f"{path.name} matches {pattern.pattern}"
