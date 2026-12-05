"""Paced narration lookahead, interrupt rewind, and resume cues.

Clocks and sleeps are injected. No test waits on wall time, opens a socket,
or touches a forbidden host.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from voice_ai.app.llm import FakeLLMProvider
from voice_ai.narration import (
    DEFAULT_MAX_LOOKAHEAD_SECONDS,
    DEFAULT_MIN_LOOKAHEAD_SECONDS,
    LiveNarration,
    LookaheadWindow,
    ManualClock,
    ManualSleeper,
    NarrationChunk,
    NarrationState,
    PacedNarrationStreamer,
    match_utterance,
    resume_announcement,
)
from voice_ai.narration.pacing import estimate_spoken_seconds, normalize_spoken
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.orchestrator.relay import CaptainRelaySession
from voice_ai.persona.film import SpokenLine

FIXTURES = Path(__file__).resolve().parent / "fixtures"
_WORDS = (
    "alpha",
    "bravo",
    "charlie",
    "delta",
    "echo",
    "foxtrot",
    "golf",
    "hotel",
    "india",
    "juliet",
)


class FakeWebSocket:
    """In-memory ConversationRelay peer. ``send_json`` records one text frame."""

    def __init__(self) -> None:
        self.frames: list[dict[str, object]] = []

    async def send_json(self, payload: dict[str, object]) -> None:
        self.frames.append(dict(payload))

    async def send_chunk(self, chunk: NarrationChunk) -> None:
        await self.send_json({"type": "text", "token": chunk.text, "last": False})
        await self.send_json({"type": "text", "token": "", "last": True})

    def tokens(self) -> list[str]:
        spoken: list[str] = []
        for frame in self.frames:
            token = frame.get("token")
            if frame.get("type") == "text" and isinstance(token, str) and token:
                spoken.append(token)
        return spoken


def _chunk(
    index: int,
    text: str,
    duration: float,
    *,
    chapter_id: str = "leg-0",
) -> NarrationChunk:
    return NarrationChunk(
        chapter_id=chapter_id,
        sentence_index=index,
        text=text,
        duration_seconds=duration,
        sequence_index=index,
        origin="Saint-Maur",
        destination="Ajaccio",
    )


def _script(count: int, duration: float) -> list[NarrationChunk]:
    return [
        _chunk(index, f"Sentence {index} about {_WORDS[index % len(_WORDS)]}.", duration)
        for index in range(count)
    ]


def _streamer(
    *,
    minimum: float = DEFAULT_MIN_LOOKAHEAD_SECONDS,
    maximum: float = DEFAULT_MAX_LOOKAHEAD_SECONDS,
) -> tuple[ManualClock, ManualSleeper, PacedNarrationStreamer]:
    clock = ManualClock()
    sleeper = ManualSleeper(clock)
    window = LookaheadWindow(minimum, maximum)
    return clock, sleeper, PacedNarrationStreamer(clock=clock, sleeper=sleeper, window=window)


def test_defaults_target_ten_to_fifteen_seconds() -> None:
    window = LookaheadWindow()
    assert window.minimum_seconds == 10
    assert window.maximum_seconds == 15
    assert DEFAULT_MIN_LOOKAHEAD_SECONDS == 10
    assert DEFAULT_MAX_LOOKAHEAD_SECONDS == 15


def test_estimate_ignores_punctuation_and_empty_text() -> None:
    assert normalize_spoken("  SAINT-MAUR!!! ") == "saint maur"
    assert normalize_spoken("L’expédition, déjà.") == "l expédition déjà"
    assert estimate_spoken_seconds("One, two!") == pytest.approx(2 * 60 / 150)
    assert estimate_spoken_seconds("   ...   ") == 0
    with pytest.raises(ValueError):
        estimate_spoken_seconds("Hello", words_per_minute=0)


@pytest.mark.asyncio
async def test_lookahead_stays_inside_the_default_ten_to_fifteen_band() -> None:
    _clock, sleeper, streamer = _streamer()
    chunks = _script(20, 2.5)
    socket = FakeWebSocket()
    releases = await streamer.stream(chunks, socket.send_chunk)

    assert sum(chunk.duration_seconds for chunk in chunks) == 50
    assert all(item.ahead_seconds <= 15 + 1e-9 for item in releases)
    opening = [item for item in releases if item.elapsed_seconds == 0]
    opened = sum(item.chunk.duration_seconds for item in opening)
    assert 10 <= opened <= 15
    assert opened < sum(chunk.duration_seconds for chunk in chunks)
    assert sleeper.sleeps
    assert max(sleeper.sleeps) > 0
    for item in releases:
        sent_before = item.sent_seconds - item.chunk.duration_seconds
        if sent_before >= 10 - 1e-9:
            assert 10 - 1e-9 <= item.ahead_seconds <= 15 + 1e-9
    assert [item.chunk.text for item in releases] == [chunk.text for chunk in chunks]
    assert socket.tokens() == [chunk.text for chunk in chunks]


@pytest.mark.asyncio
async def test_custom_window_and_repeat_runs_stay_deterministic() -> None:
    async def once() -> list[tuple[float, float]]:
        _clock, _sleeper, streamer = _streamer(minimum=4, maximum=6)
        chunks = _script(8, 2)
        socket = FakeWebSocket()
        releases = await streamer.stream(chunks, socket.send_chunk)
        return [(item.elapsed_seconds, item.ahead_seconds) for item in releases]

    first = await once()
    second = await once()
    assert first == second
    assert first
    assert all(ahead <= 6 + 1e-9 for _elapsed, ahead in first)
    assert sum(1 for elapsed, _ahead in first if elapsed == 0) * 2 <= 6
    assert first[-1][0] > 0


def test_utterance_match_is_case_punctuation_and_whitespace_tolerant() -> None:
    opening = _chunk(0, "The expedition left Saint-Maur.", 2)
    follow = _chunk(1, "The same day, the boat sailed for Ajaccio.", 2)
    sent = (opening, follow)

    exact = match_utterance("  the EXPEDITION left saint–maur!!! ", sent)
    assert exact is not None
    assert exact.partial is False
    assert exact.chunk.sentence_index == 0

    prefix = match_utterance("The   expedition", sent)
    assert prefix is not None
    assert prefix.partial is True
    assert prefix.chunk is opening

    inside = match_utterance("SAINT-MAUR", [opening])
    assert inside is not None
    assert inside.partial is False
    assert inside.chunk.sentence_index == 0

    played = match_utterance(
        "The expedition left Saint-Maur. The same day, the boat",
        sent,
    )
    assert played is not None
    assert played.partial is True
    assert played.chunk.sentence_index == 1

    assert match_utterance("   ", sent) is None
    assert match_utterance("", sent) is None
    assert match_utterance("a harbor that is not in the film", sent) is None
    assert match_utterance("Saint-Maur", ()) is None


def test_resume_cues_name_the_passage_in_english_and_french() -> None:
    assert (
        resume_announcement("en-US", origin="Saint-Maur", destination="Ajaccio")
        == "Resuming from Saint-Maur to Ajaccio."
    )
    assert (
        resume_announcement("fr_FR", origin="Saint-Maur", destination="Ajaccio")
        == "Reprise depuis Saint-Maur vers Ajaccio."
    )
    assert resume_announcement("en", destination="Marigot") == "Resuming from Marigot."
    assert resume_announcement("fr", place="la section nord") == "Reprise depuis la section nord."
    assert resume_announcement("en", place="leg-4") == "Resuming from leg-4."
    assert resume_announcement("fr") == "Reprise depuis ce passage."


@pytest.mark.asyncio
async def test_stop_drops_queued_chunks_and_cancel_emits_no_ghost_tokens() -> None:
    clock = ManualClock()
    sleeper = ManualSleeper(clock)
    streamer = PacedNarrationStreamer(clock=clock, sleeper=sleeper)
    queued = _script(4, 1)
    for chunk in queued:
        streamer.enqueue(chunk)
    dropped = streamer.stop()
    assert [chunk.text for chunk in dropped] == [chunk.text for chunk in queued]
    assert streamer.sent == ()
    socket = FakeWebSocket()
    releases = await streamer.stream(_script(2, 1), socket.send_chunk)
    assert releases == ()
    assert socket.frames == []

    _clock, sleeper, streamer = _streamer()
    chunks = _script(12, 2.5)
    task = asyncio.create_task(streamer.stream(chunks, socket.send_chunk))
    await sleeper.slept.wait()
    assert streamer.sent_seconds >= 10
    assert streamer.pending
    ghost = streamer.pending[0].text
    spoken = list(socket.tokens())
    assert ghost not in spoken
    assert spoken == [chunk.text for chunk in streamer.sent]
    streamer.stop()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0)
    assert socket.tokens() == spoken
    assert ghost not in socket.tokens()
    assert all(chunk.text != ghost for chunk in streamer.sent)


@pytest.mark.asyncio
async def test_live_narration_rewinds_to_the_interrupted_sentence() -> None:
    narration = LiveNarration.load(FIXTURES, language="en")
    clock = ManualClock()
    sleeper = ManualSleeper(clock)
    streamer = PacedNarrationStreamer(
        clock=clock,
        sleeper=sleeper,
        window=LookaheadWindow(2, 3),
    )
    socket = FakeWebSocket()

    async def hook(_live: LiveNarration, line: SpokenLine) -> None:
        chunk = NarrationChunk(
            chapter_id=line.chapter_id,
            sentence_index=line.sentence_index,
            text=line.text,
            duration_seconds=2.5,
            sequence_index=len(streamer.sent),
        )
        if not await streamer.begin_send(chunk):
            streamer.drop(chunk)
            raise asyncio.CancelledError
        await socket.send_chunk(chunk)
        streamer.commit(chunk)

    narration.after_sentence = hook
    task = asyncio.create_task(narration.play())
    await sleeper.slept.wait()
    assert streamer.sent
    ghost = streamer.pending[0].text
    streamer.stop()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert narration.state is NarrationState.PAUSED
    assert ghost not in socket.tokens()

    heard = match_utterance("The expedition", streamer.sent)
    assert heard is not None and heard.partial is True
    cursor = narration.rewind(heard.chunk.chapter_id, heard.chunk.sentence_index)
    assert (cursor.chapter_id, cursor.sentence_index) == ("leg-0", 0)

    spoken: list[str] = []

    def once(live: LiveNarration, line: SpokenLine) -> None:
        spoken.append(line.text)
        live.pause()

    narration.after_sentence = once
    resumed = await narration.resume()
    assert resumed[0].text == "The expedition left Saint-Maur."
    assert spoken == ["The expedition left Saint-Maur."]


@pytest.mark.asyncio
async def test_rewind_refuses_while_playback_is_running() -> None:
    narration = LiveNarration.load(FIXTURES, language="en")
    entered = asyncio.Event()

    async def hold(_live: LiveNarration, _line: SpokenLine) -> None:
        entered.set()
        await asyncio.Event().wait()

    narration.after_sentence = hold
    task = asyncio.create_task(narration.play())
    await entered.wait()
    with pytest.raises(RuntimeError, match="stop playback"):
        narration.rewind("leg-0", 0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_rewind_from_idle_and_finish_after_the_last_sentence() -> None:
    narration = LiveNarration.load(FIXTURES, language="en")
    cursor = narration.rewind("leg-0", 1)
    assert narration.state is NarrationState.PAUSED
    assert (cursor.chapter_id, cursor.sentence_index) == ("leg-0", 1)
    assert narration.following_cursor("leg-0", 1) == ("leg-1", 0)
    assert narration.following_cursor("leg-2", 1) is None

    async def stop(live: LiveNarration, _line: SpokenLine) -> None:
        live.pause()

    narration.after_sentence = stop
    spoken = await narration.resume()
    assert spoken[0].text == "The same day, the boat sailed for Ajaccio."

    narration.pause()
    narration.complete_after_interrupt()
    assert narration.state is NarrationState.COMPLETED
    assert narration.cursor is None
    finished = await narration.play()
    assert finished == ()


_TWO_SENTENCES = (
    "Amber bravo charlie delta echo foxtrot golf hotel india juliet.",
    "Birch bravo charlie delta echo foxtrot golf hotel india juliet.",
)


class _HoldSecondSentence:
    """Relay peer that blocks once inside the second narration token."""

    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []
        self.holding = asyncio.Event()
        self._content = 0

    async def send_json(self, payload: dict[str, object]) -> None:
        token = payload.get("token")
        if payload.get("type") == "text" and isinstance(token, str) and token:
            self._content += 1
            if self._content == 2:
                self.holding.set()
                await asyncio.Event().wait()
        self.sent.append(dict(payload))


def _write_two_sentence_film(directory: Path) -> None:
    for language in ("en", "fr"):
        document = {
            "source": "local-fixture",
            "fetched_at": "2026-12-04T06:00:00Z",
            "body": {
                "lang": language,
                "chapters": [
                    {
                        "id": "leg-0",
                        "fromName": "Saint-Maur",
                        "toName": "Ajaccio",
                        "text": " ".join(_TWO_SENTENCES),
                    }
                ],
            },
        }
        path = directory / f"film_chapters.{language}.json"
        path.write_text(json.dumps(document), encoding="utf-8")


def _relay(
    directory: Path,
    *,
    lookahead: LookaheadWindow | None = None,
) -> tuple[ManualSleeper, CaptainRelaySession]:
    clock = ManualClock()
    sleeper = ManualSleeper(clock)
    orchestrator = CaptainOrchestrator(
        llm=FakeLLMProvider(tokens=["Noted."]),
        caller_salt="narration-test-salt",
        snapshot_dir=directory,
        language="en",
        load_narration=True,
    )
    session = CaptainRelaySession(
        orchestrator,
        clock=clock,
        sleeper=sleeper,
        lookahead=lookahead,
        words_per_minute=120,
    )
    return sleeper, session


def _relay_tokens(frames: list[dict[str, object]]) -> list[str]:
    return [
        token
        for frame in frames
        if frame.get("type") == "text"
        and isinstance(token := frame.get("token"), str)
        and token
    ]


async def _setup(session: CaptainRelaySession, socket: object) -> None:
    await session.on_message(
        socket,
        json.dumps({"type": "setup", "callSid": "CA-held", "from": "+15551212009"}),
    )


async def _interrupt_after_first_sentence(
    session: CaptainRelaySession,
    socket: _HoldSecondSentence | FakeWebSocket,
) -> None:
    """Barge in on a full match of sentence 1 and check sentence 2 stays unsaid."""

    frames = socket.sent if isinstance(socket, _HoldSecondSentence) else socket.frames
    assert _relay_tokens(frames) == [_TWO_SENTENCES[0]]
    frozen = list(frames)
    await session.on_message(
        socket,
        json.dumps({"type": "interrupt", "utteranceUntilInterrupt": _TWO_SENTENCES[0]}),
    )
    await asyncio.sleep(0)
    assert frames == frozen
    assert [chunk.text for chunk in session._pacer.held_back] == [_TWO_SENTENCES[1]]
    narration = session.orchestrator.narration
    assert narration is not None
    assert narration.state is NarrationState.PAUSED
    assert narration.cursor == ("leg-0", 1)


async def _resume_and_hear_second_sentence(
    session: CaptainRelaySession,
    socket: _HoldSecondSentence | FakeWebSocket,
) -> None:
    frames = socket.sent if isinstance(socket, _HoldSecondSentence) else socket.frames
    before = len(_relay_tokens(frames))
    await session.on_message(
        socket,
        json.dumps(
            {
                "type": "prompt",
                "voicePrompt": "Please continue the story now.",
                "lang": "en-US",
                "last": True,
            }
        ),
    )
    task = session._stream_task
    assert task is not None
    await asyncio.wait_for(task, timeout=5)
    heard = _relay_tokens(frames)[before:]
    cue = heard.index("Resuming from Saint-Maur to Ajaccio.")
    assert heard[cue + 1] == _TWO_SENTENCES[1]
    assert _TWO_SENTENCES[1] not in heard[:cue]
    narration = session.orchestrator.narration
    assert narration is not None
    assert narration.state is NarrationState.COMPLETED


@pytest.mark.asyncio
async def test_full_match_resumes_at_a_held_back_last_sentence(tmp_path: Path) -> None:
    """Sentence 2 was taken off the lookahead but never committed to the socket."""

    _write_two_sentence_film(tmp_path)
    _sleeper, session = _relay(tmp_path)
    socket = _HoldSecondSentence()
    try:
        await _setup(session, socket)
        await asyncio.wait_for(socket.holding.wait(), timeout=2)
        await _interrupt_after_first_sentence(session, socket)
        await _resume_and_hear_second_sentence(session, socket)
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_full_match_resumes_at_a_sentence_still_waiting_on_the_lookahead(
    tmp_path: Path,
) -> None:
    """Sentence 2 was still queued for room in the lookahead and never written."""

    _write_two_sentence_film(tmp_path)
    assert estimate_spoken_seconds(_TWO_SENTENCES[0], words_per_minute=120) == pytest.approx(5)
    sleeper, session = _relay(tmp_path, lookahead=LookaheadWindow(1, 2))
    socket = FakeWebSocket()
    try:
        await _setup(session, socket)
        await sleeper.slept.wait()
        assert [chunk.text for chunk in session._pacer.pending] == [_TWO_SENTENCES[1]]
        await _interrupt_after_first_sentence(session, socket)
        await _resume_and_hear_second_sentence(session, socket)
    finally:
        await session.aclose()
