"""Paced narration streaming and interrupt resume.

Sentences are released only while the estimated audio still ahead of playback
stays inside a lookahead window. The default window is 10–15 seconds. A manual
clock and sleep hook let tests advance that window without waiting. On
interrupt, ``utteranceUntilInterrupt`` is matched against sentences already
handed to the socket so the cursor can return to the heard sentence. Chunks
still queued are dropped and are not spoken. Nothing here opens a socket or
writes a secret.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

DEFAULT_WORDS_PER_MINUTE = 150.0
DEFAULT_MIN_LOOKAHEAD_SECONDS = 10.0
DEFAULT_MAX_LOOKAHEAD_SECONDS = 15.0
_WORD = re.compile(r"[^\w]+", re.UNICODE)
_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "`": "'"})


class Clock(Protocol):
    """Monotonic time source. Tests supply a clock that does not move on its own."""

    def now(self) -> float:
        """Seconds since an arbitrary origin."""


class Sleeper(Protocol):
    """Async wait. Tests advance a manual clock inside ``sleep`` and return."""

    async def sleep(self, seconds: float) -> None:
        """Wait ``seconds``, or yield once when a test clock jumps ahead."""


class SystemClock:
    """Production clock. ``monotonic`` is immune to wall-clock steps."""

    def now(self) -> float:
        return time.monotonic()


class AsyncioSleeper:
    """Wait on the running event loop. Cancellation aborts the wait."""

    async def sleep(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("sleep duration must be >= 0")
        await asyncio.sleep(seconds)


class ManualClock:
    """Clock that moves only when ``advance`` or a manual sleeper says so."""

    def __init__(self, start: float = 0.0) -> None:
        if start < 0:
            raise ValueError("clock start must be >= 0")
        self._now = float(start)

    def now(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("clock advance must be >= 0")
        self._now += float(seconds)


class ManualSleeper:
    """Advance ``clock`` and yield once. The wait itself takes no wall time.

    ``slept`` is set just before the yield, so a test can stop the streamer
    while this wait is the only suspension point.
    """

    def __init__(self, clock: ManualClock) -> None:
        if not isinstance(clock, ManualClock):
            raise TypeError("manual sleeper requires a ManualClock")
        self._clock = clock
        self.sleeps: list[float] = []
        self.slept = asyncio.Event()

    async def sleep(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("sleep duration must be >= 0")
        self.sleeps.append(float(seconds))
        if seconds > 0:
            self._clock.advance(seconds)
        self.slept.set()
        await asyncio.sleep(0)


@dataclass(frozen=True, slots=True)
class LookaheadWindow:
    """How much estimated speech may sit ahead of playback.

    The buffer fills up to ``maximum_seconds`` and further sentences wait
    until releasing one would still land inside that cap. The default span
    is 10–15 seconds.
    """

    minimum_seconds: float = DEFAULT_MIN_LOOKAHEAD_SECONDS
    maximum_seconds: float = DEFAULT_MAX_LOOKAHEAD_SECONDS

    def __post_init__(self) -> None:
        if self.minimum_seconds <= 0:
            raise ValueError("lookahead minimum must be positive")
        if self.maximum_seconds < self.minimum_seconds:
            raise ValueError("lookahead maximum must cover the minimum")


@dataclass(frozen=True, slots=True)
class NarrationChunk:
    """One sentence already split, with the cursor it occupies in the film."""

    chapter_id: str
    sentence_index: int
    text: str
    duration_seconds: float
    sequence_index: int = 0
    origin: str = ""
    destination: str = ""
    place: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.chapter_id, str) or not self.chapter_id:
            raise ValueError("chapter_id must be a non-empty string")
        if isinstance(self.sentence_index, bool) or not isinstance(self.sentence_index, int):
            raise TypeError("sentence_index must be an int")
        if self.sentence_index < 0:
            raise ValueError("sentence_index must be >= 0")
        if not isinstance(self.text, str):
            raise TypeError("text must be a string")
        if isinstance(self.duration_seconds, bool) or not isinstance(
            self.duration_seconds, (int, float)
        ):
            raise TypeError("duration_seconds must be a number")
        if self.duration_seconds < 0:
            raise ValueError("duration_seconds must be >= 0")


@dataclass(frozen=True, slots=True)
class Release:
    """One chunk that crossed onto the socket, and the lookahead at that moment."""

    chunk: NarrationChunk
    elapsed_seconds: float
    sent_seconds: float
    ahead_seconds: float


@dataclass(frozen=True, slots=True)
class InterruptMatch:
    """A sent sentence that explains ``utteranceUntilInterrupt``.

    ``partial`` is true when playback stopped inside the sentence, so the
    cursor belongs back on that sentence. When false, the sentence was heard
    and playback continues at the following one.
    """

    chunk: NarrationChunk
    partial: bool


SendChunk = Callable[[NarrationChunk], Awaitable[None]]


def normalize_spoken(text: str) -> str:
    """Case-fold speech and treat punctuation as a word break.

    Hyphens, commas, and extra whitespace do not keep two copies of the same
    sentence from matching. An empty result means there was nothing to hear.
    """

    if not isinstance(text, str):
        return ""
    folded = text.translate(_APOSTROPHES).casefold()
    return " ".join(_WORD.sub(" ", folded).split())


def estimate_spoken_seconds(
    text: str,
    *,
    words_per_minute: float = DEFAULT_WORDS_PER_MINUTE,
) -> float:
    """Estimate how long ``text`` takes to speak.

    The count is the normalized word count. Punctuation is not a word.
    ``words_per_minute`` is the narration rate; 150 is about two and a half
    words a second. Empty text takes no time.
    """

    if isinstance(words_per_minute, bool) or not isinstance(words_per_minute, (int, float)):
        raise TypeError("words_per_minute must be a number")
    if words_per_minute <= 0:
        raise ValueError("words_per_minute must be positive")
    words = normalize_spoken(text).split()
    if not words:
        return 0.0
    return len(words) * 60.0 / float(words_per_minute)


def _clean(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    return ""


def _is_french(language: str) -> bool:
    token = str(language or "").strip().lower().replace("_", "-")
    return token.startswith("fr")


def place_names(metadata: Mapping[str, Any], chapter_id: str) -> tuple[str, str, str]:
    """Return ``(origin, destination, place)`` for a resume cue.

    Place names come from the chapter snapshot: departure, arrival, section,
    stop, or waypoint. The chapter id is the last resort.
    """

    origin = _clean(metadata.get("fromName"))
    destination = _clean(metadata.get("toName"))
    section = _clean(metadata.get("section"))
    stop = _clean(metadata.get("stop"))
    place = ""
    waypoint = metadata.get("waypoint")
    if isinstance(waypoint, str):
        place = waypoint.strip()
    elif isinstance(waypoint, Mapping):
        place = _clean(waypoint.get("name")) or _clean(waypoint.get("fromName"))
    if not place:
        place = section or stop or _clean(metadata.get("title")) or _clean(metadata.get("name"))
    if not origin and not destination and not place:
        place = chapter_id.strip()
    return origin, destination, place


def resume_announcement(
    language: str,
    *,
    origin: str = "",
    destination: str = "",
    place: str = "",
) -> str:
    """Short cue spoken before a film continues after an interrupt.

    English is ``Resuming from…``. French is ``Reprise depuis…``. A leg with
    both ends is named as a passage; otherwise the stop, section, or chapter
    stands alone.
    """

    french = _is_french(language)
    origin = origin.strip()
    destination = destination.strip()
    place = place.strip()
    if origin and destination:
        where = f"{origin} vers {destination}" if french else f"{origin} to {destination}"
    else:
        where = origin or destination or place
    if not where:
        where = "ce passage" if french else "this passage"
    if french:
        return f"Reprise depuis {where}."
    return f"Resuming from {where}."


def _phrase_in(haystack: str, needle: str) -> bool:
    if not needle:
        return False
    return f" {needle} " in f" {haystack} "


def _is_proper_prefix(sentence: str, utterance: str) -> bool:
    if not utterance or utterance == sentence:
        return False
    return sentence == utterance or sentence.startswith(utterance + " ")


def match_utterance(utterance: str, sent: Sequence[NarrationChunk]) -> InterruptMatch | None:
    """Find the sent sentence ``utteranceUntilInterrupt`` refers to.

    Matching ignores case, punctuation, and repeated whitespace. A proper
    prefix means the caller cut the sentence off. A full sentence, a
    word-boundary substring, or a played prefix that already covers the
    sentence means that sentence was heard. Empty text and text that matches
    nothing return ``None`` so the caller can keep its safe cursor.
    """

    heard = normalize_spoken(utterance)
    if not heard or not sent:
        return None
    consumed = _consume_played_prefix(heard, sent)
    if consumed is not None:
        return consumed
    for chunk in reversed(tuple(sent)):
        sentence = normalize_spoken(chunk.text)
        if not sentence:
            continue
        if heard == sentence or _phrase_in(sentence, heard) or _phrase_in(heard, sentence):
            return InterruptMatch(chunk=chunk, partial=_is_proper_prefix(sentence, heard))
        if sentence.startswith(heard + " ") or heard.startswith(sentence + " "):
            return InterruptMatch(chunk=chunk, partial=_is_proper_prefix(sentence, heard))
    return None


def _consume_played_prefix(
    heard: str,
    sent: Sequence[NarrationChunk],
) -> InterruptMatch | None:
    """Walk sentences in order when the heard text is a prefix of the stream."""

    remaining = heard
    last_full: NarrationChunk | None = None
    for chunk in sent:
        sentence = normalize_spoken(chunk.text)
        if not sentence:
            continue
        if remaining == sentence:
            return InterruptMatch(chunk=chunk, partial=False)
        if remaining.startswith(sentence + " "):
            remaining = remaining[len(sentence) + 1 :]
            last_full = chunk
            continue
        if _is_proper_prefix(sentence, remaining):
            return InterruptMatch(chunk=chunk, partial=True)
        break
    if last_full is not None and not remaining:
        return InterruptMatch(chunk=last_full, partial=False)
    return None


class PacedNarrationStreamer:
    """Release narration chunks into a lookahead window and drop the rest on stop.

    ``begin_send`` waits until releasing ``chunk`` would keep estimated audio
    ahead of playback at or below the window maximum. The first chunk is
    released immediately so playback can start. ``stop`` cancels that wait's
    permission and forgets every chunk that has not been ``commit``-ted, so a
    cancelled task cannot speak a ghost token.
    """

    def __init__(
        self,
        *,
        clock: Clock | None = None,
        sleeper: Sleeper | None = None,
        window: LookaheadWindow | None = None,
    ) -> None:
        self._clock = clock if clock is not None else SystemClock()
        self._sleeper = sleeper if sleeper is not None else AsyncioSleeper()
        self._window = window if window is not None else LookaheadWindow()
        self._pending: list[NarrationChunk] = []
        self._held: list[NarrationChunk] = []
        self._sent: list[NarrationChunk] = []
        self._sent_seconds = 0.0
        self._origin: float | None = None
        self._stopped = False

    @property
    def window(self) -> LookaheadWindow:
        return self._window

    @property
    def stopped(self) -> bool:
        return self._stopped

    @property
    def sent(self) -> tuple[NarrationChunk, ...]:
        """Chunks whose text was accepted onto the socket, in send order."""

        return tuple(self._sent)

    @property
    def pending(self) -> tuple[NarrationChunk, ...]:
        """Chunks waiting for room. They have not been spoken."""

        return tuple(self._pending)

    @property
    def held_back(self) -> tuple[NarrationChunk, ...]:
        """Chunks dropped by ``stop`` or ``drop`` and never committed."""

        return tuple(self._held)

    @property
    def sent_seconds(self) -> float:
        return self._sent_seconds

    @property
    def elapsed_seconds(self) -> float:
        return self._elapsed()

    @property
    def ahead_seconds(self) -> float:
        """Estimated speech already sent and not yet due at the playback clock."""

        return self._sent_seconds - self._elapsed()

    def reset(self) -> None:
        """Forget send history so the next narration burst starts at silence."""

        self._pending.clear()
        self._held.clear()
        self._sent.clear()
        self._sent_seconds = 0.0
        self._origin = None
        self._stopped = False

    def enqueue(self, chunk: NarrationChunk) -> None:
        """Queue ``chunk`` without speaking it. A stopped streamer drops it."""

        if not isinstance(chunk, NarrationChunk):
            raise TypeError("chunk must be a NarrationChunk")
        if self._stopped:
            self.drop(chunk)
            return
        self._pending.append(chunk)

    def drop(self, chunk: NarrationChunk) -> None:
        """Forget ``chunk`` if it was never committed. A second drop is a no-op."""

        try:
            self._pending.remove(chunk)
        except ValueError:
            pass
        if chunk in self._sent or chunk in self._held:
            return
        self._held.append(chunk)

    def stop(self) -> tuple[NarrationChunk, ...]:
        """Refuse further sends and return every chunk that was still queued."""

        self._stopped = True
        held = list(self._pending)
        self._pending.clear()
        self._held = held
        return tuple(self._held)

    def commit(self, chunk: NarrationChunk) -> None:
        """Record ``chunk`` as spoken and start the playback clock on the first one."""

        if chunk in self._pending:
            self._pending.remove(chunk)
        if self._origin is None:
            self._origin = self._clock.now()
        self._sent.append(chunk)
        self._sent_seconds += chunk.duration_seconds

    async def begin_send(self, chunk: NarrationChunk) -> bool:
        """Wait until ``chunk`` fits in the lookahead. False when stopped.

        The chunk sits in the pending queue for the whole wait. ``stop`` or
        cancellation removes it before a send can happen.
        """

        if not isinstance(chunk, NarrationChunk):
            raise TypeError("chunk must be a NarrationChunk")
        if self._stopped:
            return False
        self._pending.append(chunk)
        try:
            while not self._stopped:
                if self._fits(chunk.duration_seconds):
                    self._pending.remove(chunk)
                    return True
                overflow = (
                    self.ahead_seconds
                    + chunk.duration_seconds
                    - self._window.maximum_seconds
                )
                await self._sleeper.sleep(max(0.0, overflow))
            return False
        except asyncio.CancelledError:
            self.drop(chunk)
            raise

    async def stream(
        self,
        chunks: Sequence[NarrationChunk],
        send: SendChunk,
    ) -> tuple[Release, ...]:
        """Send ``chunks`` through ``send`` under the lookahead cap.

        Chunks still waiting when the streamer is stopped are dropped and are
        not passed to ``send``.
        """

        if not callable(send):
            raise TypeError("send must be callable")
        releases: list[Release] = []
        pending = list(chunks)
        index = 0
        while index < len(pending):
            chunk = pending[index]
            allowed = await self.begin_send(chunk)
            if not allowed or self._stopped:
                self.drop(chunk)
                for rest in pending[index + 1 :]:
                    self.drop(rest)
                break
            await send(chunk)
            if self._stopped:
                self.drop(chunk)
                for rest in pending[index + 1 :]:
                    self.drop(rest)
                break
            self.commit(chunk)
            releases.append(
                Release(
                    chunk=chunk,
                    elapsed_seconds=self.elapsed_seconds,
                    sent_seconds=self.sent_seconds,
                    ahead_seconds=self.ahead_seconds,
                )
            )
            index += 1
        return tuple(releases)

    def _fits(self, duration: float) -> bool:
        if duration < 0:
            raise ValueError("duration must be >= 0")
        if self._sent_seconds <= 0:
            return True
        return self.ahead_seconds + duration <= self._window.maximum_seconds + 1e-9

    def _elapsed(self) -> float:
        if self._origin is None:
            return 0.0
        return max(0.0, self._clock.now() - self._origin)
