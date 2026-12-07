"""Offline SLO summary. The sample report does not open a socket."""

from __future__ import annotations

import json
from dataclasses import dataclass

from voice_ai.observability.labels import LabelRejected
from voice_ai.observability.registry import (
    METRIC_NAMES,
    P50,
    P95,
    MetricFamily,
    MetricsRegistry,
    RegistrySnapshot,
    format_number,
    json_number,
    linear_quantile,
)
from voice_ai.observability.render import SCHEMA, render_json, render_openmetrics

SLO_P50_MS = 800.0
SLO_P95_MS = 1500.0
SAMPLE_LATENCIES_MS: tuple[float, ...] = (
    100,
    120,
    150,
    180,
    200,
    250,
    300,
    400,
    700,
    900,
)
REPORT_SCHEMA = "voice-ai.observability.sample-report.v1"

_PROBE_VALUES = ("+10000000", "1234567", "sailor@example.com", "caller_id")
_PROBES: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("phone", (("language", "+10000000"),)),
    ("phone", (("language", "1234567"),)),
    ("email", (("language", "sailor@example.com"),)),
    ("label_key", (("caller_id", "en"),)),
)
_EXPECTED: tuple[tuple[str, tuple[tuple[str, str], ...], float], ...] = (
    ("captain_active_calls", (("language", "en"),), 1.0),
    ("captain_barge_in_total", (("kind", "barge_in"), ("language", "en")), 2.0),
    (
        "captain_payment_refusal_total",
        (("language", "en"), ("reason", "money")),
        1.0,
    ),
    (
        "captain_llm_fallback_total",
        (("language", "fr"), ("provider", "fallback")),
        1.0,
    ),
    ("captain_snapshot_age_seconds", (("snapshot", "sea_state"),), 30.0),
    (
        "captain_number_guard_redactions_total",
        (("language", "en"), ("outcome", "redacted")),
        3.0,
    ),
)


@dataclass(frozen=True, slots=True)
class SeriesReading:
    """One counter or gauge series in the sample report."""

    name: str
    labels: tuple[tuple[str, str], ...]
    value: float

    def to_dict(self) -> dict[str, object]:
        return {
            "labels": dict(self.labels),
            "name": self.name,
            "value": json_number(self.value),
        }


@dataclass(frozen=True, slots=True)
class _ProbeResult:
    ok: bool
    leaked: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DiagnosticsReport:
    """Compact SLO summary for a judge or a scrape check."""

    network_calls: int
    pii_labels_rejected: bool
    pii_reasons: tuple[str, ...]
    pii_leaked: bool
    exposition_ok: bool
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    latency_count: int
    latency_sum: float
    p50_slo_ms: float
    p95_slo_ms: float
    series: tuple[SeriesReading, ...]
    slo_passed: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "exposition_ok": self.exposition_ok,
            "latency_count": self.latency_count,
            "latency_p50_ms": _optional(self.latency_p50_ms),
            "latency_p95_ms": _optional(self.latency_p95_ms),
            "latency_sum": json_number(self.latency_sum),
            "network_calls": self.network_calls,
            "p50_slo_ms": json_number(self.p50_slo_ms),
            "p95_slo_ms": json_number(self.p95_slo_ms),
            "pii_labels_rejected": self.pii_labels_rejected,
            "pii_leaked": self.pii_leaked,
            "pii_reasons": list(self.pii_reasons),
            "schema": REPORT_SCHEMA,
            "series": [item.to_dict() for item in self.series],
            "slo": "pass" if self.slo_passed else "fail",
            "slo_passed": self.slo_passed,
            "status": "ok" if self.slo_passed else "degraded",
        }

    def render_text(self) -> str:
        lines = [
            "VA-28 observability sample report",
            f"status: {self._status()}",
            f"slo: {self._slo_word()}",
            f"network_calls: {self.network_calls}",
            f"pii_labels_rejected: {_bool(self.pii_labels_rejected)}",
            f"pii_reasons: {','.join(self.pii_reasons)}",
            f"pii_leaked: {_bool(self.pii_leaked)}",
            f"exposition_ok: {_bool(self.exposition_ok)}",
            f"captain_turn_latency_ms_p50: {_optional_text(self.latency_p50_ms)}",
            f"captain_turn_latency_ms_p95: {_optional_text(self.latency_p95_ms)}",
            f"captain_turn_latency_ms_count: {self.latency_count}",
            f"captain_turn_latency_ms_sum: {format_number(self.latency_sum)}",
            f"p50_slo_ms: {format_number(self.p50_slo_ms)}",
            f"p95_slo_ms: {format_number(self.p95_slo_ms)}",
        ]
        lines.extend(
            f"{item.name}{_label_suffix(item.labels)}: {format_number(item.value)}"
            for item in self.series
        )
        return "\n".join(lines) + "\n"

    def render_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, allow_nan=False) + "\n"

    def render_markdown(self) -> str:
        lines = [
            "# VA-28 sample report",
            "",
            "| Check | Result |",
            "| --- | --- |",
            f"| status | {self._status()} |",
            f"| slo | {self._slo_word()} |",
            f"| network_calls | {self.network_calls} |",
            f"| pii_labels_rejected | {_bool(self.pii_labels_rejected)} |",
            f"| pii_leaked | {_bool(self.pii_leaked)} |",
            f"| exposition_ok | {_bool(self.exposition_ok)} |",
            f"| latency p50 (ms) | {_optional_text(self.latency_p50_ms)} |",
            f"| latency p95 (ms) | {_optional_text(self.latency_p95_ms)} |",
            f"| p50 SLO (ms) | {format_number(self.p50_slo_ms)} |",
            f"| p95 SLO (ms) | {format_number(self.p95_slo_ms)} |",
            "",
            "| Metric | Value |",
            "| --- | --- |",
        ]
        lines.extend(
            f"| {item.name}{_label_suffix(item.labels)} | {format_number(item.value)} |"
            for item in self.series
        )
        lines.append("")
        return "\n".join(lines)

    def render(self, output_format: str) -> str:
        if output_format == "text":
            return self.render_text()
        if output_format == "json":
            return self.render_json()
        if output_format == "markdown":
            return self.render_markdown()
        raise ValueError("unknown format")

    def _status(self) -> str:
        return "ok" if self.slo_passed else "degraded"

    def _slo_word(self) -> str:
        return "pass" if self.slo_passed else "fail"


def sample_registry() -> MetricsRegistry:
    """Return the deterministic demo registry. Labels are allowlisted."""
    registry = MetricsRegistry()
    registry.set_gauge("captain_active_calls", 1, labels={"language": "en"})
    for latency in SAMPLE_LATENCIES_MS:
        registry.observe(
            "captain_turn_latency_ms",
            latency,
            labels={"language": "en"},
        )
    registry.inc(
        "captain_barge_in_total",
        2,
        labels={"kind": "barge_in", "language": "en"},
    )
    registry.inc(
        "captain_payment_refusal_total",
        labels={"language": "en", "reason": "money"},
    )
    registry.inc(
        "captain_llm_fallback_total",
        labels={"language": "fr", "provider": "fallback"},
    )
    registry.set_gauge(
        "captain_snapshot_age_seconds",
        30,
        labels={"snapshot": "sea_state"},
    )
    registry.inc(
        "captain_number_guard_redactions_total",
        3,
        labels={"language": "en", "outcome": "redacted"},
    )
    return registry


def build_sample_report() -> DiagnosticsReport:
    """Record the demo series, reject PII labels, and score the SLO."""
    registry = sample_registry()
    probe = _run_probes(registry)
    snapshot = registry.snapshot()
    exposition = render_openmetrics(snapshot)
    payload = render_json(snapshot)
    latency = _latency_family(snapshot)
    readings = _readings(snapshot)
    expected_p50 = linear_quantile(SAMPLE_LATENCIES_MS, P50)
    expected_p95 = linear_quantile(SAMPLE_LATENCIES_MS, P95)
    exposition_ok = _exposition_ok(exposition, payload)
    series_ok = tuple((item.name, item.labels, item.value) for item in readings) == _EXPECTED
    latency_ok = (
        latency is not None
        and latency.p50 == expected_p50
        and latency.p95 == expected_p95
        and latency.histograms[0].count == len(SAMPLE_LATENCIES_MS)
        and latency.histograms[0].sum == sum(SAMPLE_LATENCIES_MS)
        and expected_p50 <= SLO_P50_MS
        and expected_p95 <= SLO_P95_MS
    )
    slo_passed = (
        probe.ok
        and not probe.leaked
        and exposition_ok
        and series_ok
        and latency_ok
        and probe.reasons == tuple(reason for reason, _labels in _PROBES)
    )
    return DiagnosticsReport(
        network_calls=0,
        pii_labels_rejected=probe.ok,
        pii_reasons=probe.reasons,
        pii_leaked=probe.leaked,
        exposition_ok=exposition_ok,
        latency_p50_ms=None if latency is None else latency.p50,
        latency_p95_ms=None if latency is None else latency.p95,
        latency_count=0 if latency is None else latency.histograms[0].count,
        latency_sum=0.0 if latency is None else latency.histograms[0].sum,
        p50_slo_ms=SLO_P50_MS,
        p95_slo_ms=SLO_P95_MS,
        series=readings,
        slo_passed=slo_passed,
    )


def _run_probes(registry: MetricsRegistry) -> _ProbeResult:
    reasons: list[str] = []
    leaked = False
    ok = True
    for expected, pairs in _PROBES:
        labels = dict(pairs)
        try:
            registry.inc("captain_barge_in_total", labels=labels)
        except LabelRejected as exc:
            reasons.append(exc.reason)
            if str(exc) != f"metric label rejected: {exc.reason}":
                leaked = True
            if exc.reason != expected:
                ok = False
            if any(value in str(exc) for value in _PROBE_VALUES):
                leaked = True
        else:
            ok = False
    if len(reasons) != len(_PROBES):
        ok = False
    return _ProbeResult(ok=ok, leaked=leaked, reasons=tuple(reasons))


def _exposition_ok(text: str, payload: str) -> bool:
    if text.count("# EOF") != 1 or not text.endswith("# EOF\n"):
        return False
    if not text.startswith("# HELP "):
        return False
    if "# TYPE captain_turn_latency_ms histogram" not in text:
        return False
    if any(name not in text for name in METRIC_NAMES):
        return False
    if any(value in text or value in payload for value in _PROBE_VALUES):
        return False
    try:
        document = json.loads(payload)
    except json.JSONDecodeError:
        return False
    return (
        document.get("schema") == SCHEMA
        and document.get("network_calls") == 0
        and document.get("pii") is False
    )


def _latency_family(snapshot: RegistrySnapshot) -> MetricFamily | None:
    for family in snapshot.families:
        if family.name == "captain_turn_latency_ms":
            return family
    return None


def _readings(snapshot: RegistrySnapshot) -> tuple[SeriesReading, ...]:
    readings: list[SeriesReading] = []
    for family in snapshot.families:
        for sample in family.scalars:
            readings.append(
                SeriesReading(name=family.name, labels=sample.labels, value=sample.value)
            )
    return tuple(readings)


def _label_suffix(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    inside = ",".join(f'{key}="{value}"' for key, value in labels)
    return "{" + inside + "}"


def _bool(value: bool) -> str:
    return "true" if value else "false"


def _optional(value: float | None) -> int | float | None:
    if value is None:
        return None
    return json_number(value)


def _optional_text(value: float | None) -> str:
    if value is None:
        return "none"
    return format_number(value)
