"""The keypad package makes no network calls and names no submitted domain."""

from __future__ import annotations

import ast
import os
import socket
import subprocess
import sys
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from voice_ai.dtmf_menu.cli import main, render_demo

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "voice_ai" / "dtmf_menu"
DOC = ROOT / "docs" / "VA-31-DTMF-AND-CI-SUMMARY.md"


def _submitted_domains() -> tuple[str, ...]:
    """Read the existing domain constant without importing the eval package."""
    source = (ROOT / "voice_ai" / "eval" / "grid.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if not isinstance(node, ast.AnnAssign) or not isinstance(node.target, ast.Name):
            continue
        if node.target.id != "SUBMITTED_DOMAINS" or node.value is None:
            continue
        value = ast.literal_eval(node.value)
        return tuple(value)
    raise AssertionError("SUBMITTED_DOMAINS missing")


# Snippets that would mean a client, a URL, or a money path in this package.
FORBIDDEN_SNIPPETS = (
    "http://",
    "https://",
    "httpx",
    "urllib",
    "aiohttp",
    "socket",
    "paypal",
    "stripe",
    "requests",
)


@contextmanager
def _block_network() -> Iterator[list[object]]:
    attempts: list[object] = []
    original_connect = socket.socket.connect
    original_create = socket.create_connection
    original_lookup = socket.getaddrinfo
    original_urlopen = urllib.request.urlopen

    def blocked(*args: object, **kwargs: object) -> object:
        attempts.append((args, kwargs))
        raise OSError("network blocked")

    socket.socket.connect = blocked  # type: ignore[method-assign]
    socket.create_connection = blocked  # type: ignore[assignment]
    socket.getaddrinfo = blocked  # type: ignore[assignment]
    urllib.request.urlopen = blocked  # type: ignore[assignment]
    try:
        yield attempts
    finally:
        socket.socket.connect = original_connect  # type: ignore[method-assign]
        socket.create_connection = original_create  # type: ignore[assignment]
        socket.getaddrinfo = original_lookup  # type: ignore[assignment]
        urllib.request.urlopen = original_urlopen  # type: ignore[assignment]


def test_package_and_doc_do_not_name_hosts_or_clients() -> None:
    files = sorted(PACKAGE.glob("*.py"))
    assert files
    assert DOC.is_file()
    for path in files:
        text = path.read_text(encoding="utf-8").lower()
        for snippet in FORBIDDEN_SNIPPETS:
            assert snippet not in text, f"{path.name} contains {snippet}"
        for domain in _submitted_domains():
            assert domain.lower() not in text
    documentation = DOC.read_text(encoding="utf-8").lower()
    for snippet in ("http://", "https://", "httpx", "urllib", "socket"):
        assert snippet not in documentation
    for domain in _submitted_domains():
        assert domain.lower() not in documentation


def test_doc_describes_the_menu_the_refusal_and_the_summary() -> None:
    text = DOC.read_text(encoding="utf-8")
    for phrase in (
        "expedition briefing",
        "2026 virtual simulation",
        "stops",
        "crew handoff",
        "multi_digit_rejected",
        "digit_count",
        "topics_covered",
        "languages_used",
        "stops_discussed",
        "film_chapter_reached",
        "sms_sent",
        "handoff_requested",
        "refusal_count",
        "highlights",
        "--demo-summary",
        "--lang",
        "2027-05-15",
        "15 May 2027",
        "38747",
        "38,747",
        "leg-0",
        "python -m voice_ai.dtmf_menu",
        "does not move money",
    ):
        assert phrase in text


def test_demo_makes_zero_network_calls() -> None:
    with _block_network() as attempts:
        text = render_demo("en")
        assert main(["--demo-summary", "--lang", "fr"]) == 0
    assert attempts == []
    assert "once the boat is financed" in text


def test_subprocess_demo_is_blocked_from_the_network(tmp_path: Path) -> None:
    guard = tmp_path / "sitecustomize.py"
    guard.write_text(
        "import socket\n"
        "import urllib.request\n"
        "def _blocked(*args, **kwargs):\n"
        "    raise OSError('network blocked')\n"
        "socket.socket.connect = _blocked\n"
        "socket.create_connection = _blocked\n"
        "socket.getaddrinfo = _blocked\n"
        "urllib.request.urlopen = _blocked\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(tmp_path)
    env.pop("PYTHONSAFEPATH", None)
    completed = subprocess.run(
        [sys.executable, "-m", "voice_ai.dtmf_menu", "--demo-summary"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "network blocked" not in completed.stderr
    assert "2026 virtual simulation" in completed.stdout
