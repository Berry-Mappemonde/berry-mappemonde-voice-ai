"""Streaming chat completions from an OpenAI-compatible endpoint.

Used for Azure, Nebius, and NVIDIA NIM. The key is read from ``api_key_env`` on
each call. Nothing in this module logs the key, the prompt, the reply, or a
response body.
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit

import httpx

from voice_ai.app.llm import (
    LLMConfigurationError,
    LLMResponseError,
    ProviderHTTPError,
    retry_after_seconds,
    system_instruction,
    turn_text,
)

DEFAULT_NIM_BASE_URL = "https://integrate.api.nvidia.com/v1"
NIM_BASE_URL_ENV = "NIM_BASE_URL"
NVIDIA_API_KEY_ENV = "NVIDIA_API_KEY"

# The request shape this provider owns. Extra body keys cannot replace them.
_RESERVED_BODY_KEYS = frozenset({"model", "messages", "stream"})
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_THINK_OPEN = "<think>"
_THINK_CLOSE = "</think>"
_REASONING_FIELDS = ("reasoning_content", "reasoning")


class OpenAICompatProvider:
    """``LLMProvider`` over ``POST {base_url}/chat/completions`` with ``stream: true``.

    ``api_key_header`` other than ``authorization`` carries the bare key, as Azure's
    ``api-key`` does. ``base_url_env`` only names the setting in errors. ``on_reasoning``
    is called, without the text, when a reply carries hidden reasoning,
    ``on_finish`` with the reason the host gives for the end of the reply, and
    ``on_usage`` with the token counts when the host sends them.
    """

    def __init__(
        self,
        model: str,
        *,
        source: str = "nim",
        base_url: str | None = None,
        extra_body: Mapping[str, Any] | None = None,
        api_key_env: str = NVIDIA_API_KEY_ENV,
        api_key_header: str = "authorization",
        base_url_env: str = NIM_BASE_URL_ENV,
        on_reasoning: Callable[[], None] | None = None,
        on_finish: Callable[[str], None] | None = None,
        on_usage: Callable[[Mapping[str, Any]], None] | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        if not isinstance(model, str) or not model.strip():
            raise LLMConfigurationError("model id is required")
        self.model = model.strip()
        self.source = source
        configured = base_url
        if configured is None:
            configured = os.environ.get(NIM_BASE_URL_ENV, "").strip() or DEFAULT_NIM_BASE_URL
        self.base_url = validate_base_url(configured, base_url_env)
        self.extra_body = {
            key: value
            for key, value in dict(extra_body or {}).items()
            if key not in _RESERVED_BODY_KEYS
        }
        self._api_key_env = api_key_env
        self._api_key_header = api_key_header
        self.on_reasoning = on_reasoning
        self.on_finish = on_finish
        self.on_usage = on_usage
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
            self._owned = httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=30.0))
        return self._owned

    def request_body(
        self,
        *,
        system: str,
        user: str,
        history: Sequence[Mapping[str, str]] | None,
        language: str | None,
    ) -> dict[str, Any]:
        """JSON body for one turn. Public so tests can check the mapping."""
        return {
            **self.extra_body,
            "model": self.model,
            "messages": chat_messages(system, user, history, language),
            "stream": True,
        }

    async def stream(
        self,
        *,
        system: str,
        user: str,
        history: Sequence[Mapping[str, str]] | None = None,
        language: str | None = None,
    ) -> AsyncIterator[str]:
        api_key = os.environ.get(self._api_key_env, "").strip()
        if not api_key:
            raise LLMConfigurationError(f"{self._api_key_env} is unset")
        body = self.request_body(system=system, user=user, history=history, language=language)
        bearer = self._api_key_header == "authorization"
        headers = {
            self._api_key_header: f"Bearer {api_key}" if bearer else api_key,
            "content-type": "application/json",
            "accept": "text/event-stream",
        }
        url = f"{self.base_url}/chat/completions"
        think = _ThinkFilter()
        guard = _GptOssGuard() if "gpt-oss" in self.model.lower() else None
        try:
            async with self._client().stream(
                "POST", url, headers=headers, json=body
            ) as response:
                if response.status_code != 200:
                    await response.aread()
                    raise ProviderHTTPError(
                        f"{self.source} stream failed with HTTP {response.status_code}",
                        status_code=response.status_code,
                        retry_after_s=retry_after_seconds(response),
                    )
                complete = False
                async for line in response.aiter_lines():
                    payload = _sse_payload(line)
                    if payload is _DONE:
                        complete = True
                        break
                    reasoning = _has_reasoning(payload)
                    for text in texts_from_openai_payload(payload):
                        spoken = think.feed(text)
                        if guard is not None:
                            spoken = guard.feed(spoken)
                        reasoning = reasoning or think.dropped
                        if spoken:
                            yield spoken
                    if reasoning and self.on_reasoning is not None:
                        self.on_reasoning()
                    finish = _finish_reason(payload)
                    if finish == "stop":
                        complete = True
                    if self.on_finish is not None and finish is not None:
                        self.on_finish(finish)
                    usage = payload.get("usage") if isinstance(payload, dict) else None
                    if self.on_usage is not None and isinstance(usage, dict):
                        self.on_usage(usage)
                if self.source in {"azure", "nebius"} and not complete:
                    raise LLMResponseError("live reply ended before the final event")
                tail = think.flush()
                if guard is not None:
                    tail = guard.feed(tail) + guard.flush()
                if tail:
                    yield tail
        except httpx.HTTPError as exc:
            raise LLMResponseError(f"{self.source} stream failed") from exc


def validate_base_url(value: str, setting: str = NIM_BASE_URL_ENV) -> str:
    """Return ``value`` without a trailing slash. https only, http for localhost."""
    parts = urlsplit(value.strip())
    host = (parts.hostname or "").lower()
    if not host or parts.query or parts.fragment or parts.username or parts.password:
        raise LLMConfigurationError(f"{setting} is not a valid base URL")
    if parts.scheme == "https" or (parts.scheme == "http" and host in _LOCAL_HOSTS):
        return value.strip().rstrip("/")
    raise LLMConfigurationError(f"{setting} must use https")


def chat_messages(
    system: str,
    user: str,
    history: Sequence[Mapping[str, str]] | None,
    language: str | None,
) -> list[dict[str, str]]:
    """System, prior turns, then the current utterance, in OpenAI roles."""
    messages = [{"role": "system", "content": system_instruction(system, language)}]
    for turn in history or ():
        role = turn.get("role")
        if role in {"model", "assistant"}:
            role = "assistant"
        elif role != "user":
            continue
        text = turn_text(turn)
        if text is not None:
            messages.append({"role": role, "content": text})
    messages.append({"role": "user", "content": user})
    return messages


_DONE = object()


def _sse_payload(line: str) -> object:
    stripped = line.strip()
    if not stripped.startswith("data:"):
        return None
    data = stripped[5:].strip()
    if data == "[DONE]":
        return _DONE
    if not data:
        return None
    try:
        return json.loads(data)
    except json.JSONDecodeError:
        return None


def texts_from_openai_payload(payload: object) -> list[str]:
    """``choices[].delta.content`` strings. Reasoning fields are never returned."""
    if not isinstance(payload, dict):
        return []
    if "error" in payload:
        raise LLMResponseError("stream returned an error payload")
    choices = payload.get("choices")
    if not isinstance(choices, list):
        return []
    texts: list[str] = []
    for choice in choices:
        delta = choice.get("delta") if isinstance(choice, dict) else None
        content = delta.get("content") if isinstance(delta, dict) else None
        if isinstance(content, str) and content:
            texts.append(content)
    return texts


def _has_reasoning(payload: object) -> bool:
    """Whether a chunk carries reasoning text, or usage that counts reasoning tokens."""
    if not isinstance(payload, dict):
        return False
    usage = payload.get("usage")
    details = usage.get("completion_tokens_details") if isinstance(usage, dict) else None
    if isinstance(details, dict) and details.get("reasoning_tokens"):
        return True
    choices = payload.get("choices")
    for choice in choices if isinstance(choices, list) else ():
        delta = choice.get("delta") if isinstance(choice, dict) else None
        if isinstance(delta, dict) and any(delta.get(field) for field in _REASONING_FIELDS):
            return True
    return False


def _finish_reason(payload: object) -> str | None:
    choices = payload.get("choices") if isinstance(payload, dict) else None
    for choice in choices if isinstance(choices, list) else ():
        reason = choice.get("finish_reason") if isinstance(choice, dict) else None
        if isinstance(reason, str):
            return reason
    return None


class _ThinkFilter:
    """Drop ``<think>…</think>`` spans, including tags split across chunks.

    Reasoning models can put their thinking in ``content``. It must never be
    spoken to a caller. Some prompt templates open the span themselves, so only
    ``</think>`` arrives: the tag and the text just before it are dropped, but
    text already passed on in earlier chunks cannot be taken back. That is why
    reasoning is switched off in the request. ``dropped`` is true once real
    reasoning text was seen.
    """

    def __init__(self) -> None:
        self._inside = False
        self._pending = ""
        self._seen_text = False
        self.dropped = False

    def feed(self, text: str) -> str:
        buffer = self._pending + text
        self._pending = ""
        out = ""
        while buffer:
            close = buffer.find(_THINK_CLOSE)
            start = -1 if self._inside else buffer.find(_THINK_OPEN)
            if close >= 0 and (start < 0 or close < start):
                hidden = buffer[:close] if self._inside else out + buffer[:close]
                if hidden.strip() or (not self._inside and self._seen_text):
                    self.dropped = True
                if not self._inside:
                    out = ""
                self._inside = False
                buffer = buffer[close + len(_THINK_CLOSE):]
                continue
            if start >= 0:
                out += buffer[:start]
                self._inside = True
                buffer = buffer[start + len(_THINK_OPEN):]
                continue
            keep = _partial_suffix(buffer, _THINK_CLOSE)
            if not self._inside:
                keep = max(keep, _partial_suffix(buffer, _THINK_OPEN))
            passed = buffer[: len(buffer) - keep]
            if not self._inside:
                out += passed
            elif passed.strip():
                self.dropped = True
            self._pending = buffer[len(buffer) - keep:] if keep else ""
            break
        self._seen_text = self._seen_text or bool(out.strip())
        return out

    def flush(self) -> str:
        """Text held back as a possible tag start, when the stream ends outside a span."""
        pending, self._pending = self._pending, ""
        return "" if self._inside else pending


class _GptOssGuard:
    """Stop a gpt-oss reply whose raw reasoning reaches the spoken text.

    gpt-oss always reasons. The host should move that to its own field. If its
    parser fails, the reply starts with the channel name (``analysis`` or
    ``commentary``, perhaps after ``assistant``), or holds a ``<|…|>`` marker or
    ``assistantfinal``. The error makes the router try the
    next provider, or the Captain gives the safe reply.
    """

    _STARTS = ("analysis", "commentary", "assistantanalysis", "assistantcommentary")
    _CHANGE = "assistantfinal"

    def __init__(self) -> None:
        self._held = ""
        self._started = False
        self._recent = ""

    def feed(self, text: str) -> str:
        recent = self._recent + text
        self._recent = recent[-len(self._CHANGE):]
        if "<|" in text or self._CHANGE in recent:
            raise LLMResponseError("the reply holds raw reasoning")
        if self._started:
            return text
        self._held += text
        start = self._held.lstrip()
        if start.startswith(self._STARTS):
            raise LLMResponseError("the reply holds raw reasoning")
        if any(name.startswith(start) for name in self._STARTS):
            return ""  # too short to tell yet
        self._started = True
        return self.flush()

    def flush(self) -> str:
        held, self._held = self._held, ""
        return held


def _partial_suffix(text: str, tag: str) -> int:
    """Length of the longest suffix of ``text`` that starts ``tag``."""
    for size in range(min(len(text), len(tag) - 1), 0, -1):
        if tag.startswith(text[-size:]):
            return size
    return 0
