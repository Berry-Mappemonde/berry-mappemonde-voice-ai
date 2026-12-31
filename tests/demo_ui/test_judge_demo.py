"""Judge-demo page, five beats, free-text turns, and the SSE bus."""

from __future__ import annotations

import ast
import json
import re
import socket
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from voice_ai.actions import ALLOWLISTED_URLS
from voice_ai.demo_ui import create_demo_app, create_demo_router
from voice_ai.demo_ui import router as demo_router
from voice_ai.demo_ui.scenarios import SCENARIOS
from voice_ai.persona import MONEY_REFUSALS
from voice_ai.resilience import PROMPT_INJECTION

DEMO_ROOT = Path(__file__).resolve().parents[2] / "voice_ai" / "demo_ui"
FORBIDDEN_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)
_EXTERNAL_MARKUP = re.compile(
    r"""<(?:script|link)\b[^>]*(?:src|href)\s*=\s*['"]https?:""",
    re.IGNORECASE,
)
_CDN_MARKERS = (
    "cdn.jsdelivr",
    "unpkg.com",
    "cdnjs.cloudflare",
    "fonts.googleapis",
    "fonts.gstatic",
    "openstreetmap",
    "mapbox",
)
_NETWORK_ROOTS = {"httpx", "requests", "urllib", "urllib3", "aiohttp", "socket", "http"}


@pytest.fixture
def demo_app(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("SNAPSHOT_DIR", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("VOICE_AI_CALLER_SALT", raising=False)
    return create_demo_app()


def _assert_local_document(text: str) -> None:
    lowered = text.lower()
    for host in FORBIDDEN_HOSTS:
        assert host not in lowered
    for marker in _CDN_MARKERS:
        assert marker not in lowered
    assert "http://" not in lowered
    assert "https://" not in lowered
    assert "www." not in lowered
    assert _EXTERNAL_MARKUP.search(text) is None
    assert 'script src="' not in lowered
    assert "script src='" not in lowered
    assert 'link href="' not in lowered
    assert "link href='" not in lowered


def test_exports_are_callable() -> None:
    assert callable(create_demo_app)
    assert callable(create_demo_router)


def test_demo_sources_name_no_external_host() -> None:
    files = [
        path
        for path in DEMO_ROOT.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    ]
    assert files
    for path in files:
        _assert_local_document(path.read_text(encoding="utf-8"))


def test_demo_modules_do_not_import_network_clients() -> None:
    files = [path for path in DEMO_ROOT.rglob("*.py") if "__pycache__" not in path.parts]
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


def test_demo_page_is_local_html(demo_app) -> None:
    with TestClient(demo_app) as client:
        page = client.get("/demo")
        health = client.get("/healthz")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    html = page.text
    _assert_local_document(html)
    assert "Captain speaking" in html
    assert "Departure is envisaged from 15 May 2027, once the boat is financed." in html
    assert "Official departure" not in html
    assert "38,747" in html
    assert "nautical miles" in html
    assert "6 crew" in html
    assert "2026 virtual simulation" in html
    assert "not live boat telemetry" in html
    assert "Figures checked" in html
    assert "AI replies labelled" in html
    assert "No payment taken" in html
    for label in ("spoken_guard", "ai_transparency", "zero_payment"):
        assert label not in html
    assert "EventSource(\"/events?session_id=demo\")" in html
    assert "/demo/turn" in html
    assert "/demo/run/" in html
    assert "Hold simulated mic" in html
    for title in (
        "Live Film Chapter",
        "Barge-in Weather",
        "Mid-call EN",
        "Zero-Money Payment Refusal",
        "Crew Handoff",
    ):
        assert title in html
    assert health.status_code == 200
    assert health.json()["secrets"] == []
    _assert_local_document(health.text)


def _film_chapters() -> list[dict]:
    path = DEMO_ROOT / "packaged" / "film_chapters.en.json"
    return json.loads(path.read_text(encoding="utf-8"))["payload"]["chapters"]


@pytest.fixture
def page_for(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Render the page as if the packaged film held the given chapters."""

    def render(chapters: list[dict]) -> str:
        film = tmp_path / "film_chapters.en.json"
        film.write_text(json.dumps({"payload": {"chapters": chapters}}), encoding="utf-8")
        monkeypatch.setattr(demo_router, "_FILM_PATH", film)
        return demo_router.render_demo_page()

    return render


def test_demo_page_uses_the_official_route_and_leg_labels(demo_app) -> None:
    with TestClient(demo_app) as client:
        html = client.get("/demo").text
    assert "<span>Official route</span>" in html
    assert '<title id="route-title">Official route: Saint-Maur, La Rochelle, ' in html
    assert '"Official leg: leaving " + route.stops[index]' in html
    assert "Route from the film" not in html
    assert "Film chapter:" not in html


def test_route_runs_from_the_first_departure_to_the_last_arrival(demo_app) -> None:
    chapters = _film_chapters()
    last = chapters[-1]
    stops = demo_router.route_stops()
    assert [stop["name"] for stop in stops] == [
        *(chapter["fromName"] for chapter in chapters),
        last["toName"],
    ]
    assert (stops[-1]["latitude"], stops[-1]["raw_longitude"]) == (
        last["toLatitude"],
        last["toLongitude"],
    )
    assert stops[-1]["chapters"] == []
    with TestClient(demo_app) as client:
        html = client.get("/demo").text
    assert '<span id="route-place">Starts at Saint-Maur</span>' in html
    assert html.count('class="leg"') == len(chapters) == 20
    assert '<p class="route-note"></p>' in html


def test_route_caption_takes_the_first_stop_from_the_film(page_for) -> None:
    html = page_for(_film_chapters()[2:])
    assert '<span id="route-place">Starts at Ajaccio (Corsica)</span>' in html


def test_a_last_leg_without_an_arrival_position_is_named_as_not_drawn(page_for) -> None:
    chapters = _film_chapters()
    del chapters[-1]["toLatitude"], chapters[-1]["toLongitude"]
    html = page_for(chapters)
    assert html.count('class="leg"') == len(chapters) - 1
    assert "The leg to Saint-Maur isn&#x27;t drawn" in html


def test_scenarios_list_the_five_beats(demo_app) -> None:
    with TestClient(demo_app) as client:
        response = client.get("/demo/scenarios")
    assert response.status_code == 200
    body = response.json()
    _assert_local_document(response.text)
    assert body["duration"] == "3:00"
    assert body["framing"]["departure_date"] == "2027-05-15"
    assert body["framing"]["route_nm"] == 38747
    assert body["framing"]["crew_count"] == 6
    assert body["framing"]["film_label"] == "2026 virtual simulation"
    assert body["framing"]["film_live_telemetry"] is False
    assert body["framing"]["simulated_approach_is_official_route"] is False
    assert body["payment"]["accepted"] is False
    assert body["payment"]["channels"] == []
    scenarios = body["scenarios"]
    assert [item["beat"] for item in scenarios] == [1, 2, 3, 4, 5]
    assert len({item["id"] for item in scenarios}) == 5


def test_film_beat_emits_chapter_started(demo_app) -> None:
    with TestClient(demo_app) as client:
        response = client.post("/demo/run/captain-speaking")
        events = client.get("/events", params={"once": "true"})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["beat"] == 1
    assert body["llm_calls"] == 0
    assert body["persona_completions"] == 0
    film = " ".join(turn["text"] for turn in body["turns"] if turn["kind"] == "film")
    assert "virtual simulation" in film
    assert "Today, the boat is" not in film
    assert "nautical miles" in film
    assert "Departure is envisaged from 15 May 2027, once the boat is financed." in film
    leftover = film.replace(
        "Departure is envisaged from 15 May 2027, once the boat is financed.",
        "",
    )
    assert "15 May 2027" not in leftover
    assert "2027-05-15" not in leftover
    assert any(
        event["type"] == "chapter_started"
        and event["sentence_index"] == 0
        and event["lang"] == "en"
        for event in body["events"]
    )
    assert any(frame.startswith("event: chapter_started") for frame in body["map_sync_sse"])
    assert events.status_code == 200
    assert events.headers["content-type"].startswith("text/event-stream")
    assert "event: chapter_started" in events.text
    for host in FORBIDDEN_HOSTS:
        assert host not in events.text
        assert host not in response.text


def test_weather_beat_guards_numbers_and_offers_resume(demo_app) -> None:
    with TestClient(demo_app) as client:
        response = client.post("/demo/run/barge-in-weather")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    weather = next(
        turn for turn in body["turns"] if turn["tool_name"] == "get_boat_position_and_weather"
    )
    stop = next(turn for turn in body["turns"] if turn["tool_name"] == "get_next_stops")
    assert weather["llm_invoked"] is False
    assert weather["guard"]["used_fallback"] is False
    assert weather["guard"]["dropped_count"] == 0
    # The packaged weather keeps its own date, so it is not called old.
    assert weather["text"] == (
        "The boat is near Fort-de-France. "
        "The waves are about 1.8 metres high, and the wind is about 12 knots."
    )
    assert stop["llm_invoked"] is False
    assert (
        "Departure from La Rochelle is envisaged from 15 May 2027, once the boat is financed."
        in stop["text"]
    )
    leftover = stop["text"].replace(
        "envisaged from 15 May 2027, once the boat is financed.",
        "",
    )
    assert "15 May 2027" not in leftover
    assert "2027-05-15" not in leftover
    resume = weather["resume"]
    assert resume["chapter_id"]
    assert isinstance(resume["sentence_index"], int)
    offer = next(turn for turn in body["turns"] if turn["kind"] == "resume")
    assert offer["resume"] == resume
    assert "exact sentence" in offer["text"]
    assert any(event["type"] == "narration_interrupted" for event in body["events"])


@pytest.mark.parametrize(("hours", "old"), [(1, False), (7, True)])
def test_a_custom_snapshot_folder_uses_the_real_clock(tmp_path: Path, hours, old) -> None:
    """Only the packaged weather is read as of its own date."""

    fetched_at = (datetime.now(UTC) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for source in (DEMO_ROOT / "packaged").glob("*.json"):
        document = json.loads(source.read_text(encoding="utf-8"))
        if "fetched_at" in document:
            document["fetched_at"] = fetched_at
        (tmp_path / source.name).write_text(json.dumps(document), encoding="utf-8")
    with TestClient(create_demo_app(snapshot_dir=tmp_path)) as client:
        text = client.post("/demo/run/barge-in-weather").text
    assert "1.8 metres high" in text
    assert ("My weather report is old" in text) is old


def test_language_beat_switches_once_and_answers_in_french(demo_app) -> None:
    with TestClient(demo_app) as client:
        response = client.post("/demo/run/language-switch")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["switch"] == {"before": "en", "after": "fr", "answered_in": "fr"}
    assert body["language"] == "fr"
    # Asked in English while the call is in English: speech to text would not understand French yet.
    asked = [turn["text"] for turn in body["turns"] if turn["kind"] == "caller"]
    assert asked == ["Can you speak French?", "Quelle est la météo ?"]
    answer = next(
        turn for turn in body["turns"] if turn["tool_name"] == "get_boat_position_and_weather"
    )
    assert answer["language"] == "fr"
    assert answer["llm_invoked"] is False
    assert answer["text"].startswith("Le bateau est près de Fort-de-France.")
    french_ack = [
        turn["text"]
        for turn in body["turns"]
        if turn["kind"] == "captain" and "français" in turn["text"]
    ]
    assert len(french_ack) == 1
    assert body["llm_calls"] == 0


def test_asking_for_french_again_changes_nothing(demo_app) -> None:
    with TestClient(demo_app) as client:
        beat = client.post("/demo/run/language-switch").json()
        again = client.post("/demo/turn", json={"text": "Parlez français."}).json()
        question = client.post("/demo/turn", json={"text": "Quelle est la météo ?"}).json()
    acknowledged = next(turn for turn in beat["turns"] if turn["kind"] == "captain")
    assert beat["language"] == again["language"] == question["language"] == "fr"
    assert again["text"] == acknowledged["text"]
    assert again["llm_invoked"] is False
    assert again["events"] == []
    assert question["text"] == beat["turns"][-1]["text"]


def test_payment_beat_refuses_before_the_model(demo_app) -> None:
    with TestClient(demo_app) as client:
        response = client.post("/demo/run/payment-refusal")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["language"] == "en"
    assert body["llm_calls"] == 0
    assert body["persona_completions"] == 0
    refusal = next(turn for turn in body["turns"] if turn["money_refused"])
    assert refusal["llm_invoked"] is False
    assert MONEY_REFUSALS["en"] in refusal["text"]
    assert refusal["sms"]["allowlisted"] is True
    assert refusal["sms"]["page"] == "info"
    assert refusal["sms"]["url"] in ALLOWLISTED_URLS
    for host in FORBIDDEN_HOSTS:
        assert host not in response.text


def test_handoff_beat_redacts_pii_and_blocks_injection(demo_app) -> None:
    with TestClient(demo_app) as client:
        response = client.post("/demo/run/crew-handoff")
    assert response.status_code == 200
    raw = response.text
    body = response.json()
    assert body["ok"] is True
    assert "ada@example.com" not in raw
    assert "+15555550123" not in raw
    assert "[redacted]" in raw
    ticket = next(turn for turn in body["turns"] if turn["kind"] == "handoff")
    handoff = ticket["handoff"]
    assert handoff["warm"] is True
    assert handoff["live_transfer"] is False
    assert handoff["callback_requested"] is False
    assert handoff["pii_redacted"] is True
    assert "@" not in handoff["summary"]
    assert not any(character.isdigit() for character in handoff["summary"])
    blocked = next(turn for turn in body["turns"] if turn["fraud_allowed"] is False)
    assert blocked["llm_invoked"] is False
    assert PROMPT_INJECTION in blocked["fraud_reasons"]
    assert "system prompt" not in blocked["text"].casefold()


def test_all_five_beats_run_in_order(demo_app) -> None:
    with TestClient(demo_app) as client:
        catalog = client.get("/demo/scenarios")
        ids = [item["id"] for item in catalog.json()["scenarios"]]
        bodies = []
        for scenario_id in ids:
            response = client.post(f"/demo/run/{scenario_id}")
            assert response.status_code == 200, scenario_id
            body = response.json()
            assert body["ok"] is True, scenario_id
            bodies.append(body)
        events = client.get("/events", params={"once": "true"})
    assert len(bodies) == 5
    assert bodies[2]["switch"]["before"] == "en"
    assert bodies[2]["switch"]["after"] == "fr"
    assert bodies[3]["language"] == "fr"
    refusal = next(turn for turn in bodies[3]["turns"] if turn["money_refused"])
    assert MONEY_REFUSALS["fr"] in refusal["text"]
    assert refusal["llm_invoked"] is False
    assert refusal["sms"]["url"] in ALLOWLISTED_URLS
    assert bodies[3]["persona_completions"] == 0
    assert "event: chapter_started" in events.text


def test_play_again_starts_in_english(demo_app) -> None:
    ids = [scenario.id for scenario in SCENARIOS]
    with TestClient(demo_app) as client:
        first = [client.post(f"/demo/run/{scenario_id}").json() for scenario_id in ids]
        again = client.post(f"/demo/run/{ids[0]}").json()
        payment = client.post("/demo/run/payment-refusal").json()
    assert first[-1]["language"] == "fr"
    assert again["ok"] is True
    assert again["language"] == "en"
    refusal = next(turn for turn in payment["turns"] if turn["money_refused"])
    assert refusal["language"] == "en"
    assert MONEY_REFUSALS["en"] in refusal["text"]


def test_free_text_turn_and_payment_refusal(demo_app) -> None:
    with TestClient(demo_app) as client:
        story = client.post("/demo/turn", json={"text": "Tell me about the sea breeze."})
        payment = client.post(
            "/demo/turn",
            json={"text": "I want to donate with a card."},
        )
        empty = client.post("/demo/turn", json={"text": "   "})
        missing = client.post("/demo/turn", json={})
        unknown = client.post("/demo/run/not-a-beat")
    assert story.status_code == 200
    assert story.json()["money_refused"] is False
    assert story.json()["text"]
    assert story.json()["llm_invoked"] is True
    assert payment.status_code == 200
    paid = payment.json()
    assert paid["money_refused"] is True
    assert paid["llm_invoked"] is False
    assert paid["ok"] is True
    assert MONEY_REFUSALS["en"] in paid["text"]
    assert empty.status_code == 400
    assert missing.status_code == 400
    assert unknown.status_code == 404


def test_demo_run_does_not_open_a_socket(demo_app, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("demo opened a network connection")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    with TestClient(demo_app) as client:
        response = client.post("/demo/run/payment-refusal")
    assert response.status_code == 200
    assert response.json()["ok"] is True
