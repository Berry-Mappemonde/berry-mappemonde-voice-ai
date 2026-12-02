"""WebSocket Conversation Relay session. The LLM is the in-process fake."""

from __future__ import annotations

import asyncio

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from voice_ai.app.llm import FakeLLMProvider
from voice_ai.app.signatures import compute_signature

FORM = {"CallSid": "CA123", "From": "+15550001111", "To": "+15550002222"}
SIGNATURE = compute_signature("test-auth-token", "https://voice.example.com/twiml", FORM)
from voice_ai.app.main import create_app
from voice_ai.app.relay import CallTokenStore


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


def test_prompt_streams_tokens_then_handles_interrupt_dtmf_and_error(client: TestClient):
    with client.websocket_connect(_ws_url(client)) as websocket:
        websocket.send_json({"type": "setup", "callSid": "CA123"})
        websocket.send_json(
            {"type": "prompt", "voicePrompt": "Where is the boat?", "lang": "en-US", "last": True}
        )
        first = _read_until_last(websocket)
        assert first == [
            {"type": "text", "token": "Captain ", "last": False},
            {"type": "text", "token": "speaking.", "last": False},
            {"type": "text", "token": "", "last": True},
        ]

        websocket.send_json(
            {
                "type": "interrupt",
                "utteranceUntilInterrupt": "Captain",
                "durationUntilInterruptMs": 40,
            }
        )
        websocket.send_json({"type": "dtmf", "digit": "1"})
        websocket.send_json({"type": "error", "description": "fixture error"})
        websocket.send_json({"type": "prompt", "voicePrompt": "Continue.", "last": True})
        second = _read_until_last(websocket)
        assert second[-1] == {"type": "text", "token": "", "last": True}
        assert [item["token"] for item in second if item["last"] is False] == [
            "Captain ",
            "speaking.",
        ]


def test_missing_token_is_rejected(client: TestClient):
    with (
        pytest.raises(WebSocketDisconnect) as caught,
        client.websocket_connect("/ws") as websocket,
    ):
        websocket.receive_text()
    assert caught.value.code == 1008


def test_invalid_token_is_rejected(client: TestClient):
    with (
        pytest.raises(WebSocketDisconnect) as caught,
        client.websocket_connect("/ws?token=not-issued") as websocket,
    ):
        websocket.receive_text()
    assert caught.value.code == 1008


def test_spent_token_cannot_open_a_second_socket(client: TestClient):
    url = _ws_url(client)
    with client.websocket_connect(url) as websocket:
        websocket.send_json({"type": "setup", "callSid": "CA123"})
    with (
        pytest.raises(WebSocketDisconnect) as caught,
        client.websocket_connect(url) as websocket,
    ):
        websocket.receive_text()
    assert caught.value.code == 1008


def test_expired_token_is_rejected():
    store = CallTokenStore(ttl_seconds=-1)
    token = store.issue()
    application = create_app(llm=FakeLLMProvider(), tokens=store)
    with (
        TestClient(application) as client,
        pytest.raises(WebSocketDisconnect) as caught,
        client.websocket_connect(f"/ws?token={token}") as websocket,
    ):
        websocket.receive_text()
    assert caught.value.code == 1008


class _GatedLLM:
    """Yields one token, then waits until the stream is cancelled."""

    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.calls = 0
        self.closed = 0

    async def stream(self, *, system: str, user: str, history=None, language=None):
        self.calls += 1
        if self.calls == 1:
            yield "partial "
            try:
                await self.release.wait()
            finally:
                self.closed += 1
            yield "tail"
            return
        yield "second"

    async def aclose(self) -> None:
        return None


def test_interrupt_cancels_the_in_flight_stream(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "test-auth-token")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://voice.example.com/")
    gated = _GatedLLM()
    application = create_app(llm=gated)
    with (
        TestClient(application) as client,
        client.websocket_connect(_ws_url(client)) as websocket,
    ):
        websocket.send_json({"type": "setup", "callSid": "CA123"})
        websocket.send_json({"type": "prompt", "voicePrompt": "Start.", "last": True})
        first = websocket.receive_json()
        assert first == {"type": "text", "token": "partial ", "last": False}

        websocket.send_json({"type": "interrupt", "utteranceUntilInterrupt": "partial"})
        websocket.send_json({"type": "prompt", "voicePrompt": "Again.", "last": True})
        rest = _read_until_last(websocket)

    assert gated.closed == 1
    assert [item["token"] for item in rest] == ["second", ""]
    assert rest[-1]["last"] is True
