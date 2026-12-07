"""A spoken story length picks the edition and the hangup, like the call page."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest
from starlette.websockets import WebSocketDisconnect

from tests.orchestrator.conftest import CALLER_ID, CALLER_SALT
from voice_ai.app.relay import CallTokenStore
from voice_ai.cost_guard.config import ABSOLUTE_CALL_CEILING_SECONDS
from voice_ai.narration.controller import LiveNarration
from voice_ai.narration.pacing import ManualClock, ManualSleeper
from voice_ai.orchestrator import CaptainOrchestrator, create_captain_app
from voice_ai.orchestrator.relay import CaptainRelaySession, RelayReconnect, _run_call
from voice_ai.orchestrator.routing import story_duration_preference

_START = 1_000.0
_BASELINE = 17
_BROWSER_ID = "client:web-visitor"
_PLACES = ("Ajaccio", "Bastia", "Calvi", "Dakar", "Funchal", "Horta", "Lisbon", "Marigot")
_WINDS = ("light", "steady", "fresh", "gentle", "warm", "cool", "soft", "fair", "brisk", "mild")


@pytest.fixture(autouse=True)
def story_length_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "10.00")
    monkeypatch.setenv("MAX_CALL_SECONDS", str(_BASELINE))
    for name in (
        "VOICE_AI_COST_GUARD_STATE_PATH",
        "VOICE_AI_CALL_CEILING_SECONDS",
        "VOICE_AI_CALL_QA_MARGIN_SECONDS",
        "DAILY_CALL_MINUTES_CAP",
        "MAX_CONCURRENT_CALLS",
        "KILL_SWITCH",
        "TWILIO_AUTH_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)


def _prompt(text: str, lang: str = "en-US") -> dict[str, object]:
    return {"type": "prompt", "voicePrompt": text, "lang": lang, "last": True}


async def _armed_deadlines(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    messages: list[dict[str, object]],
) -> list[float]:
    """Run one call through ``/ws``. Return every hangup the relay armed, in
    seconds after the call started. The first entry is the opening deadline."""

    tokens = CallTokenStore()
    app = create_captain_app(orchestrator=orchestrator, tokens=tokens)
    loop = asyncio.get_running_loop()
    now = _START
    monkeypatch.setattr(loop, "time", lambda: now)
    armed: list[float] = []
    call_deadline: list[asyncio.Timeout] = []
    call_at = loop.call_at

    def schedule(when, callback, *args, context=None):
        owner = getattr(callback, "__self__", None)
        # The relay arms its hangup before anything else. Model timeouts that
        # come later belong to other Timeout objects and are left alone.
        if isinstance(owner, asyncio.Timeout) and not call_deadline:
            call_deadline.append(owner)
        if call_deadline and owner is call_deadline[0]:
            armed.append(when - _START)
            return asyncio.TimerHandle(when, callback, args, loop, context)
        return call_at(when, callback, *args, context=context)

    monkeypatch.setattr(loop, "call_at", schedule)

    async def skip_playback(_narration: LiveNarration) -> None:
        pass

    monkeypatch.setattr(LiveNarration, "play", skip_playback)
    outbound: list[dict] = []
    pending = list(messages)
    prompts_sent = 0

    def finished_replies() -> int:
        frames = [json.loads(item["text"]) for item in outbound if item["type"] == "websocket.send"]
        return sum(1 for frame in frames if frame.get("type") == "text" and frame.get("last") is True)

    async def send(message):
        outbound.append(message)

    async def receive():
        nonlocal prompts_sent, now
        if not outbound:
            return {"type": "websocket.connect"}
        give_up = time.monotonic() + 5
        while finished_replies() < prompts_sent:
            assert time.monotonic() < give_up, "the Captain never finished the reply"
            await asyncio.sleep(0)
        if not pending:
            return {"type": "websocket.disconnect", "code": 1000}
        message = pending.pop(0)
        # Time passes before every prompt: an extension counts from call start.
        now += 30 * (message["type"] == "prompt")
        prompts_sent += message["type"] == "prompt"
        return {"type": "websocket.receive", "text": json.dumps(message)}

    await app(
        {
            "type": "websocket",
            "path": "/ws",
            "headers": [],
            "query_string": f"token={tokens.issue()}".encode(),
        },
        receive,
        send,
    )
    assert not pending
    return armed


@pytest.mark.asyncio
@pytest.mark.parametrize("caller", [CALLER_ID, _BROWSER_ID], ids=["phone", "browser"])
async def test_english_ten_minute_request_extends_the_deadline(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch, caller: str
) -> None:
    armed = await _armed_deadlines(
        orchestrator,
        monkeypatch,
        [{"type": "setup", "from": caller}, _prompt("Tell me the story in 10 minutes.")],
    )
    assert armed == [_BASELINE, 10 * 60 + 180]


@pytest.mark.asyncio
@pytest.mark.parametrize("caller", [CALLER_ID, _BROWSER_ID], ids=["phone", "browser"])
async def test_french_five_minute_request_extends_the_deadline(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch, caller: str
) -> None:
    armed = await _armed_deadlines(
        orchestrator,
        monkeypatch,
        [
            {"type": "setup", "from": caller, "customParameters": {"lang": "fr"}},
            _prompt("Raconte le voyage en 5 minutes.", "fr-FR"),
        ],
    )
    assert armed == [_BASELINE, 5 * 60 + 180]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("utterance", "lang"),
    [
        ("Version intégrale, s'il vous plaît.", "fr-FR"),
        ("Give me the full story.", "en-US"),
    ],
)
async def test_full_version_request_goes_to_the_ceiling(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch, utterance: str, lang: str
) -> None:
    armed = await _armed_deadlines(
        orchestrator, monkeypatch, [{"type": "setup", "from": CALLER_ID}, _prompt(utterance, lang)]
    )
    assert armed == [_BASELINE, ABSOLUTE_CALL_CEILING_SECONDS]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("ceiling", "utterance", "seconds"),
    [
        ("600", "Tell me the story in 10 minutes.", 600),
        (None, "Tell me the story in 60 minutes.", ABSOLUTE_CALL_CEILING_SECONDS),
    ],
    ids=["configured-ceiling", "hard-ceiling"],
)
async def test_request_above_the_ceiling_is_capped(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    ceiling: str | None,
    utterance: str,
    seconds: int,
) -> None:
    if ceiling is not None:
        monkeypatch.setenv("VOICE_AI_CALL_CEILING_SECONDS", ceiling)
    armed = await _armed_deadlines(
        orchestrator, monkeypatch, [{"type": "setup", "from": CALLER_ID}, _prompt(utterance)]
    )
    assert armed == [_BASELINE, seconds]


@pytest.mark.asyncio
async def test_later_shorter_request_leaves_the_deadline_unchanged(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch
) -> None:
    armed = await _armed_deadlines(
        orchestrator,
        monkeypatch,
        [
            {"type": "setup", "from": CALLER_ID},
            _prompt("Tell me the story in 10 minutes."),
            _prompt("Actually, tell me the story in 2 minutes."),
        ],
    )
    assert armed == [_BASELINE, 10 * 60 + 180]


@pytest.mark.asyncio
async def test_shorter_request_never_cuts_a_page_selected_call(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch
) -> None:
    armed = await _armed_deadlines(
        orchestrator,
        monkeypatch,
        [
            {
                "type": "setup",
                "from": _BROWSER_ID,
                "customParameters": {"mode": "story", "duration": "10"},
            },
            _prompt("Tell me the story in 2 minutes."),
        ],
    )
    assert armed == [_BASELINE, 10 * 60 + 180]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "utterance",
    [
        "Where is the boat?",
        "Tell me about the voyage.",
        "I will ring you again in 10 minutes.",
        "One minute, please.",
        "Can someone call me back in 5 minutes about the trip?",
        "Give me a quick summary of the weather.",
        "Is the weather good for the entire trip?",
        "I have 5 minutes before my film starts, where is the boat?",
        "How long did the entire voyage take?",
        "Did you sail the whole trip without stopping?",
        "Stop the story for 5 minutes.",
        ("En bref, où est le bateau ?", "fr-FR"),
        ("Attendez une minute, où en est le voyage ?", "fr-FR"),
    ],
)
async def test_utterance_without_a_story_length_leaves_the_deadline_unchanged(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    utterance: str | tuple[str, str],
) -> None:
    prompt = _prompt(utterance) if isinstance(utterance, str) else _prompt(*utterance)
    armed = await _armed_deadlines(
        orchestrator, monkeypatch, [{"type": "setup", "from": CALLER_ID}, prompt]
    )
    assert armed == [_BASELINE]


@pytest.mark.parametrize(
    ("utterance", "duration"),
    [
        ("Tell me the story in 10 minutes.", "10"),
        ("Can you tell me the story in 10 minutes?", "10"),
        ("Raconte le voyage en 5 minutes.", "5"),
        ("Raconte-moi l'histoire en dix minutes.", "10"),
        ("Give me the 3 minute version.", "3"),
        ("I'd like the five-minute story, please.", "5"),
        ("Tell me the story in 7 minutes.", "5"),
        ("Tell me the story in 60 minutes.", "integral"),
        ("Version intégrale, s'il vous plaît.", "integral"),
        ("The full story.", "integral"),
        ("Give me the full story.", "integral"),
        ("La version courte, s'il vous plaît.", "2"),
        ("The short version please.", "2"),
        ("Where is the boat?", None),
        ("Tell me about the voyage.", None),
        ("One minute, please.", None),
        ("Can someone call me back in 5 minutes about the trip?", None),
        ("Give me a quick summary of the weather.", None),
        ("Is the weather good for the entire trip?", None),
        ("How long did the entire voyage take?", None),
        ("Did you sail the whole trip without stopping?", None),
        ("Stop the story for 5 minutes.", None),
        ("En bref, où est le bateau ?", None),
        ("Attendez une minute, où en est le voyage ?", None),
    ],
)
def test_story_duration_preference_needs_a_story_request(
    utterance: str, duration: str | None
) -> None:
    assert story_duration_preference(utterance, full_film_seconds=742) == duration


@pytest.mark.asyncio
async def test_reconnected_call_extends_from_the_original_call_start(
    orchestrator: CaptainOrchestrator,
) -> None:
    now = asyncio.get_running_loop().time()
    started_at = now - 100
    reconnect = RelayReconnect("CA-again", {"mode": "chat"}, now + 50, now + 50, started_at)
    session = CaptainRelaySession(orchestrator, reconnect=reconnect)
    inbound = [
        {"type": "setup", "callSid": "CA-again", "from": CALLER_ID, "reconnect": True},
        _prompt("Tell me the story in 10 minutes."),
    ]
    sent: list[dict] = []

    class Socket:
        async def send_json(self, payload: dict) -> None:
            sent.append(payload)

        async def receive_text(self) -> str:
            if inbound:
                return json.dumps(inbound.pop(0))
            if session._stream_task is not None:
                await asyncio.wait_for(session._stream_task, timeout=5)
            raise WebSocketDisconnect(code=1000)

    class Usage:
        def minute_block_reason(self) -> None:
            return None

    try:
        with pytest.raises(WebSocketDisconnect):
            await _run_call(Socket(), session, float(_BASELINE), lambda: None, Usage())
    finally:
        await session.aclose()

    assert session.deadline_at == started_at + 10 * 60 + 180


def _long_film(directory: Path) -> None:
    """Two chapters, long enough that every condensed edition drops sentences."""

    templates = {
        "en": "The crew sails past {place} under a {wind} breeze and keeps a calm watch.",
        "fr": "Le bateau longe {place} sous une brise {wind} et garde un cap tranquille.",
    }
    for lang, template in templates.items():
        lines = [template.format(place=place, wind=wind) for place in _PLACES for wind in _WINDS]
        half = len(lines) // 2
        chapters = [
            {"id": "leg-0", "text": " ".join(lines[:half])},
            {"id": "leg-1", "text": " ".join(lines[half:])},
        ]
        (directory / f"film_chapters.{lang}.json").write_text(
            json.dumps({"chapters": chapters}), encoding="utf-8"
        )


async def _spoken_call(
    directory: Path, messages: list[dict[str, object]]
) -> tuple[list[str], dict[str, str]]:
    """Feed one relay session and return what it spoke and its preferences."""

    captain = CaptainOrchestrator(caller_salt=CALLER_SALT, snapshot_dir=directory)
    clock = ManualClock()
    session = CaptainRelaySession(captain, clock=clock, sleeper=ManualSleeper(clock))
    sent: list[dict] = []

    class Socket:
        async def send_json(self, payload: dict) -> None:
            sent.append(payload)

    try:
        for message in messages:
            await session.on_message(Socket(), json.dumps(message))
            if session._stream_task is not None:
                await asyncio.wait_for(session._stream_task, timeout=5)
        spoken = [item["token"] for item in sent if item.get("type") == "text" and item["token"]]
        return spoken, dict(session.preferences or {})
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("lang", "locale", "utterance"),
    [
        ("en", "en-US", "Tell me the story in 2 minutes."),
        ("fr", "fr-FR", "Raconte le voyage en 2 minutes."),
    ],
)
async def test_spoken_length_plays_the_same_edition_as_the_call_page(
    tmp_path: Path, lang: str, locale: str, utterance: str
) -> None:
    _long_film(tmp_path)
    chat = {"type": "setup", "from": CALLER_ID, "customParameters": {"mode": "chat", "lang": lang}}
    page = {
        "type": "setup",
        "from": CALLER_ID,
        "customParameters": {"mode": "story", "duration": "2", "lang": lang},
    }
    full = {"type": "setup", "from": CALLER_ID, "customParameters": {"mode": "story", "lang": lang}}

    full_film, _ = await _spoken_call(tmp_path, [full])
    page_film, _ = await _spoken_call(tmp_path, [page])
    spoken, preferences = await _spoken_call(tmp_path, [chat, _prompt(utterance, locale)])

    assert 1 < len(page_film) < len(full_film)
    assert spoken[1:] == page_film
    assert preferences["duration"] == "2"


@pytest.mark.asyncio
async def test_new_length_during_a_story_starts_that_edition_without_a_resume_cue(
    tmp_path: Path,
) -> None:
    _long_film(tmp_path)
    page = {"type": "setup", "from": CALLER_ID, "customParameters": {"mode": "story"}}
    short = {
        "type": "setup",
        "from": CALLER_ID,
        "customParameters": {"mode": "story", "duration": "2"},
    }
    short_film, _ = await _spoken_call(tmp_path, [short])

    captain = CaptainOrchestrator(caller_salt=CALLER_SALT, snapshot_dir=tmp_path)
    clock = ManualClock()
    session = CaptainRelaySession(captain, clock=clock, sleeper=ManualSleeper(clock))
    sent: list[dict] = []
    heard = asyncio.Event()
    hold = asyncio.Event()

    class Socket:
        async def send_json(self, payload: dict) -> None:
            sent.append(payload)
            if payload.get("last") is True and not hold.is_set():
                heard.set()
                await hold.wait()

    try:
        await session.on_message(Socket(), json.dumps(page))
        await asyncio.wait_for(heard.wait(), timeout=5)
        first = sent[0]["token"]
        await session.on_message(
            Socket(), json.dumps({"type": "interrupt", "utteranceUntilInterrupt": first})
        )
        hold.set()
        before = len(sent)
        await session.on_message(Socket(), json.dumps(_prompt("Tell me the story in 2 minutes.")))
        await asyncio.wait_for(session._stream_task, timeout=5)
    finally:
        await session.aclose()

    spoken = [item["token"] for item in sent[before:] if item["token"]]
    assert spoken[1:] == short_film


@pytest.mark.asyncio
async def test_question_during_a_story_keeps_the_edition_and_the_place(tmp_path: Path) -> None:
    _long_film(tmp_path)
    page = {
        "type": "setup",
        "from": CALLER_ID,
        "customParameters": {"mode": "story", "duration": "2"},
    }
    short_film, _ = await _spoken_call(tmp_path, [page])

    captain = CaptainOrchestrator(caller_salt=CALLER_SALT, snapshot_dir=tmp_path)
    clock = ManualClock()
    session = CaptainRelaySession(captain, clock=clock, sleeper=ManualSleeper(clock))
    sent: list[dict] = []
    heard = asyncio.Event()
    hold = asyncio.Event()

    class Socket:
        async def send_json(self, payload: dict) -> None:
            sent.append(payload)
            if payload.get("last") is True and not hold.is_set():
                heard.set()
                await hold.wait()

    try:
        await session.on_message(Socket(), json.dumps(page))
        await asyncio.wait_for(heard.wait(), timeout=5)
        first = sent[0]["token"]
        await session.on_message(
            Socket(), json.dumps({"type": "interrupt", "utteranceUntilInterrupt": first})
        )
        hold.set()
        await session.on_message(
            Socket(), json.dumps(_prompt("How long did the entire voyage take?"))
        )
        await asyncio.wait_for(session._stream_task, timeout=5)
    finally:
        await session.aclose()

    spoken = [item["token"] for item in sent if item["token"]]
    assert spoken[0] == short_film[0]
    assert spoken[-len(short_film) + 1 :] == short_film[1:]
    assert session.preferences == {"mode": "story", "duration": "2"}


@pytest.mark.asyncio
async def test_spoken_full_version_replaces_a_page_selected_short_story(tmp_path: Path) -> None:
    _long_film(tmp_path)
    full = {"type": "setup", "from": CALLER_ID, "customParameters": {"mode": "story"}}
    short_chat = {
        "type": "setup",
        "from": CALLER_ID,
        "customParameters": {"mode": "story", "duration": "2"},
    }

    full_film, _ = await _spoken_call(tmp_path, [full])
    spoken, preferences = await _spoken_call(tmp_path, [short_chat, _prompt("The full story.")])

    assert spoken[-len(full_film) :] == full_film
    assert preferences["duration"] == "integral"
