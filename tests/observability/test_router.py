"""GET /metrics and GET /metrics.json stay in process."""

from __future__ import annotations

import socket
import warnings

import pytest

warnings.filterwarnings(
    "ignore",
    message="Using `httpx` with `starlette.testclient` is deprecated",
)
from fastapi import FastAPI
from starlette.testclient import TestClient

from tests.observability.test_render import assert_openmetrics, assert_snapshot
from voice_ai.observability.registry import MetricsRegistry
from voice_ai.observability.render import PROMETHEUS_CONTENT_TYPE
from voice_ai.observability.router import create_observability_router


def test_router_serves_openmetrics_and_json_from_the_same_registry() -> None:
    registry = MetricsRegistry()
    app = FastAPI()
    app.include_router(create_observability_router(registry))
    connects: list[object] = []
    original_connect = socket.socket.connect
    original_create = socket.create_connection

    def _connect(sock: socket.socket, address: object) -> None:
        connects.append(address)
        original_connect(sock, address)

    def _create(*args: object, **kwargs: object) -> socket.socket:
        connects.append(args[0] if args else kwargs.get("address"))
        return original_create(*args, **kwargs)  # type: ignore[arg-type]

    socket.socket.connect = _connect  # type: ignore[method-assign]
    socket.create_connection = _create  # type: ignore[assignment]
    try:
        with TestClient(app) as client:
            metrics = client.get("/metrics")
            document = client.get("/metrics.json")
            rejected = client.post("/metrics")
            assert metrics.status_code == 200
            assert metrics.headers["content-type"] == PROMETHEUS_CONTENT_TYPE
            assert "text/plain; version=0.0.4" in metrics.headers["content-type"]
            assert_openmetrics(metrics.text)
            assert document.status_code == 200
            assert document.headers["content-type"].startswith("application/json")
            assert_snapshot(document.text)
            assert rejected.status_code == 405
            registry.inc("captain_number_guard_redactions_total", labels={"outcome": "redacted"})
            registry.observe("captain_turn_latency_ms", 180, labels={"language": "en"})
            live = client.get("/metrics")
            live_json = client.get("/metrics.json").json()
    finally:
        socket.socket.connect = original_connect  # type: ignore[method-assign]
        socket.create_connection = original_create  # type: ignore[assignment]

    assert connects == []
    assert 'captain_number_guard_redactions_total{outcome="redacted"} 1' in live.text
    latency = next(
        item for item in live_json["metrics"] if item["name"] == "captain_turn_latency_ms"
    )
    assert latency["p50"] == 180
    assert latency["p95"] == 180
    assert live_json["pii"] is False
    assert live_json["network_calls"] == 0


def test_router_requires_a_registry() -> None:
    with pytest.raises(TypeError):
        create_observability_router(object())  # type: ignore[arg-type]
