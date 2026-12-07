"""OpenMetrics text and the JSON snapshot."""

from __future__ import annotations

import json
import re

from voice_ai.observability.registry import METRIC_NAMES, MetricsRegistry
from voice_ai.observability.render import (
    SCHEMA,
    OpenMetricsRenderer,
    escape_help,
    escape_label_value,
    render_json,
    render_openmetrics,
)

_SAMPLE_RE = re.compile(
    r"^(?P<name>[a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{(?P<labels>[^}]*)\})? (?P<value>\d+(?:\.\d+)?)$"
)
_BUCKET_ORDER = ("50", "100", "200", "400", "800", "1500", "3000", "5000", "+Inf")


def test_empty_registry_is_valid_openmetrics_and_json() -> None:
    registry = MetricsRegistry()
    text = OpenMetricsRenderer(registry).render()
    payload = OpenMetricsRenderer(registry).render_json()
    assert_openmetrics(text)
    document = assert_snapshot(payload)
    active = document["metrics"][0]
    assert active["name"] == "captain_active_calls"
    assert active["series"] == [{"labels": {}, "value": 0}]
    latency = document["metrics"][1]
    assert latency["p50"] is None
    assert latency["p95"] is None
    assert latency["series"][0]["count"] == 0
    assert latency["series"][0]["buckets"][-1] == {"cumulative_count": 0, "le": "+Inf"}
    assert "exemplar" not in text
    assert "_created" not in text


def test_recorded_samples_render_buckets_quantiles_and_labels() -> None:
    registry = MetricsRegistry()
    registry.set_gauge("captain_active_calls", 2, labels={"language": "fr"})
    registry.observe("captain_turn_latency_ms", 100, labels={"language": "en"})
    registry.observe("captain_turn_latency_ms", 900, labels={"language": "en"})
    registry.inc("captain_barge_in_total", labels={"language": "fr"})
    registry.inc("captain_barge_in_total", labels={"language": "en"})
    registry.inc(
        "captain_payment_refusal_total",
        labels={"reason": "money", "language": "en"},
    )
    text = render_openmetrics(registry.snapshot())
    assert_openmetrics(text)
    assert 'captain_active_calls{language="fr"} 2' in text
    assert 'captain_turn_latency_ms_bucket{language="en",le="50"} 0' in text
    assert 'captain_turn_latency_ms_bucket{language="en",le="100"} 1' in text
    assert 'captain_turn_latency_ms_bucket{language="en",le="+Inf"} 2' in text
    assert 'captain_turn_latency_ms_sum{language="en"} 1000' in text
    assert 'captain_turn_latency_ms_count{language="en"} 2' in text
    assert 'captain_barge_in_total{language="en"} 1' in text
    assert 'captain_barge_in_total{language="fr"} 1' in text
    barge = text.split("# TYPE captain_barge_in_total counter", 1)[1].split("# HELP", 1)[0]
    assert barge.index('language="en"') < barge.index('language="fr"')
    assert 'captain_payment_refusal_total{language="en",reason="money"} 1' in text
    document = assert_snapshot(render_json(registry.snapshot()))
    latency = document["metrics"][1]
    assert latency["p50"] == 500
    assert latency["p95"] == 860
    assert latency["series"][0]["retained_samples"] == 2
    assert latency["series"][0]["p50"] == 500
    assert latency["series"][0]["p95"] == 860


def test_help_and_label_escaping() -> None:
    assert escape_label_value('say "hi"') == 'say \\"hi\\"'
    assert escape_label_value("a\\b") == "a\\\\b"
    assert escape_label_value("a\nb") == "a\\nb"
    assert escape_help("line\nnext\\end") == "line\\nnext\\\\end"


def assert_openmetrics(text: str) -> None:
    assert text.endswith("\n")
    lines = text.splitlines()
    assert lines[-1] == "# EOF"
    assert all(line != "" for line in lines)
    assert lines[0].startswith("# HELP ")
    families: list[str] = []
    index = 0
    while lines[index] != "# EOF":
        help_match = re.fullmatch(r"# HELP ([a-z_]+) (.+)", lines[index])
        assert help_match is not None, lines[index]
        name = help_match.group(1)
        index += 1
        type_match = re.fullmatch(r"# TYPE ([a-z_]+) (counter|gauge|histogram)", lines[index])
        assert type_match is not None
        assert type_match.group(1) == name
        metric_type = type_match.group(2)
        index += 1
        families.append(name)
        buckets: dict[tuple[tuple[str, str], ...], list[tuple[str, int]]] = {}
        while index < len(lines) and not lines[index].startswith("#"):
            sample_name, labels, value = _parse_sample(lines[index])
            assert sample_name == name or sample_name.startswith(name + "_")
            assert value >= 0
            if metric_type == "histogram" and sample_name.endswith("_bucket"):
                assert labels[-1][0] == "le"
                key = tuple(labels[:-1])
                buckets.setdefault(key, []).append((labels[-1][1], int(value)))
            index += 1
        if metric_type == "histogram":
            assert buckets
            for series in buckets.values():
                bounds = [bound for bound, _count in series]
                assert tuple(bounds) == _BUCKET_ORDER
                counts = [count for _bound, count in series]
                assert counts == sorted(counts)
    assert index == len(lines) - 1
    assert families == list(METRIC_NAMES)


def assert_snapshot(payload: str) -> dict:
    document = json.loads(payload)
    assert payload.endswith("\n")
    assert document["schema"] == SCHEMA
    assert document["network_calls"] == 0
    assert document["pii"] is False
    assert [item["name"] for item in document["metrics"]] == list(METRIC_NAMES)
    return document


def _parse_sample(line: str) -> tuple[str, list[tuple[str, str]], float]:
    match = _SAMPLE_RE.fullmatch(line)
    assert match is not None, line
    labels = _split_labels(match.group("labels"))
    return match.group("name"), labels, float(match.group("value"))


def _split_labels(body: str | None) -> list[tuple[str, str]]:
    if not body:
        return []
    parsed: list[tuple[str, str]] = []
    for part in body.split(","):
        key, separator, raw = part.partition("=")
        assert separator == "="
        assert raw.startswith('"') and raw.endswith('"')
        parsed.append((key, raw[1:-1]))
    return parsed
