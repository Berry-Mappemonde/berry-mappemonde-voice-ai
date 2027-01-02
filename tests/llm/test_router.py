"""TieredRouter over real providers on fake httpx transports. No network, fake clock."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable

import httpx
import pytest

from voice_ai.app.llm import GeminiLLMProvider, LLMResponseError
from voice_ai.llm import (
    CircuitBreaker,
    OpenAICompatProvider,
    ProviderUnavailable,
    RouteSlot,
    TieredRouter,
    outer_timeout_seconds,
)
from voice_ai.naviguide_ext.transparency import is_ai_generated_source
from voice_ai.resilience import CANNED_CAPTAIN_EN, CANNED_SOURCE, FallbackLLMProvider

GEMINI_KEY = "test-gemini-key"
NIM_KEY = "test-nvidia-api-key"
GEMINI_MODEL = "gemini-3.5-flash-lite"
NIM_MODEL = "nvidia/test-nemotron-model"
USER_TEXT = "Private caller question"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Body(httpx.AsyncByteStream):
    """Response body that can stall or break, and records whether it was closed."""

    def __init__(
        self,
        chunks: list[str],
        *,
        stall_before: int | None = None,
        fail_before: int | None = None,
    ) -> None:
        self.chunks = chunks
        self.stall_before = stall_before
        self.fail_before = fail_before
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for index, chunk in enumerate(self.chunks):
            if index == self.stall_before:
                await asyncio.sleep(3600)
            if index == self.fail_before:
                raise httpx.ReadError("connection dropped")
            yield chunk.encode()

    async def aclose(self) -> None:
        self.closed = True


def gemini_sse(*texts: str) -> list[str]:
    return [
        "data: "
        + json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]})
        + "\n\n"
        for text in texts
    ]


def nim_sse(*texts: str) -> list[str]:
    chunks = [
        "data: " + json.dumps({"choices": [{"delta": {"content": text}}]}) + "\n\n"
        for text in texts
    ]
    return [*chunks, "data: [DONE]\n\n"]


type Script = Callable[[httpx.Request], httpx.Response]


class Upstream:
    """One fake transport for both hosts. Each host follows its own script."""

    def __init__(self, gemini: Script, nim: Script) -> None:
        self.scripts = {"generativelanguage.googleapis.com": gemini,
                        "integrate.api.nvidia.com": nim}
        self.calls = {"gemini": 0, "nim": 0}

    def handler(self, request: httpx.Request) -> httpx.Response:
        name = "gemini" if "googleapis" in request.url.host else "nim"
        self.calls[name] += 1
        return self.scripts[request.url.host](request)


def ok(chunks: list[str]) -> Script:
    return lambda request: httpx.Response(200, stream=Body(chunks))


def status(code: int, headers: dict[str, str] | None = None) -> Script:
    return lambda request: httpx.Response(code, headers=headers, json={"error": {}})


@pytest.fixture(autouse=True)
def _keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", GEMINI_KEY)
    monkeypatch.setenv("NVIDIA_API_KEY", NIM_KEY)
    monkeypatch.delenv("NIM_BASE_URL", raising=False)


@pytest.fixture
def clock() -> Clock:
    return Clock()


async def make_router(
    upstream: Upstream, clock: Clock, *, timeout: float = 0.2
) -> tuple[TieredRouter, httpx.AsyncClient]:
    client = httpx.AsyncClient(transport=httpx.MockTransport(upstream.handler))
    slots = [
        RouteSlot(
            provider=GeminiLLMProvider(http_client=client, model=GEMINI_MODEL),
            source="gemini",
            model=GEMINI_MODEL,
            breaker=CircuitBreaker(clock=clock),
        ),
        RouteSlot(
            provider=OpenAICompatProvider(NIM_MODEL, http_client=client),
            source="nim",
            model=NIM_MODEL,
            breaker=CircuitBreaker(clock=clock),
        ),
    ]
    return TieredRouter(slots, first_token_timeout_s=timeout), client


async def ask(router: TieredRouter) -> tuple[list[str], tuple[str, str] | None]:
    stream = router.stream(system="Be brief.", user=USER_TEXT, language="en-US")
    tokens = [token async for token in stream]
    return tokens, stream.answered_by


def outcomes(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage().split("provider=", 1)[1]
        for record in caplog.records
        if record.getMessage().startswith("llm attempt ")
    ]


@pytest.mark.asyncio
async def test_gemini_answers_first_and_nim_is_never_called(
    clock: Clock, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.INFO, logger="voice_ai.llm.router")
    upstream = Upstream(ok(gemini_sse("Aye, ", "captain.")), ok(nim_sse("no")))
    router, client = await make_router(upstream, clock)
    async with client:
        tokens, answered = await ask(router)
    assert tokens == ["Aye, ", "captain."]
    assert answered == ("gemini", GEMINI_MODEL)
    assert upstream.calls == {"gemini": 1, "nim": 0}
    [line] = outcomes(caplog)
    assert line.startswith(f"gemini model={GEMINI_MODEL} ms=") and line.endswith("outcome=ok")


@pytest.mark.asyncio
async def test_first_token_timeout_falls_through_and_closes_the_slow_response(
    clock: Clock, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.INFO, logger="voice_ai.llm.router")
    slow = Body(gemini_sse("late"), stall_before=0)
    upstream = Upstream(lambda request: httpx.Response(200, stream=slow),
                        ok(nim_sse("Still ", "here.")))
    router, client = await make_router(upstream, clock, timeout=0.05)
    async with client:
        tokens, answered = await asyncio.wait_for(ask(router), 2)
    assert tokens == ["Still ", "here."]
    assert answered == ("nim", NIM_MODEL)
    assert slow.closed
    lines = outcomes(caplog)
    assert lines[0].endswith("outcome=timeout")
    assert lines[1].startswith(f"nim model={NIM_MODEL}") and lines[1].endswith("outcome=ok")
    assert router.slots[0].breaker.failures == 1


@pytest.mark.asyncio
async def test_429_retry_after_skips_gemini_until_it_expires(
    clock: Clock, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.INFO, logger="voice_ai.llm.router")
    upstream = Upstream(status(429, {"retry-after": "30"}), ok(nim_sse("Aye.")))
    router, client = await make_router(upstream, clock)
    async with client:
        _, answered = await ask(router)
        assert answered == ("nim", NIM_MODEL)
        assert outcomes(caplog)[0].endswith("outcome=http_429")

        clock.now += 29
        _, answered = await ask(router)
        assert answered == ("nim", NIM_MODEL)
        assert upstream.calls["gemini"] == 1
        assert outcomes(caplog)[2] == f"gemini model={GEMINI_MODEL} ms=0 outcome=skipped_retry_after"

        upstream.scripts["generativelanguage.googleapis.com"] = ok(gemini_sse("Back."))
        clock.now += 2
        tokens, answered = await ask(router)
    assert tokens == ["Back."]
    assert answered == ("gemini", GEMINI_MODEL)
    assert upstream.calls["gemini"] == 2


@pytest.mark.asyncio
async def test_breaker_opens_after_three_failures_then_half_opens_after_60s(
    clock: Clock, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.INFO, logger="voice_ai.llm.router")
    upstream = Upstream(status(503), ok(nim_sse("Aye.")))
    router, client = await make_router(upstream, clock)
    breaker = router.slots[0].breaker
    async with client:
        for _ in range(3):
            _, answered = await ask(router)
            assert answered == ("nim", NIM_MODEL)
        assert breaker.state == "open"
        assert upstream.calls["gemini"] == 3

        clock.now += 59
        await ask(router)
        assert upstream.calls["gemini"] == 3
        assert outcomes(caplog)[-2].endswith("outcome=skipped_breaker")

        clock.now += 1
        assert breaker.state == "half_open"
        await ask(router)  # the trial fails: open for another 60 s
        assert upstream.calls["gemini"] == 4
        assert breaker.state == "open"

        clock.now += 60
        upstream.scripts["generativelanguage.googleapis.com"] = ok(gemini_sse("Back."))
        _, answered = await ask(router)
    assert answered == ("gemini", GEMINI_MODEL)
    assert breaker.state == "closed"
    assert breaker.failures == 0


def test_half_open_admits_one_trial_at_a_time(clock: Clock):
    breaker = CircuitBreaker(clock=clock)
    for _ in range(3):
        assert breaker.acquire() is None
        breaker.record_failure(breaker.openings)
    assert breaker.acquire() == "skipped_breaker"
    clock.now += 60
    assert breaker.acquire() is None
    assert breaker.acquire() == "skipped_breaker"
    breaker.release(breaker.openings)
    assert breaker.acquire() is None
    breaker.record_success(breaker.openings)
    assert breaker.state == "closed"


@pytest.mark.asyncio
async def test_mid_stream_error_after_first_token_is_not_retried(
    clock: Clock, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.INFO, logger="voice_ai.llm.router")
    broken = Body(gemini_sse("Aye, ", "never"), fail_before=1)
    upstream = Upstream(lambda request: httpx.Response(200, stream=broken), ok(nim_sse("no")))
    router, client = await make_router(upstream, clock)
    received: list[str] = []
    async with client:
        stream = router.stream(system="s", user=USER_TEXT)
        with pytest.raises(LLMResponseError):
            async for token in stream:
                received.append(token)
    assert received == ["Aye, "]
    assert stream.answered_by == ("gemini", GEMINI_MODEL)
    assert upstream.calls == {"gemini": 1, "nim": 0}
    assert broken.closed
    assert router.slots[0].breaker.failures == 1
    assert any("outcome=connect_error" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_barge_in_during_first_token_wait_cancels_cleanly(
    clock: Clock, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.INFO, logger="voice_ai.llm.router")
    slow = Body(gemini_sse("late"), stall_before=0)
    upstream = Upstream(lambda request: httpx.Response(200, stream=slow), ok(nim_sse("no")))
    router, client = await make_router(upstream, clock, timeout=5.0)
    breaker = router.slots[0].breaker
    async with client:
        stream = router.stream(system="s", user=USER_TEXT)
        waiting = asyncio.create_task(stream.__anext__())
        await asyncio.sleep(0.05)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        await stream.aclose()
        await asyncio.sleep(0)
        pending = asyncio.all_tasks() - {asyncio.current_task()}
    assert pending == set()
    assert slow.closed
    assert stream.answered_by is None
    assert (breaker.state, breaker.failures) == ("closed", 0)
    assert upstream.calls == {"gemini": 1, "nim": 0}
    assert outcomes(caplog)[-1].endswith("outcome=cancelled")


@pytest.mark.asyncio
async def test_barge_in_on_a_half_open_trial_gives_the_slot_back(clock: Clock):
    slow = Body(gemini_sse("late"), stall_before=0)
    upstream = Upstream(lambda request: httpx.Response(200, stream=slow), ok(nim_sse("no")))
    router, client = await make_router(upstream, clock, timeout=5.0)
    breaker = router.slots[0].breaker
    for _ in range(3):
        breaker.record_failure(breaker.openings)
    clock.now += 60
    async with client:
        stream = router.stream(system="s", user=USER_TEXT)
        waiting = asyncio.create_task(stream.__anext__())
        await asyncio.sleep(0.05)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        await stream.aclose()
    assert breaker.state == "half_open"
    assert breaker.failures == 3
    assert breaker.acquire() is None  # the trial slot is free again


@pytest.mark.asyncio
async def test_barge_in_after_the_first_word_of_a_trial_gives_the_slot_back(clock: Clock):
    upstream = Upstream(ok(gemini_sse("Aye, ", "more")), ok(nim_sse("Reserve.")))
    router, client = await make_router(upstream, clock)
    breaker = router.slots[0].breaker
    for _ in range(3):
        breaker.record_failure(breaker.openings)
    clock.now += 60
    async with client:
        stream = router.stream(system="s", user=USER_TEXT)
        assert await stream.__anext__() == "Aye, "
        await stream.aclose()
        assert breaker.state == "half_open"
        assert await ask(router) == (["Aye, ", "more"], ("gemini", GEMINI_MODEL))
    assert breaker.state == "closed"


@pytest.mark.asyncio
async def test_a_provider_that_stalls_mid_reply_ends_the_reply_and_opens_the_breaker(
    clock: Clock,
):
    upstream = Upstream(
        lambda r: httpx.Response(200, stream=Body(gemini_sse("Aye, ", "x"), stall_before=1)),
        ok(nim_sse("Reserve.")),
    )
    router, client = await make_router(upstream, clock, timeout=0.05)
    async with client:
        for _ in range(3):
            async with asyncio.timeout(1):
                with pytest.raises(LLMResponseError):
                    await ask(router)
        assert await ask(router) == (["Reserve."], ("nim", NIM_MODEL))
    assert upstream.calls["gemini"] == 3


@pytest.mark.parametrize("stall_before", [0, 1], ids=["no-word", "after-first-word"])
@pytest.mark.asyncio
async def test_callers_who_speak_into_a_long_silence_still_open_the_breaker(
    clock: Clock, stall_before: int
):
    upstream = Upstream(
        lambda r: httpx.Response(
            200, stream=Body(gemini_sse("Aye, ", "x"), stall_before=stall_before)
        ),
        ok(nim_sse("Reserve.")),
    )
    router, client = await make_router(upstream, clock, timeout=0.4)
    async with client:
        for _ in range(3):
            turn = asyncio.create_task(ask(router))
            await asyncio.sleep(0.3)
            turn.cancel()
            with pytest.raises(asyncio.CancelledError):
                await turn
        assert router.slots[0].breaker.state == "open"


def test_an_older_reply_ending_well_does_not_close_an_open_breaker(clock: Clock):
    breaker = CircuitBreaker(clock=clock)
    openings = breaker.openings
    for _ in range(3):
        breaker.record_failure(openings)
    breaker.record_success(openings)
    assert breaker.state == "open"
    clock.now += 60
    assert breaker.acquire() is None
    breaker.record_success(breaker.openings)
    assert breaker.state == "closed"


@pytest.mark.parametrize("ending", ["well", "with-an-error", "hang-up"])
@pytest.mark.asyncio
async def test_an_older_reply_does_not_decide_for_the_half_open_trial(clock: Clock, ending: str):
    fail_before = 2 if ending == "with-an-error" else None
    older = Body(gemini_sse("Old, ", "reply", "."), fail_before=fail_before)
    trial = Body(gemini_sse("Trial, ", "reply"))
    replies = [
        httpx.Response(200, stream=older),
        *(httpx.Response(500) for _ in range(3)),
        httpx.Response(200, stream=trial),
    ]
    upstream = Upstream(lambda request: replies.pop(0), ok(nim_sse("Reserve.")))
    router, client = await make_router(upstream, clock)
    breaker = router.slots[0].breaker
    async with client:
        older_stream = router.stream(system="s", user=USER_TEXT)
        assert await older_stream.__anext__() == "Old, "
        for _ in range(3):
            await ask(router)
        clock.now += 60
        trial_stream = router.stream(system="s", user=USER_TEXT)
        assert await trial_stream.__anext__() == "Trial, "

        if ending == "hang-up":
            await older_stream.aclose()
        elif ending == "with-an-error":
            with pytest.raises(LLMResponseError):
                [token async for token in older_stream]
        else:
            assert [token async for token in older_stream] == ["reply", "."]

        assert breaker.state == "half_open"
        assert await ask(router) == (["Reserve."], ("nim", NIM_MODEL))  # one trial at a time
        assert [token async for token in trial_stream] == ["reply"]
        assert breaker.state == "closed"


@pytest.mark.asyncio
async def test_an_older_reply_ending_well_does_not_replace_the_trial(clock: Clock):
    replies = [
        httpx.Response(200, stream=Body(gemini_sse("Old, ", "reply"))),
        *(httpx.Response(500) for _ in range(4)),
    ]
    upstream = Upstream(lambda request: replies.pop(0), ok(nim_sse("Reserve.")))
    router, client = await make_router(upstream, clock)
    breaker = router.slots[0].breaker
    async with client:
        older_stream = router.stream(system="s", user=USER_TEXT)
        await older_stream.__anext__()
        for _ in range(3):
            await ask(router)
        clock.now += 60
        assert [token async for token in older_stream] == ["reply"]
        assert breaker.state == "half_open"
        await ask(router)  # the trial fails, so one failure is enough to open it again
        assert breaker.state == "open"


@pytest.mark.asyncio
async def test_a_quick_barge_in_after_the_first_word_keeps_the_failure_count(clock: Clock):
    upstream = Upstream(ok(gemini_sse("Aye, ", "more")), ok(nim_sse("no")))
    router, client = await make_router(upstream, clock)
    breaker = router.slots[0].breaker
    breaker.record_failure(breaker.openings)
    breaker.record_failure(breaker.openings)
    async with client:
        stream = router.stream(system="s", user=USER_TEXT)
        await stream.__anext__()
        await stream.aclose()
        assert breaker.failures == 2
        await ask(router)
        assert breaker.failures == 0


@pytest.mark.asyncio
async def test_close_mid_stream_after_commit_closes_without_a_failure(clock: Clock):
    body = Body(gemini_sse("Aye, ", "more", "and more"))
    upstream = Upstream(lambda request: httpx.Response(200, stream=body), ok(nim_sse("no")))
    router, client = await make_router(upstream, clock)
    breaker = router.slots[0].breaker
    async with client:
        stream = router.stream(system="s", user=USER_TEXT)
        assert await stream.__anext__() == "Aye, "
        await stream.aclose()
    assert body.closed
    assert (breaker.state, breaker.failures) == ("closed", 0)
    assert upstream.calls == {"gemini": 1, "nim": 0}


@pytest.mark.asyncio
async def test_every_provider_failing_raises_provider_unavailable(clock: Clock):
    upstream = Upstream(status(500), status(502))
    router, client = await make_router(upstream, clock)
    async with client:
        with pytest.raises(ProviderUnavailable):
            await ask(router)


@pytest.mark.asyncio
async def test_transparency_labels_name_the_provider_that_answered(clock: Clock):
    upstream = Upstream(status(503), ok(nim_sse("Aye.")))
    router, client = await make_router(upstream, clock)
    fallback = FallbackLLMProvider(router, timeout_seconds=outer_timeout_seconds(router))
    async with client:
        tokens = [t async for t in fallback.stream(system="s", user=USER_TEXT)]
        assert tokens == ["Aye."]
        assert fallback.ai_transparency == {
            "ai_generated": True,
            "ai_source": "nim",
            "ai_model": NIM_MODEL,
        }
        assert is_ai_generated_source("nim")

        upstream.scripts["generativelanguage.googleapis.com"] = ok(gemini_sse("Hello."))
        gemini_tokens = [t async for t in fallback.stream(system="s", user=USER_TEXT)]
        assert gemini_tokens == ["Hello."]
        assert fallback.ai_transparency["ai_source"] == "gemini"
        assert fallback.ai_transparency["ai_model"] == GEMINI_MODEL

        upstream.scripts["generativelanguage.googleapis.com"] = status(500)
        upstream.scripts["integrate.api.nvidia.com"] = status(500)
        canned = [t async for t in fallback.stream(system="s", user=USER_TEXT)]
    assert canned == [CANNED_CAPTAIN_EN]
    assert fallback.ai_transparency == {
        "ai_generated": False,
        "ai_source": CANNED_SOURCE,
        "ai_model": None,
    }


@pytest.mark.asyncio
async def test_logs_hold_no_keys_prompts_or_replies(
    clock: Clock, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.DEBUG)
    upstream = Upstream(status(429, {"retry-after": "5"}), ok(nim_sse("Secret reply words")))
    router, client = await make_router(upstream, clock)
    async with client:
        await ask(router)
    for forbidden in (GEMINI_KEY, NIM_KEY, USER_TEXT, "Secret reply words", "Be brief."):
        assert forbidden not in caplog.text


def test_outer_timeout_covers_every_router_attempt(clock: Clock):
    router = TieredRouter(
        [
            RouteSlot(provider=object(), source="gemini", model=GEMINI_MODEL),  # type: ignore[arg-type]
            RouteSlot(provider=object(), source="nim", model=NIM_MODEL),  # type: ignore[arg-type]
        ],
        first_token_timeout_s=3.0,
    )
    assert outer_timeout_seconds(router) == 7.0
    assert outer_timeout_seconds(GeminiLLMProvider()) == 5.0
