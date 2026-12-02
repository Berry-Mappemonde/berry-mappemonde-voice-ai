"""Streaming LLM providers for Conversation Relay.

``LLMProvider.stream`` is an async iterator so a caller can close it and stop
the provider before the reply finishes. VA-4 uses that to cancel speech when
the caller interrupts.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Any, Protocol

import httpx

from voice_ai.app.signatures import install_secret_redaction

logger = logging.getLogger(__name__)
install_secret_redaction(logger)

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent"
_MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

CAPTAIN_SYSTEM_PROMPT = (
    "You are the Captain of the Berry-Mappemonde sailing expedition on a phone call. "
    "Speak in short plain sentences with no markdown. "
    "Never ask for or accept payment, a pledge, or card details. "
    "If a fact is not in the conversation, say you do not have it."
)


class LLMConfigurationError(RuntimeError):
    """The provider is missing configuration and must not call the network."""


class LLMResponseError(RuntimeError):
    """The provider returned a response that cannot be spoken."""


class LLMProvider(Protocol):
    """Token stream used by the Conversation Relay session."""

    def stream(
        self,
        *,
        system: str,
        user: str,
        history: Sequence[Mapping[str, str]] | None = None,
    ) -> AsyncIterator[str]:
        """Yield spoken text pieces. Closing the iterator cancels the provider."""


class FakeLLMProvider:
    """Deterministic provider for tests. Yields ``tokens`` and records prompts."""

    def __init__(self, tokens: Sequence[str] | None = None) -> None:
        self.tokens = list(tokens) if tokens is not None else ["Captain ", "speaking."]
        self.prompts: list[tuple[str, str]] = []

    async def stream(
        self,
        *,
        system: str,
        user: str,
        history: Sequence[Mapping[str, str]] | None = None,
    ) -> AsyncIterator[str]:
        self.prompts.append((system, user))
        for token in self.tokens:
            yield token

    async def aclose(self) -> None:
        return None


class GeminiLLMProvider:
    """Stream Gemini tokens over HTTP. The API key is read from ``GEMINI_API_KEY`` only."""

    def __init__(self, http_client: httpx.AsyncClient | None = None) -> None:
        self._http = http_client
        self._owned: httpx.AsyncClient | None = None

    async def aclose(self) -> None:
        if self._owned is not None:
            await self._owned.aclose()
            self._owned = None

    def _client(self) -> httpx.AsyncClient:
        if self._http is not None:
            return self._http
        if self._owned is None:
            self._owned = httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=60.0))
        return self._owned

    async def stream(
        self,
        *,
        system: str,
        user: str,
        history: Sequence[Mapping[str, str]] | None = None,
    ) -> AsyncIterator[str]:
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise LLMConfigurationError("GEMINI_API_KEY is unset")
        model = _model_id()
        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": _contents(history, user),
        }
        headers = {
            "x-goog-api-key": api_key,
            "content-type": "application/json",
            "accept": "text/event-stream",
        }
        url = _GEMINI_URL.format(model=model)
        client = self._client()
        try:
            async with client.stream(
                "POST",
                url,
                headers=headers,
                params={"alt": "sse"},
                json=payload,
            ) as response:
                if response.status_code != 200:
                    await response.aread()
                    raise LLMResponseError(
                        f"Gemini stream failed with HTTP {response.status_code}"
                    )
                async for line in response.aiter_lines():
                    for text in texts_from_sse_line(line):
                        yield text
        except httpx.HTTPError as exc:
            raise LLMResponseError("Gemini stream failed") from exc


def _model_id() -> str:
    model = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
    if _MODEL_ID.fullmatch(model) is None:
        raise LLMConfigurationError("GEMINI_MODEL is not a valid model id")
    return model


def _contents(history: Sequence[Mapping[str, str]] | None, user: str) -> list[dict[str, Any]]:
    contents: list[dict[str, Any]] = []
    for turn in history or ():
        role = turn.get("role")
        text = turn.get("text")
        if role not in {"user", "model"} or not isinstance(text, str) or not text:
            continue
        contents.append({"role": role, "parts": [{"text": text}]})
    contents.append({"role": "user", "parts": [{"text": user}]})
    return contents


def texts_from_sse_line(line: str) -> list[str]:
    """Pull spoken text out of one Gemini server-sent event line."""
    stripped = line.strip()
    if not stripped.startswith("data:"):
        return []
    data = stripped[5:].strip()
    if not data or data == "[DONE]":
        return []
    try:
        payload = json.loads(data)
    except json.JSONDecodeError:
        return []
    return texts_from_gemini_payload(payload)


def texts_from_gemini_payload(payload: object) -> list[str]:
    """Return spoken text parts. Thought summaries are skipped and never yielded."""
    if not isinstance(payload, dict):
        return []
    if "error" in payload:
        raise LLMResponseError("Gemini stream returned an error payload")
    texts: list[str] = []
    candidates = payload.get("candidates") or []
    if not isinstance(candidates, list):
        return []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        content = candidate.get("content") or {}
        if not isinstance(content, dict):
            continue
        parts = content.get("parts") or []
        if not isinstance(parts, list):
            continue
        for part in parts:
            if not isinstance(part, dict) or part.get("thought") is True:
                continue
            text = part.get("text")
            if isinstance(text, str) and text:
                texts.append(text)
    return texts
