"""Gemini streaming over httpx.MockTransport. No live network calls."""

from __future__ import annotations

import json

import httpx
import pytest

from voice_ai.app.llm import (
    GeminiLLMProvider,
    LLMConfigurationError,
    LLMResponseError,
    texts_from_gemini_payload,
)


def _sse(chunks: list[dict]) -> str:
    return "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)


def _chunk(text: str, *, thought: bool = False) -> dict:
    part: dict[str, object] = {"text": text}
    if thought:
        part["thought"] = True
    return {"candidates": [{"content": {"parts": [part], "role": "model"}}]}


@pytest.mark.asyncio
async def test_gemini_provider_streams_sse_tokens(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["header"] = request.headers.get("x-goog-api-key")
        seen["body"] = json.loads(request.content.decode())
        payload = _sse(
            [
                _chunk("hidden", thought=True),
                _chunk("Hello "),
                _chunk("there"),
            ]
        )
        return httpx.Response(200, text=payload)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http:
        provider = GeminiLLMProvider(http_client=http)
        tokens = [
            token
            async for token in provider.stream(
                system="Be brief.",
                user="Where are we?",
                history=({"role": "user", "text": "Hello"}, {"role": "model", "text": "Aye."}),
            )
        ]

    assert tokens == ["Hello ", "there"]
    assert seen["header"] == "test-gemini-key"
    url = str(seen["url"])
    assert "gemini-3.5-flash-lite:streamGenerateContent" in url
    assert "alt=sse" in url
    assert "key=" not in url
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["systemInstruction"]["parts"][0]["text"] == "Be brief."
    assert body["contents"][0]["role"] == "user"
    assert body["contents"][-1] == {"role": "user", "parts": [{"text": "Where are we?"}]}


@pytest.mark.asyncio
async def test_gemini_stream_can_be_closed_early(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=_sse([_chunk("one"), _chunk("two"), _chunk("three")]))

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http:
        provider = GeminiLLMProvider(http_client=http)
        stream = provider.stream(system="s", user="u")
        first = await stream.__anext__()
        await stream.aclose()

    assert first == "one"


@pytest.mark.asyncio
async def test_gemini_provider_refuses_to_call_without_an_api_key(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Gemini was called without an API key")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http:
        provider = GeminiLLMProvider(http_client=http)
        with pytest.raises(LLMConfigurationError):
            async for _token in provider.stream(system="s", user="u"):
                pass


@pytest.mark.asyncio
async def test_gemini_error_does_not_echo_the_api_key(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http:
        provider = GeminiLLMProvider(http_client=http)
        with pytest.raises(LLMResponseError) as caught:
            async for _token in provider.stream(system="s", user="u"):
                pass

    assert "test-gemini-key" not in str(caught.value)
    assert "503" in str(caught.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("language", "expected_system"),
    [
        (None, "Be brief."),
        ("en-US", "Be brief. Reply in English."),
        ("fr-FR", "Be brief. Reply in French."),
    ],
)
async def test_gemini_accepts_assistant_history_and_optional_language(
    monkeypatch: pytest.MonkeyPatch,
    language: str | None,
    expected_system: str,
):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content.decode())
        return httpx.Response(200, text=_sse([_chunk("Hi")]))

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http:
        provider = GeminiLLMProvider(http_client=http)
        tokens = [
            token
            async for token in provider.stream(
                system="Be brief.",
                user="Where are we?",
                history=(
                    {"role": "user", "content": "Hello"},
                    {"role": "assistant", "content": "Aye."},
                ),
                language=language,
            )
        ]

    assert tokens == ["Hi"]
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["systemInstruction"]["parts"][0]["text"] == expected_system
    assert body["contents"] == [
        {"role": "user", "parts": [{"text": "Hello"}]},
        {"role": "model", "parts": [{"text": "Aye."}]},
        {"role": "user", "parts": [{"text": "Where are we?"}]},
    ]


def test_thought_parts_are_not_spoken():
    payload = _chunk("secret", thought=True)
    payload["candidates"][0]["content"]["parts"].append({"text": "spoken"})
    assert texts_from_gemini_payload(payload) == ["spoken"]
