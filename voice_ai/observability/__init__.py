"""Zero-PII OpenMetrics registry for the Captain.

Counters, gauges, and histograms stay in memory. Label values are an
allowlist. The process does not open a socket, read a secret, or take a
payment. ``python -m voice_ai.observability --sample-report`` prints an
offline SLO summary.
"""

from voice_ai.observability.cli import main
from voice_ai.observability.diagnostics import DiagnosticsReport, build_sample_report
from voice_ai.observability.labels import LabelRejected
from voice_ai.observability.registry import METRIC_NAMES, SAMPLE_WINDOW, MetricsRegistry
from voice_ai.observability.render import PROMETHEUS_CONTENT_TYPE, OpenMetricsRenderer
from voice_ai.observability.router import create_observability_router, get_router

__all__ = [
    "METRIC_NAMES",
    "PROMETHEUS_CONTENT_TYPE",
    "SAMPLE_WINDOW",
    "DiagnosticsReport",
    "LabelRejected",
    "MetricsRegistry",
    "OpenMetricsRenderer",
    "build_sample_report",
    "create_observability_router",
    "get_router",
    "main",
]
