"""Conversation Relay and the map-sync WebSocket use the Captain."""

from __future__ import annotations

import asyncio
import json

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.orchestrator.conftest import AUTH_TOKEN, CALLER_ID, PUBLIC_BASE_URL
from voice_ai.actions import ALLOWLISTED_URLS
from voice_ai.app.signatures import compute_signature
from voice_ai.orchestrator import create_captain_app
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.persona import MONEY_REFUSALS

FORM = {"CallSid": "CA999", "From": CALLER_ID, "To": "+15550002222"}
SIGNATURE = compute_signature(AUTH_TOKEN, "https://voice.example.com/twiml", FORM)


def _ws_url(client: TestClient) -> str:
    response = client.post("/twiml", data=FORM, headers={"X-Twilio-Signature": SIGNATURE})
    assert response.status_code == 200
    root_url = response.text.split('url="', 1)[1].split('"', 1)[0]
    return root_url.removeprefix("wss://voice.example.com")


def _read_until_last(websocket) -> list[dict]:
    messages: list[dict] = []
    while True:
        message = websocket.receive_json()
        messages.append(message)
        if message.get("last") is True:
            return messages


def _spoken(messages: list[dict]) -> str:
    return "".join(item.get("token", "") for item in messages if item.get("type") == "text")


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, orchestrator: CaptainOrchestrator):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    application = create_captain_app(orchestrator=orchestrator)
    with TestClient(application) as test_client:
        yield test_client


def test_websocket_answers_with_a_tool_then_refuses_payment(
    client: TestClient,
    orchestrator: CaptainOrchestrator,
    fake_llm,
) -> None:
    with client.websocket_connect(_ws_url(client)) as websocket:
        websocket.send_json({"type": "setup", "callSid": "CA999", "from": CALLER_ID})
        websocket.send_json(
            {"type": "prompt", "voicePrompt": "Where is the boat?", "lang": "en-US", "last": True}
        )
        weather = _read_until_last(websocket)
        assert "14.6" in _spoken(weather)
        assert fake_llm.calls == []

        websocket.send_json({"type": "dtmf", "digit": "1"})
        websocket.send_json(
            {
                "type": "prompt",
                "voicePrompt": "Please take my payment by card.",
                "lang": "en-US",
                "last": True,
            }
        )
        payment = _read_until_last(websocket)
        assert MONEY_REFUSALS["en"] in _spoken(payment)
        assert fake_llm.calls == []
        assert orchestrator.persona_completions == 0
        assert orchestrator.sms.sent
        assert orchestrator.sms.sent[-1].url in ALLOWLISTED_URLS

        websocket.send_json(
            {
                "type": "prompt",
                "voicePrompt": "Parlez français.",
                "lang": "en-US",
                "last": True,
            }
        )
        switched = _read_until_last(websocket)
        assert {
            "type": "language",
            "ttsLanguage": "fr-FR",
            "transcriptionLanguage": "fr-FR",
        } in switched
        assert "français" in _spoken(switched)
        assert fake_llm.calls == []
        assert orchestrator.language == "fr"


def test_missing_websocket_token_is_rejected(client: TestClient) -> None:
    with (
        pytest.raises(WebSocketDisconnect) as caught,
        client.websocket_connect("/ws") as websocket,
    ):
        websocket.receive_text()
    assert caught.value.code == 1008


def test_events_websocket_replays_map_sync(
    monkeypatch: pytest.MonkeyPatch,
    orchestrator: CaptainOrchestrator,
) -> None:
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    asyncio.run(orchestrator.narrate(max_sentences=1))
    application = create_captain_app(orchestrator=orchestrator)
    with (
        TestClient(application) as client,
        client.websocket_connect("/events") as websocket,
    ):
        frame = json.loads(websocket.receive_text())
        assert frame["type"] == "chapter_started"
        assert frame["chapter_id"] == "leg-0"
        assert frame["lang"] == "en"
