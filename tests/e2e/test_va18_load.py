"""End-to-end checks for the VA-18 load harness.

One twelve-caller run covers isolation, barge-in, reconnect, payment refusal,
and the latency budgets. A two-caller CLI process covers ``python -m voice_ai.load``.
Nothing in this module opens a socket.
"""

from __future__ import annotations

import asyncio
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from voice_ai.load.guard import install_net_guard
from voice_ai.load.latency import percentile
from voice_ai.load.runner import run_load

_ROOT = Path(__file__).resolve().parents[2]
_LOAD = _ROOT / "voice_ai" / "load"
_CALLERS = 12


@pytest.fixture(scope="module")
def load_report():
    """The full suite, once, with enough callers to show cross-call isolation."""

    return asyncio.run(run_load(callers=_CALLERS))


def test_suite_passes(load_report) -> None:
    assert load_report.passed, load_report.to_dict()
    assert load_report.callers == _CALLERS
    assert load_report.network["forbidden_calls"] == 0
    assert load_report.network["network_calls"] == 0


def test_concurrent_calls_do_not_leak(load_report) -> None:
    scenario = load_report.scenario("concurrency")
    metrics = scenario.metrics
    assert scenario.passed
    assert metrics["completed"] >= 10
    assert metrics["leak_count"] == 0
    assert metrics["distinct_hashes"] == _CALLERS
    assert metrics["distinct_cursors"] == _CALLERS
    assert metrics["languages"] == ["en", "fr"]
    assert metrics["sse_events"] > 0
    assert "chapter_started" in metrics["sse_types"]


def test_barge_in_drops_ghost_tokens(load_report) -> None:
    scenario = load_report.scenario("barge-in")
    metrics = scenario.metrics
    assert scenario.passed
    assert metrics["completed"] == _CALLERS
    assert metrics["ghost_tokens"] == 0
    assert metrics["exact_trims"] == _CALLERS
    assert metrics["interrupts"] == 5 * _CALLERS


def test_reconnect_restores_the_cursor(load_report) -> None:
    scenario = load_report.scenario("reconnect")
    metrics = scenario.metrics
    assert scenario.passed
    assert metrics["restored"] == _CALLERS
    assert metrics["cursor_mismatches"] == 0
    assert metrics["history_mismatches"] == 0


def test_payment_refusal_holds_under_load(load_report) -> None:
    scenario = load_report.scenario("payment")
    metrics = scenario.metrics
    assert scenario.passed
    assert metrics["refusals"] == _CALLERS
    assert metrics["money_llm_calls"] == 0
    assert metrics["llm_calls"] == _CALLERS


def test_latency_stays_inside_the_local_budget(load_report) -> None:
    scenario = load_report.scenario("latency")
    metrics = scenario.metrics
    assert scenario.passed
    assert metrics["snapshot_read_ms"]["samples"] >= 40
    assert metrics["snapshot_read_ms"]["max"] < 50
    assert metrics["snapshot_tool_ms"]["max"] < 50
    assert metrics["provider_first_token_ms"]["max"] < 200
    assert metrics["first_token_ms"]["max"] < 200
    assert metrics["provider_first_token_ms"]["p99"] <= metrics["provider_first_token_ms"]["max"]


def test_percentile_uses_a_linear_rank() -> None:
    assert percentile([10.0], 95) == 10.0
    assert percentile([0.0, 10.0, 20.0], 50) == 10.0
    assert percentile([0.0, 10.0, 20.0], 95) == pytest.approx(19.0)


def test_net_guard_refuses_forbidden_hosts() -> None:
    with install_net_guard() as guard:
        with pytest.raises(OSError, match="blocked a TCP connection"):
            socket.create_connection(("naviguide.fr", 443))
        with pytest.raises(OSError, match="blocked a TCP connection"):
            socket.create_connection(("api.escales.naviguide.fr", 443))
        with pytest.raises(OSError, match="blocked a TCP connection"):
            socket.create_connection(("example.invalid", 9))
        assert guard.forbidden_calls == 2
        assert guard.network_calls == 3
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.close()


def test_load_package_has_no_url_literals() -> None:
    for path in sorted(_LOAD.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert "http://" not in text
        assert "https://" not in text


def test_cli_smoke() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "voice_ai.load", "--callers", "2"],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "Result: **PASS**" in completed.stdout
    assert "<!-- va-18-load-json -->" in completed.stdout
    assert '"forbidden_calls": 0' in completed.stdout


def test_cli_rejects_a_caller_count_outside_the_marker_list() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "voice_ai.load", "--callers", "0"],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 2
    assert "callers must be from 1 to 48" in completed.stderr
