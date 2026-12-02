"""Live map page, vendored expedition JSON, and narration SSE."""

from __future__ import annotations

import ast
import itertools
import json
import re
import socket
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from voice_ai.app.llm import FakeLLMProvider
from voice_ai.narration import NarrationEvent, decode_sse
from voice_ai.orchestrator import create_captain_app
from voice_ai.web.catalog import (
    FILM_LABEL_EN,
    FILM_LABEL_FR,
    PAYMENT_FOOTER_EN,
    PAYMENT_FOOTER_FR,
    build_expedition_payload,
)

WEB_ROOT = Path(__file__).resolve().parents[2] / "voice_ai" / "web"
FRESH = Path(__file__).resolve().parents[1] / "tools" / "fixtures" / "fresh"
FORBIDDEN_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)
EVENT_NAMES = (
    "chapter_started",
    "chapter_paused",
    "chapter_resumed",
    "chapter_completed",
    "narration_interrupted",
)
_NETWORK_ROOTS = {"httpx", "requests", "urllib", "urllib3", "aiohttp", "socket", "http"}
_EXTERNAL_MARKUP = re.compile(
    r"""<(?:script|link)\b[^>]*(?:src|href)\s*=\s*['"]https?:""",
    re.IGNORECASE,
)


def _events() -> list[NarrationEvent]:
    return [
        NarrationEvent(
            type="chapter_started",
            chapter_id="leg-2",
            sentence_index=0,
            lang="en",
            coordinates={"latitude": 14.6, "longitude": -61.05},
        ),
        NarrationEvent(
            type="chapter_paused",
            chapter_id="leg-2",
            sentence_index=1,
            lang="en",
        ),
        NarrationEvent(
            type="chapter_resumed",
            chapter_id="leg-2",
            sentence_index=1,
            lang="fr",
        ),
        NarrationEvent(
            type="narration_interrupted",
            chapter_id="leg-2",
            sentence_index=1,
            lang="fr",
        ),
        NarrationEvent(
            type="chapter_completed",
            chapter_id="leg-2",
            sentence_index=2,
            lang="en",
        ),
    ]


def _app(snapshot_dir: Path | None = None) -> object:
    return create_captain_app(llm=FakeLLMProvider(), snapshot_dir=snapshot_dir)


def _assert_local_document(text: str) -> None:
    lowered = text.lower()
    for host in FORBIDDEN_HOSTS:
        assert host not in lowered
    assert "http://" not in lowered
    assert "https://" not in lowered
    assert "www." not in lowered
    assert _EXTERNAL_MARKUP.search(text) is None
    assert 'script src="http' not in lowered
    assert "script src='http" not in lowered
    assert 'link href="http' not in lowered
    assert "link href='http" not in lowered


def test_web_sources_name_no_external_host_or_scheme() -> None:
    files = [
        path
        for path in WEB_ROOT.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    ]
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        _assert_local_document(text)


def test_web_modules_do_not_import_network_clients() -> None:
    files = [path for path in WEB_ROOT.rglob("*.py") if "__pycache__" not in path.parts]
    assert files
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for module in modules:
                root = module.split(".", 1)[0]
                assert root not in _NETWORK_ROOTS, f"{path.name} imports {module}"


def test_payload_does_not_open_a_client_or_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("network client opened")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(httpx.Client, "__init__", refuse)
    monkeypatch.setattr(httpx.AsyncClient, "__init__", refuse)
    payload = build_expedition_payload(None)
    assert payload["facts"]["route_nm"] == 38747
    assert payload["network"] is False


def test_embedded_film_keeps_official_facts_and_simulation_framing() -> None:
    payload = build_expedition_payload(None)
    facts = payload["facts"]
    assert facts["departure_date"] == "2027-05-15"
    assert facts["route_nm"] == 38747
    assert facts["crew_count"] == 6
    assert facts["simulated_approach_nm"] == 39384
    assert facts["approach_role"] == "2026_virtual_simulation_legs"
    film = payload["film"]
    assert film["year"] == 2026
    assert film["role"] == "2026_virtual_simulation"
    assert film["live_telemetry"] is False
    assert film["chapters_source"] == "embedded"
    assert "virtual simulation" in film["label_en"]
    assert "not live" in film["label_en"]
    assert "simulation virtuelle" in film["label_fr"]
    assert payload["payment"]["accepted"] is False
    assert payload["payment"]["channels"] == []
    assert payload["chapters"]
    assert payload["stopovers"]
    assert len(payload["stopovers"]) == 19
    opening = payload["chapters"][0]
    assert opening["id"] == "leg-0"
    assert opening["origin_stop_id"] == "la-rochelle"
    assert opening["stop_id"] == "ajaccio"
    assert opening["live_telemetry"] is False
    spoken = " ".join(opening["sentences"]["en"])
    assert "2026 in the virtual simulation" in spoken
    closing = payload["chapters"][-1]
    assert closing["id"] == "leg-17"
    closing_en = " ".join(closing["sentences"]["en"])
    assert "In the 2026 virtual simulation, the boat is in La Rochelle." in closing_en
    assert "Today, the boat is" not in closing_en
    _assert_route(payload)


def test_missing_snapshot_films_fall_back_to_the_embedded_film(tmp_path: Path) -> None:
    payload = build_expedition_payload(tmp_path)
    assert payload["film"]["chapters_source"] == "embedded"
    assert len(payload["chapters"]) == 18


def test_chapter_addresses_are_stripped(tmp_path: Path) -> None:
    text = (
        "See naviguide.fr, https://escales.naviguide.fr/voyage, "
        "and blueintelligence.online before departure."
    )
    document = {
        "body": {
            "chapters": [
                {
                    "id": "leg-1",
                    "fromName": "Ajaccio",
                    "toName": "Fort-de-France",
                    "text": text,
                }
            ]
        }
    }
    payload_text = json.dumps(document)
    (tmp_path / "film_chapters.en.json").write_text(payload_text, encoding="utf-8")
    (tmp_path / "film_chapters.fr.json").write_text(payload_text, encoding="utf-8")
    payload = build_expedition_payload(tmp_path)
    assert payload["film"]["chapters_source"] == "snapshot"
    spoken = " ".join(payload["chapters"][0]["sentences"]["en"])
    serialized = json.dumps(payload)
    for host in FORBIDDEN_HOSTS:
        assert host not in spoken
        assert host not in serialized
    assert "://" not in serialized
    assert "See" in spoken
    assert "departure" in spoken


def _assert_route(payload: dict[str, object]) -> None:
    stopovers = payload["stopovers"]
    assert isinstance(stopovers, list)
    for stop in stopovers:
        assert isinstance(stop, dict)
        assert isinstance(stop["latitude"], float)
        assert isinstance(stop["longitude"], float)
        assert -90 <= stop["latitude"] <= 90
        assert -180 <= stop["longitude"] <= 180
    ajaccio = next(stop for stop in stopovers if stop["id"] == "ajaccio")
    assert ajaccio["latitude"] == pytest.approx(41.919)
    assert ajaccio["longitude"] == pytest.approx(8.739)
    segments = payload["route"]["segments"]
    assert isinstance(segments, list)
    crossing = [
        segment
        for segment in segments
        if segment["from_id"] == "mata-utu" and segment["to_id"] == "noumea"
    ]
    assert len(crossing) == 2
    for segment in segments:
        longitudes = [point["longitude"] for point in segment["points"]]
        for left, right in itertools.pairwise(longitudes):
            assert abs(right - left) <= 180


def test_map_page_is_local_html(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SNAPSHOT_DIR", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    application = _app()
    with TestClient(application) as client:
        page = client.get("/ui")
        root = client.get("/")
    assert page.status_code == 200
    assert root.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert root.headers["content-type"].startswith("text/html")
    assert page.text == root.text
    html = page.text
    _assert_local_document(html)
    assert "<form" not in html.lower()
    assert "EventSource('/events')" in html
    assert 'fetch("/api/expedition")' in html
    assert "splitAntimeridian(" in html
    assert "Math.pow(2" in html
    for name in EVENT_NAMES:
        assert name in html
    for label in ("Idle", "Narrating", "Paused", "Interrupted"):
        assert label in html
    assert "2027-05-15" in html
    assert "38747" in html
    assert "crew of 6" in html
    assert "2026 virtual simulation" in html
    assert "not live boat telemetry" in html
    assert PAYMENT_FOOTER_EN in html
    assert PAYMENT_FOOTER_FR in html
    assert FILM_LABEL_EN in html
    assert FILM_LABEL_FR in html
    assert "Preview film" in html


def test_expedition_endpoint_serves_official_facts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SNAPSHOT_DIR", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    application = _app()
    with TestClient(application) as client:
        response = client.get("/api/expedition")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    _assert_local_document(response.text)
    body = response.json()
    assert body["facts"]["departure_date"] == "2027-05-15"
    assert body["facts"]["route_nm"] == 38747
    assert body["facts"]["crew_count"] == 6
    assert body["film"]["live_telemetry"] is False
    assert body["film"]["year"] == 2026
    assert "virtual simulation" in body["film"]["label_en"]
    assert body["chapters"]
    assert body["stopovers"]
    assert body["payment"]["accepted"] is False
    assert body["payment"]["footer_en"] == PAYMENT_FOOTER_EN


def test_snapshot_directory_supplies_local_chapters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("SNAPSHOT_DIR", str(FRESH))
    application = _app(FRESH)
    with TestClient(application) as client:
        body = client.get("/api/expedition").json()
    assert body["film"]["chapters_source"] == "snapshot"
    assert [chapter["id"] for chapter in body["chapters"]] == ["leg-0", "leg-4"]
    assert body["facts"]["departure_date"] == "2027-05-15"
    assert body["facts"]["route_nm"] == 38747
    assert body["facts"]["crew_count"] == 6
    assert len(body["stopovers"]) == 19
    _assert_local_document(json.dumps(body))


def test_events_stream_bus_frames(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SNAPSHOT_DIR", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    application = _app()
    samples = _events()
    for event in samples:
        application.state.orchestrator.bus.publish(event)
    with TestClient(application) as client:
        response = client.get("/events", params={"once": "true"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    frames = [decode_sse(part) for part in response.text.split("\n\n") if part.strip()]
    assert [frame.type for frame in frames] == [event.type for event in samples]
    assert frames[0].chapter_id == "leg-2"
    assert frames[0].lang == "en"
    assert frames[2].lang == "fr"
    for name in ("chapter_started", "chapter_paused", "chapter_resumed", "narration_interrupted"):
        assert f"event: {name}" in response.text
