"""Live narration over the persona chapter iterator.

Playback, pause, chapter jumps, and language changes only move the
``(chapter_id, sentence_index)`` cursor of ``FilmNarration``. Sentence text is
the text split when the local ``film_chapters.{en,fr}.json`` files were loaded.
A question detour stores a caller-supplied answer and does not call a language
model. No function in this module opens a network connection.
"""

from __future__ import annotations

import asyncio
import enum
import inspect
import json
import re
from collections.abc import Awaitable, Callable, Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

from voice_ai.narration.anchors import condense_chapters
from voice_ai.narration.bus import EventBus
from voice_ai.narration.events import NarrationEvent, location_fields
from voice_ai.persona.film import FilmNarration, NarrationCursor, SpokenLine, extract_chapters
from voice_ai.persona.prompts import normalize_language

_FILM_FILENAME = re.compile(r"^film_chapters\.(en|fr)\.json$")
_FILM_LANGUAGES = ("en", "fr")

AfterSentence = Callable[["LiveNarration", SpokenLine], Awaitable[None] | None]


class NarrationState(enum.Enum):
    """High-level state of one live narration."""

    IDLE = "idle"
    PLAYING = "playing"
    PAUSED = "paused"
    DETOUR = "detour"
    COMPLETED = "completed"


class DetourTurn:
    """One question asked during a barge-in, with the sentence to resume at.

    ``answer`` is the text the caller already has. The narration controller
    does not rewrite it.
    """

    def __init__(self, question: str, answer: str, chapter_id: str, sentence_index: int) -> None:
        self.question = question
        self.answer = answer
        self.chapter_id = chapter_id
        self.sentence_index = sentence_index

    @property
    def resume_at(self) -> NarrationCursor:
        return NarrationCursor(self.chapter_id, self.sentence_index)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, DetourTurn):
            return NotImplemented
        return (
            self.question == other.question
            and self.answer == other.answer
            and self.chapter_id == other.chapter_id
            and self.sentence_index == other.sentence_index
        )

    def __repr__(self) -> str:
        return (
            "DetourTurn("
            f"chapter_id={self.chapter_id!r}, sentence_index={self.sentence_index!r})"
        )


class _Catalog:
    """Sentence metadata copied off a throwaway pass of the chapter iterator."""

    def __init__(
        self,
        chapter_ids: tuple[str, ...],
        metadata: dict[tuple[str, int], dict[str, Any]],
    ) -> None:
        self.chapter_ids = chapter_ids
        self._metadata = metadata

    @classmethod
    def from_lines(cls, lines: tuple[SpokenLine, ...]) -> _Catalog:
        order: list[str] = []
        seen: set[str] = set()
        metadata: dict[tuple[str, int], dict[str, Any]] = {}
        for line in lines:
            if line.chapter_id not in seen:
                seen.add(line.chapter_id)
                order.append(line.chapter_id)
            metadata[(line.chapter_id, line.sentence_index)] = deepcopy(dict(line.metadata))
        return cls(tuple(order), metadata)

    def metadata(self, chapter_id: str, sentence_index: int) -> Mapping[str, Any]:
        try:
            return self._metadata[(chapter_id, sentence_index)]
        except KeyError as exc:
            raise ValueError(
                f"chapter {chapter_id} has no sentence {sentence_index}"
            ) from exc

    def cursors(self) -> tuple[NarrationCursor, ...]:
        """Every sentence cursor in playback order. Does not move the iterator."""

        indexes: dict[str, list[int]] = {}
        for chapter_id, sentence_index in self._metadata:
            indexes.setdefault(chapter_id, []).append(sentence_index)
        ordered: list[NarrationCursor] = []
        for chapter_id in self.chapter_ids:
            for sentence_index in sorted(indexes.get(chapter_id, ())):
                ordered.append(NarrationCursor(chapter_id, sentence_index))
        return tuple(ordered)


def _language_from_filename(path: Path) -> str:
    match = _FILM_FILENAME.match(path.name)
    if match is None:
        raise ValueError(
            "live narration reads only local film_chapters.en.json or film_chapters.fr.json"
        )
    return match.group(1)


def _read_directory(directory: Path) -> dict[str, Any]:
    payloads: dict[str, Any] = {}
    for lang in _FILM_LANGUAGES:
        path = directory / f"film_chapters.{lang}.json"
        if path.is_file():
            payloads[lang] = json.loads(path.read_text(encoding="utf-8"))
    if not payloads:
        raise FileNotFoundError(
            f"{directory} has no film_chapters.en.json or film_chapters.fr.json"
        )
    return payloads


def _compile(payload: Any, language: str) -> tuple[FilmNarration, _Catalog]:
    live = FilmNarration.from_payload(payload, language=language)
    scratch = FilmNarration.from_payload(payload, language=language)
    return live, _Catalog.from_lines(tuple(scratch))


def _move_to_end(film: FilmNarration) -> None:
    while film.next_sentence() is not None:
        pass


class LiveNarration:
    """Play frozen chapters and publish map-sync events.

    ``play`` speaks through ``FilmNarration.next_sentence``. ``pause`` is the
    barge-in: it freezes the next sentence and emits ``chapter_paused`` plus
    ``narration_interrupted``. ``detour`` records a question and an answer the
    caller already produced, without moving that cursor.     ``resume`` speaks
    again at that exact sentence. ``rewind`` and ``complete_after_interrupt``
    put that cursor back on a sentence the caller actually heard.
    ``next_chapter`` and ``previous_chapter`` jump to sentence 0 of another
    chapter. ``switch_language`` keeps the same cursor in the other local film
    file.
    """

    def __init__(
        self,
        films: dict[str, FilmNarration],
        catalogs: dict[str, _Catalog],
        *,
        language: str,
        bus: EventBus,
        after_sentence: AfterSentence | None = None,
    ) -> None:
        if language not in films:
            raise ValueError(f"no film is loaded for {language}")
        self._films = films
        self._catalogs = catalogs
        self._language = language
        self._film = films[language]
        self._bus = bus
        self._after_sentence = after_sentence
        self._state = NarrationState.IDLE
        self._pause_requested = False
        self._detour_after_pause = False
        self._resume_at: NarrationCursor | None = None
        self._spoken: list[SpokenLine] = []
        self._detours: list[DetourTurn] = []
        self._last_spoken: SpokenLine | None = None
        self._open_chapter: str | None = None
        self._open_lang: str | None = None

    @classmethod
    def load(
        cls,
        source: str | Path,
        *,
        language: str | None = None,
        bus: EventBus | None = None,
        after_sentence: AfterSentence | None = None,
        window: int | None = None,
    ) -> LiveNarration:
        """Load ``film_chapters.en.json`` and ``film_chapters.fr.json``.

        ``source`` is a directory that holds those files, or one of the files
        itself. Sibling files in the same directory are loaded so a narration
        can switch language. ``window`` selects a condensed edition in minutes.
        """
        path = Path(source)
        if path.is_dir():
            directory = path
            selected = normalize_language(language) if language is not None else None
        elif path.is_file():
            file_language = _language_from_filename(path)
            if language is not None and normalize_language(language) != file_language:
                raise ValueError(
                    f"{path.name} is a {file_language} film; "
                    f"language {normalize_language(language)!r} does not match"
                )
            directory = path.parent
            selected = file_language
        else:
            raise FileNotFoundError(path)

        payloads = _read_directory(directory)
        if selected is None:
            selected = "en" if "en" in payloads else "fr"
        if selected not in payloads:
            raise FileNotFoundError(directory / f"film_chapters.{selected}.json")

        films: dict[str, FilmNarration] = {}
        catalogs: dict[str, _Catalog] = {}
        for lang, payload in payloads.items():
            if window is not None:
                chapters, metadata = extract_chapters(payload, lang)
                payload = {**metadata, "chapters": condense_chapters(chapters, window)}
            films[lang], catalogs[lang] = _compile(payload, lang)
        return cls(
            films,
            catalogs,
            language=selected,
            bus=bus if bus is not None else EventBus(),
            after_sentence=after_sentence,
        )

    @property
    def bus(self) -> EventBus:
        return self._bus

    @property
    def state(self) -> NarrationState:
        return self._state

    @property
    def language(self) -> str:
        return self._language

    @property
    def cursor(self) -> NarrationCursor | None:
        """Next sentence the iterator will speak, or ``None`` at the end."""
        return self._film.cursor

    @property
    def chapter_ids(self) -> tuple[str, ...]:
        return self._catalogs[self._language].chapter_ids

    @property
    def spoken(self) -> tuple[SpokenLine, ...]:
        """Sentences already returned by the chapter iterator, in order."""
        return tuple(self._spoken)

    @property
    def detours(self) -> tuple[DetourTurn, ...]:
        return tuple(self._detours)

    @property
    def after_sentence(self) -> AfterSentence | None:
        """Hook invoked after each spoken sentence, before the next one.

        Playback awaits the hook, so a barge-in from the hook or from another
        task on this event loop is applied before the following sentence.
        """
        return self._after_sentence

    @after_sentence.setter
    def after_sentence(self, hook: AfterSentence | None) -> None:
        if hook is not None and not callable(hook):
            raise TypeError("after_sentence must be callable")
        self._after_sentence = hook

    async def play(self) -> tuple[SpokenLine, ...]:
        """Speak from the cursor until a barge-in or the end of the film.

        Lines come from ``FilmNarration.next_sentence``. That class already framed
        each sentence as the 2026 virtual simulation. This method does not
        rebuild the text. Returns only the lines spoken by this call.
        """
        if self._state is NarrationState.PLAYING:
            raise RuntimeError("narration is already playing")
        if self._film.cursor is None:
            self._state = NarrationState.COMPLETED
            return ()
        if self._state in (NarrationState.PAUSED, NarrationState.DETOUR):
            self._restore()
            cursor = self._film.cursor
            if cursor is None:
                self._state = NarrationState.COMPLETED
                return ()
            self._announce("chapter_resumed", cursor.chapter_id, cursor.sentence_index)
        self._pause_requested = False
        self._detour_after_pause = False
        self._state = NarrationState.PLAYING
        spoken: list[SpokenLine] = []
        try:
            while not self._pause_requested:
                if self._film.cursor is None:
                    self._state = NarrationState.COMPLETED
                    break
                line = self._film.next_sentence()
                if line is None:
                    self._state = NarrationState.COMPLETED
                    break
                self._note_spoken(line, spoken)
                await self._checkpoint(line)
            if self._pause_requested:
                self._finish_pause()
        except BaseException:
            if self._state is NarrationState.PLAYING:
                self._pause_requested = False
                self._detour_after_pause = False
                cursor = self._film.cursor
                self._resume_at = cursor
                self._state = (
                    NarrationState.PAUSED if cursor is not None else NarrationState.COMPLETED
                )
            raise
        return tuple(spoken)

    def pause(self) -> NarrationCursor | None:
        """Barge in. Return the sentence ``resume`` will speak.

        While a ``play`` call is in progress the pause lands at the next
        sentence boundary. A second pause does not emit another event pair.
        """
        if self._state is NarrationState.PLAYING:
            cursor = self._film.pause()
            self._pause_requested = True
            self._resume_at = cursor
            return cursor
        if self._state in (NarrationState.PAUSED, NarrationState.DETOUR):
            return self._resume_at
        cursor = self._film.cursor
        if cursor is None:
            self._state = NarrationState.COMPLETED
            return None
        self._resume_at = cursor
        self._state = NarrationState.PAUSED
        self._announce("chapter_paused", cursor.chapter_id, cursor.sentence_index)
        self._announce("narration_interrupted", cursor.chapter_id, cursor.sentence_index)
        return cursor

    def detour(self, question: str, answer: str) -> DetourTurn:
        """Pause for a question, store ``answer`` as given, and keep the cursor.

        ``answer`` must already be known. This method does not call a language
        model, does not invent film text, and does not advance the iterator.
        """
        if not isinstance(question, str) or not isinstance(answer, str):
            raise TypeError("question and answer must be strings")
        if not question.strip():
            raise ValueError("question must not be empty")
        if not answer.strip():
            raise ValueError("answer must not be empty")
        cursor = self.pause()
        if cursor is None:
            raise RuntimeError("the film has finished; there is no sentence to resume")
        if self._state is NarrationState.PLAYING:
            self._detour_after_pause = True
        else:
            self._state = NarrationState.DETOUR
        turn = DetourTurn(
            question=question,
            answer=answer,
            chapter_id=cursor.chapter_id,
            sentence_index=cursor.sentence_index,
        )
        self._detours.append(turn)
        return turn

    def forget_detours(self) -> None:
        """Delete the questions and answers. The place in the film stays."""
        self._detours.clear()

    async def resume(self) -> tuple[SpokenLine, ...]:
        """Emit ``chapter_resumed`` and play from the saved sentence."""
        if self._state not in (NarrationState.PAUSED, NarrationState.DETOUR):
            raise RuntimeError("narration is not paused")
        return await self.play()

    def rewind(self, chapter_id: str, sentence_index: int) -> NarrationCursor:
        """Park playback on a sentence that was already part of this film.

        Playback must be stopped first. The next ``resume`` speaks this
        sentence. A finished film becomes paused so that sentence can be
        heard again. No map event is emitted.
        """

        if self._state is NarrationState.PLAYING:
            raise RuntimeError("stop playback before rewinding")
        cursor = self._film.resume(chapter_id, sentence_index)
        self._resume_at = cursor
        self._pause_requested = False
        if self._state in (NarrationState.COMPLETED, NarrationState.IDLE):
            self._state = NarrationState.PAUSED
        return cursor

    def complete_after_interrupt(self) -> None:
        """Mark the film finished when the caller heard its last sentence."""

        if self._state is NarrationState.PLAYING:
            raise RuntimeError("stop playback before rewinding")
        _move_to_end(self._film)
        self._resume_at = None
        self._pause_requested = False
        self._state = NarrationState.COMPLETED

    def following_cursor(self, chapter_id: str, sentence_index: int) -> NarrationCursor | None:
        """Return the sentence after ``(chapter_id, sentence_index)``.

        ``None`` when that sentence is the last one loaded. The playback
        cursor stays where it is.
        """

        if not isinstance(chapter_id, str) or not chapter_id:
            raise ValueError("chapter_id must be a non-empty string")
        if isinstance(sentence_index, bool) or not isinstance(sentence_index, int):
            raise TypeError("sentence_index must be an int")
        if sentence_index < 0:
            raise ValueError("sentence_index must be >= 0")
        ordered = self._catalogs[self._language].cursors()
        target = NarrationCursor(chapter_id, sentence_index)
        try:
            index = ordered.index(target)
        except ValueError as exc:
            raise ValueError(
                f"chapter {chapter_id} has no sentence {sentence_index}"
            ) from exc
        if index + 1 >= len(ordered):
            return None
        return ordered[index + 1]

    def cursor_metadata(self) -> Mapping[str, Any] | None:
        """A copy of the metadata for the sentence playback will speak next."""

        cursor = self.cursor
        if cursor is None:
            return None
        metadata = self._catalogs[self._language].metadata(cursor.chapter_id, cursor.sentence_index)
        return dict(metadata)

    def next_chapter(self) -> NarrationCursor | None:
        """Jump to sentence 0 of the next chapter. ``None`` on the last chapter."""
        current = self._reference_chapter()
        cursor = self.cursor
        if current is None or cursor is None:
            return None
        ids = self.chapter_ids
        index = ids.index(current)
        if index + 1 >= len(ids):
            return None
        return self._jump_to(ids[index + 1])

    def previous_chapter(self) -> NarrationCursor | None:
        """Jump to sentence 0 of the previous chapter.

        On the first chapter, jump to its first sentence when playback has
        moved past it. At the end of the film, restart the last chapter.
        """
        current = self._reference_chapter()
        if current is None:
            return None
        ids = self.chapter_ids
        index = ids.index(current)
        cursor = self.cursor
        if cursor is None:
            return self._jump_to(current)
        if index == 0:
            if cursor.sentence_index == 0:
                return cursor
            return self._jump_to(ids[0])
        return self._jump_to(ids[index - 1])

    def switch_language(self, language: str) -> NarrationCursor | None:
        """Keep the cursor and read the other ``film_chapters.{lang}.json``.

        The iterator for that language is resumed at the same
        ``(chapter_id, sentence_index)``. Chapter text is whatever that file
        stored. A language change during or after playback emits
        ``chapter_started`` so map clients see the new ``lang`` immediately.
        """
        lang = normalize_language(language)
        if lang not in self._films:
            available = ", ".join(sorted(self._films))
            raise ValueError(f"film_chapters.{lang}.json is not loaded (have: {available})")
        if lang == self._language:
            return self.cursor
        cursor = self.cursor
        target = self._films[lang]
        if cursor is None:
            _move_to_end(target)
            self._film = target
            self._language = lang
            self._state = NarrationState.COMPLETED
            self._resume_at = None
            return None
        try:
            restored = target.resume(cursor.chapter_id, cursor.sentence_index)
        except ValueError as exc:
            raise ValueError(
                f"film_chapters.{lang}.json has no {cursor.chapter_id} "
                f"sentence {cursor.sentence_index}"
            ) from exc
        self._film = target
        self._language = lang
        self._resume_at = restored
        if self._state is not NarrationState.IDLE or self._open_chapter is not None:
            self._announce_start(restored.chapter_id, restored.sentence_index)
        return restored

    def _note_spoken(self, line: SpokenLine, spoken: list[SpokenLine]) -> None:
        if self._open_chapter != line.chapter_id or self._open_lang != self._language:
            self._announce_start(line.chapter_id, line.sentence_index)
        spoken.append(line)
        self._spoken.append(line)
        self._last_spoken = line
        cursor = self._film.cursor
        if cursor is None or cursor.chapter_id != line.chapter_id:
            self._announce("chapter_completed", line.chapter_id, line.sentence_index)

    def _reference_chapter(self) -> str | None:
        cursor = self.cursor
        if cursor is not None:
            return cursor.chapter_id
        if self._last_spoken is not None:
            return self._last_spoken.chapter_id
        ids = self.chapter_ids
        return ids[0] if ids else None

    def _jump_to(self, chapter_id: str) -> NarrationCursor:
        before = self.cursor
        cursor = self._film.resume(chapter_id, 0)
        self._resume_at = cursor
        if (
            before != cursor
            or self._open_lang != self._language
            or self._open_chapter != chapter_id
        ):
            self._announce_start(cursor.chapter_id, cursor.sentence_index)
        if self._state is NarrationState.COMPLETED:
            self._state = NarrationState.IDLE
        return cursor

    def _restore(self) -> None:
        if self._resume_at is None:
            return
        self._film.resume(self._resume_at.chapter_id, self._resume_at.sentence_index)

    def _finish_pause(self) -> None:
        self._pause_requested = False
        detour = self._detour_after_pause
        self._detour_after_pause = False
        cursor = self._film.cursor
        self._resume_at = cursor
        if cursor is None:
            self._state = NarrationState.COMPLETED
            return
        self._state = NarrationState.DETOUR if detour else NarrationState.PAUSED
        self._announce("chapter_paused", cursor.chapter_id, cursor.sentence_index)
        self._announce("narration_interrupted", cursor.chapter_id, cursor.sentence_index)

    async def _checkpoint(self, line: SpokenLine) -> None:
        hook = self._after_sentence
        if hook is None:
            await asyncio.sleep(0)
            return
        result = hook(self, line)
        if inspect.isawaitable(result):
            await result

    def _announce_start(self, chapter_id: str, sentence_index: int) -> NarrationEvent:
        event = self._announce("chapter_started", chapter_id, sentence_index)
        self._open_chapter = chapter_id
        self._open_lang = self._language
        return event

    def _announce(
        self,
        event_type: str,
        chapter_id: str,
        sentence_index: int,
    ) -> NarrationEvent:
        metadata = self._catalogs[self._language].metadata(chapter_id, sentence_index)
        waypoint, coordinates = location_fields(metadata)
        event = NarrationEvent(
            type=event_type,
            chapter_id=chapter_id,
            sentence_index=sentence_index,
            lang=self._language,
            waypoint=waypoint,
            coordinates=coordinates,
        )
        self._bus.publish(event)
        return event
