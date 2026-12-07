"""The relay logs the real voice's speaking rate on barge-in, as counts only."""

from __future__ import annotations

import asyncio
import json
import logging

import pytest

from tests.orchestrator.conftest import CALLER_ID
from voice_ai.orchestrator import relay
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.orchestrator.relay import CaptainRelaySession
from voice_ai.speech_timing import parse_samples

HEARD = "Saint-Maur sits on the Loire, and we left it at dawn"


class _HeldSocket:
    """Holds the story mid-flight after its first sentence, as a slow phone line would."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.gate = asyncio.Event()

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)
        if payload.get("last") is True:
            await self.gate.wait()


def _timing_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("speech timing")]


@pytest.mark.asyncio
async def test_story_barge_in_logs_counts_and_never_the_words(
    orchestrator: CaptainOrchestrator, caplog: pytest.LogCaptureFixture
) -> None:
    session = CaptainRelaySession(orchestrator)
    socket = _HeldSocket()
    try:
        await session.on_message(
            socket, json.dumps({"type": "setup", "callSid": "CA-timing", "from": CALLER_ID})
        )
        for _ in range(50):
            if session._narrating:
                break
            await asyncio.sleep(0)
        assert session._narrating
        with caplog.at_level(logging.INFO, logger=relay.logger.name):
            await session.on_message(
                socket,
                json.dumps(
                    {
                        "type": "interrupt",
                        "utteranceUntilInterrupt": HEARD,
                        "durationUntilInterruptMs": "3600",
                    }
                ),
            )
    finally:
        await session.aclose()
    lines = _timing_lines(caplog)
    assert lines == [f"speech timing lang=en narrating=1 chars={len(HEARD)} words=12 ms=3600"]
    assert "Saint" not in lines[0] and "Loire" not in lines[0]
    # The report reads back exactly what the relay wrote.
    [sample] = parse_samples(lines)
    assert (sample.narrating, sample.chars, sample.words, sample.ms) == (True, len(HEARD), 12, 3600)


@pytest.mark.parametrize(
    ("message", "logged"),
    [
        ({"durationUntilInterruptMs": 1500}, True),
        ({"durationUntilInterruptMs": 1500.4}, True),
        ({}, False),
        ({"durationUntilInterruptMs": "soon"}, False),
        ({"durationUntilInterruptMs": True}, False),
        ({"durationUntilInterruptMs": 0}, False),
        ({"durationUntilInterruptMs": -20}, False),
        ({"durationUntilInterruptMs": "nan"}, False),
        ({"durationUntilInterruptMs": "inf"}, False),
        ({"durationUntilInterruptMs": None}, False),
        ({"durationUntilInterruptMs": 10**400}, False),
    ],
)
def test_only_a_positive_finite_duration_is_logged(
    caplog: pytest.LogCaptureFixture, message: dict, logged: bool
) -> None:
    with caplog.at_level(logging.INFO, logger=relay.logger.name):
        relay._log_speech_timing(message, "Hello there", "fr", narrating=False)
    lines = _timing_lines(caplog)
    assert bool(lines) is logged
    if logged:
        assert lines[0] == "speech timing lang=fr narrating=0 chars=11 words=2 ms=1500"


@pytest.mark.parametrize("heard", ["", "   ", "…"])
def test_nothing_heard_logs_nothing(caplog: pytest.LogCaptureFixture, heard: str) -> None:
    with caplog.at_level(logging.INFO, logger=relay.logger.name):
        relay._log_speech_timing({"durationUntilInterruptMs": 900}, heard, "en", narrating=True)
    assert not _timing_lines(caplog)


@pytest.mark.asyncio
async def test_a_broken_timing_line_never_breaks_barge_in(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("diagnostics failed")

    monkeypatch.setattr(relay, "_log_speech_timing", explode)
    session = CaptainRelaySession(orchestrator)
    socket = _HeldSocket()
    try:
        await session.on_message(
            socket, json.dumps({"type": "setup", "callSid": "CA-timing-2", "from": CALLER_ID})
        )
        for _ in range(50):
            if session._narrating:
                break
            await asyncio.sleep(0)
        await session.on_message(
            socket,
            json.dumps({"type": "interrupt", "utteranceUntilInterrupt": HEARD, "durationUntilInterruptMs": 900}),
        )
        # The story still rewinds to the interrupted sentence.
        assert session._resume_after_answer is True
    finally:
        await session.aclose()
