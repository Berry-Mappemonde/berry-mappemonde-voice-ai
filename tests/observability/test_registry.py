"""Recording, histogram quantiles, and the thread-safe registry."""

from __future__ import annotations

import math
import threading

import pytest

from voice_ai.observability.registry import (
    METRIC_NAMES,
    METRICS,
    P50,
    P95,
    SAMPLE_WINDOW,
    TURN_LATENCY_BUCKETS_MS,
    MetricsRegistry,
    linear_quantile,
)


def test_catalog_is_the_seven_captain_metrics() -> None:
    assert METRIC_NAMES == (
        "captain_active_calls",
        "captain_turn_latency_ms",
        "captain_barge_in_total",
        "captain_payment_refusal_total",
        "captain_llm_fallback_total",
        "captain_snapshot_age_seconds",
        "captain_number_guard_redactions_total",
    )
    kinds = {spec.name: spec.type for spec in METRICS}
    assert kinds["captain_active_calls"] == "gauge"
    assert kinds["captain_snapshot_age_seconds"] == "gauge"
    assert kinds["captain_turn_latency_ms"] == "histogram"
    assert kinds["captain_payment_refusal_total"] == "counter"
    payment = next(spec for spec in METRICS if spec.name == "captain_payment_refusal_total")
    assert "No payment is taken." in payment.help
    assert TURN_LATENCY_BUCKETS_MS == (50, 100, 200, 400, 800, 1500, 3000, 5000)
    assert SAMPLE_WINDOW == 4096


def test_counter_adds_and_gauge_replaces() -> None:
    registry = MetricsRegistry()
    assert registry.value("captain_barge_in_total") == 0
    registry.inc("captain_barge_in_total")
    registry.inc("captain_barge_in_total", 2, labels={"language": "fr"})
    assert registry.value("captain_barge_in_total") == 1
    assert registry.value("captain_barge_in_total", labels={"language": "fr"}) == 2
    registry.set_gauge("captain_active_calls", 2, labels={"language": "en"})
    registry.set_gauge("captain_active_calls", 1, labels={"language": "en"})
    assert registry.value("captain_active_calls", labels={"language": "en"}) == 1
    registry.set_gauge("captain_snapshot_age_seconds", 0, labels={"snapshot": "sea_state"})
    assert registry.value("captain_snapshot_age_seconds", labels={"snapshot": "sea_state"}) == 0


def test_type_mismatch_names_the_catalog_metric() -> None:
    registry = MetricsRegistry()
    with pytest.raises(ValueError, match="captain_active_calls is a gauge"):
        registry.inc("captain_active_calls")
    with pytest.raises(ValueError, match="captain_barge_in_total is a counter"):
        registry.set_gauge("captain_barge_in_total", 1)
    with pytest.raises(ValueError, match="captain_turn_latency_ms is a histogram"):
        registry.value("captain_turn_latency_ms")


def test_unknown_metric_does_not_echo_the_name() -> None:
    registry = MetricsRegistry()
    name = "+10000000"
    with pytest.raises(ValueError) as caught:
        registry.inc(name)
    assert str(caught.value) == "unknown metric"
    assert name not in str(caught.value)


@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("inc", ("captain_barge_in_total", 0)),
        ("inc", ("captain_barge_in_total", -1)),
        ("inc", ("captain_barge_in_total", True)),
        ("inc", ("captain_barge_in_total", math.nan)),
        ("inc", ("captain_barge_in_total", math.inf)),
        ("set_gauge", ("captain_active_calls", -1)),
        ("set_gauge", ("captain_active_calls", True)),
        ("observe", ("captain_turn_latency_ms", -0.1)),
        ("observe", ("captain_turn_latency_ms", math.nan)),
    ],
)
def test_bad_values_are_rejected(method: str, args: tuple[object, ...]) -> None:
    registry = MetricsRegistry()
    with pytest.raises((TypeError, ValueError)):
        getattr(registry, method)(*args)


def test_histogram_buckets_and_linear_quantiles() -> None:
    registry = MetricsRegistry()
    registry.observe("captain_turn_latency_ms", 100)
    registry.observe("captain_turn_latency_ms", 900)
    assert registry.quantile("captain_turn_latency_ms", P50) == 500
    assert registry.quantile("captain_turn_latency_ms", P95) == 860
    sample = _latency(registry)
    assert sample.counts == (0, 1, 1, 1, 1, 2, 2, 2, 2)
    assert sample.sum == 1000
    assert sample.count == 2
    assert sample.retained == 2
    assert sample.p50 == 500
    assert sample.p95 == 860
    assert linear_quantile((10, 20, 30), 0.5) == 20
    assert linear_quantile((10,), 0.95) == 10
    assert linear_quantile((10, 20), 0) == 10
    assert linear_quantile((10, 20), 1) == 20


def test_quantiles_pool_series_and_can_be_read_alone() -> None:
    registry = MetricsRegistry()
    registry.observe("captain_turn_latency_ms", 100, labels={"language": "en"})
    registry.observe("captain_turn_latency_ms", 300, labels={"language": "en"})
    registry.observe("captain_turn_latency_ms", 500, labels={"language": "fr"})
    assert registry.quantile("captain_turn_latency_ms", 0.5, labels={"language": "en"}) == 200
    assert registry.quantile("captain_turn_latency_ms", 0.5, labels={"language": "fr"}) == 500
    assert registry.quantile("captain_turn_latency_ms", 0.5) == 300
    assert registry.quantile("captain_turn_latency_ms", 0.95) == 480
    assert registry.quantile("captain_turn_latency_ms", 0.5, labels={}) is None
    assert registry.quantile("captain_turn_latency_ms", 0.5, labels={"language": "fr-FR"}) is None


def test_empty_histogram_quantile_is_none_and_bad_q_raises() -> None:
    registry = MetricsRegistry()
    assert registry.quantile("captain_turn_latency_ms", 0.5) is None
    with pytest.raises(ValueError, match="between 0 and 1"):
        registry.quantile("captain_turn_latency_ms", 1.1)
    with pytest.raises(TypeError):
        registry.quantile("captain_turn_latency_ms", True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="observations"):
        linear_quantile((), 0.5)


def test_retained_window_drops_old_samples_and_buckets_stay_cumulative() -> None:
    registry = MetricsRegistry(sample_window=2)
    assert registry.sample_window == 2
    registry.observe("captain_turn_latency_ms", 10)
    registry.observe("captain_turn_latency_ms", 20)
    registry.observe("captain_turn_latency_ms", 30)
    sample = _latency(registry)
    assert sample.count == 3
    assert sample.retained == 2
    assert sample.sum == 60
    assert sample.counts[0] == 3
    assert sample.counts[-1] == 3
    assert registry.quantile("captain_turn_latency_ms", 0.5) == 25
    with pytest.raises(TypeError):
        MetricsRegistry(sample_window=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="at least 1"):
        MetricsRegistry(sample_window=0)


def test_counter_and_histogram_updates_are_thread_safe() -> None:
    registry = MetricsRegistry()

    def hit_counter() -> None:
        for _ in range(100):
            registry.inc("captain_barge_in_total")

    def hit_histogram() -> None:
        for _ in range(50):
            registry.observe("captain_turn_latency_ms", 10)

    threads = [threading.Thread(target=hit_counter) for _ in range(8)]
    threads.extend(threading.Thread(target=hit_histogram) for _ in range(4))
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert registry.value("captain_barge_in_total") == 800
    assert _latency(registry).count == 200
    assert _latency(registry).sum == 2000


def _latency(registry: MetricsRegistry):
    family = next(
        item for item in registry.snapshot().families if item.name == "captain_turn_latency_ms"
    )
    assert len(family.histograms) == 1
    return family.histograms[0]
