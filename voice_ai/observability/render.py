"""OpenMetrics text and a JSON snapshot of the same registry copy."""

from __future__ import annotations

import json
import re

from voice_ai.observability.registry import (
    TURN_LATENCY_BUCKETS_MS,
    HistogramSample,
    MetricFamily,
    MetricsRegistry,
    RegistrySnapshot,
    ScalarSample,
    format_number,
    json_number,
)

SCHEMA = "voice-ai.observability.v1"
PROMETHEUS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
JSON_CONTENT_TYPE = "application/json"
_PLUS_INF = "+Inf"
_NAME = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")
_LabelKey = tuple[tuple[str, str], ...]


class OpenMetricsRenderer:
    """Render one registry as OpenMetrics text or JSON."""

    def __init__(self, registry: object) -> None:
        if not isinstance(registry, MetricsRegistry):
            raise TypeError("registry must be a MetricsRegistry")
        self._registry = registry

    def render(self) -> str:
        """Return the OpenMetrics text exposition, including ``# EOF``."""
        return render_openmetrics(self._registry.snapshot())

    def render_json(self) -> str:
        """Return the JSON snapshot, including histogram p50 and p95."""
        return render_json(self._registry.snapshot())

    @staticmethod
    def escape_label_value(value: str) -> str:
        return escape_label_value(value)

    @staticmethod
    def escape_help(value: str) -> str:
        return escape_help(value)


def render_openmetrics(snapshot: RegistrySnapshot) -> str:
    """Render ``# HELP``, ``# TYPE``, samples, and a final ``# EOF``."""
    lines: list[str] = []
    for family in snapshot.families:
        _check_name(family.name)
        lines.append(f"# HELP {family.name} {escape_help(family.help)}")
        lines.append(f"# TYPE {family.name} {family.type}")
        if family.type == "histogram":
            lines.extend(_histogram_lines(family))
        elif family.type in {"counter", "gauge"}:
            lines.extend(_scalar_lines(family))
        else:
            raise ValueError("unknown metric type")
    lines.append("# EOF")
    return "\n".join(lines) + "\n"


def render_json(snapshot: RegistrySnapshot) -> str:
    """Render the same snapshot as indented JSON."""
    payload = {
        "metrics": [_family_json(family) for family in snapshot.families],
        "network_calls": 0,
        "pii": False,
        "schema": SCHEMA,
    }
    return json.dumps(payload, indent=2, allow_nan=False) + "\n"


def escape_label_value(value: str) -> str:
    """Escape a label value for the OpenMetrics text format."""
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def escape_help(value: str) -> str:
    """Keep a HELP line on one physical line."""
    return value.replace("\\", "\\\\").replace("\n", "\\n")


def _histogram_lines(family: MetricFamily) -> list[str]:
    lines: list[str] = []
    for sample in family.histograms:
        lines.extend(_one_histogram(family.name, sample))
    return lines


def _one_histogram(name: str, sample: HistogramSample) -> list[str]:
    bounds: tuple[float | None, ...] = (*TURN_LATENCY_BUCKETS_MS, None)
    if len(sample.counts) != len(bounds):
        raise ValueError("histogram bucket size mismatch")
    lines: list[str] = []
    for bound, count in zip(bounds, sample.counts, strict=True):
        labels = (*sample.labels, ("le", _bound_label(bound)))
        lines.append(_sample_line(f"{name}_bucket", labels, count))
    lines.append(_sample_line(f"{name}_sum", sample.labels, sample.sum))
    lines.append(_sample_line(f"{name}_count", sample.labels, sample.count))
    return lines


def _scalar_lines(family: MetricFamily) -> list[str]:
    return [_sample_line(family.name, sample.labels, sample.value) for sample in family.scalars]


def _sample_line(name: str, labels: _LabelKey, value: float) -> str:
    rendered = format_number(value)
    if not labels:
        return f"{name} {rendered}"
    inside = ",".join(f'{key}="{escape_label_value(label)}"' for key, label in labels)
    return f"{name}{{{inside}}} {rendered}"


def _bound_label(bound: float | None) -> str:
    if bound is None:
        return _PLUS_INF
    return format_number(bound)


def _family_json(family: MetricFamily) -> dict[str, object]:
    if family.type == "histogram":
        series: list[dict[str, object]] = [_histogram_json(sample) for sample in family.histograms]
        return {
            "help": family.help,
            "name": family.name,
            "p50": _optional_number(family.p50),
            "p95": _optional_number(family.p95),
            "series": series,
            "type": family.type,
        }
    return {
        "help": family.help,
        "name": family.name,
        "series": [_scalar_json(sample) for sample in family.scalars],
        "type": family.type,
    }


def _scalar_json(sample: ScalarSample) -> dict[str, object]:
    return {"labels": dict(sample.labels), "value": json_number(sample.value)}


def _histogram_json(sample: HistogramSample) -> dict[str, object]:
    bounds: tuple[float | None, ...] = (*TURN_LATENCY_BUCKETS_MS, None)
    if len(sample.counts) != len(bounds):
        raise ValueError("histogram bucket size mismatch")
    buckets = [
        {"cumulative_count": count, "le": _bound_label(bound)}
        for bound, count in zip(bounds, sample.counts, strict=True)
    ]
    return {
        "buckets": buckets,
        "count": sample.count,
        "labels": dict(sample.labels),
        "p50": _optional_number(sample.p50),
        "p95": _optional_number(sample.p95),
        "retained_samples": sample.retained,
        "sum": json_number(sample.sum),
    }


def _optional_number(value: float | None) -> int | float | None:
    if value is None:
        return None
    return json_number(value)


def _check_name(name: str) -> None:
    if _NAME.fullmatch(name) is None:
        raise ValueError("invalid metric name")
