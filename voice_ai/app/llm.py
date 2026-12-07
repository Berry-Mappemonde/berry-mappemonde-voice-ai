"""Streaming LLM providers for Conversation Relay.

``LLMProvider.stream`` is an async iterator so a caller can close it and stop
the provider before the reply finishes. ``history`` and ``language`` are
optional so existing callers keep working. History rows may be
``{"role": "user"|"assistant", "content": ...}`` or the Gemini shape
``{"role": "user"|"model", "text": ...}``.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import time
from collections.abc import AsyncIterator, Mapping, Sequence
from email.utils import parsedate_to_datetime
from typing import Any, Protocol

import httpx

from voice_ai.app.signatures import install_secret_redaction
from voice_ai.app.twiml import PRIMARY_LANGUAGE, SECONDARY_LANGUAGE

logger = logging.getLogger(__name__)
install_secret_redaction(logger)

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent"
_MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

# Library prompt for ``RelaySession`` only. The served Captain uses
# ``voice_ai.persona.prompts.system_prompt``.
CAPTAIN_SYSTEM_PROMPT = (
    "You are the Captain of the Berry-Mappemonde sailing expedition on a phone call. "
    "Speak in short plain sentences with no markdown. "
    "Never ask for or accept payment, a pledge, or card details. "
    "If a fact is not in the conversation, say you do not have it."
)

_LANGUAGE_LINES = {
    PRIMARY_LANGUAGE: "Reply in English.",
    SECONDARY_LANGUAGE: "Reply in French.",
}


class LLMConfigurationError(RuntimeError):
    """The provider is missing configuration and must not call the network."""


class LLMResponseError(RuntimeError):
    """The provider returned a response that cannot be spoken."""


class ProviderHTTPError(LLMResponseError):
    """A provider answered with a non-200 status.

    ``retry_after_s`` is the server's back-off hint in seconds, when it sent
    one. The message names the status only, never the response body.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int,
        retry_after_s: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after_s = retry_after_s


class LLMProvider(Protocol):
    """Token stream used by the Conversation Relay session."""

    def stream(
        self,
        *,
        system: str,
        user: str,
        history: Sequence[Mapping[str, str]] | None = None,
        language: str | None = None,
    ) -> AsyncIterator[str]:
        """Yield spoken text pieces. Closing the iterator cancels the provider.

        ``history`` is the prior turns only; ``user`` is the current utterance.
        ``language`` is a BCP-47 tag such as ``en-US`` or ``fr-FR``.
        """


class FakeLLMProvider:
    """Deterministic provider for tests. Yields ``tokens`` and records prompts."""

    def __init__(self, tokens: Sequence[str] | None = None) -> None:
        self.tokens = list(tokens) if tokens is not None else ["Captain ", "speaking."]
        self.prompts: list[tuple[str, str]] = []
        self.calls: list[dict[str, object]] = []

    async def stream(
        self,
        *,
        system: str,
        user: str,
        history: Sequence[Mapping[str, str]] | None = None,
        language: str | None = None,
    ) -> AsyncIterator[str]:
        self.prompts.append((system, user))
        self.calls.append(
            {
                "system": system,
                "user": user,
                "history": None if history is None else [dict(turn) for turn in history],
                "language": language,
            }
        )
        for token in self.tokens:
            yield token

    async def aclose(self) -> None:
        return None


class GeminiLLMProvider:
    """Stream Gemini tokens over HTTP. The API key is read from ``GEMINI_API_KEY`` only.

    ``model`` pins the model id. ``None`` reads ``GEMINI_MODEL`` on each call.
    """

    def __init__(
        self,
        http_client: httpx.AsyncClient | None = None,
        *,
        model: str | None = None,
    ) -> None:
        if model is not None and _MODEL_ID.fullmatch(model) is None:
            raise LLMConfigurationError("Gemini model is not a valid model id")
        self.model = model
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
        language: str | None = None,
    ) -> AsyncIterator[str]:
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise LLMConfigurationError("GEMINI_API_KEY is unset")
        model = self.model or _model_id()
        payload = {
            "systemInstruction": {"parts": [{"text": system_instruction(system, language)}]},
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
                    raise ProviderHTTPError(
                        f"Gemini stream failed with HTTP {response.status_code}",
                        status_code=response.status_code,
                        retry_after_s=retry_after_seconds(response),
                    )
                async for line in response.aiter_lines():
                    for text in texts_from_sse_line(line):
                        yield text
        except httpx.HTTPError as exc:
            raise LLMResponseError("Gemini stream failed") from exc


def retry_after_seconds(response: httpx.Response) -> float | None:
    """Back-off hint from ``Retry-After`` or a Google ``RetryInfo.retryDelay``.

    Accepts delta seconds or an HTTP date in the header. The body is parsed
    only for the delay and is never logged.
    """
    header = parse_retry_after(response.headers.get("retry-after"))
    if header is not None:
        return header
    try:
        payload = response.json()
    except (ValueError, httpx.ResponseNotRead):
        return None
    error = payload.get("error") if isinstance(payload, dict) else None
    details = error.get("details") if isinstance(error, dict) else None
    for detail in details if isinstance(details, list) else ():
        delay = detail.get("retryDelay") if isinstance(detail, dict) else None
        if isinstance(delay, str) and delay.endswith("s"):
            seconds = _non_negative_float(delay[:-1])
            if seconds is not None:
                return seconds
    return None


def parse_retry_after(value: str | None) -> float | None:
    """Seconds from a ``Retry-After`` value: delta seconds or an HTTP date."""
    if value is None or not value.strip():
        return None
    seconds = _non_negative_float(value.strip())
    if seconds is not None:
        return seconds
    try:
        when = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    return max(0.0, when.timestamp() - time.time())


def _non_negative_float(text: str) -> float | None:
    try:
        number = float(text)
    except ValueError:
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return number


def _model_id() -> str:
    model = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
    if _MODEL_ID.fullmatch(model) is None:
        raise LLMConfigurationError("GEMINI_MODEL is not a valid model id")
    return model


def system_instruction(system: str, language: str | None) -> str:
    """System prompt plus the reply-language line for ``language``."""
    line = _LANGUAGE_LINES.get(language or "")
    if line is None or system.endswith(line):
        return system
    return f"{system} {line}"


def _gemini_role(role: object) -> str | None:
    if role == "user":
        return "user"
    if role in {"assistant", "model"}:
        return "model"
    return None


def turn_text(turn: Mapping[str, str]) -> str | None:
    """Text of one history row, from ``text`` or ``content``."""
    for key in ("text", "content"):
        value = turn.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _contents(history: Sequence[Mapping[str, str]] | None, user: str) -> list[dict[str, Any]]:
    contents: list[dict[str, Any]] = []
    for turn in history or ():
        role = _gemini_role(turn.get("role"))
        text = turn_text(turn)
        if role is None or text is None:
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
