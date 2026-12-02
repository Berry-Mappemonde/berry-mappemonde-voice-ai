"""Captain tools stay on local data: no network, no forbidden hosts, no money tools."""

from __future__ import annotations

import ast
import json
import socket
from pathlib import Path

import httpx

from tests.tools.conftest import FORBIDDEN_HOSTS, FRESH, HARNESS, STALE, TOOLS_ROOT
from voice_ai.tools import (
    TOOL_NAMES,
    captain_registry,
    get_boat_position_and_weather,
    get_expedition_facts,
    get_film_chapter_info,
    get_next_stops,
    get_stop_details,
)
from voice_ai.tools.speech import STATUS_LINES

_NETWORK_MODULES = {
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
    "twilio",
    "elevenlabs",
}
_MONEY_TOKENS = ("pay", "card", "pledge", "donat", "stripe", "paypal", "dtmf")


def _results():
    return [
        get_expedition_facts(),
        get_next_stops(now="2027-05-01T00:00:00Z", limit=3),
        get_next_stops(now="2027-07-16T00:00:00Z", limit=2),
        get_next_stops(now="2028-06-01T00:00:00Z"),
        get_stop_details(stop_id="ajaccio"),
        get_stop_details(stop_id="pointe-a-pitre"),
        get_stop_details(stop_id="la-rochelle-return"),
        get_stop_details(stop_id="missing-stop"),
        get_boat_position_and_weather(snapshot_dir=FRESH),
        get_boat_position_and_weather(snapshot_dir=STALE),
        get_boat_position_and_weather(snapshot_dir=HARNESS),
        get_film_chapter_info(snapshot_dir=FRESH, language="en"),
        get_film_chapter_info(snapshot_dir=FRESH, language="fr", chapter_id="leg-4"),
        get_film_chapter_info(snapshot_dir=STALE, language="en", chapter_id="leg-0"),
        get_film_chapter_info(snapshot_dir=HARNESS, language="fr", chapter_id="leg-1"),
        get_film_chapter_info(snapshot_dir=FRESH, chapter_id="nope"),
    ]


def test_every_tool_summary_passes_the_number_guard(grounded):
    registry = captain_registry()
    assert registry.names() == TOOL_NAMES
    seen = set()
    for result in _results():
        grounded(result)
        seen.add(result.name)
        blob = json.dumps(result.to_dict()).lower()
        assert "://" not in blob
        for host in FORBIDDEN_HOSTS:
            assert host not in blob
    assert seen == set(TOOL_NAMES)


def test_registry_has_no_money_tools():
    registry = captain_registry()
    for tool in registry.catalog():
        blob = f"{tool['name']} {tool['description']}".lower()
        for token in _MONEY_TOKENS:
            assert token not in blob


def test_status_lines_contain_no_figures():
    from voice_ai.naviguide.spoken_guard import filter_numbers

    for text in STATUS_LINES:
        for spelled in (False, True):
            kept, dropped = filter_numbers(text, {}, spelled=spelled)
            assert dropped == 0
            assert kept == text


def test_tool_sources_do_not_name_forbidden_hosts_or_urls():
    seen = False
    for path in TOOLS_ROOT.rglob("*"):
        if "__pycache__" in path.parts or not path.is_file():
            continue
        if path.suffix not in {".py", ".json"}:
            continue
        seen = True
        text = path.read_text(encoding="utf-8").lower()
        assert "http://" not in text
        assert "https://" not in text
        for host in FORBIDDEN_HOSTS:
            assert host not in text, f"{host} appears in {path.name}"
    assert seen


def test_tool_sources_do_not_import_network_modules():
    for path in TOOLS_ROOT.rglob("*.py"):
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
                root = module.split(".", 1)[0]
                assert root not in _NETWORK_MODULES, f"{path.name} imports {module}"


def test_running_the_tools_does_not_open_a_client_or_socket(monkeypatch, grounded):
    def refuse_client(*args, **kwargs):
        raise AssertionError("httpx client created")

    def refuse_connection(*args, **kwargs):
        raise AssertionError("socket connection opened")

    monkeypatch.setattr(httpx.Client, "__init__", refuse_client)
    monkeypatch.setattr(httpx, "get", refuse_connection)
    monkeypatch.setattr(httpx, "request", refuse_connection)
    monkeypatch.setattr(socket, "create_connection", refuse_connection)
    for result in _results():
        grounded(result)


def test_tools_do_not_touch_another_directory(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = get_expedition_facts()
    assert result.facts["route_nm"] == 38747
    assert list(tmp_path.iterdir()) == []
