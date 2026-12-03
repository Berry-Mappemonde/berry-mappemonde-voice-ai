"""Offline sample report: p50/p95, PII rejection, and zero network calls."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from voice_ai.eval.netguard import install_net_guard
from voice_ai.observability.cli import main
from voice_ai.observability.diagnostics import (
    SAMPLE_LATENCIES_MS,
    SLO_P50_MS,
    SLO_P95_MS,
    build_sample_report,
    sample_registry,
)
from voice_ai.observability.registry import P50, P95, linear_quantile
from voice_ai.observability.render import OpenMetricsRenderer

ROOT = Path(__file__).resolve().parents[2]
_PROBES = ("+10000000", "1234567", "sailor@example.com", "caller_id")


def test_sample_quantiles_match_the_published_slo_numbers() -> None:
    assert linear_quantile(SAMPLE_LATENCIES_MS, P50) == 225
    assert linear_quantile(SAMPLE_LATENCIES_MS, P95) == 810
    assert 225 <= SLO_P50_MS
    assert 810 <= SLO_P95_MS


def test_sample_report_passes_and_is_deterministic() -> None:
    with install_net_guard() as guard:
        first = build_sample_report()
        second = build_sample_report()
        text = OpenMetricsRenderer(sample_registry()).render()
    assert guard.network_calls == 0
    assert guard.forbidden_calls == 0
    assert first.to_dict() == second.to_dict()
    assert first.slo_passed is True
    assert first.network_calls == 0
    assert first.pii_labels_rejected is True
    assert first.pii_leaked is False
    assert first.pii_reasons == ("phone", "phone", "email", "label_key")
    assert first.exposition_ok is True
    assert first.latency_p50_ms == 225
    assert first.latency_p95_ms == 810
    assert first.latency_count == 10
    assert first.latency_sum == 3300
    assert "# EOF" in text
    for probe in _PROBES:
        assert probe not in text
        assert probe not in first.render_text()
        assert probe not in first.render_json()
        assert probe not in first.render_markdown()


def test_cli_formats_and_usage(capsys: pytest.CaptureFixture[str]) -> None:
    with install_net_guard() as guard:
        assert main(["--sample-report"]) == 0
        assert main(["--sample-report", "--format", "json"]) == 0
        assert main(["--sample-report", "--format", "markdown"]) == 0
        assert main([]) == 2
        assert main(["--format", "xml"]) == 2
        assert main(["--help"]) == 0
    assert guard.network_calls == 0
    captured = capsys.readouterr()
    assert "pass --sample-report" in captured.err
    assert "VA-28 observability sample report" in captured.out
    assert "captain_turn_latency_ms_p50: 225" in captured.out
    assert "captain_turn_latency_ms_p95: 810" in captured.out
    assert "network_calls: 0" in captured.out
    assert "slo: pass" in captured.out
    assert '"schema": "voice-ai.observability.sample-report.v1"' in captured.out
    assert "# VA-28 sample report" in captured.out
    assert "| network_calls | 0 |" in captured.out
    assert "--sample-report" in captured.out
    for probe in _PROBES:
        assert probe not in captured.out
        assert probe not in captured.err


def test_cli_json_document(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--sample-report", "--format", "json"]) == 0
    document = json.loads(capsys.readouterr().out)
    assert document["slo_passed"] is True
    assert document["status"] == "ok"
    assert document["network_calls"] == 0
    assert document["latency_p50_ms"] == 225
    assert document["latency_p95_ms"] == 810
    assert document["pii_leaked"] is False
    names = [item["name"] for item in document["series"]]
    assert "captain_payment_refusal_total" in names
    assert "captain_llm_fallback_total" in names
    assert "captain_number_guard_redactions_total" in names


def test_module_cli_exits_zero() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "voice_ai.observability", "--sample-report", "--format", "json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    document = json.loads(completed.stdout)
    assert document["network_calls"] == 0
    assert document["slo_passed"] is True
    assert document["latency_p95_ms"] == 810
    for probe in _PROBES:
        assert probe not in completed.stdout
        assert probe not in completed.stderr
