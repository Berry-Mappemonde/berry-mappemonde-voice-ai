"""Opt-in /demo on the phone app keeps the live Captain."""

from __future__ import annotations

import json

import pytest
from starlette.testclient import TestClient

from tests.orchestrator.conftest import AUTH_TOKEN, CALLER_ID, PUBLIC_BASE_URL
from voice_ai.app.llm import FakeLLMProvider
from voice_ai.app.signatures import compute_signature
from voice_ai.demo_ui import create_demo_app
from voice_ai.demo_ui.app import _DEMO_SALT
from voice_ai.orchestrator.app import create_captain_app

LIVE_SALT = "live-captain-salt"
EMAIL = "ada@example.com"
PHONE = "+15555550123"
PII_UTTERANCE = f"Please email {EMAIL} or phone {PHONE} about the breeze."
FORM = {"CallSid": "CA999", "From": CALLER_ID, "To": "+15550002222"}
SIGNATURE = compute_signature(AUTH_TOKEN, "https://voice.example.com/twiml", FORM)


class RecordingLLM:
    """Stand-in for the configured phone model. It records the user text."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def stream(
        self,
        *,
        system: str,
        user: str,
        history: object = None,
        language: str | None = None,
    ):
        del system, history, language
        self.calls.append(user)
        yield "The logbook is quiet."

    async def aclose(self) -> None:
        return None


def _prepare(monkeypatch: pytest.MonkeyPatch, env_value: str | None) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("SNAPSHOT_DIR", raising=False)
    monkeypatch.setenv("VOICE_AI_CALLER_SALT", LIVE_SALT)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "20")
    if env_value is None:
        monkeypatch.delenv("VOICE_AI_ENABLE_DEMO_UI", raising=False)
    else:
        monkeypatch.setenv("VOICE_AI_ENABLE_DEMO_UI", env_value)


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


def _assert_live_captain(application, recorder: RecordingLLM) -> None:
    live = application.state.orchestrator
    demo = application.state.demo_orchestrator
    assert live._llm is recorder
    assert live._caller_salt == LIVE_SALT
    assert not isinstance(live._llm, FakeLLMProvider)
    assert demo is not None
    assert demo is not live
    assert isinstance(demo._llm, FakeLLMProvider)
    assert demo._llm is not recorder
    assert demo._caller_salt == _DEMO_SALT
    assert demo._caller_salt != LIVE_SALT


def test_explicit_flag_serves_demo_and_keeps_the_phone_captain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _prepare(monkeypatch, None)
    recorder = RecordingLLM()
    application = create_captain_app(llm=recorder, enable_demo_ui=True)
    with TestClient(application) as client:
        _assert_live_captain(application, recorder)
        assert client.get("/").status_code == 404
        assert client.get("/ui").status_code == 404
        _assert_live_captain(application, recorder)

        page = client.get("/demo")
        assert page.status_code == 200
        assert "Captain speaking" in page.text
        story = client.post("/demo/turn", json={"text": "Tell me about the sea breeze."})
        assert story.status_code == 200
        assert story.json()["llm_invoked"] is True
        assert recorder.calls == []
        assert application.state.demo_orchestrator.llm_calls == 1

        with client.websocket_connect(_ws_url(client)) as websocket:
            websocket.send_json({"type": "setup", "callSid": "CA999", "from": CALLER_ID})
            websocket.send_json(
                {
                    "type": "prompt",
                    "voicePrompt": PII_UTTERANCE,
                    "lang": "en-US",
                    "last": True,
                }
            )
            spoken = _read_until_last(websocket)
            assert spoken
            assert application.state.demo_orchestrator.llm_calls == 1
            assert recorder.calls
            assert EMAIL not in recorder.calls[-1]
            assert PHONE not in recorder.calls[-1]
            assert "[redacted]" in recorder.calls[-1]
            call = application.state.calls[-1]
            assert call._llm is recorder
            assert call._caller_salt == LIVE_SALT
            stored = json.dumps(call.history)
            assert EMAIL not in stored
            assert PHONE not in stored
            assert "[redacted]" in stored
        _assert_live_captain(application, recorder)


def test_env_flag_serves_demo_and_keeps_the_phone_captain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _prepare(monkeypatch, "true")
    recorder = RecordingLLM()
    application = create_captain_app(llm=recorder)
    with TestClient(application) as client:
        _assert_live_captain(application, recorder)
        assert client.get("/").status_code == 404
        assert client.get("/ui").status_code == 404
        assert client.get("/demo").status_code == 200
        with client.websocket_connect(_ws_url(client)) as websocket:
            websocket.send_json({"type": "setup", "callSid": "CA999", "from": CALLER_ID})
            websocket.send_json(
                {
                    "type": "prompt",
                    "voicePrompt": "How deep is the uncharted trench?",
                    "lang": "en-US",
                    "last": True,
                }
            )
            _read_until_last(websocket)
            assert recorder.calls == ["How deep is the uncharted trench?"]
            assert application.state.calls[-1]._llm is recorder
            assert application.state.calls[-1]._caller_salt == LIVE_SALT
        assert recorder.calls == ["How deep is the uncharted trench?"]
        assert application.state.demo_orchestrator.llm_calls == 0


@pytest.mark.parametrize("env_value", ["1", "yes", "TRUE", " Yes "])
def test_truthy_env_values_mount_demo(monkeypatch: pytest.MonkeyPatch, env_value: str) -> None:
    _prepare(monkeypatch, env_value)
    recorder = RecordingLLM()
    application = create_captain_app(llm=recorder)
    with TestClient(application) as client:
        assert client.get("/demo").status_code == 200
        _assert_live_captain(application, recorder)
        assert client.get("/").status_code == 404
        assert client.get("/ui").status_code == 404


@pytest.mark.parametrize("env_value", [None, "false", "0", "no", ""])
def test_demo_is_absent_unless_enabled(
    monkeypatch: pytest.MonkeyPatch,
    env_value: str | None,
) -> None:
    _prepare(monkeypatch, env_value)
    recorder = RecordingLLM()
    application = create_captain_app(llm=recorder)
    with TestClient(application) as client:
        assert client.get("/demo").status_code == 404
        assert client.get("/demo/scenarios").status_code == 404
        assert application.state.demo_orchestrator is None
        assert application.state.orchestrator._llm is recorder
        assert application.state.orchestrator._caller_salt == LIVE_SALT
        assert not isinstance(application.state.orchestrator._llm, FakeLLMProvider)


def test_explicit_false_overrides_a_truthy_env(monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare(monkeypatch, "true")
    recorder = RecordingLLM()
    application = create_captain_app(llm=recorder, enable_demo_ui=False)
    with TestClient(application) as client:
        assert client.get("/demo").status_code == 404
        assert application.state.demo_orchestrator is None
        assert application.state.orchestrator._caller_salt == LIVE_SALT
        assert application.state.orchestrator._llm is recorder


def test_explicit_true_overrides_a_false_env(monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare(monkeypatch, "false")
    recorder = RecordingLLM()
    application = create_captain_app(llm=recorder, enable_demo_ui=True)
    with TestClient(application) as client:
        assert client.get("/demo").status_code == 200
        _assert_live_captain(application, recorder)


def test_create_demo_app_does_not_swap_in_a_second_captain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _prepare(monkeypatch, "true")
    monkeypatch.delenv("VOICE_AI_CALLER_SALT", raising=False)
    application = create_demo_app()
    assert application.state.demo_orchestrator is None
    assert isinstance(application.state.orchestrator._llm, FakeLLMProvider)
    assert application.state.orchestrator._caller_salt == _DEMO_SALT
    with TestClient(application) as client:
        assert client.get("/demo").status_code == 200
        health = client.get("/healthz")
        assert health.status_code == 200
