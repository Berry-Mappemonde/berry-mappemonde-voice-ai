"""The relay speaks the bulletin and stores the voice report without the model."""

from __future__ import annotations

import json

import pytest

from voice_ai.app.llm import FakeLLMProvider
from voice_ai.narrative.voice_report import PENDING_MODERATION, VOICE_REPORT_SECONDS
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.orchestrator.relay import CaptainRelaySession


class _Socket:
    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []

    async def send_json(self, payload: dict[str, object]) -> None:
        self.sent.append(payload)


def _texts(socket: _Socket) -> list[str]:
    return [str(item["token"]) for item in socket.sent if item.get("type") == "text"]


async def _prompt(session: CaptainRelaySession, socket: _Socket, voice: str) -> None:
    await session.on_message(
        socket,
        json.dumps({"type": "prompt", "voicePrompt": voice, "last": True}),
    )


@pytest.mark.asyncio
async def test_coastal_bulletin_does_not_call_the_model(
    orchestrator: CaptainOrchestrator, fake_llm: FakeLLMProvider
) -> None:
    session = CaptainRelaySession(orchestrator)
    session._welcome_menu = True
    session.preferences = {}
    socket = _Socket()
    await _prompt(session, socket, "Coastal bulletin, please.")
    assert fake_llm.calls == []
    assert session._welcome_menu is False
    assert any("coastal bulletin" in text.casefold() for text in _texts(socket))
    await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "2"}))
    assert session._stream_task is None


@pytest.mark.asyncio
async def test_coastal_bulletin_names_the_coast_from_the_port(
    orchestrator: CaptainOrchestrator, fake_llm: FakeLLMProvider
) -> None:
    session = CaptainRelaySession(orchestrator)
    socket = _Socket()
    await _prompt(session, socket, "Coastal bulletin for Calvi.")
    assert fake_llm.calls == []
    assert any("corsica" in text.casefold() for text in _texts(socket))


@pytest.mark.asyncio
async def test_voice_report_is_stored_pending_moderation(
    orchestrator: CaptainOrchestrator, fake_llm: FakeLLMProvider
) -> None:
    session = CaptainRelaySession(orchestrator)
    socket = _Socket()
    await _prompt(session, socket, "I want to leave a voice report.")
    assert fake_llm.calls == []
    stored = session.voice_reports.pending()
    assert len(stored) == 1
    assert stored[0].duration_seconds == VOICE_REPORT_SECONDS
    assert stored[0].status == PENDING_MODERATION
    assert stored[0].language == "en"
    assert "voice report" in stored[0].transcript.casefold()
    assert any("moderation" in text.casefold() for text in _texts(socket))


@pytest.mark.asyncio
async def test_spanish_bulletin_and_french_report(
    orchestrator: CaptainOrchestrator, fake_llm: FakeLLMProvider
) -> None:
    session = CaptainRelaySession(orchestrator)
    socket = _Socket()
    await _prompt(session, socket, "Quiero el boletín costero.")
    assert any("boletín" in text.casefold() or "boletin" in text.casefold() for text in _texts(socket))
    await _prompt(session, socket, "Je laisse un rapport vocal.")
    assert fake_llm.calls == []
    reports = session.voice_reports.pending()
    assert len(reports) == 1
    assert reports[0].language == "fr"
    assert reports[0].status == PENDING_MODERATION
