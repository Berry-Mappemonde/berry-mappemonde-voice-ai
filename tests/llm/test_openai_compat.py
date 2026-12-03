"""OpenAI-compatible (NVIDIA NIM) streaming over httpx.MockTransport. No network."""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from voice_ai.app.llm import (
    GeminiLLMProvider,
    LLMConfigurationError,
    LLMResponseError,
    ProviderHTTPError,
    parse_retry_after,
)
from voice_ai.llm.openai_compat import (
    DEFAULT_NIM_BASE_URL,
    OpenAICompatProvider,
    chat_messages,
    validate_base_url,
)

KEY = "nvapi-test-secret-key-0001"
MODEL = "nvidia/test-nemotron-model"


def _sse(*chunks: object) -> str:
    lines = [f"data: {json.dumps(chunk)}\n\n" for chunk in chunks]
    return "".join(lines) + "data: [DONE]\n\n"


def _delta(**delta: object) -> dict:
    return {"choices": [{"index": 0, "delta": delta}]}


async def _collect(provider, **kwargs) -> list[str]:
    kwargs.setdefault("system", "Be brief.")
    kwargs.setdefault("user", "Where is the boat?")
    return [token async for token in provider.stream(**kwargs)]


@pytest.fixture(autouse=True)
def _nim_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NVIDIA_API_KEY", KEY)
    monkeypatch.delenv("NIM_BASE_URL", raising=False)


@pytest.mark.asyncio
async def test_streams_content_and_maps_the_request():
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            text=_sse(
                _delta(role="assistant"),
                _delta(reasoning_content="private plan"),
                _delta(content="Aye, "),
                _delta(content="we sail."),
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        provider = OpenAICompatProvider(
            MODEL,
            extra_body={"max_tokens": 160, "model": "other", "stream": False},
            http_client=http,
        )
        tokens = await _collect(
            provider,
            history=(
                {"role": "user", "text": "Hello"},
                {"role": "model", "text": "Captain here."},
                {"role": "system", "content": "ignored"},
                {"role": "assistant", "content": "Ask away."},
            ),
            language="fr-FR",
        )

    assert tokens == ["Aye, ", "we sail."]
    assert seen["url"] == f"{DEFAULT_NIM_BASE_URL}/chat/completions"
    assert seen["auth"] == f"Bearer {KEY}"
    assert seen["body"] == {
        "max_tokens": 160,
        "model": MODEL,
        "stream": True,
        "messages": [
            {"role": "system", "content": "Be brief. Reply in French."},
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Captain here."},
            {"role": "assistant", "content": "Ask away."},
            {"role": "user", "content": "Where is the boat?"},
        ],
    }


@pytest.mark.asyncio
async def test_think_spans_are_never_spoken_even_when_split_across_chunks():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=_sse(
                _delta(content="<thi"),
                _delta(content="nk>secret plan</th"),
                _delta(content="ink>Aye"),
                _delta(content=" captain <"),
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        tokens = await _collect(OpenAICompatProvider(MODEL, http_client=http))

    assert "".join(tokens) == "Aye captain <"
    assert all("secret" not in token for token in tokens)


@pytest.mark.asyncio
async def test_rate_limit_raises_http_error_with_retry_after():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"retry-after": "12"},
            json={"error": {"message": f"quota for {KEY}"}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(ProviderHTTPError) as caught:
            await _collect(OpenAICompatProvider(MODEL, http_client=http))

    assert caught.value.status_code == 429
    assert caught.value.retry_after_s == 12.0
    assert isinstance(caught.value, LLMResponseError)
    assert KEY not in str(caught.value)
    assert "quota" not in str(caught.value)


@pytest.mark.asyncio
async def test_connection_error_is_wrapped_with_its_cause():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(LLMResponseError) as caught:
            await _collect(OpenAICompatProvider(MODEL, http_client=http))

    assert isinstance(caught.value.__cause__, httpx.ConnectError)


@pytest.mark.asyncio
async def test_error_payload_in_stream_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=_sse({"error": {"message": "overloaded"}}))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(LLMResponseError):
            await _collect(OpenAICompatProvider(MODEL, http_client=http))


@pytest.mark.asyncio
async def test_missing_key_never_calls_the_network(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("NVIDIA_API_KEY")
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, text=_sse())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(LLMConfigurationError):
            await _collect(OpenAICompatProvider(MODEL, http_client=http))
    assert calls == []


@pytest.mark.asyncio
async def test_nothing_secret_or_spoken_is_logged(caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.DEBUG)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=_sse(_delta(content="Hidden reply text")))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await _collect(
            OpenAICompatProvider(MODEL, http_client=http), user="Private caller question"
        )

    logged = caplog.text
    for secret in (KEY, "Hidden reply text", "Private caller question"):
        assert secret not in logged


def test_base_url_must_be_https_except_localhost(monkeypatch: pytest.MonkeyPatch):
    assert validate_base_url("https://nim.example.com/v1/") == "https://nim.example.com/v1"
    assert validate_base_url("http://localhost:8000/v1") == "http://localhost:8000/v1"
    for bad in ("http://nim.example.com/v1", "ftp://x/v1", "https://", "https://u:p@x/v1"):
        with pytest.raises(LLMConfigurationError):
            validate_base_url(bad)
    monkeypatch.setenv("NIM_BASE_URL", "http://nim.example.com/v1")
    with pytest.raises(LLMConfigurationError):
        OpenAICompatProvider(MODEL)


def test_chat_messages_without_language_keeps_the_system_prompt():
    assert chat_messages("Sys.", "Hi", None, None) == [
        {"role": "system", "content": "Sys."},
        {"role": "user", "content": "Hi"},
    ]


def test_parse_retry_after_accepts_seconds_and_dates():
    assert parse_retry_after("7") == 7.0
    assert parse_retry_after("1.5") == 1.5
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0.0
    for bad in (None, "", "soon", "-3", "nan", "inf"):
        assert parse_retry_after(bad) is None


@pytest.mark.asyncio
async def test_gemini_http_error_carries_status_and_retry_delay(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")

    def handler(request: httpx.Request) -> httpx.Response:
        assert "/models/gemini-pinned-model:" in str(request.url)
        return httpx.Response(
            429,
            json={
                "error": {
                    "status": "RESOURCE_EXHAUSTED",
                    "details": [{"@type": "RetryInfo", "retryDelay": "21s"}],
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        provider = GeminiLLMProvider(http_client=http, model="gemini-pinned-model")
        with pytest.raises(ProviderHTTPError) as caught:
            await _collect(provider)

    assert caught.value.status_code == 429
    assert caught.value.retry_after_s == 21.0
    assert str(caught.value) == "Gemini stream failed with HTTP 429"


def test_gemini_rejects_an_invalid_pinned_model():
    with pytest.raises(LLMConfigurationError):
        GeminiLLMProvider(model="bad/model")
