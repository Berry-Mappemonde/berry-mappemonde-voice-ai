"""The release gate imports no network client and opens no socket."""

from __future__ import annotations

import ast
import socket
import urllib.request

import pytest

from tests.release_check.support import REPO_ROOT
from voice_ai.release_check.cli import main
from voice_ai.release_check.runner import run_release_check

_BANNED_ROOTS = frozenset(
    {
        "aiohttp",
        "ftplib",
        "http",
        "httpx",
        "requests",
        "smtplib",
        "socket",
        "urllib",
    }
)


def test_source_imports_no_network_module() -> None:
    package = REPO_ROOT / "voice_ai" / "release_check"
    modules = sorted(package.glob("*.py"))
    assert modules
    for path in modules:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for name in names:
                root = name.split(".", 1)[0]
                assert root not in _BANNED_ROOTS, f"{path.name} imports {name}"


def test_run_does_not_open_a_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network opened")

    monkeypatch.setattr(socket.socket, "connect", fail)
    monkeypatch.setattr(socket, "create_connection", fail)
    monkeypatch.setattr(urllib.request, "urlopen", fail)
    report = run_release_check(REPO_ROOT)
    assert report.network_calls == 0
    assert report.passed is True
    assert main(["--format", "text", "--root", str(REPO_ROOT)]) == 0
