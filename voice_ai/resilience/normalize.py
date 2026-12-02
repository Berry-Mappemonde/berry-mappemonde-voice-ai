"""Validators shared by conversation memory and session reconnect.

Free text is redacted and clipped before it can be stored. Identifiers that
could be a phone number are rejected instead of being echoed in an error.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from voice_ai.app.language import canonical_language
from voice_ai.resilience.caller_hash import redact_phone_numbers

_CHAPTER_ID = re.compile(r"^[A-Za-z][A-Za-z0-9._-]{0,63}$")
_SESSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_DIGITS_ONLY = re.compile(r"\d{8,}")
_SUMMARY_LIMIT = 280
_TURN_LIMIT = 500
_HISTORY_TURNS = 40
_ROLES = frozenset({"user", "assistant"})


def require_language(language: object) -> str:
    """Return ``en-US`` or ``fr-FR``. Accepts ``en``, ``fr``, and BCP-47 tags."""
    if not isinstance(language, str):
        raise TypeError("language must be a string")
    code = canonical_language(language)
    if code is None:
        raise ValueError("language must be English or French")
    return code


def require_session_id(session_id: object) -> str:
    """Return a call-session id. Raw phone numbers are rejected."""
    if not isinstance(session_id, str) or _SESSION_ID.fullmatch(session_id) is None:
        raise ValueError("session_id must be a call session id")
    if _DIGITS_ONLY.fullmatch(session_id) is not None:
        raise ValueError("session_id must be a call session id")
    return session_id


def require_film(film: object) -> tuple[str, int]:
    """Return ``(chapter_id, sentence_index)`` from a tuple or cursor."""
    chapter_id, sentence_index = _film_parts(film)
    if not isinstance(chapter_id, str) or _CHAPTER_ID.fullmatch(chapter_id) is None:
        raise ValueError("chapter_id must be a short letter-led token")
    if isinstance(sentence_index, bool) or not isinstance(sentence_index, int):
        raise TypeError("sentence_index must be an integer")
    if sentence_index < 0 or sentence_index > 100_000:
        raise ValueError("sentence_index is out of range")
    return chapter_id, sentence_index


def concise_summary(summary: object) -> str:
    """Redact phone numbers and clip a memory summary to a few sentences."""
    if not isinstance(summary, str):
        raise TypeError("summary must be a string")
    return _clip(redact_phone_numbers(summary), _SUMMARY_LIMIT)


def conversation_history(
    history: Sequence[Mapping[str, object]] | None,
) -> tuple[tuple[str, str], ...]:
    """Copy ``user`` and ``assistant`` turns. Phone numbers in the text are redacted."""
    if history is None:
        return ()
    if isinstance(history, (str, bytes)) or not isinstance(history, Sequence):
        raise TypeError("history must be a sequence of turns")
    turns: list[tuple[str, str]] = []
    for item in history:
        if not isinstance(item, Mapping):
            continue
        role = item.get("role")
        content = item.get("content")
        if role not in _ROLES or not isinstance(content, str):
            continue
        spoken = _clip(redact_phone_numbers(content), _TURN_LIMIT)
        if not spoken:
            continue
        turns.append((str(role), spoken))
        if len(turns) >= _HISTORY_TURNS:
            break
    return tuple(turns)


def _film_parts(film: object) -> tuple[object, object]:
    if isinstance(film, tuple) and len(film) == 2:
        return film[0], film[1]
    chapter_id = getattr(film, "chapter_id", None)
    sentence_index = getattr(film, "sentence_index", None)
    if chapter_id is None or sentence_index is None:
        raise TypeError("film must be (chapter_id, sentence_index)")
    return chapter_id, sentence_index


def _clip(text: str, limit: int) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if len(cleaned) <= limit:
        return cleaned
    if limit <= 3:
        return cleaned[:limit]
    return cleaned[: limit - 3].rstrip() + "..."
