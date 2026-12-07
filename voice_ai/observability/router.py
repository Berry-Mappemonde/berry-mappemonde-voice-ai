"""Mountable metrics routes. This module does not bind a port."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import Response

from voice_ai.observability.registry import MetricsRegistry
from voice_ai.observability.render import (
    JSON_CONTENT_TYPE,
    PROMETHEUS_CONTENT_TYPE,
    OpenMetricsRenderer,
)


def get_router() -> APIRouter:
    """In-memory ``/metrics`` routes for ``mount_available_extensions``.

    The registry stays in this process. The router does not open a socket
    and does not read a secret.
    """

    return create_observability_router(MetricsRegistry())


def create_observability_router(registry: MetricsRegistry) -> APIRouter:
    """Return routes for ``GET /metrics`` and ``GET /metrics.json``.

    ``/metrics`` is OpenMetrics text (``text/plain; version=0.0.4``).
    ``/metrics.json`` is the same snapshot as JSON. The router does not
    open a socket and does not read a secret.
    """
    if not isinstance(registry, MetricsRegistry):
        raise TypeError("registry must be a MetricsRegistry")
    renderer = OpenMetricsRenderer(registry)
    router = APIRouter()

    @router.get("/metrics.json", response_model=None)
    def metrics_json() -> Response:
        """JSON snapshot, including histogram p50 and p95."""
        return Response(content=renderer.render_json(), media_type=JSON_CONTENT_TYPE)

    @router.get("/metrics", response_model=None)
    def metrics() -> Response:
        """OpenMetrics text exposition."""
        return Response(content=renderer.render(), media_type=PROMETHEUS_CONTENT_TYPE)

    return router
