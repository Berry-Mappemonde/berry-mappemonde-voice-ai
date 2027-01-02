"""Azure and Nebius: the two providers real callers use. No network."""

from __future__ import annotations

import asyncio
import json
import logging
import time

import httpx
import pytest

from voice_ai.app.llm import GeminiLLMProvider
from voice_ai.llm import (
    TieredRouter,
    UnavailableProvider,
    build_llm_from_env,
    outer_timeout_seconds,
)
from voice_ai.naviguide_ext.transparency import attach_ai_transparency, is_ai_generated_source
from voice_ai.resilience.fallback import (
    CANNED_CAPTAIN_EN,
    CANNED_CAPTAIN_FR,
    FallbackLLMProvider,
)

RESERVE = "deepseek-ai/DeepSeek-V4.1-Flash-1017-fast"
GPT_OSS = "openai/gpt-oss-120b"
CHAIN = f"azure:deepseek-v4-flash,nebius:{RESERVE}"
AZURE_KEY = "test-azure-key"
NEBIUS_KEY = "test-nebius-key"
ENV = {"LLM_CHAIN": CHAIN, "AZURE_API_KEY": AZURE_KEY, "NEBIUS_API_KEY": NEBIUS_KEY}
AZURE_HOST = "berry-mappemonde-ai-fr.services.ai.azure.com"
NEBIUS_HOST = "api.tokenfactory.eu-south1.nebius.com"
CALLER_WORDS = "Private caller question"


@pytest.fixture(autouse=True)
def _keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AZURE_API_KEY", AZURE_KEY)
    monkeypatch.setenv("NEBIUS_API_KEY", NEBIUS_KEY)


def sse(*deltas: dict) -> httpx.Response:
    lines = [f"data: {json.dumps({'choices': [{'delta': d}]})}\n\n" for d in deltas]
    return httpx.Response(200, text="".join(lines) + "data: [DONE]\n\n")


def router_with(handler, env: dict[str, str] = ENV) -> TieredRouter:
    router = build_llm_from_env(env)
    assert isinstance(router, TieredRouter)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    for slot in router.slots:
        slot.provider._http = client
    return router


async def speak(provider, language: str = "en-US") -> list[str]:
    fallback = FallbackLLMProvider(provider, timeout_seconds=outer_timeout_seconds(provider))
    return [
        text
        async for text in fallback.stream(system="Sys.", user=CALLER_WORDS, language=language)
    ]


@pytest.mark.asyncio
async def test_azure_answers_first_with_the_documented_request():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return sse({"content": "Aye."})

    assert await speak(router_with(handler)) == ["Aye."]
    [request] = seen
    assert str(request.url) == f"https://{AZURE_HOST}/openai/v1/chat/completions"
    assert request.headers["api-key"] == AZURE_KEY
    assert "authorization" not in request.headers
    body = json.loads(request.content)
    assert body["model"] == "deepseek-v4-flash"
    assert body["stream"] is True
    assert body["reasoning_effort"] == "none"
    assert "thinking" not in body


@pytest.mark.asyncio
async def test_nebius_answers_when_azure_fails_with_the_documented_request():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == AZURE_HOST:
            return httpx.Response(503)
        seen.append(request)
        return sse({"content": "Aye."})

    assert await speak(router_with(handler)) == ["Aye."]
    [request] = seen
    assert str(request.url) == f"https://{NEBIUS_HOST}/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {NEBIUS_KEY}"
    assert "api-key" not in request.headers
    body = json.loads(request.content)
    assert body["model"] == RESERVE
    assert body["reasoning_effort"] == "none"


@pytest.mark.parametrize("field", ["reasoning_content", "reasoning"])
@pytest.mark.asyncio
async def test_reasoning_fields_are_never_spoken(field: str):
    def handler(request: httpx.Request) -> httpx.Response:
        return sse({field: "secret plan"}, {"content": "Aye."})

    assert await speak(router_with(handler)) == ["Aye."]


@pytest.mark.parametrize(
    ("language", "line"), [("en-US", CANNED_CAPTAIN_EN), ("fr-FR", CANNED_CAPTAIN_FR)]
)
@pytest.mark.asyncio
async def test_both_failing_gives_the_safe_reply_at_once(language: str, line: str):
    router = router_with(lambda request: httpx.Response(500))
    started = time.perf_counter()
    assert await speak(router, language) == [line]
    assert time.perf_counter() - started < 1.0


@pytest.mark.parametrize(
    "env",
    [
        {"LLM_CHAIN": CHAIN},
        {**ENV, "LLM_CHAIN": f"azure:deepseek-v4-flash,,nebius:{RESERVE}"},
        {**ENV, "LLM_CHAIN": "azure:"},
        {
            **ENV,
            "LLM_CHAIN": "azure:deepseek-v4-flash",
            "AZURE_BASE_URL": "http://azure.example.com",
        },
    ],
    ids=["no-keys", "malformed", "no-model", "insecure-url"],
)
@pytest.mark.asyncio
async def test_an_unusable_live_chain_never_falls_back_to_gemini(
    env: dict[str, str], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    async def gemini_must_not_run(self, **kwargs):
        raise AssertionError("Gemini was called for a live chain")
        yield ""

    monkeypatch.setattr(GeminiLLMProvider, "stream", gemini_must_not_run)
    provider = build_llm_from_env(env)
    assert not isinstance(provider, GeminiLLMProvider)
    assert await speak(provider) == [CANNED_CAPTAIN_EN]
    assert "safe reply" in caplog.text


def test_development_providers_are_dropped_from_a_live_chain(caplog: pytest.LogCaptureFixture):
    env = {**ENV, "LLM_CHAIN": f"gemini,{CHAIN},nim:some/model", "NVIDIA_API_KEY": "test-nim"}
    router = build_llm_from_env(env)
    assert isinstance(router, TieredRouter)
    assert [slot.source for slot in router.slots] == ["azure", "nebius"]
    assert "gemini and nim entries skipped" in caplog.text


@pytest.mark.parametrize(
    ("missing", "left"), [("AZURE_API_KEY", "nebius"), ("NEBIUS_API_KEY", "azure")]
)
def test_one_missing_key_keeps_the_other_provider(
    missing: str, left: str, caplog: pytest.LogCaptureFixture
):
    router = build_llm_from_env({k: v for k, v in ENV.items() if k != missing})
    assert isinstance(router, TieredRouter)
    assert [slot.source for slot in router.slots] == [left]
    assert f"{missing} is unset" in caplog.text


def test_keys_alone_change_nothing_until_llm_chain_is_set():
    env = {k: v for k, v in ENV.items() if k != "LLM_CHAIN"}
    assert type(build_llm_from_env(env)) is GeminiLLMProvider


def test_the_azure_url_can_be_overridden_and_errors_name_the_setting(
    caplog: pytest.LogCaptureFixture,
):
    router = build_llm_from_env({**ENV, "AZURE_BASE_URL": "https://azure.example.com/v1/"})
    assert router.slots[0].provider.base_url == "https://azure.example.com/v1"
    build_llm_from_env({**ENV, "AZURE_BASE_URL": "http://azure.example.com"})
    assert "AZURE_BASE_URL must use https" in caplog.text


@pytest.mark.asyncio
async def test_each_nebius_model_uses_its_own_european_url_and_reasoning_level():
    seen: dict[str, tuple[str, str]] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen[body["model"]] = (request.url.host, body["reasoning_effort"])
        return httpx.Response(503)

    env = {**ENV, "LLM_CHAIN": f"nebius:{RESERVE},nebius:{GPT_OSS}"}
    await speak(router_with(handler, env))
    assert seen == {
        RESERVE: ("api.tokenfactory.eu-south1.nebius.com", "none"),
        GPT_OSS: ("api.tokenfactory.eu-north1.nebius.com", "low"),
    }


@pytest.mark.parametrize(
    "model", ["nvidia/Nemotron-3.5-Super-VL", "deepseek-ai/DeepSeek-V4.1-Flash-1017"]
)
def test_a_nebius_model_outside_europe_is_never_used(
    model: str, caplog: pytest.LogCaptureFixture
):
    router = build_llm_from_env({**ENV, "LLM_CHAIN": f"azure:deepseek-v4-flash,nebius:{model}"})
    assert isinstance(router, TieredRouter)
    assert [slot.source for slot in router.slots] == ["azure"]
    assert "nebius entry skipped" in caplog.text


@pytest.mark.parametrize(
    "chunks",
    [
        ["analysis", "We need to answer.", "assistantfinal", "Aye."],
        ["ana", "lysisWe need to answer."],
        ["commentary to the user"],
        ["<|channel|>analysis<|message|>We need to answer."],
        ["<", "|channel|>analysis"],
        ["assistant", "analysis", "We need to answer."],
        ["assistantcommentary to the user"],
    ],
    ids=["plain", "split", "commentary", "markers", "split-marker", "role", "role-2"],
)
@pytest.mark.asyncio
async def test_raw_gpt_oss_reasoning_gives_the_safe_reply_instead(chunks: list[str]):
    env = {**ENV, "LLM_CHAIN": f"nebius:{GPT_OSS}"}
    router = router_with(lambda r: sse(*({"content": c} for c in chunks)), env)
    assert await speak(router) == [CANNED_CAPTAIN_EN]


@pytest.mark.asyncio
async def test_a_channel_change_inside_a_gpt_oss_reply_stops_it():
    env = {**ENV, "LLM_CHAIN": f"nebius:{GPT_OSS}"}
    chunks = ["Aye.", " We plan.", "assistant", "final", "Secret."]
    router = router_with(lambda r: sse(*({"content": c} for c in chunks)), env)
    assert "Secret." not in "".join(await speak(router))


@pytest.mark.parametrize("chunks", [["a", "nchor is up."], ["Analysis", " done."], ["an"]])
@pytest.mark.asyncio
async def test_normal_gpt_oss_text_is_spoken_in_full(chunks: list[str]):
    env = {**ENV, "LLM_CHAIN": f"nebius:{GPT_OSS}"}
    router = router_with(
        lambda r: sse({"reasoning": "secret plan"}, *({"content": c} for c in chunks)), env
    )
    assert "".join(await speak(router)) == "".join(chunks)


@pytest.mark.asyncio
async def test_a_hanging_provider_is_skipped_after_three_callers():
    azure_calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal azure_calls
        if request.url.host == AZURE_HOST:
            azure_calls += 1
            await asyncio.sleep(30)
        return sse({"content": "Aye."})

    router = router_with(handler, {**ENV, "LLM_FIRST_TOKEN_TIMEOUT_S": "0.1"})
    for _ in range(3):
        assert await speak(router) == ["Aye."]
    started = time.perf_counter()
    assert await speak(router) == ["Aye."]
    assert time.perf_counter() - started < 0.1
    assert azure_calls == 3


@pytest.mark.asyncio
async def test_logs_hold_no_key_and_no_words(caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.DEBUG)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == AZURE_HOST:
            return httpx.Response(401, json={"error": {"message": f"{AZURE_KEY} {CALLER_WORDS}"}})
        return sse({"reasoning_content": "secret plan"}, {"content": "Spoken reply"})

    await speak(router_with(handler))
    assert "provider=azure" in caplog.text
    for forbidden in (AZURE_KEY, NEBIUS_KEY, CALLER_WORDS, "secret plan", "Spoken reply"):
        assert forbidden not in caplog.text


@pytest.mark.parametrize("source", ["azure", "nebius"])
def test_answers_are_labelled_as_ai(source: str):
    assert is_ai_generated_source(source)


@pytest.mark.parametrize(
    ("source", "model"),
    [("azure", "deepseek-v4-flash"), ("nebius", "some/other-model")],
)
def test_transparency_keeps_the_exact_model_id(source: str, model: str):
    turn = {"text": "Aye.", "source": source, "engine": source, "model": model}
    labelled = attach_ai_transparency(turn)
    assert (labelled["ai_generated"], labelled["ai_source"], labelled["ai_model"]) == (
        True,
        source,
        model,
    )


@pytest.mark.parametrize("raw", ['"azure:deepseek-v4-flash"', "azure deepseek-v4-flash"])
def test_a_mistyped_live_chain_never_builds_gemini(raw: str):
    provider = build_llm_from_env({**ENV, "LLM_CHAIN": raw})
    assert isinstance(provider, UnavailableProvider)


def test_live_chain_timeout_covers_both_complete_replies():
    router = build_llm_from_env(ENV)
    assert isinstance(router, TieredRouter)
    assert router.reply_timeout_s == 7.5
    assert outer_timeout_seconds(router) == 16.0


@pytest.mark.asyncio
async def test_an_unfinished_azure_fragment_is_replaced_by_the_nebius_reply():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == AZURE_HOST:
            fragment = {"choices": [{"delta": {"content": "Discard this fragment. "}}]}
            return httpx.Response(200, text=f"data: {json.dumps(fragment)}\n\n")
        return sse({"content": "Réponse de secours."})

    spoken = "".join(await speak(router_with(handler), "fr-FR"))
    assert spoken == "Réponse de secours."
    assert "Discard" not in spoken


@pytest.mark.asyncio
async def test_blank_text_does_not_count_as_a_first_word():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == AZURE_HOST:
            blank = {"choices": [{"delta": {"content": "\n\n"}}]}
            return httpx.Response(200, text=f"data: {json.dumps(blank)}\n\ndata: [DONE]\n\n")
        return sse({"content": "\n"}, {"content": "Aye."})

    assert "".join(await speak(router_with(handler))).strip() == "Aye."


@pytest.mark.parametrize(
    "chunks", [["plan</think>Aye."], ["</th", "ink>Aye."]], ids=["one-chunk", "split-tag"]
)
@pytest.mark.asyncio
async def test_a_closing_tag_alone_is_not_spoken(chunks: list[str]):
    assert "".join(await speak(router_with(lambda r: sse(*({"content": c} for c in chunks))))) == (
        "Aye."
    )
