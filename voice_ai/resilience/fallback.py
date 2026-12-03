"""Primary LLM, then secondary, then a canned Captain line.

``FallbackLLMProvider.stream`` matches ``voice_ai.app.llm.LLMProvider``:
keyword arguments ``system``, ``user``, ``history``, and ``language``, yielding
spoken text. A timeout or an exception before the first token tries the next
provider. When every provider fails, the Captain speaks a fixed English or
French line. Each choice sets ``ai_transparency`` with ``ai_generated``,
``ai_source``, and ``ai_model``.

Nothing in this module opens a socket. Provider clients, if they use the
network, stay inside the providers they wrap.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Mapping, Sequence

from voice_ai.app.language import canonical_language
from voice_ai.app.llm import (
    DEFAULT_GEMINI_MODEL,
    FakeLLMProvider,
    GeminiLLMProvider,
    LLMProvider,
)
from voice_ai.app.signatures import install_secret_redaction
from voice_ai.app.twiml import SECONDARY_LANGUAGE

logger = logging.getLogger(__name__)
install_secret_redaction(logger)

CANNED_SOURCE = "canned-captain"
CANNED_CAPTAIN_EN = (
    "Captain speaking. I cannot reach the logbook just now. "
    "Please ask me again in a moment."
)
CANNED_CAPTAIN_FR = (
    "Le capitaine à l'appareil. Je n'atteins pas le journal de bord pour le moment. "
    "Redemandez-moi dans un instant."
)

type Transparency = dict[str, bool | str | None]
_END = object()
type _History = Sequence[Mapping[str, str]] | None


class FallbackLLMProvider:
    """Wrap a primary and an optional secondary ``LLMProvider``."""

    def __init__(
        self,
        primary: LLMProvider,
        secondary: LLMProvider | None = None,
        *,
        timeout_seconds: float = 5.0,
        primary_source: str | None = None,
        primary_model: str | None = None,
        secondary_source: str | None = None,
        secondary_model: str | None = None,
    ) -> None:
        if primary is None:
            raise TypeError("primary provider is required")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)):
            raise TypeError("timeout_seconds must be a number")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.timeout_seconds = float(timeout_seconds)
        self._primary = primary
        self._secondary = secondary
        self._primary_labels = describe_provider(
            primary, source=primary_source, model=primary_model
        )
        self._secondary_labels = describe_provider(
            secondary, source=secondary_source, model=secondary_model
        )
        self.ai_transparency: Transparency = {
            "ai_generated": False,
            "ai_source": None,
            "ai_model": None,
        }

    def stream(
        self,
        *,
        system: str,
        user: str,
        history: _History = None,
        language: str | None = None,
    ) -> AsyncIterator[str]:
        """Yield spoken text from the first provider that answers in time."""
        return self._stream(
            system=system,
            user=user,
            history=history,
            language=language,
        )

    async def _stream(
        self,
        *,
        system: str,
        user: str,
        history: _History,
        language: str | None,
    ) -> AsyncIterator[str]:
        chain: tuple[tuple[LLMProvider | None, tuple[str, str]], ...] = (
            (self._primary, self._primary_labels),
            (self._secondary, self._secondary_labels),
        )
        for provider, (source, model) in chain:
            if provider is None:
                continue
            opened = await _open_provider(
                provider,
                system=system,
                user=user,
                history=history,
                language=language,
                timeout_seconds=self.timeout_seconds,
            )
            if opened is None:
                continue
            task, queue, first, agen = opened
            source, model = _answered_by(agen) or (source, model)
            self._remember(generated=True, source=source, model=model)
            try:
                yield first
                async for token in _remaining(queue):
                    yield token
            finally:
                await _cancel_pump(task)
            return
        self._remember(generated=False, source=CANNED_SOURCE, model=None)
        yield canned_captain_reply(language)

    def _remember(self, *, generated: bool, source: str, model: str | None) -> None:
        self.ai_transparency = {
            "ai_generated": generated,
            "ai_source": source,
            "ai_model": model,
        }
        logger.info(
            "llm fallback selected source=%s generated=%s",
            source,
            generated,
        )


def canned_captain_reply(language: str | None) -> str:
    """Fixed Captain line. French when the call language is French, else English."""
    if canonical_language(language) == SECONDARY_LANGUAGE:
        return CANNED_CAPTAIN_FR
    return CANNED_CAPTAIN_EN


def describe_provider(
    provider: object,
    *,
    source: str | None = None,
    model: str | None = None,
) -> tuple[str, str]:
    """Source and model labels for transparency. Explicit labels win."""
    if source is not None or model is not None:
        resolved_source = source or model or "llm"
        resolved_model = model or source or "llm"
        return resolved_source, resolved_model
    if isinstance(provider, GeminiLLMProvider):
        configured = (
            provider.model
            or os.environ.get("GEMINI_MODEL", "").strip()
            or DEFAULT_GEMINI_MODEL
        )
        return "gemini", configured
    if isinstance(provider, FakeLLMProvider):
        return "fake", "fake"
    explicit_source = getattr(provider, "source", None)
    explicit_model = getattr(provider, "model", None)
    if isinstance(explicit_source, str) and explicit_source.strip():
        label = explicit_source.strip()
        if isinstance(explicit_model, str) and explicit_model.strip():
            return label, explicit_model.strip()
        return label, label
    return "llm", "llm"


async def _open_provider(
    provider: object,
    *,
    system: str,
    user: str,
    history: _History,
    language: str | None,
    timeout_seconds: float,
) -> tuple[asyncio.Task[None], asyncio.Queue[object], str, object] | None:
    stream = getattr(provider, "stream", None)
    if stream is None:
        logger.warning("llm provider failed (%s)", _safe_type(provider))
        return None
    try:
        agen = stream(system=system, user=user, history=history, language=language)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - every provider failure fails over
        logger.warning("llm provider failed (%s)", _safe_type(provider))
        return None
    queue: asyncio.Queue[object] = asyncio.Queue()
    task = asyncio.create_task(_pump(agen, queue))
    try:
        item = await asyncio.wait_for(queue.get(), timeout_seconds)
    except TimeoutError:
        logger.warning("llm provider timed out")
        await _cancel_pump(task)
        return None
    except asyncio.CancelledError:
        await _cancel_pump(task)
        raise
    if item is _END or isinstance(item, Exception):
        await _finish_pump(task)
        if isinstance(item, Exception):
            logger.warning("llm provider failed (%s)", type(item).__name__)
        return None
    if not isinstance(item, str):
        await _cancel_pump(task)
        return None
    return task, queue, item, agen


def _answered_by(stream: object) -> tuple[str, str] | None:
    """Labels a routing stream sets at its first token, e.g. ``TieredRouter``."""
    answered = getattr(stream, "answered_by", None)
    if (
        isinstance(answered, tuple)
        and len(answered) == 2
        and all(isinstance(label, str) and label for label in answered)
    ):
        return answered
    return None


async def _pump(agen: AsyncIterator[str], queue: asyncio.Queue[object]) -> None:
    try:
        async for token in agen:
            await queue.put(token)
        await queue.put(_END)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - the queued error selects the next provider
        await queue.put(exc)
    finally:
        await _close_iterator(agen)


async def _remaining(queue: asyncio.Queue[object]) -> AsyncIterator[str]:
    while True:
        item = await queue.get()
        if item is _END or isinstance(item, Exception):
            if isinstance(item, Exception):
                logger.warning("llm provider ended early (%s)", type(item).__name__)
            return
        if isinstance(item, str):
            yield item


async def _close_iterator(agen: AsyncIterator[str]) -> None:
    aclose = getattr(agen, "aclose", None)
    if aclose is None:
        return
    try:
        await aclose()
    except Exception:  # noqa: BLE001 - closing a failed provider must not mask failover
        return


async def _finish_pump(task: asyncio.Task[None]) -> None:
    try:
        await task
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - the provider error was already queued
        return


async def _cancel_pump(task: asyncio.Task[None]) -> None:
    if not task.done():
        task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        return
    except Exception:  # noqa: BLE001 - shutdown must not replace the failover result
        return


def _safe_type(provider: object) -> str:
    return type(provider).__name__
