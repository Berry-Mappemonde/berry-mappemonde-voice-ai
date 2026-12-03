"""CLI text and JSON modes, and a run that does not touch the network."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

from voice_ai.chaos import FAULT_IDS, FORBIDDEN_HOSTS
from voice_ai.chaos.cli import main
from voice_ai.chaos.runner import run_chaos

ROOT = Path(__file__).resolve().parents[2]
CHAOS = ROOT / "voice_ai" / "chaos"
DOC = ROOT / "docs" / "VA-34-CHAOS-ISOLATION.md"
_BANNED_IMPORTS = {"httpx", "requests", "urllib", "aiohttp", "socket", "twilio", "websockets"}


def _run_module(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "voice_ai.chaos", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_run_text_and_json_modes() -> None:
    text = _run_module("--run")
    payload = _run_module("--run", "--format", "json")
    again = _run_module("--run", "--format", "json")
    assert text.returncode == 0
    assert payload.returncode == 0
    assert again.returncode == 0
    assert "llm provider failed" not in text.stderr
    assert "llm provider failed" not in payload.stderr
    assert "Traceback" not in text.stderr
    assert "Traceback" not in payload.stderr
    assert payload.stdout == again.stdout
    assert text.stdout.startswith("# VA-34 chaos and cross-caller isolation\n")
    assert "network_calls: 0\n" in text.stdout
    assert "forbidden_calls: 0\n" in text.stdout
    assert "unhandled_exceptions: 0\n" in text.stdout
    for name in (
        "websocket_drop",
        "tool_failure",
        "slow_llm",
        "caller_a_recall",
        "cross_caller_isolation",
        "zero_pii_storage",
    ):
        assert f"{name}: pass\n" in text.stdout
    assert text.stdout.endswith("All checks passed.\n")
    assert not text.stdout.lstrip().startswith("{")
    document = json.loads(payload.stdout)
    assert document == json.loads(again.stdout)
    assert document["suite"] == "va-34"
    assert document["passed"] is True
    assert document["exit_code"] == 0
    assert document["network_calls"] == 0
    assert document["forbidden_calls"] == 0
    assert document["unhandled_exceptions"] == 0
    assert document["forbidden_hosts_refused"] == len(FORBIDDEN_HOSTS) * 2
    assert [item["id"] for item in document["faults"]] == list(FAULT_IDS)
    assert all(item["passed"] for item in document["faults"])
    assert document["isolation"]["caller_a_calls"] == 3
    assert document["isolation"]["cross_caller_leaks"] == 0
    assert document["isolation"]["pii_stored"] is False
    assert document["isolation"]["raw_phone_numbers_stored"] == 0
    assert document["isolation"]["deterministic"] is True
    for raw in ("+15555550101", "+15555550102", "+15555550103", "+15555550199"):
        assert raw not in payload.stdout
        assert raw not in text.stdout
        assert raw not in payload.stderr
        assert raw not in text.stderr
    for host in FORBIDDEN_HOSTS:
        assert host not in payload.stdout
        assert host not in text.stdout


def test_missing_run_flag_exits_2(capsys) -> None:
    assert main([]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "--run" in captured.err
    assert main(["--format", "json"]) == 2
    unknown = main(["--run", "--format", "yaml"])
    assert unknown == 2


def test_suite_reports_zero_network_calls(tmp_path: Path) -> None:
    report = run_chaos(tmp_path)
    assert report.passed
    assert report.exit_code == 0
    assert report.network_calls == 0
    assert report.forbidden_calls == 0
    assert report.unhandled_exceptions == 0
    assert report.forbidden_hosts_refused == len(FORBIDDEN_HOSTS) * 2
    rendered = json.dumps(report.to_dict())
    for host in FORBIDDEN_HOSTS:
        assert host not in rendered


def test_sources_do_not_spell_forbidden_hosts_or_import_clients() -> None:
    chaos_files = [path for path in CHAOS.rglob("*.py") if "__pycache__" not in path.parts]
    test_files = list(Path(__file__).parent.glob("*.py"))
    assert DOC.is_file()
    assert chaos_files
    assert test_files
    scheme = "https" + "://"
    plain = "http" + "://"
    for path in (*chaos_files, DOC, *test_files):
        text = path.read_text(encoding="utf-8")
        lowered = text.casefold()
        for host in FORBIDDEN_HOSTS:
            assert host not in lowered, path.name
        if path in test_files:
            continue
        assert scheme not in lowered
        assert plain not in lowered
        if path.suffix != ".py":
            continue
        tree = ast.parse(text, filename=str(path))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for module in modules:
                assert module.split(".", 1)[0] not in _BANNED_IMPORTS
