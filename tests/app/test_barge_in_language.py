"""Per-session history, barge-in trim, and mid-call en-US / fr-FR switching."""

from __future__ import annotations

import asyncio
import json
import threading

import pytest
from starlette.testclient import TestClient

from voice_ai.app.language import canonical_language, language_intent
from voice_ai.app.llm import FakeLLMProvider
from voice_ai.app.main import create_app
from voice_ai.app.relay import RelaySession
from voice_ai.app.signatures import compute_signature

FORM = {"CallSid": "CA123", "From": "+15550001111", "To": "+15550002222"}
SIGNATURE = compute_signature("test-auth-token", "https://voice.example.com/twiml", FORM)


class _Socket:
    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []

    async def send_json(self, payload: dict[str, object]) -> None:
        self.sent.append(payload)


class _GhostLLM:
    """Parks after the first token, then yields queued tokens once cancelled."""

    def __init__(self) -> None:
        self.calls = 0
        self.cancelled = 0
        self.closed = 0
        self.late_tokens = 0
        self.parked = threading.Event()
        self.cancelled_event = threading.Event()
        self.histories: list[list[dict[str, str]]] = []
        self.languages: list[str | None] = []

    async def stream(self, *, system: str, user: str, history=None, language=None):
        del system, user
        self.calls += 1
        self.histories.append([dict(turn) for turn in (history or ())])
        self.languages.append(language)
        if self.calls > 1:
            yield "next"
            return
        yield "Hello "
        try:
            # Set before the await so a TestClient can wait until cancel will
            # land inside this generator, not on the earlier token send.
            self.parked.set()
            await asyncio.Future()
        except asyncio.CancelledError:
            self.cancelled += 1
            self.cancelled_event.set()
            # Queued after cancel. The session must not speak any of these.
            for token in ("GHOST", "GHOST-2"):
                self.late_tokens += 1
                yield token
            return
        finally:
            self.closed += 1
            self.cancelled_event.set()


def _prompt(text: str, lang: str | None = None) -> str:
    payload: dict[str, object] = {"type": "prompt", "voicePrompt": text, "last": True}
    if lang is not None:
        payload["lang"] = lang
    return json.dumps(payload)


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


def _language_messages(messages: list[dict]) -> list[dict]:
    return [message for message in messages if message.get("type") == "language"]


def _language(code: str) -> dict[str, str]:
    return {
        "type": "language",
        "ttsLanguage": code,
        "transcriptionLanguage": code,
    }


async def _finish(session: RelaySession) -> None:
    task = session._stream_task
    if task is not None:
        await asyncio.wait_for(task, timeout=2)


def test_canonical_language_and_intent():
    assert canonical_language("fr-FR") == "fr-FR"
    assert canonical_language("FR-fr") == "fr-FR"
    assert canonical_language("french") == "fr-FR"
    assert canonical_language("en_US") == "en-US"
    assert canonical_language("es-ES") is None
    assert canonical_language(None) is None
    assert language_intent("Can you speak French?") == "fr-FR"
    assert language_intent("Parlez anglais.") == "en-US"
    assert language_intent("Where is the boat?") is None
    assert language_intent("speak French and speak English") is None


@pytest.mark.asyncio
async def test_history_is_ordered_and_passed_to_the_provider():
    llm = FakeLLMProvider(tokens=["Aye."])
    session = RelaySession(llm)
    other = RelaySession(FakeLLMProvider(tokens=["No."]))
    socket = _Socket()

    await session.on_message(socket, _prompt("First"))
    await _finish(session)
    await session.on_message(socket, _prompt("Second"))
    await _finish(session)

    assert session.history == [
        {"role": "user", "content": "First"},
        {"role": "assistant", "content": "Aye."},
        {"role": "user", "content": "Second"},
        {"role": "assistant", "content": "Aye."},
    ]
    assert other.history == []
    assert llm.calls[0]["history"] == []
    assert llm.calls[0]["language"] == "en-US"
    assert llm.calls[1]["history"] == [
        {"role": "user", "content": "First"},
        {"role": "assistant", "content": "Aye."},
    ]
    assert llm.calls[1]["user"] == "Second"
    assert llm.calls[1]["language"] == "en-US"


@pytest.mark.asyncio
async def test_interrupt_cancels_the_stream_and_drops_queued_ghost_tokens():
    llm = _GhostLLM()
    session = RelaySession(llm)
    socket = _Socket()

    await session.on_message(socket, _prompt("Start."))
    for _ in range(50):
        if any(message.get("token") == "Hello " for message in socket.sent):
            break
        await asyncio.sleep(0)
    else:
        raise AssertionError(socket.sent)

    spoken = [dict(message) for message in socket.sent]
    task = session._stream_task
    assert task is not None
    await asyncio.wait_for(
        session.on_message(
            socket,
            json.dumps({"type": "interrupt", "utteranceUntilInterrupt": "Hello"}),
        ),
        timeout=2,
    )
    assert task.cancelled()
    await asyncio.sleep(0)

    assert llm.cancelled == 1
    assert llm.late_tokens >= 1
    assert llm.closed == 1
    assert socket.sent == spoken
    assert all(message.get("token") not in {"GHOST", "GHOST-2"} for message in socket.sent)
    assert session.history == [
        {"role": "user", "content": "Start."},
        {"role": "assistant", "content": "Hello"},
    ]

    await session.on_message(socket, _prompt("Again."))
    await _finish(session)
    assert llm.histories[-1] == [
        {"role": "user", "content": "Start."},
        {"role": "assistant", "content": "Hello"},
    ]
    assert "GHOST" not in json.dumps(session.history)


@pytest.mark.asyncio
async def test_completed_turn_is_trimmed_to_the_spoken_utterance():
    llm = FakeLLMProvider(tokens=["Life is a complex set of ", "circumstances."])
    session = RelaySession(llm)
    socket = _Socket()

    await session.on_message(socket, _prompt("Hi"))
    await _finish(session)
    assert session.history[-1]["content"] == "Life is a complex set of circumstances."

    await session.on_message(
        socket,
        json.dumps(
            {
                "type": "interrupt",
                "utteranceUntilInterrupt": "  Life is a complex set of  ",
            }
        ),
    )
    assert session.history == [
        {"role": "user", "content": "Hi"},
        {"role": "assistant", "content": "Life is a complex set of"},
    ]

    await session.on_message(socket, _prompt("Next"))
    await _finish(session)
    assert llm.calls[-1]["history"] == [
        {"role": "user", "content": "Hi"},
        {"role": "assistant", "content": "Life is a complex set of"},
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"type": "interrupt", "utteranceUntilInterrupt": "   "},
        {"type": "interrupt", "utteranceUntilInterrupt": ""},
        {"type": "interrupt", "utteranceUntilInterrupt": None},
        {"type": "interrupt"},
    ],
)
async def test_blank_interrupt_omits_the_assistant_turn(payload: dict):
    session = RelaySession(FakeLLMProvider(tokens=["Captain ", "speaking."]))
    socket = _Socket()
    await session.on_message(socket, _prompt("Hi"))
    await _finish(session)
    assert session.history[-1]["role"] == "assistant"

    await session.on_message(socket, json.dumps(payload))

    assert session.history == [{"role": "user", "content": "Hi"}]


@pytest.mark.asyncio
async def test_blank_interrupt_during_a_stream_omits_the_assistant_turn():
    llm = _GhostLLM()
    session = RelaySession(llm)
    socket = _Socket()
    await session.on_message(socket, _prompt("Start."))
    for _ in range(50):
        if socket.sent:
            break
        await asyncio.sleep(0)

    await asyncio.wait_for(
        session.on_message(socket, json.dumps({"type": "interrupt"})),
        timeout=2,
    )

    assert llm.cancelled == 1
    assert all(message.get("token") != "GHOST" for message in socket.sent)
    assert session.history == [{"role": "user", "content": "Start."}]


@pytest.mark.asyncio
async def test_language_helper_emits_once_each_way_and_ignores_repeats():
    session = RelaySession(FakeLLMProvider())
    socket = _Socket()

    assert await session.switch_language(socket, "en-US") is False
    assert await session.switch_language(socket, "fr-FR") is True
    assert await session.switch_language(socket, "fr-fr") is False
    assert await session.switch_language(socket, "french") is False
    assert await session.switch_language(socket, "en-US") is True
    assert await session.switch_language(socket, "english") is False
    assert await session.switch_language(socket, "es-ES") is False

    assert socket.sent == [_language("fr-FR"), _language("en-US")]
    assert session.language == "en-US"

    await session.on_message(socket, json.dumps({"type": "directive", "language": "fr-FR"}))
    await session.on_message(socket, json.dumps({"type": "directive", "language": "fr-FR"}))
    await session.on_message(socket, json.dumps({"type": "switch_language", "lang": "en-US"}))
    await session.on_message(socket, json.dumps({"type": "switch_language", "lang": "en-US"}))
    assert socket.sent == [
        _language("fr-FR"),
        _language("en-US"),
        _language("fr-FR"),
        _language("en-US"),
    ]


def test_prompt_passes_prior_turns_to_the_provider(client: TestClient, fake_llm: FakeLLMProvider):
    with client.websocket_connect(_ws_url(client)) as websocket:
        websocket.send_json({"type": "setup", "callSid": "CA123"})
        websocket.send_json({"type": "prompt", "voicePrompt": "First", "last": True})
        _read_until_last(websocket)
        websocket.send_json(
            {"type": "prompt", "voicePrompt": "Second", "lang": "en-US", "last": True}
        )
        second = _read_until_last(websocket)

    assert _language_messages(second) == []
    assert fake_llm.calls[1]["history"] == [
        {"role": "user", "content": "First"},
        {"role": "assistant", "content": "Captain speaking."},
    ]
    assert fake_llm.calls[1]["language"] == "en-US"


def test_websocket_sessions_do_not_share_history(client: TestClient, fake_llm: FakeLLMProvider):
    with client.websocket_connect(_ws_url(client)) as first:
        first.send_json({"type": "setup", "callSid": "CA123"})
        first.send_json({"type": "prompt", "voicePrompt": "First", "last": True})
        _read_until_last(first)
    with client.websocket_connect(_ws_url(client)) as second:
        second.send_json({"type": "setup", "callSid": "CA456"})
        second.send_json({"type": "prompt", "voicePrompt": "Second", "last": True})
        _read_until_last(second)

    assert fake_llm.calls[0]["history"] == []
    assert fake_llm.calls[1]["history"] == []


def test_websocket_interrupt_drops_ghost_tokens_and_trims_history(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "test-auth-token")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://voice.example.com/")
    llm = _GhostLLM()
    application = create_app(llm=llm)
    with (
        TestClient(application) as client,
        client.websocket_connect(_ws_url(client)) as websocket,
    ):
        websocket.send_json({"type": "setup", "callSid": "CA123"})
        websocket.send_json({"type": "prompt", "voicePrompt": "Start.", "last": True})
        first = websocket.receive_json()
        assert first == {"type": "text", "token": "Hello ", "last": False}
        # send_json only enqueues the frame. Wait until the provider is inside
        # its cancellable await, then until that await observes cancellation.
        assert llm.parked.wait(timeout=2.0)
        websocket.send_json({"type": "interrupt", "utteranceUntilInterrupt": "Hello"})
        assert llm.cancelled_event.wait(timeout=2.0)
        assert llm.cancelled == 1
        websocket.send_json({"type": "prompt", "voicePrompt": "Again.", "last": True})
        rest = _read_until_last(websocket)

    assert [item.get("token") for item in rest] == ["next", ""]
    assert all(item.get("token") not in {"GHOST", "GHOST-2", "TAIL"} for item in rest)
    assert llm.histories[1] == [
        {"role": "user", "content": "Start."},
        {"role": "assistant", "content": "Hello"},
    ]


def test_prompt_lang_switches_once_each_way(client: TestClient):
    with client.websocket_connect(_ws_url(client)) as websocket:
        websocket.send_json({"type": "setup", "callSid": "CA123"})
        websocket.send_json(
            {"type": "prompt", "voicePrompt": "Bonjour", "lang": "fr-FR", "last": True}
        )
        to_french = _read_until_last(websocket)
        assert _language_messages(to_french) == [_language("fr-FR")]

        websocket.send_json(
            {"type": "prompt", "voicePrompt": "Encore", "lang": "fr-FR", "last": True}
        )
        assert _language_messages(_read_until_last(websocket)) == []

        websocket.send_json(
            {"type": "prompt", "voicePrompt": "Hello", "lang": "en-US", "last": True}
        )
        to_english = _read_until_last(websocket)
        assert _language_messages(to_english) == [_language("en-US")]

        websocket.send_json(
            {"type": "prompt", "voicePrompt": "Thanks", "lang": "en-US", "last": True}
        )
        assert _language_messages(_read_until_last(websocket)) == []


def test_user_intent_switches_despite_echoed_prompt_lang(
    client: TestClient,
    fake_llm: FakeLLMProvider,
):
    with client.websocket_connect(_ws_url(client)) as websocket:
        websocket.send_json({"type": "setup", "callSid": "CA123"})
        websocket.send_json(
            {
                "type": "prompt",
                "voicePrompt": "Please speak French.",
                "lang": "en-US",
                "last": True,
            }
        )
        to_french = _read_until_last(websocket)
        assert _language_messages(to_french) == [_language("fr-FR")]
        assert fake_llm.calls[-1]["language"] == "fr-FR"

        websocket.send_json(
            {
                "type": "prompt",
                "voicePrompt": "Parlez anglais.",
                "lang": "fr-FR",
                "last": True,
            }
        )
        to_english = _read_until_last(websocket)
        assert _language_messages(to_english) == [_language("en-US")]
        assert fake_llm.calls[-1]["language"] == "en-US"

        websocket.send_json(
            {
                "type": "prompt",
                "voicePrompt": "Please speak English.",
                "lang": "en-US",
                "last": True,
            }
        )
        assert _language_messages(_read_until_last(websocket)) == []


def test_unsupported_prompt_lang_does_not_emit(client: TestClient, fake_llm: FakeLLMProvider):
    with client.websocket_connect(_ws_url(client)) as websocket:
        websocket.send_json({"type": "setup", "callSid": "CA123"})
        websocket.send_json(
            {"type": "prompt", "voicePrompt": "Hola", "lang": "es-ES", "last": True}
        )
        messages = _read_until_last(websocket)

    assert _language_messages(messages) == []
    assert fake_llm.calls[-1]["language"] == "en-US"
