"""Ordered LLM chain with first-token failover and per-provider circuit breakers.

``TieredRouter.stream`` tries each provider in order until one yields a first
token within ``first_token_timeout_s``. Live calls set ``reply_timeout_s`` to
keep a partial answer private until it finishes. A stall can then fail over
without speaking two different answers. Other clients still stream immediately.

Each attempt logs one info line with the provider label, model id, elapsed
milliseconds, and an outcome. Prompts, replies, keys, and bodies are never
logged.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field

import httpx

from voice_ai.app.llm import LLMProvider, LLMResponseError, ProviderHTTPError
from voice_ai.app.signatures import install_secret_redaction

logger = logging.getLogger(__name__)
install_secret_redaction(logger)

DEFAULT_FIRST_TOKEN_TIMEOUT_S = 3.0
BREAKER_FAILURE_THRESHOLD = 3
BREAKER_COOLDOWN_S = 60.0
MAX_RETRY_AFTER_S = 300.0

SKIPPED_BREAKER = "skipped_breaker"
SKIPPED_RETRY_AFTER = "skipped_retry_after"

type Clock = Callable[[], float]
type _History = Sequence[Mapping[str, str]] | None


class ProviderUnavailable(LLMResponseError):
    """Every provider in the chain was skipped or failed before a first token."""


class UnavailableProvider:
    """Fails at once, so the caller hears the safe reply and no other model is used."""

    source = "unavailable"
    model = "unavailable"

    async def stream(self, **_: object) -> AsyncIterator[str]:
        raise ProviderUnavailable("no live LLM provider is configured")
        yield ""  # makes this an async generator


class CircuitBreaker:
    """Closed → open after ``threshold`` consecutive failures → half-open after ``cooldown_s``.

    Half-open lets one trial request through. A trial success closes the
    breaker; a trial failure opens it for another ``cooldown_s``. A
    ``Retry-After`` block is tracked separately and always wins while it lasts.

    A caller notes ``openings`` after ``acquire`` and passes it back with the
    result. A request sent before the breaker last opened is old news: its result
    is ignored, so only the trial decides.
    """

    def __init__(
        self,
        *,
        threshold: int = BREAKER_FAILURE_THRESHOLD,
        cooldown_s: float = BREAKER_COOLDOWN_S,
        clock: Clock = time.monotonic,
    ) -> None:
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self._clock = clock
        self.failures = 0
        self.openings = 0
        self._open_until: float | None = None
        self._trial_in_flight = False
        self._blocked_until: float | None = None

    @property
    def state(self) -> str:
        if self._open_until is None:
            return "closed"
        if self._clock() < self._open_until:
            return "open"
        return "half_open"

    def acquire(self) -> str | None:
        """``None`` when a request may go out, else the skip outcome.

        In half-open the caller that gets ``None`` holds the single trial slot
        and must end it with ``record_success``, ``record_failure``, or
        ``release``.
        """
        now = self._clock()
        if self._blocked_until is not None:
            if now < self._blocked_until:
                return SKIPPED_RETRY_AFTER
            self._blocked_until = None
        state = self.state
        if state == "open":
            return SKIPPED_BREAKER
        if state == "half_open":
            if self._trial_in_flight:
                return SKIPPED_BREAKER
            self._trial_in_flight = True
        return None

    def record_success(self, openings: int) -> None:
        if openings != self.openings:
            return
        self.failures = 0
        self._open_until = None
        self._trial_in_flight = False

    def record_failure(self, openings: int) -> None:
        if openings != self.openings:
            return
        self.failures += 1
        if self._trial_in_flight or self.failures >= self.threshold:
            self._open_until = self._clock() + self.cooldown_s
            self.openings += 1
        self._trial_in_flight = False

    def release(self, openings: int) -> None:
        """Give back a half-open trial slot without counting a result."""
        if openings == self.openings:
            self._trial_in_flight = False

    def block_for(self, seconds: float) -> None:
        """Skip the provider for ``seconds`` (``Retry-After``), capped at five minutes."""
        until = self._clock() + min(max(seconds, 0.0), MAX_RETRY_AFTER_S)
        if self._blocked_until is None or until > self._blocked_until:
            self._blocked_until = until


@dataclass
class RouteSlot:
    """One provider in the chain with its transparency labels and breaker."""

    provider: LLMProvider
    source: str
    model: str
    breaker: CircuitBreaker = field(default_factory=CircuitBreaker)


class RoutedStream:
    """Async iterator for one reply. ``answered_by`` is set at the first token.

    Each reply gets its own stream object, so concurrent calls sharing a
    router never read each other's labels.
    """

    def __init__(self, router: TieredRouter, **kwargs: object) -> None:
        self.answered_by: tuple[str, str] | None = None
        self._gen = router._route(self, **kwargs)

    def __aiter__(self) -> RoutedStream:
        return self

    async def __anext__(self) -> str:
        return await self._gen.__anext__()

    async def aclose(self) -> None:
        await self._gen.aclose()


class TieredRouter:
    """``LLMProvider`` that fails over along ``slots`` before the first token."""

    def __init__(
        self,
        slots: Sequence[RouteSlot],
        *,
        first_token_timeout_s: float = DEFAULT_FIRST_TOKEN_TIMEOUT_S,
        reply_timeout_s: float | None = None,
        clock: Clock = time.perf_counter,
    ) -> None:
        if not slots:
            raise ValueError("at least one provider is required")
        if first_token_timeout_s <= 0:
            raise ValueError("first_token_timeout_s must be positive")
        if reply_timeout_s is not None and reply_timeout_s <= 0:
            raise ValueError("reply_timeout_s must be positive")
        self.slots = tuple(slots)
        self.first_token_timeout_s = float(first_token_timeout_s)
        self.reply_timeout_s = reply_timeout_s
        self._elapsed_clock = clock

    @property
    def source(self) -> str:
        """Default transparency label: the primary provider."""
        return self.slots[0].source

    @property
    def model(self) -> str:
        return self.slots[0].model

    def stream(
        self,
        *,
        system: str,
        user: str,
        history: _History = None,
        language: str | None = None,
    ) -> RoutedStream:
        return RoutedStream(self, system=system, user=user, history=history, language=language)

    async def aclose(self) -> None:
        for slot in self.slots:
            closer = getattr(slot.provider, "aclose", None)
            if closer is None:
                continue
            try:
                await closer()
            except Exception:  # noqa: BLE001 - one provider must not block closing the rest
                logger.warning("llm provider close failed provider=%s", slot.source)

    async def _route(
        self,
        routed: RoutedStream,
        *,
        system: str,
        user: str,
        history: _History,
        language: str | None,
    ) -> AsyncIterator[str]:
        for slot in self.slots:
            skip = slot.breaker.acquire()
            if skip is not None:
                _log_attempt(slot, 0.0, skip)
                continue
            openings = slot.breaker.openings
            started = self._elapsed_clock()
            try:
                agen = slot.provider.stream(
                    system=system, user=user, history=history, language=language
                )
            except Exception as exc:  # noqa: BLE001 - a provider that cannot start fails over
                slot.breaker.record_failure(openings)
                _log_attempt(slot, self._ms_since(started), _failure_outcome(exc))
                continue
            try:
                async with asyncio.timeout(self.reply_timeout_s):
                    first = await asyncio.wait_for(_first_token(agen), self.first_token_timeout_s)
                    first_ms = self._ms_since(started)
                    if first and self.reply_timeout_s is not None:
                        first = await _complete_reply(agen, first, self.first_token_timeout_s)
            except asyncio.CancelledError:
                # Barge-in or hang-up. A quick one says nothing about the provider.
                if self._too_long(started):
                    slot.breaker.record_failure(openings)
                else:
                    slot.breaker.release(openings)
                _log_attempt(slot, self._ms_since(started), "cancelled")
                await _close(agen)
                raise
            except TimeoutError:
                slot.breaker.record_failure(openings)
                _log_attempt(slot, self._ms_since(started), "timeout")
                await _close(agen)
                continue
            except Exception as exc:  # noqa: BLE001 - nothing has been spoken yet
                slot.breaker.record_failure(openings)
                if (
                    isinstance(exc, ProviderHTTPError)
                    and exc.status_code == 429
                    and exc.retry_after_s is not None
                ):
                    slot.breaker.block_for(exc.retry_after_s)
                _log_attempt(slot, self._ms_since(started), _failure_outcome(exc))
                await _close(agen)
                continue
            if first is None:
                slot.breaker.record_failure(openings)
                _log_attempt(slot, self._ms_since(started), "empty")
                await _close(agen)
                continue

            _log_attempt(slot, first_ms, "ok")
            routed.answered_by = (slot.source, slot.model)
            if self.reply_timeout_s is not None:
                await _close(agen)
                slot.breaker.record_success(openings)
                yield first
                return
            waiting_since: float | None = None
            try:
                yield first
                while True:
                    waiting_since = self._elapsed_clock()
                    try:
                        token = await asyncio.wait_for(
                            agen.__anext__(), self.first_token_timeout_s
                        )
                    except StopAsyncIteration:
                        break
                    waiting_since = None
                    if token:
                        yield token
                slot.breaker.record_success(openings)
            except (GeneratorExit, asyncio.CancelledError):
                if waiting_since is not None and self._too_long(waiting_since):
                    slot.breaker.record_failure(openings)
                else:
                    slot.breaker.release(openings)
                raise
            except Exception as exc:
                slot.breaker.record_failure(openings)
                logger.warning(
                    "llm stream ended early provider=%s model=%s outcome=%s",
                    slot.source,
                    slot.model,
                    _failure_outcome(exc),
                )
                if isinstance(exc, TimeoutError):
                    raise LLMResponseError("the reply stalled") from exc
                raise
            finally:
                await _close(agen)
            return
        raise ProviderUnavailable("no LLM provider answered")

    def _too_long(self, since: float) -> bool:
        """Whether a cancelled wait was already long enough to blame the provider."""
        return self._elapsed_clock() - since >= self.first_token_timeout_s / 2

    def _ms_since(self, started: float) -> float:
        return (self._elapsed_clock() - started) * 1000.0


async def _complete_reply(agen: AsyncIterator[str], first: str, gap: float) -> str:
    """Keep the idle limit between tokens inside the deadline for this attempt."""
    parts = [first]
    while True:
        try:
            parts.append(await asyncio.wait_for(anext(agen), gap))
        except StopAsyncIteration:
            return "".join(parts)


async def _first_token(agen: AsyncIterator[str]) -> str | None:
    """First piece with a visible character, or ``None`` when the stream ends without one.

    Blank text before it is kept in front. On its own it is not an answer, so it
    must not stop the failover.
    """
    blank = ""
    while True:
        try:
            token = await agen.__anext__()
        except StopAsyncIteration:
            return None
        if token.strip():
            return blank + token
        blank += token


async def _close(agen: AsyncIterator[str]) -> None:
    """Close a provider stream, which also closes its HTTP response."""
    closer = getattr(agen, "aclose", None)
    if closer is None:
        return
    try:
        await closer()
    except Exception:  # noqa: BLE001 - closing must not replace the routing result
        return


def _failure_outcome(exc: BaseException) -> str:
    if isinstance(exc, ProviderHTTPError):
        return f"http_{exc.status_code}"
    cause: BaseException | None = exc
    while cause is not None:
        if isinstance(cause, (TimeoutError, httpx.TimeoutException)):
            return "timeout"
        if isinstance(cause, httpx.TransportError):
            return "connect_error"
        cause = cause.__cause__
    return "error"


def _log_attempt(slot: RouteSlot, elapsed_ms: float, outcome: str) -> None:
    logger.info(
        "llm attempt provider=%s model=%s ms=%d outcome=%s",
        slot.source,
        slot.model,
        round(elapsed_ms),
        outcome,
    )
