"""Conversation Relay and the map-sync WebSocket use the Captain."""

from __future__ import annotations

import asyncio
import json
import logging

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.orchestrator.conftest import AUTH_TOKEN, CALLER_ID, CALLER_SALT, FRESH, PUBLIC_BASE_URL
from voice_ai.actions import ALLOWLISTED_URLS
from voice_ai.app.llm import CAPTAIN_SYSTEM_PROMPT, FakeLLMProvider
from voice_ai.app.signatures import compute_signature
from voice_ai.naviguide_ext import guard_spoken_reply
from voice_ai.orchestrator import create_captain_app
from voice_ai.orchestrator.captain import MONEY_HISTORY_PLACEHOLDER, CaptainOrchestrator
from voice_ai.orchestrator.relay import CaptainRelaySession
from voice_ai.orchestrator.speech import SpeechBuffer
from voice_ai.persona import MONEY_REFUSALS, system_prompt
from voice_ai.resilience import JsonMemoryStore
from voice_ai.speech_qa import SpeechQualityLinter

FORM = {"CallSid": "CA999", "From": CALLER_ID, "To": "+15550002222"}
SIGNATURE = compute_signature(AUTH_TOKEN, "https://voice.example.com/twiml", FORM)
_SPOKEN_POSITION = "near Fort-de-France"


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


def _read_until_contains(websocket, needle: str, limit: int = 16) -> list[dict]:
    messages: list[dict] = []
    for _ in range(limit):
        message = websocket.receive_json()
        messages.append(message)
        if needle in _spoken(messages) and message.get("last") is True:
            return messages
    raise AssertionError(f"{needle!r} not found in {_spoken(messages)!r}")


def _last_utterance(messages: list[dict]) -> list[dict]:
    current: list[dict] = []
    chunks: list[list[dict]] = []
    for message in messages:
        current.append(message)
        if message.get("last") is True:
            chunks.append(current)
            current = []
    return chunks[-1] if chunks else messages


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, orchestrator: CaptainOrchestrator):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "20")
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
        weather = _read_until_contains(websocket, _SPOKEN_POSITION)
        assert SpeechQualityLinter().lint(_spoken(_last_utterance(weather)), "en").ok
        assert all("interruptible" not in item for item in weather if item.get("type") == "text")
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
        payment = _read_until_contains(websocket, MONEY_REFUSALS["en"][:24])
        refusal = _last_utterance(payment)
        assert MONEY_REFUSALS["en"] in _spoken(refusal)
        assert all(
            item.get("interruptible") is False for item in refusal if item.get("type") == "text"
        )
        assert fake_llm.calls == []
        call = client.app.state._calls_by_session["CA999"]
        assert call.persona_completions == 0
        assert orchestrator.persona_completions == 0
        assert orchestrator.sms.sent
        assert orchestrator.sms.sent[-1].url in ALLOWLISTED_URLS
        assert orchestrator.sms.sent[-1].url.startswith("https://www.berrymappemonde.org/")

        websocket.send_json(
            {
                "type": "prompt",
                "voicePrompt": "Parlez français.",
                "lang": "en-US",
                "last": True,
            }
        )
        switched = _read_until_contains(websocket, "français")
        assert {
            "type": "language",
            "ttsLanguage": "fr-FR",
            "transcriptionLanguage": "fr-FR",
        } in switched
        assert "français" in _spoken(switched)
        assert fake_llm.calls == []
        assert call.language == "fr"
        assert orchestrator.language == "en"
        assert orchestrator.history == []


@pytest.mark.parametrize(
    ("lang", "phrase", "target", "acknowledged"),
    [
        ("en", "Can you speak French?", "fr-FR", "français"),
        ("fr", "Pouvez-vous parler anglais ?", "en-US", "English"),
    ],
)
def test_the_call_page_suggestions_switch_the_language(
    client: TestClient, lang: str, phrase: str, target: str, acknowledged: str
) -> None:
    """The two phrases /call suggests, each said in a call in its own language."""

    with client.websocket_connect(_ws_url(client)) as websocket:
        websocket.send_json(
            {
                "type": "setup",
                "callSid": "CA999",
                "from": "client:browser",
                "customParameters": {"lang": lang, "mode": "chat"},
            }
        )
        spoken_in = {"en": "en-US", "fr": "fr-FR"}[lang]
        websocket.send_json(
            {"type": "prompt", "voicePrompt": phrase, "lang": spoken_in, "last": True}
        )
        reply = _read_until_last(websocket)
    assert [item for item in reply if item["type"] == "language"] == [
        {"type": "language", "ttsLanguage": target, "transcriptionLanguage": target}
    ]
    assert acknowledged in _spoken(reply)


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


def test_events_socket_treats_starlette_disconnect_as_closed() -> None:
    """Starlette 1.10 raises WebSocketDisconnected when a send hits a closed socket."""

    from starlette.websockets import WebSocketDisconnected

    from voice_ai.orchestrator.app import _socket_closed

    async def dropped() -> None:
        raise WebSocketDisconnected()

    async def other() -> None:
        raise RuntimeError("boom")

    async def closed(coro) -> bool:
        task = asyncio.create_task(coro())
        try:
            await task
        except (WebSocketDisconnected, RuntimeError):
            pass
        return _socket_closed(task)

    assert asyncio.run(closed(dropped)) is True
    with pytest.raises(RuntimeError, match="boom"):
        asyncio.run(closed(other))


def test_two_sockets_do_not_share_language_or_history(
    client: TestClient,
    orchestrator: CaptainOrchestrator,
) -> None:
    url_a = _ws_url(client)
    url_b = _ws_url(client)
    with (
        client.websocket_connect(url_a) as socket_a,
        client.websocket_connect(url_b) as socket_b,
    ):
        socket_a.send_json({"type": "setup", "callSid": "CA-A", "from": "+15551110001"})
        socket_a.send_json(
            {
                "type": "prompt",
                "voicePrompt": "Parlez français.",
                "lang": "en-US",
                "last": True,
            }
        )
        _read_until_contains(socket_a, "français")
        socket_b.send_json({"type": "setup", "callSid": "CA-B", "from": "+15551110002"})
        socket_b.send_json(
            {
                "type": "prompt",
                "voicePrompt": "Where is the boat?",
                "lang": "en-US",
                "last": True,
            }
        )
        weather = _read_until_contains(socket_b, _SPOKEN_POSITION)
        assert _SPOKEN_POSITION in _spoken(weather)
        assert "français" not in _spoken(weather)
        calls_dict = client.app.state._calls_by_session
        assert len(calls_dict) == 2
        call_a = calls_dict["CA-A"]
        call_b = calls_dict["CA-B"]
        assert call_a is not call_b
        assert call_a is not orchestrator
        assert call_b is not orchestrator
        assert call_a.narration is not call_b.narration
        assert call_a.language == "fr"
        assert call_b.language == "en"
        assert any(turn["content"] == "Parlez français." for turn in call_a.history)
        assert all("Parlez" not in turn["content"] for turn in call_b.history)
        assert all("français" not in turn["content"] for turn in call_b.history)
        assert orchestrator.history == []
        assert orchestrator.language == "en"


def test_create_captain_app_healthz_is_degraded_without_a_directory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("SNAPSHOT_DIR", raising=False)
    monkeypatch.delenv("VOICE_AI_CALLER_SALT", raising=False)
    application = create_captain_app()
    with TestClient(application) as client:
        response = client.get("/healthz")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["secrets"] == []


def test_served_socket_uses_the_persona_system_prompt(
    client: TestClient,
    fake_llm: FakeLLMProvider,
) -> None:
    with client.websocket_connect(_ws_url(client)) as websocket:
        websocket.send_json({"type": "setup", "callSid": "CA-prompt", "from": CALLER_ID})
        websocket.send_json(
            {
                "type": "prompt",
                "voicePrompt": "How deep is the uncharted trench?",
                "lang": "en-US",
                "last": True,
            }
        )
        spoken = _read_until_contains(websocket, "logbook")
    assert fake_llm.calls
    assert fake_llm.calls[-1]["system"] == system_prompt("en")
    assert fake_llm.calls[-1]["system"] != CAPTAIN_SYSTEM_PROMPT
    assert "99" not in _spoken(spoken)


def test_missing_salt_does_not_persist_or_log_a_value(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    fake_llm: FakeLLMProvider,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("VOICE_AI_CALLER_SALT", raising=False)
    monkeypatch.delenv("CALLER_HASH_SALT", raising=False)
    monkeypatch.setenv("SNAPSHOT_DIR", str(FRESH))
    store = JsonMemoryStore(tmp_path / "callers.json", ttl_seconds=3600)
    with caplog.at_level(logging.WARNING, logger="voice_ai.orchestrator.captain"):
        captain = CaptainOrchestrator(llm=fake_llm, memory=store, snapshot_dir=FRESH)
    try:
        assert captain._persist_memory is False
        assert "VOICE_AI_CALLER_SALT" in caplog.text
        assert "unset" in caplog.text.casefold()
        assert captain._caller_salt not in caplog.text
        assert "dev-caller-salt" not in caplog.text
        asyncio.run(captain.narrate(max_sentences=1))
        asyncio.run(
            captain.handle_utterance("Where is the boat?", caller_id=CALLER_ID, call_id="CA1")
        )
        assert captain.history
        assert not (tmp_path / "callers.json").exists()
    finally:
        captain.close()


def test_card_runs_are_masked_in_logs(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("voice_ai.orchestrator.captain")
    with caplog.at_level(logging.INFO, logger="voice_ai.orchestrator.captain"):
        logger.info("caller said 4242 4242 4242 4242")
    assert "4242" not in caplog.text
    assert "[redacted]" in caplog.text


class _ListSocket:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)


class _GateSocket:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.gate = asyncio.Event()
        self.blocked = False

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)
        if payload.get("last") is True and not self.blocked:
            self.blocked = True
            await self.gate.wait()


class _GhostLLM:
    def __init__(self) -> None:
        self.calls = 0
        self.histories: list[list[dict[str, str]]] = []
        self.buffered = asyncio.Event()

    async def stream(self, *, system: str, user: str, history=None, language=None):
        del system, user, language
        self.calls += 1
        self.histories.append([dict(turn) for turn in (history or ())])
        if self.calls > 1:
            yield "next"
            return
        yield "Hello "
        yield "unfinished"
        self.buffered.set()
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            yield "GHOST"
            return


async def _wait_turn(session: CaptainRelaySession) -> None:
    task = session._stream_task
    if task is not None:
        await asyncio.wait_for(task, timeout=2)


@pytest.mark.asyncio
async def test_barge_in_resumes_the_same_narration_cursor(
    orchestrator: CaptainOrchestrator,
) -> None:
    session = CaptainRelaySession(orchestrator)
    socket = _GateSocket()
    try:
        await session.on_message(
            socket,
            json.dumps(
                {
                    "type": "setup",
                    "callSid": "CA-film",
                    "from": CALLER_ID,
                    "customParameters": {"mode": "story"},
                }
            ),
        )
        for _ in range(50):
            if any(item.get("last") is True for item in socket.sent):
                break
            await asyncio.sleep(0)
        assert any("Saint-Maur" in str(item.get("token", "")) for item in socket.sent)
        cursor = orchestrator.narration.cursor
        assert cursor is not None
        saved = (cursor.chapter_id, cursor.sentence_index)
        await session.on_message(
            socket, json.dumps({"type": "interrupt", "utteranceUntilInterrupt": "Saint-Maur"})
        )
        assert orchestrator.narration.cursor is not None
        assert (orchestrator.narration.cursor.chapter_id, orchestrator.narration.cursor.sentence_index) == saved
        await session.on_message(
            socket,
            json.dumps(
                {"type": "prompt", "voicePrompt": "Where is the boat?", "lang": "en-US", "last": True}
            ),
        )
        await _wait_turn(session)
        spoken = _spoken(socket.sent)
        assert _SPOKEN_POSITION in spoken
        assert "Marigot" in spoken
        assert saved == ("leg-4", 0)
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_interrupt_trims_history_and_drops_ghost_tokens() -> None:
    llm = _GhostLLM()
    orchestrator = CaptainOrchestrator(
        llm=llm,
        caller_salt=CALLER_SALT,
        snapshot_dir=None,
        load_narration=False,
    )
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, json.dumps({"type": "prompt", "voicePrompt": "Start.", "last": True}))
        await asyncio.wait_for(llm.buffered.wait(), timeout=2)
        assert socket.sent[0]["preemptible"] is False
        spoken = [socket.sent[0], {"type": "text", "token": "Hello ", "last": False}]
        assert socket.sent == spoken
        task = session._stream_task
        await session.on_message(
            socket, json.dumps({"type": "interrupt", "utteranceUntilInterrupt": "Hello"})
        )
        assert task is not None and task.cancelled()
        await asyncio.sleep(0)
        assert socket.sent == spoken
        assert all(item.get("token") != "GHOST" for item in socket.sent)
        assert session.history == [
            {"role": "user", "content": "Start."},
            {"role": "assistant", "content": "Hello"},
        ]
        await session.on_message(socket, json.dumps({"type": "prompt", "voicePrompt": "Again.", "last": True}))
        await _wait_turn(session)
        assert llm.histories[-1] == session.history[:2]
        assert "GHOST" not in json.dumps(session.history)
        assert socket.sent[2]["preemptible"] is False
        assert _spoken(socket.sent[3:]) == "next"
    finally:
        await session.aclose()


def test_stream_retains_multitoken_coordinates_and_link_labels() -> None:
    text = 'At 48,125 ° 12 ′ 3 " N, read [the logbook](https://example.test/Berry-Mappemonde).'
    speech = SpeechBuffer("en-US")
    spoken = "".join(speech.feed(char) for char in text) + speech.finish()
    assert spoken == (
        "At forty-eight point one two five degrees twelve minutes three seconds north, "
        "read the logbook."
    )
    assert SpeechQualityLinter().lint(spoken, "en").ok


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("language", "opening", "ending", "expected"),
    [
        ("en-US", "Wind ", " near La Rochelle.", "Wind twelve knots near Lah Roh-shell."),
        ("fr-FR", "Vent ", " près de La Rochelle.", "Vent douze nœuds près de La Ro-chelle."),
    ],
)
async def test_streamed_figures_are_cleaned_once_and_the_first_word_is_sent_early(
    monkeypatch: pytest.MonkeyPatch,
    language: str,
    opening: str,
    ending: str,
    expected: str,
) -> None:
    mid_number = asyncio.Event()
    continue_reply = asyncio.Event()

    class SplitLLM:
        async def stream(self, **_kwargs):
            yield opening
            yield "1"
            mid_number.set()
            await continue_reply.wait()
            yield "2 kn"
            yield ending

    def grounded_guard(text, facts, *, lang):
        # Permit the recorded wind and its in-progress prefix through the real guard.
        # Free replies also pass the verified expedition table, so merge rather than replace.
        allowed: dict[str, object] = {"fixture_wind": [1, 12]}
        if isinstance(facts, dict):
            allowed.update(facts)
        return guard_spoken_reply(text, allowed, lang=lang)

    monkeypatch.setattr("voice_ai.orchestrator.captain.guard_spoken_reply", grounded_guard)
    captain = CaptainOrchestrator(llm=SplitLLM(), caller_salt=CALLER_SALT, load_narration=False)
    session = CaptainRelaySession(captain)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket,
            json.dumps({"type": "prompt", "voicePrompt": "Tell me more.", "lang": language}),
        )
        await asyncio.wait_for(mid_number.wait(), timeout=2)
        # The presentation has its own completed talk cycle before the answer.
        intro = next(frame for frame in socket.sent if frame["type"] == "text")
        assert intro["last"] and intro["preemptible"] is False
        socket.sent.remove(intro)
        assert _spoken(socket.sent) == opening
        assert not any(frame.get("last") for frame in socket.sent)

        continue_reply.set()
        await _wait_turn(session)
        spoken = _spoken(socket.sent)
        assert spoken == expected
        assert SpeechQualityLinter().lint(spoken, language).ok
        assert [frame for frame in socket.sent if frame.get("last")] == [
            {"type": "text", "token": "", "last": True}
        ]
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("lang", "script", "expected"),
    [
        (
            "en",
            "Wind 12 kn. The mark is at 48,125° 12′ 3″ N and 1 nm away.",
            [
                "Wind twelve knots.",
                (
                    "The mark is at forty-eight point one two five degrees twelve minutes "
                    "three seconds north "
                    "and one nautical mile away."
                ),
            ],
        ),
        (
            "fr",
            "Vent 12 kn. La bouée est à 48° 12′ 3″ N et à 1 nm.",
            [
                "Vent douze nœuds.",
                (
                    "La bouée est à quarante-huit degrés douze minutes trois secondes nord "
                    "et à un mille nautique."
                ),
            ],
        ),
    ],
)
async def test_narration_cleans_each_spoken_sentence(tmp_path, lang, script, expected) -> None:
    chapter = {"id": "leg-0", "text": script}
    (tmp_path / f"film_chapters.{lang}.json").write_text(
        json.dumps({"chapters": [chapter]})
    )
    captain = CaptainOrchestrator(
        caller_salt=CALLER_SALT,
        snapshot_dir=tmp_path,
        language=lang,
    )
    session = CaptainRelaySession(captain)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket, json.dumps({"type": "setup", "customParameters": {"mode": "story"}})
        )
        await _wait_turn(session)
        spoken = [item["token"] for item in socket.sent if not item["last"]]
        assert spoken == expected
        assert sum(item["last"] for item in socket.sent) == len(expected)
        assert all(SpeechQualityLinter().lint(line, lang).ok for line in spoken)
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_language_frame_is_emitted_once_each_way() -> None:
    llm = FakeLLMProvider(tokens=["Aye."])
    orchestrator = CaptainOrchestrator(
        llm=llm,
        caller_salt=CALLER_SALT,
        snapshot_dir=None,
        load_narration=False,
    )
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        assert await session.switch_language(socket, "en-US") is False
        assert await session.switch_language(socket, "fr-FR") is True
        assert await session.switch_language(socket, "fr-FR") is False
        assert await session.switch_language(socket, "en-US") is True
        languages = [item for item in socket.sent if item.get("type") == "language"]
        assert languages == [
            {"type": "language", "ttsLanguage": "fr-FR", "transcriptionLanguage": "fr-FR"},
            {"type": "language", "ttsLanguage": "en-US", "transcriptionLanguage": "en-US"},
        ]
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_reconnect_restores_the_checkpoint_and_redacts_the_card(
    orchestrator: CaptainOrchestrator,
) -> None:
    from voice_ai.app.twiml import build_conversation_relay_twiml

    twiml = build_conversation_relay_twiml(websocket_url="wss://voice.example.com/ws?token=abc")
    assert 'applicationReconnect="true"' in twiml
    assert "<Dial" not in twiml

    session = CaptainRelaySession(orchestrator)
    socket = _GateSocket()
    socket.blocked = True
    try:
        await session.on_message(
            socket, json.dumps({"type": "setup", "callSid": "CA-back", "from": CALLER_ID})
        )
        await session.on_message(
            socket,
            json.dumps({"type": "prompt", "voicePrompt": "Parlez français.", "last": True}),
        )
        await _wait_turn(session)
        await session.on_message(
            socket,
            json.dumps(
                {
                    "type": "prompt",
                    "voicePrompt": "My card number is 4242 4242 4242 4242.",
                    "last": True,
                }
            ),
        )
        await _wait_turn(session)
        assert MONEY_HISTORY_PLACEHOLDER in json.dumps(session.history)
        assert "4242" not in json.dumps(session.history)
    finally:
        await session.aclose()

    revived = orchestrator.fork_call()
    again = CaptainRelaySession(revived)
    restored = _GateSocket()
    restored.blocked = True
    try:
        await again.on_message(
            restored,
            json.dumps(
                {
                    "type": "setup",
                    "callSid": "CA-back",
                    "from": CALLER_ID,
                    "connectionType": "reconnect",
                }
            ),
        )
        await _wait_turn(again)
        assert any(item.get("ttsLanguage") == "fr-FR" for item in restored.sent)
        assert MONEY_HISTORY_PLACEHOLDER in json.dumps(revived.history)
        assert "4242" not in json.dumps(revived.history)
        assert revived.language == "fr"
    finally:
        await again.aclose()


@pytest.mark.asyncio
async def test_missing_logbook_topics_and_public_sms_link(
    orchestrator: CaptainOrchestrator,
    fake_llm: FakeLLMProvider,
) -> None:
    before = len(fake_llm.calls)
    for text in (
        "What is the ETA?",
        "Which marina are we using?",
        "Are we in a restricted zone?",
        "Quelle est l'heure d'arrivée ?",
    ):
        turn = await orchestrator.handle_utterance(text, caller_id=CALLER_ID, call_id="CA1")
        assert turn.llm_invoked is False
        folded = turn.text.casefold()
        assert "logbook" in folded or "journal de bord" in folded
    link = await orchestrator.handle_utterance(
        "Send me the link.",
        caller_id=CALLER_ID,
        call_id="CA1",
        sms_to=CALLER_ID,
    )
    assert link.llm_invoked is False
    assert link.sms is not None
    assert link.sms.page == "project"
    assert link.sms.url == "https://www.berrymappemonde.org/en/expedition/"
    assert "escales.naviguide.fr" not in link.sms.url
    assert len(fake_llm.calls) == before
