"""Film narration from frozen chapter snapshots.

Chapters are read from ``film_chapters.{en,fr}.json`` (snapshot envelope or the
raw NAVIGUIDE fixture shape) and split once with
``voice_ai.naviguide.spoken_guard.split_short_sentences``. Playback only moves
a ``(chapter_id, sentence_index)`` cursor. Nothing here calls a language model
or rewrites the chapter JSON. Spoken sentences are framed as the 2026 virtual
simulation.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Mapping
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple, Protocol

from voice_ai.naviguide.spoken_guard import split_short_sentences
from voice_ai.persona.framing import frame_spoken_film
from voice_ai.persona.prompts import normalize_language

# After split_short_sentences, sentences are separated by whitespace that
# follows ., !, ?, or an ellipsis. The same boundaries as spoken_guard.
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?…])\s+")
_FILENAME_LANG = re.compile(r"film_chapters\.(en|fr)\.json$", re.IGNORECASE)

@dataclass(frozen=True)
class ChapterStarted:
    """Browser-sync event emitted when narration enters a chapter.

    ``index`` is the zero-based chapter index. ``metadata["sentence_index"]``
    is the sentence the caller is about to hear, so a player can seek without
    asking a model to rewrite the chapter.
    """

    chapter_id: str
    index: int
    language: str
    metadata: Mapping[str, Any]
    type: str = "chapter_started"

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready payload for the browser film player."""
        return {
            "type": self.type,
            "chapter_id": self.chapter_id,
            "index": self.index,
            "language": self.language,
            "metadata": deepcopy(dict(self.metadata)),
        }


class ChapterStartedListener(Protocol):
    """Callback interface for chapter-start events (browser sync)."""

    def on_chapter_started(self, event: ChapterStarted) -> None:
        """Receive one ``chapter_started`` event."""


ChapterStartedCallback = Callable[[ChapterStarted], None]


@dataclass(frozen=True)
class SpokenLine:
    """One spoken sentence, already split, tied to a stable cursor."""

    chapter_id: str
    chapter_index: int
    sentence_index: int
    text: str
    metadata: Mapping[str, Any]


class NarrationCursor(NamedTuple):
    """Next sentence to speak. Equal to ``(chapter_id, sentence_index)``."""

    chapter_id: str
    sentence_index: int


@dataclass(frozen=True)
class _Chapter:
    id: str
    index: int
    sentences: tuple[str, ...]
    metadata: Mapping[str, Any]


def _split_spoken_sentences(text: str) -> tuple[str, ...]:
    """Split chapter prose into the short sentences ``split_short_sentences`` produced."""
    spoken = split_short_sentences(text or "").strip()
    if not spoken:
        return ()
    return tuple(part.strip() for part in _SENTENCE_BOUNDARY.split(spoken) if part.strip())


def _language_from_filename(path: Path) -> str | None:
    match = _FILENAME_LANG.search(path.name)
    if match is None:
        return None
    return match.group(1).lower()


def _envelope_meta(payload: Mapping[str, Any]) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    if "source" in payload:
        meta["source"] = payload["source"]
    if "query" in payload:
        meta["query"] = payload["query"]
    if "fetched_at" in payload:
        meta["fetched_at"] = payload["fetched_at"]
    elif "fetchedAt" in payload:
        meta["fetched_at"] = payload["fetchedAt"]
    return meta


def _document_notes(node: Mapping[str, Any]) -> dict[str, Any]:
    skip = {"chapters", "fr", "en", "body"}
    return {key: value for key, value in node.items() if key not in skip}


def _chapters_for_language(node: Mapping[str, Any], language: str) -> list[Any]:
    branch = node.get(language)
    if isinstance(branch, dict) and isinstance(branch.get("chapters"), list):
        return list(branch["chapters"])
    if isinstance(branch, list):
        return list(branch)
    chapters = node.get("chapters")
    if isinstance(chapters, list) and language not in node:
        return list(chapters)
    raise ValueError(f"film document has no chapters for {language}")


def extract_chapters(payload: Any, language: str) -> tuple[list[Any], dict[str, Any]]:
    """Return ``(chapters, document_metadata)`` from a snapshot or a raw film document.

    Accepted shapes:

    * snapshot envelope ``{"source", "query", "fetched_at", "body": ...}``
    * raw contract ``{"chapters": [...]}`` (``tests/fixtures/naviguide/film_150_raw_*.json``)
    * bilingual contract ``{"fr": {"chapters": [...]}, "en": {"chapters": [...]}}``
    * a bare list of chapter objects
    """
    lang = normalize_language(language)
    if isinstance(payload, list):
        return list(payload), {}
    if not isinstance(payload, dict):
        raise TypeError("film document must be a JSON object or a list of chapters")

    document_meta: dict[str, Any] = {}
    node: Any = payload
    if isinstance(payload.get("body"), (dict, list)):
        document_meta.update(_envelope_meta(payload))
        node = payload["body"]
    if isinstance(node, list):
        return list(node), document_meta
    if not isinstance(node, dict):
        raise TypeError("film body must be an object or a list of chapters")
    document_meta.update(_document_notes(node))
    return _chapters_for_language(node, lang), document_meta


def _parse_chapter(
    raw: Any,
    index: int,
    document_meta: Mapping[str, Any],
    language: str,
) -> _Chapter:
    if not isinstance(raw, dict):
        raise TypeError(f"chapter {index} must be an object")
    chapter_id = raw.get("id")
    if not isinstance(chapter_id, str):
        raise TypeError(f"chapter {index} id must be a string")
    if not chapter_id:
        raise ValueError(f"chapter {index} is missing id")
    text = raw.get("text", "")
    if text is None:
        text = ""
    if not isinstance(text, str):
        raise TypeError(f"chapter {chapter_id} text must be a string")
    meta: dict[str, Any] = dict(document_meta)
    for key, value in raw.items():
        if key == "text":
            continue
        meta[key] = value
    return _Chapter(
        id=chapter_id,
        index=index,
        sentences=tuple(
            frame_spoken_film(sentence, language) for sentence in _split_spoken_sentences(text)
        ),
        metadata=meta,
    )


def _as_callback(
    listener: ChapterStartedListener | ChapterStartedCallback | None,
) -> ChapterStartedCallback | None:
    if listener is None:
        return None
    method = getattr(listener, "on_chapter_started", None)
    if callable(method):
        return method
    if callable(listener):
        return listener
    raise TypeError("listener must be callable or implement on_chapter_started")


class FilmNarration:
    """Cursor over pre-split chapter sentences.

    ``pause`` returns the next ``(chapter_id, sentence_index)``. ``resume``
    puts the cursor back on that sentence and does not call
    ``split_short_sentences`` again. A ``chapter_started`` event is emitted
    when the sentence about to be spoken belongs to a different chapter from
    the one last spoken (including the first sentence of the film).
    """

    def __init__(
        self,
        chapters: list[_Chapter],
        *,
        language: str,
        on_chapter_started: ChapterStartedListener | ChapterStartedCallback | None = None,
    ) -> None:
        seen: set[str] = set()
        for chapter in chapters:
            if chapter.id in seen:
                raise ValueError(f"duplicate chapter id: {chapter.id}")
            seen.add(chapter.id)
        self.language = language
        self._chapters = tuple(chapters)
        self._by_id = {chapter.id: chapter for chapter in self._chapters}
        self._lines = tuple(
            SpokenLine(
                chapter_id=chapter.id,
                chapter_index=chapter.index,
                sentence_index=sentence_index,
                text=sentence,
                metadata=chapter.metadata,
            )
            for chapter in self._chapters
            for sentence_index, sentence in enumerate(chapter.sentences)
        )
        self._index = 0
        self._last_spoken_chapter_id: str | None = None
        self._on_chapter_started = _as_callback(on_chapter_started)

    @classmethod
    def from_payload(
        cls,
        payload: Any,
        *,
        language: str,
        on_chapter_started: ChapterStartedListener | ChapterStartedCallback | None = None,
    ) -> FilmNarration:
        """Build a narration from an already-parsed snapshot or fixture document."""
        lang = normalize_language(language)
        raw_chapters, document_meta = extract_chapters(payload, lang)
        # Freeze a private copy so later edits to the caller's dict do not move the cursor text.
        raw_chapters = deepcopy(raw_chapters)
        document_meta = deepcopy(document_meta)
        chapters = [
            _parse_chapter(raw, index, document_meta, lang)
            for index, raw in enumerate(raw_chapters)
        ]
        return cls(chapters, language=lang, on_chapter_started=on_chapter_started)

    @classmethod
    def load(
        cls,
        path: str | Path,
        *,
        language: str | None = None,
        on_chapter_started: ChapterStartedListener | ChapterStartedCallback | None = None,
    ) -> FilmNarration:
        """Load ``film_chapters.{en,fr}.json`` or a raw ``film_*.json`` fixture.

        When ``language`` is omitted, ``film_chapters.en.json`` and
        ``film_chapters.fr.json`` select the language. Any other file defaults
        to French, which is the language of the raw fixture.
        """
        film_path = Path(path)
        selected = language if language is not None else _language_from_filename(film_path)
        if selected is None:
            selected = "fr"
        payload = json.loads(film_path.read_text(encoding="utf-8"))
        return cls.from_payload(payload, language=selected, on_chapter_started=on_chapter_started)

    @property
    def chapter_ids(self) -> tuple[str, ...]:
        return tuple(chapter.id for chapter in self._chapters)

    @property
    def cursor(self) -> NarrationCursor | None:
        """Next sentence to speak, or ``None`` when the film is finished."""
        if self._index >= len(self._lines):
            return None
        line = self._lines[self._index]
        return NarrationCursor(line.chapter_id, line.sentence_index)

    def pause(self) -> NarrationCursor | None:
        """Return the current cursor. Does not advance and does not rebuild text."""
        return self.cursor

    def resume(self, chapter_id: str, sentence_index: int) -> NarrationCursor:
        """Continue at this exact sentence. Raises ``ValueError`` when it does not exist."""
        if not isinstance(chapter_id, str):
            raise TypeError("chapter_id must be a string")
        if not chapter_id:
            raise ValueError("chapter_id must be a non-empty string")
        if isinstance(sentence_index, bool) or not isinstance(sentence_index, int):
            raise TypeError("sentence_index must be an int")
        if sentence_index < 0:
            raise ValueError("sentence_index must be >= 0")
        for index, line in enumerate(self._lines):
            if line.chapter_id == chapter_id and line.sentence_index == sentence_index:
                self._index = index
                cursor = self.cursor
                if cursor is None:
                    raise ValueError(f"chapter {chapter_id} has no sentence {sentence_index}")
                return cursor
        if chapter_id not in self._by_id:
            raise ValueError(f"unknown chapter id: {chapter_id}")
        raise ValueError(f"chapter {chapter_id} has no sentence {sentence_index}")

    def next_sentence(self) -> SpokenLine | None:
        """Speak the sentence at the cursor and advance by one.

        Returns the stored sentence object. The text is the string split at
        load time.
        """
        if self._index >= len(self._lines):
            return None
        line = self._lines[self._index]
        self._index += 1
        if line.chapter_id != self._last_spoken_chapter_id:
            self._emit_chapter_started(line)
        self._last_spoken_chapter_id = line.chapter_id
        return line

    def __iter__(self) -> Iterator[SpokenLine]:
        while (line := self.next_sentence()) is not None:
            yield line

    def _emit_chapter_started(self, line: SpokenLine) -> None:
        if self._on_chapter_started is None:
            return
        metadata = deepcopy(dict(line.metadata))
        metadata["sentence_index"] = line.sentence_index
        event = ChapterStarted(
            chapter_id=line.chapter_id,
            index=line.chapter_index,
            language=self.language,
            metadata=metadata,
        )
        self._on_chapter_started(event)
