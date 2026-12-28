"""Relay pacing, utteranceUntilInterrupt rewind, and localized resume cues.

The sleeper advances a manual clock, so the lookahead wait does not use wall
time. No test opens a socket or contacts a forbidden host.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from tests.orchestrator.conftest import CALLER_ID, CALLER_SALT, FRESH
from voice_ai.app.llm import FakeLLMProvider
from voice_ai.narration import NarrationState
from voice_ai.narration.pacing import ManualClock, ManualSleeper, estimate_spoken_seconds
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.orchestrator.relay import CaptainRelaySession

_TAIL = "bravo charlie delta echo foxtrot golf hotel india juliet."
_MARKERS = ("Amber", "Birch", "Cedar", "Dawn", "Ember", "Flint", "Grove", "Harbor")
_MARKERS_FR = ("Ambre", "Bouleau", "Cedre", "Aube", "Braise", "Silex", "Bosquet", "Havre")


class _Socket:
    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []

    async def send_json(self, payload: dict[str, object]) -> None:
        self.sent.append(dict(payload))


class _HoldSecondContent:
    """Block inside the second narration token, before it is recorded."""

    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []
        self.holding = asyncio.Event()
        self._content = 0

    async def send_json(self, payload: dict[str, object]) -> None:
        token = payload.get("token")
        content = (
            payload.get("type") == "text"
            and isinstance(token, str)
            and token != ""
            and payload.get("last") is not True
        )
        if content:
            self._content += 1
            if self._content == 2:
                self.holding.set()
                await asyncio.Event().wait()
        self.sent.append(dict(payload))


def _line(marker: str) -> str:
    return f"{marker} {_TAIL}"


def _write_films(directory: Path, english: list[str], french: list[str]) -> None:
    for language, sentences in (("en", english), ("fr", french)):
        document = {
            "source": "local-fixture",
            "fetched_at": "2026-12-02T06:00:00Z",
            "body": {
                "lang": language,
                "chapters": [
                    {
                        "id": "leg-0",
                        "fromName": "Saint-Maur",
                        "toName": "Ajaccio",
                        "section": "opening leg",
                        "text": " ".join(sentences),
                    }
                ],
            },
        }
        path = directory / f"film_chapters.{language}.json"
        path.write_text(json.dumps(document), encoding="utf-8")


def _tokens(frames: list[dict[str, object]]) -> list[str]:
    spoken: list[str] = []
    for frame in frames:
        token = frame.get("token")
        if frame.get("type") == "text" and isinstance(token, str) and token:
            spoken.append(token)
    return spoken


def _session(
    directory: Path,
    *,
    language: str,
    sleeper: ManualSleeper,
    clock: ManualClock,
) -> tuple[CaptainOrchestrator, CaptainRelaySession]:
    orchestrator = CaptainOrchestrator(
        llm=FakeLLMProvider(tokens=["Noted."]),
        caller_salt=CALLER_SALT,
        snapshot_dir=directory,
        language=language,
        load_narration=True,
    )
    session = CaptainRelaySession(
        orchestrator,
        clock=clock,
        sleeper=sleeper,
        words_per_minute=120,
    )
    return orchestrator, session


async def _prime(session: CaptainRelaySession, socket: _Socket, sleeper: ManualSleeper) -> None:
    await session.on_message(
        socket,
        json.dumps({"type": "setup", "callSid": "CA-r2", "from": CALLER_ID}),
    )
    await sleeper.slept.wait()


async def _resume(session: CaptainRelaySession, socket: _Socket, *, language: str) -> None:
    voice = (
        "Continue simplement maintenant."
        if language == "fr"
        else "Please continue the story now."
    )
    await session.on_message(
        socket,
        json.dumps(
            {
                "type": "prompt",
                "voicePrompt": voice,
                "lang": "fr-FR" if language == "fr" else "en-US",
                "last": True,
            }
        ),
    )
    task = session._stream_task
    assert task is not None
    await asyncio.wait_for(task, timeout=5)


def test_relay_lookahead_defaults_to_ten_through_fifteen_seconds() -> None:
    orchestrator = CaptainOrchestrator(
        llm=FakeLLMProvider(tokens=["Noted."]),
        caller_salt=CALLER_SALT,
        snapshot_dir=None,
        load_narration=False,
    )
    try:
        session = CaptainRelaySession(orchestrator)
        assert session._pacer.window.minimum_seconds == 10
        assert session._pacer.window.maximum_seconds == 15
    finally:
        orchestrator.close()


@pytest.mark.asyncio
async def test_paced_stream_rewinds_a_partial_utterance_and_drops_ghosts(
    tmp_path: Path,
) -> None:
    lines = [_line(marker) for marker in _MARKERS]
    _write_films(tmp_path, lines, lines)
    assert estimate_spoken_seconds(lines[0], words_per_minute=120) == pytest.approx(5)
    clock = ManualClock()
    sleeper = ManualSleeper(clock)
    _orchestrator, session = _session(tmp_path, language="en", sleeper=sleeper, clock=clock)
    socket = _Socket()
    try:
        await _prime(session, socket, sleeper)
        assert session._pacer.window.maximum_seconds == 15
        assert 10 <= session._pacer.ahead_seconds <= 15
        assert [chunk.text for chunk in session._pacer.sent] == lines[:3]
        assert session._pacer.pending
        ghost = session._pacer.pending[0].text
        assert ghost == lines[3]
        spoken = _tokens(socket.sent)
        assert spoken == lines[:3]
        assert ghost not in spoken
        frozen = list(socket.sent)
        await session.on_message(
            socket,
            json.dumps({"type": "interrupt", "utteranceUntilInterrupt": "  AMBER, bravo  "}),
        )
        await asyncio.sleep(0)
        assert socket.sent == frozen
        assert ghost not in _tokens(socket.sent)
        cursor = session.orchestrator.narration.cursor
        assert cursor is not None
        assert (cursor.chapter_id, cursor.sentence_index) == ("leg-0", 0)
        await _resume(session, socket, language="en")
        heard = _tokens(socket.sent)
        cue = next(token for token in heard if token.startswith("Resuming from"))
        assert cue == "Resuming from Saint-Maur to Ajaccio."
        assert heard[heard.index(cue) + 1] == lines[0]
        cue_at = heard.index(cue)
        assert ghost not in heard[:cue_at]
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_full_utterance_resumes_on_the_next_sentence_in_french(tmp_path: Path) -> None:
    english = [_line(marker) for marker in _MARKERS]
    french = [f"{marker} {_TAIL}" for marker in _MARKERS_FR]
    _write_films(tmp_path, english, french)
    clock = ManualClock()
    sleeper = ManualSleeper(clock)
    _orchestrator, session = _session(tmp_path, language="fr", sleeper=sleeper, clock=clock)
    socket = _Socket()
    try:
        await _prime(session, socket, sleeper)
        assert [chunk.text for chunk in session._pacer.sent] == french[:3]
        ghost = french[3]
        assert ghost not in _tokens(socket.sent)
        noisy = f"  {french[0].upper()}!!  "
        await session.on_message(
            socket,
            json.dumps({"type": "interrupt", "utteranceUntilInterrupt": noisy}),
        )
        cursor = session.orchestrator.narration.cursor
        assert cursor is not None
        assert (cursor.chapter_id, cursor.sentence_index) == ("leg-0", 1)
        assert ghost not in _tokens(socket.sent)
        await _resume(session, socket, language="fr")
        heard = _tokens(socket.sent)
        cue = next(token for token in heard if token.startswith("Reprise depuis"))
        assert cue == "Reprise depuis Saint-Maur vers Ajaccio."
        assert heard[heard.index(cue) + 1] == french[1]
        assert ghost not in heard[: heard.index(cue)]
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("utterance", ["   ", "zzzz-not-in-the-film"])
async def test_empty_or_unmatched_interrupt_keeps_the_unsent_sentence(
    tmp_path: Path,
    utterance: str,
) -> None:
    lines = [_line(marker) for marker in _MARKERS]
    _write_films(tmp_path, lines, lines)
    clock = ManualClock()
    sleeper = ManualSleeper(clock)
    _orchestrator, session = _session(tmp_path, language="en", sleeper=sleeper, clock=clock)
    socket = _Socket()
    try:
        await _prime(session, socket, sleeper)
        clock.advance(20)  # The welcome greeting is over: the caller is hearing the film.
        frozen = list(socket.sent)
        await session.on_message(
            socket,
            json.dumps({"type": "interrupt", "utteranceUntilInterrupt": utterance}),
        )
        await asyncio.sleep(0)
        assert socket.sent == frozen
        assert lines[3] not in _tokens(socket.sent)
        cursor = session.orchestrator.narration.cursor
        assert cursor is not None
        assert (cursor.chapter_id, cursor.sentence_index) == ("leg-0", 3)
        await _resume(session, socket, language="en")
        heard = _tokens(socket.sent)
        cue = next(token for token in heard if token.startswith("Resuming from"))
        assert heard[heard.index(cue) + 1] == lines[3]
        assert heard[heard.index(cue) + 1] != lines[0]
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_disconnect_cancels_the_pacing_task(tmp_path: Path) -> None:
    lines = [_line(marker) for marker in _MARKERS]
    _write_films(tmp_path, lines, lines)
    clock = ManualClock()
    sleeper = ManualSleeper(clock)
    _orchestrator, session = _session(tmp_path, language="en", sleeper=sleeper, clock=clock)
    socket = _Socket()
    await _prime(session, socket, sleeper)
    task = session._stream_task
    assert task is not None and not task.done()
    spoken = list(socket.sent)
    await session.aclose()
    await asyncio.sleep(0)
    assert task.cancelled() or task.done()
    assert socket.sent == spoken
    assert session._stream_task is None


@pytest.mark.asyncio
async def test_cancelled_inflight_sentence_is_held_until_resume() -> None:
    orchestrator = CaptainOrchestrator(
        llm=FakeLLMProvider(tokens=["Noted."]),
        caller_salt=CALLER_SALT,
        snapshot_dir=FRESH,
        load_narration=True,
    )
    session = CaptainRelaySession(orchestrator)
    socket = _HoldSecondContent()
    ghost = "The leg toward Marigot is short."
    try:
        await session.on_message(
            socket,
            json.dumps({"type": "setup", "callSid": "CA-ghost", "from": CALLER_ID}),
        )
        await asyncio.wait_for(socket.holding.wait(), timeout=2)
        heard = _tokens(socket.sent)
        assert heard == ["The expedition left Saint-Maur."]
        assert ghost not in heard
        await session.on_message(
            socket,
            json.dumps({"type": "interrupt", "utteranceUntilInterrupt": heard[0]}),
        )
        await asyncio.sleep(0)
        assert ghost not in _tokens(socket.sent)
        narration = session.orchestrator.narration
        assert narration is not None
        assert narration.state is NarrationState.PAUSED
        cursor = narration.cursor
        assert cursor is not None
        assert narration.following_cursor(cursor.chapter_id, cursor.sentence_index) is None
        await session.on_message(
            socket,
            json.dumps(
                {
                    "type": "prompt",
                    "voicePrompt": "Where is the boat?",
                    "lang": "en-US",
                    "last": True,
                }
            ),
        )
        task = session._stream_task
        assert task is not None
        await asyncio.wait_for(task, timeout=2)
        heard = _tokens(socket.sent)
        cue = next(index for index, token in enumerate(heard) if token.startswith("Resuming from"))
        assert "near Fort-de-France" in " ".join(heard[:cue])
        assert ghost not in heard[:cue]
        assert heard[cue + 1] == ghost
        assert narration.state is NarrationState.COMPLETED
    finally:
        await session.aclose()
        orchestrator.close()
