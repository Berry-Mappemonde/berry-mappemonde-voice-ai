"""In-memory counters, gauges, and one latency histogram.

The registry is process-local and guarded by a lock. It does not open a
socket, read the environment, or store a label that failed validation.
Histogram quantiles use the retained window. Bucket counts stay cumulative.
"""

from __future__ import annotations

import math
import threading
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction

from voice_ai.observability.labels import validate_labels

SAMPLE_WINDOW = 4096
P50 = 0.5
P95 = 0.95
TURN_LATENCY_BUCKETS_MS: tuple[float, ...] = (50, 100, 200, 400, 800, 1500, 3000, 5000)
_MAX_EXACT_INT = 2**53


@dataclass(frozen=True, slots=True)
class MetricSpec:
    """One published Captain metric."""

    name: str
    type: str
    help: str


METRICS: tuple[MetricSpec, ...] = (
    MetricSpec("captain_active_calls", "gauge", "Calls the Captain is handling now."),
    MetricSpec(
        "captain_turn_latency_ms",
        "histogram",
        "Caller turn latency in milliseconds.",
    ),
    MetricSpec("captain_barge_in_total", "counter", "Barge-in events from the caller."),
    MetricSpec(
        "captain_payment_refusal_total",
        "counter",
        "Money turns refused by the Captain. No payment is taken.",
    ),
    MetricSpec(
        "captain_llm_fallback_total",
        "counter",
        "Turns answered by the local fallback reply.",
    ),
    MetricSpec(
        "captain_snapshot_age_seconds",
        "gauge",
        "Age of a local snapshot, in seconds.",
    ),
    MetricSpec(
        "captain_number_guard_redactions_total",
        "counter",
        "Digit runs removed by the spoken-number guard.",
    ),
)

METRIC_NAMES: tuple[str, ...] = tuple(spec.name for spec in METRICS)
_BY_NAME: dict[str, MetricSpec] = {spec.name: spec for spec in METRICS}
_LabelKey = tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class ScalarSample:
    """One counter or gauge series."""

    labels: _LabelKey
    value: float


@dataclass(frozen=True, slots=True)
class HistogramSample:
    """One histogram series.

    ``counts`` aligns with ``TURN_LATENCY_BUCKETS_MS`` and a final ``+Inf``
    bucket. ``p50`` and ``p95`` are computed from ``retained`` samples.
    ``count`` and ``sum`` count every observation since process start.
    """

    labels: _LabelKey
    counts: tuple[int, ...]
    sum: float
    count: int
    retained: int
    p50: float | None
    p95: float | None


@dataclass(frozen=True, slots=True)
class MetricFamily:
    """Every series of one metric, in label order."""

    name: str
    type: str
    help: str
    scalars: tuple[ScalarSample, ...] = ()
    histograms: tuple[HistogramSample, ...] = ()
    p50: float | None = None
    p95: float | None = None


@dataclass(frozen=True, slots=True)
class RegistrySnapshot:
    """A consistent copy of the registry."""

    families: tuple[MetricFamily, ...]


class _HistogramSeries:
    __slots__ = ("count", "counts", "samples", "sum")

    def __init__(self, window: int) -> None:
        self.counts = [0] * (len(TURN_LATENCY_BUCKETS_MS) + 1)
        self.sum = 0.0
        self.count = 0
        self.samples: deque[float] = deque(maxlen=window)

    def add(self, value: float) -> None:
        self.sum += value
        self.count += 1
        self.samples.append(value)
        for index, bound in enumerate(TURN_LATENCY_BUCKETS_MS):
            if value <= bound:
                self.counts[index] += 1
        self.counts[-1] += 1


class MetricsRegistry:
    """Thread-safe zero-PII metrics for the Captain."""

    __slots__ = ("_counters", "_gauges", "_histograms", "_lock", "_window")

    def __init__(self, sample_window: int = SAMPLE_WINDOW) -> None:
        if isinstance(sample_window, bool) or not isinstance(sample_window, int):
            raise TypeError("sample_window must be an int")
        if sample_window < 1:
            raise ValueError("sample_window must be at least 1")
        self._window = sample_window
        self._lock = threading.Lock()
        self._counters: dict[str, dict[_LabelKey, float]] = {
            spec.name: {} for spec in METRICS if spec.type == "counter"
        }
        self._gauges: dict[str, dict[_LabelKey, float]] = {
            spec.name: {} for spec in METRICS if spec.type == "gauge"
        }
        self._histograms: dict[str, dict[_LabelKey, _HistogramSeries]] = {
            spec.name: {} for spec in METRICS if spec.type == "histogram"
        }

    @property
    def sample_window(self) -> int:
        return self._window

    def inc(
        self,
        name: str,
        amount: float = 1,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        """Add ``amount`` to a counter. ``amount`` must be greater than zero."""
        spec = _require(name, "counter")
        delta = _positive(amount)
        key = validate_labels(labels)
        with self._lock:
            series = self._counters[spec.name]
            series[key] = series.get(key, 0.0) + delta

    def set_gauge(
        self,
        name: str,
        value: float,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        """Set a gauge. The value must be finite and at least zero."""
        spec = _require(name, "gauge")
        number = _non_negative(value)
        key = validate_labels(labels)
        with self._lock:
            self._gauges[spec.name][key] = number

    def observe(
        self,
        name: str,
        value: float,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        """Record one histogram observation in milliseconds."""
        spec = _require(name, "histogram")
        number = _non_negative(value)
        key = validate_labels(labels)
        with self._lock:
            series = self._histograms[spec.name]
            bucket = series.get(key)
            if bucket is None:
                bucket = _HistogramSeries(self._window)
                series[key] = bucket
            bucket.add(number)

    def value(self, name: str, labels: Mapping[str, str] | None = None) -> float:
        """Return one counter or gauge series. A missing series is zero."""
        spec = _require_any(name, frozenset({"counter", "gauge"}))
        key = validate_labels(labels)
        with self._lock:
            store = self._counters if spec.type == "counter" else self._gauges
            return store[spec.name].get(key, 0.0)

    def quantile(
        self,
        name: str,
        q: float,
        labels: Mapping[str, str] | None = None,
    ) -> float | None:
        """Return a linear quantile.

        Omit ``labels`` to pool every series. Pass a mapping, including an
        empty one, to read that series only. An empty window returns ``None``.
        """
        spec = _require(name, "histogram")
        _check_quantile(q)
        with self._lock:
            series = self._histograms[spec.name]
            if labels is None:
                samples = [sample for item in series.values() for sample in item.samples]
            else:
                key = validate_labels(labels)
                item = series.get(key)
                samples = [] if item is None else list(item.samples)
        if not samples:
            return None
        return linear_quantile(samples, q)

    def snapshot(self) -> RegistrySnapshot:
        """Copy every family. Untouched metrics are present as zeros."""
        with self._lock:
            families = tuple(_freeze(spec, self) for spec in METRICS)
        return RegistrySnapshot(families=families)


def linear_quantile(samples: Sequence[float], q: float) -> float:
    """Linear quantile on ``[0, 1]`` over the sorted samples.

    The position is ``q * (n - 1)``. A fractional position interpolates the
    two surrounding observations. ``q`` of ``0.5`` and ``0.95`` are the p50
    and p95 used by the SLO report.
    """
    _check_quantile(q)
    if isinstance(samples, (str, bytes)) or not isinstance(samples, Sequence):
        raise TypeError("samples must be a sequence of real numbers")
    if not samples:
        raise ValueError("quantile requires observations")
    ordered = sorted(_non_negative(sample) for sample in samples)
    if len(ordered) == 1:
        return ordered[0]
    position = Fraction(q).limit_denominator(10_000) * (len(ordered) - 1)
    lower = int(position)
    if position == lower:
        return ordered[lower]
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    span = ordered[upper] - ordered[lower]
    return float(ordered[lower] + span * weight.numerator / weight.denominator)


def format_number(value: float) -> str:
    """Render a finite sample without an exponent."""
    number = _real(value)
    if number.is_integer() and abs(number) < _MAX_EXACT_INT:
        return str(int(number))
    text = f"{number:.6f}".rstrip("0").rstrip(".")
    if text in {"", "-", "-0"}:
        return "0"
    return text


def json_number(value: float) -> int | float:
    """Use an int when the value is an exact integer."""
    number = _real(value)
    if number.is_integer() and abs(number) < _MAX_EXACT_INT:
        return int(number)
    return number


def _freeze(spec: MetricSpec, registry: MetricsRegistry) -> MetricFamily:
    if spec.type == "histogram":
        return _freeze_histogram(spec, registry._histograms[spec.name])
    store = registry._counters if spec.type == "counter" else registry._gauges
    return _freeze_scalar(spec, store[spec.name])


def _freeze_scalar(spec: MetricSpec, series: dict[_LabelKey, float]) -> MetricFamily:
    if not series:
        samples = (ScalarSample(labels=(), value=0.0),)
    else:
        samples = tuple(
            ScalarSample(labels=key, value=value) for key, value in sorted(series.items())
        )
    return MetricFamily(name=spec.name, type=spec.type, help=spec.help, scalars=samples)


def _freeze_histogram(
    spec: MetricSpec,
    series: dict[_LabelKey, _HistogramSeries],
) -> MetricFamily:
    if not series:
        empty = HistogramSample(
            labels=(),
            counts=tuple(0 for _ in range(len(TURN_LATENCY_BUCKETS_MS) + 1)),
            sum=0.0,
            count=0,
            retained=0,
            p50=None,
            p95=None,
        )
        return MetricFamily(
            name=spec.name,
            type=spec.type,
            help=spec.help,
            histograms=(empty,),
        )
    histograms: list[HistogramSample] = []
    pooled: list[float] = []
    for key, item in sorted(series.items()):
        retained = tuple(item.samples)
        pooled.extend(retained)
        histograms.append(
            HistogramSample(
                labels=key,
                counts=tuple(item.counts),
                sum=item.sum,
                count=item.count,
                retained=len(retained),
                p50=linear_quantile(retained, P50) if retained else None,
                p95=linear_quantile(retained, P95) if retained else None,
            )
        )
    return MetricFamily(
        name=spec.name,
        type=spec.type,
        help=spec.help,
        histograms=tuple(histograms),
        p50=linear_quantile(pooled, P50) if pooled else None,
        p95=linear_quantile(pooled, P95) if pooled else None,
    )


def _require(name: object, expected: str) -> MetricSpec:
    spec = _lookup(name)
    if spec.type != expected:
        raise ValueError(f"{spec.name} is a {spec.type}")
    return spec


def _require_any(name: object, expected: frozenset[str]) -> MetricSpec:
    spec = _lookup(name)
    if spec.type not in expected:
        raise ValueError(f"{spec.name} is a {spec.type}")
    return spec


def _lookup(name: object) -> MetricSpec:
    if not isinstance(name, str):
        raise TypeError("metric name must be a string")
    spec = _BY_NAME.get(name)
    if spec is None:
        raise ValueError("unknown metric")
    return spec


def _check_quantile(q: object) -> None:
    number = _real(q)
    if not 0.0 <= number <= 1.0:
        raise ValueError("quantile must be between 0 and 1")


def _real(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("metric value must be a real number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("metric value must be finite")
    return number


def _non_negative(value: object) -> float:
    number = _real(value)
    if number < 0:
        raise ValueError("metric value must be zero or greater")
    return number


def _positive(value: object) -> float:
    number = _real(value)
    if number <= 0:
        raise ValueError("metric value must be greater than zero")
    return number
