"""Exercise the caller's talk cycles with no sockets, credentials or real-time sleeps."""

import asyncio
import json
import re

import pytest

from tests.orchestrator.conftest import CALLER_SALT
from voice_ai.app.llm import FakeLLMProvider, LLMResponseError
from voice_ai.llm import RouteSlot, TieredRouter
from voice_ai.orchestrator import CaptainOrchestrator
from voice_ai.orchestrator.holding import CONTINUATION, INTRODUCTIONS
from voice_ai.orchestrator.relay import CaptainRelaySession
from voice_ai.orchestrator.speech import SpeechBuffer
from voice_ai.resilience import canned_captain_reply


@pytest.mark.parametrize("lang", ["en", "fr"])
def test_holding_passages_describe_the_expedition(lang):
    assert "Saint-Maur" in CONTINUATION[lang]
    for line in (*INTRODUCTIONS[lang], CONTINUATION[lang]):
        assert not re.search(r"school|class|exchange|[ée]cole|[ée]change", line, re.IGNORECASE)
        if lang == "fr":
            assert "territoires d'outre-mer" in line


class Playback:
    """Model the ConversationRelay queue. Only a preemptible cycle may be replaced."""

    def __init__(self):
        self.queue = []
        self.partial = ""
        self.preemptible = False
        self.second = asyncio.Event()

    async def send_json(self, frame):
        if frame["type"] != "text":
            return
        if self.preemptible:
            self.queue.clear()
        self.partial += frame["token"]
        if frame["last"]:
            self.preemptible = frame.get("preemptible", False)
            if "Berry-Mappemonde" in self.partial or self.partial in CONTINUATION.values():
                assert frame["interruptible"] and frame["preemptible"] is False
            self.queue.append(self.partial)
            self.partial = ""
            if len(self.queue) == 2:
                self.second.set()


def session(model):
    return CaptainRelaySession(
        CaptainOrchestrator(llm=model, caller_salt=CALLER_SALT, load_narration=False)
    )


async def ask(call, socket, lang="en"):
    question = "Pourquoi ce projet ?" if lang == "fr" else "Why this project?"
    await call.on_message(
        socket, json.dumps({"type": "prompt", "voicePrompt": question, "lang": lang})
    )
    return call._stream_task


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
async def test_fast_answer_is_next_in_queue_while_entire_intro_is_still_playing(lang):
    socket = Playback()
    reply = "Voici le projet." if lang == "fr" else "Here is the project."

    class Immediate:
        async def stream(self, **kwargs):
            assert socket.queue[0] in INTRODUCTIONS[lang]
            assert kwargs["language"].startswith(lang)
            yield reply

    call = session(Immediate())
    try:
        previous = None
        for _ in range(3):
            await asyncio.wait_for(await ask(call, socket, lang), 1)
            intro, answer = socket.queue
            assert intro in INTRODUCTIONS[lang] and intro != previous
            assert answer == reply
            assert call.history[-1]["content"] == reply
            previous = intro
            socket.queue.clear()
    finally:
        await call.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("interrupt", [False, True])
async def test_second_passage_then_reply_or_caller_interrupt(monkeypatch, interrupt):
    socket = Playback()
    release = asyncio.Event()
    closed = asyncio.Event()

    class Slow:
        async def stream(self, **kwargs):
            try:
                await release.wait()
                yield "La réponse."
            finally:
                closed.set()

    monkeypatch.setattr("voice_ai.orchestrator.relay.estimate_spoken_seconds", lambda *a, **k: 0)
    call = session(Slow())
    try:
        task = await ask(call, socket, "fr")
        await asyncio.wait_for(socket.second.wait(), 1)
        first, second = socket.queue
        assert first in INTRODUCTIONS["fr"] and second == CONTINUATION["fr"]
        if interrupt:
            await call.on_message(
                socket, json.dumps({"type": "interrupt", "utteranceUntilInterrupt": second[:27]})
            )
            assert task.cancelled() and closed.is_set()
            assert len(call.history) == 1 and call.history[0]["role"] == "user"
            assert socket.queue == [first, second]
        else:
            release.set()
            await asyncio.wait_for(task, 1)
            assert socket.queue == [first, second, "La réponse."]
    finally:
        await call.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
@pytest.mark.parametrize("failure", ["timeout", "markup", "routing"])
async def test_incomplete_turn_always_queues_a_localized_fallback(
    monkeypatch, lang, failure, caplog
):
    class Failing:
        async def stream(self, **kwargs):
            if failure == "timeout":
                await asyncio.Future()
            yield "https://example.org"

    def broken(*args, **kwargs):
        raise ValueError("sensitive example")

    socket = Playback()
    call = session(Failing())
    if failure == "routing":
        monkeypatch.setattr(call.orchestrator, "_retrieve", broken)
    monkeypatch.setattr("voice_ai.orchestrator.relay._MODEL_DEADLINE_S", 0.05)
    try:
        await asyncio.wait_for(await ask(call, socket, lang), 1)
        assert socket.queue == [call._previous_intro, canned_captain_reply(lang)]
        assert "sensitive example" not in caplog.text
    finally:
        await call.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["error", "stalled", "both"])
async def test_broken_azure_answer_is_discarded_before_nebius_speaks(failure):
    class Unfinished:
        async def stream(self, **kwargs):
            yield "Discard this fragment. "
            if failure == "stalled":
                await asyncio.Future()
            raise LLMResponseError("interrupted stream")

    reserve = FakeLLMProvider(["Réponse de secours."]) if failure != "both" else Unfinished()
    router = TieredRouter(
        [RouteSlot(Unfinished(), "azure", "primary"), RouteSlot(reserve, "nebius", "reserve")],
        first_token_timeout_s=1,
        reply_timeout_s=0.05,
    )
    call = session(router)
    socket = Playback()
    try:
        await asyncio.wait_for(await ask(call, socket, "fr"), 1)
        expected = canned_captain_reply("fr") if failure == "both" else "Réponse de secours."
        assert socket.queue == [call._previous_intro, expected]
        assert "Discard" not in str(call.history)
        if failure != "both":
            assert call.orchestrator.fallback.ai_transparency["ai_source"] == "nebius"
    finally:
        await call.aclose()


def test_territories_are_spoken_consistently_even_across_token_boundaries():
    buffer = SpeechBuffer("fr-FR")
    words = "Relier le Berry aux territoires ultramarins français."
    assert "".join(buffer.feed(c) for c in words) + buffer.finish() == (
        "Relier le Berry aux territoires d'outre-mer français."
    )
