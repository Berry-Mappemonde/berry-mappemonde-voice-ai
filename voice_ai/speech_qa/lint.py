"""Detect and clean voice-unfriendly Captain turns.

``SpeechQualityLinter`` reports raw Markdown, raw URLs, unexpanded maritime
units, and turns that exceed a word or character budget. ``sanitize_for_tts``
removes those artifacts. Numeric tokens are never rewritten and never sliced.
A grouped figure such as ``1 819`` or ``5,153`` is kept whole or dropped whole
when the budget cannot hold it. No digit is invented.

The functions are pure. They do not open a socket.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from voice_ai.speech_qa.language import normalize_lang
from voice_ai.speech_qa.lexicon import apply_pronunciation

DEFAULT_MAX_WORDS = 80
DEFAULT_MAX_CHARS = 420

_ISSUE_MESSAGES = {
    "length": "turn exceeds the word or character budget",
    "markdown": "raw markdown",
    "unit": "unexpanded unit",
    "url": "raw URL",
}

_FENCE = re.compile(r"```(?:[^\n`]*)\n?(.*?)```", re.DOTALL)
_AUTOLINK = re.compile(r"<(https?://[^>\s]+)>", re.IGNORECASE)
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>\[\]()]+")
_BOLD = re.compile(r"(\*\*|__)(.+?)\1", re.DOTALL)
_ITALIC_STAR = re.compile(r"(?<![\w*])\*(?!\s)([^*\n]+?)\*(?![\w*])")
_ITALIC_UNDER = re.compile(r"(?<![\w_])_(?!\s)([^_\n]+?)_(?![\w_])")
_STRIKE = re.compile(r"~~(.+?)~~", re.DOTALL)
_HEADING = re.compile(r"(?m)^[ \t]{0,3}#{1,6}[ \t]+")
_QUOTE = re.compile(r"(?m)^[ \t]{0,3}>[ \t]?")
_HR = re.compile(r"(?m)^[ \t]{0,3}(?:---|\*\*\*|___){1,}[ \t]*$")
_UL = re.compile(r"(?m)^[ \t]{0,3}[-*+][ \t]+")
_OL = re.compile(r"(?m)^[ \t]{0,3}(\d{1,2})\.[ \t]+")
_FOOTNOTE = re.compile(r"\[\^(\d+)\]")
_STRAY_TICKS = re.compile(r"`+")
_STRAY_STARS = re.compile(r"(?<!\d)\*+(?!\d)")
_STRAY_HASH = re.compile(r"(?<!\w)#{1,6}")
_TABLE_RULE = re.compile(r"(?m)^[ \t|:\-]{3,}$")

_UNIT_BODY = r"(?:°\s*[cf]|º\s*[cf]|℃|℉|kts|kt|kn|nmi|nm)"
_NUMBER_BODY = r"[+-]?(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+(?:[.,]\d+)?)"
_ATTACHED_UNIT = re.compile(
    rf"(?<![\w.])({_NUMBER_BODY})\s*({_UNIT_BODY})(?![\w])",
    re.IGNORECASE,
)
_BARE_UNIT = re.compile(rf"(?<![\w.])({_UNIT_BODY})(?![\w])", re.IGNORECASE)
_NUMBER_TOKEN = re.compile(rf"(?<![\d])({_NUMBER_BODY})(?![\d])")
_MARKDOWN_DETECTORS = (
    _FENCE,
    re.compile(r"`[^`\n]+`"),
    re.compile(r"\*\*|__"),
    _ITALIC_STAR,
    _IMAGE,
    _LINK,
    _HEADING,
    _QUOTE,
    _UL,
    _OL,
    _STRIKE,
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+")
_CLAUSE_SPLIT = re.compile(r"\s*(?:;|,|\u2014|\u2013)\s+")
_ATOM = re.compile(
    rf"{_NUMBER_BODY}(?:er|ère|ème|eme|st|nd|rd|th)?"
    r"|\s+"
    r"|[^\s\d+-]+"
    r"|[+-]"
)
_TRAILING_URL = ".,;:!?…"
_CLOSERS = ".!?…"


@dataclass(frozen=True, slots=True)
class SpeechIssue:
    """One lint finding. ``message`` never quotes a URL or a secret."""

    code: str
    message: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class SpeechLint:
    """Lint result for one turn. ``ok`` is true when ``issues`` is empty."""

    language: str
    word_count: int
    char_count: int
    max_words: int
    max_chars: int
    issues: tuple[SpeechIssue, ...]

    @property
    def ok(self) -> bool:
        return not self.issues


def require_budget(max_words: object, max_chars: object) -> tuple[int, int]:
    """Return the budget, or raise ``ValueError`` when it is not a positive int."""

    if isinstance(max_words, bool) or not isinstance(max_words, int) or max_words < 1:
        raise ValueError("max_words must be a positive integer")
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 1:
        raise ValueError("max_chars must be a positive integer")
    return max_words, max_chars


def _require_text(text: object) -> str:
    if not isinstance(text, str):
        raise TypeError("text must be a str")
    return text


def number_tokens(text: str) -> tuple[str, ...]:
    """Return numeric tokens, including signs and grouped thousands.

    ``1 819``, ``5,153``, ``12,5``, and ``-3`` are each one token. The
    characters inside the token are the written form, not a parsed value.
    """

    if not isinstance(text, str):
        raise TypeError("text must be a str")
    return tuple(match.group(1) for match in _NUMBER_TOKEN.finditer(text))


def _is_one(raw: str) -> bool:
    compact = re.sub(r"[ \u00a0\u202f]", "", raw)
    if compact[:1] in "+-":
        sign = compact[0]
        compact = compact[1:]
    else:
        sign = ""
    compact = compact.replace(",", ".")
    try:
        value = float(compact)
    except ValueError:
        return False
    if sign == "-":
        value = -value
    return value == 1.0


def _unit_kind(unit: str) -> str:
    folded = "".join(unit.casefold().split())
    folded = folded.replace("º", "°")
    if folded in {"kts", "kt", "kn"}:
        return "knot"
    if folded in {"nmi", "nm"}:
        return "nm"
    core = folded.replace("°", "")
    if core in {"f", "℉"} or folded.endswith("f"):
        return "f"
    return "c"


def _unit_words(language: str, kind: str, number: str | None) -> str:
    one = _is_one(number) if number else False
    if language == "fr":
        if kind == "knot":
            return "nœud" if one else "nœuds"
        if kind == "nm":
            return "mille nautique" if one else "milles nautiques"
        if kind == "f":
            return "degré Fahrenheit" if one else "degrés Fahrenheit"
        return "degré Celsius" if one else "degrés Celsius"
    if kind == "knot":
        return "knot" if one else "knots"
    if kind == "nm":
        return "nautical mile" if one else "nautical miles"
    if kind == "f":
        return "degree Fahrenheit" if one else "degrees Fahrenheit"
    return "degree Celsius" if one else "degrees Celsius"


def _expand_units(text: str, language: str) -> str:
    def attached(match: re.Match[str]) -> str:
        number = match.group(1)
        words = _unit_words(language, _unit_kind(match.group(2)), number)
        return f"{number} {words}"

    def bare(match: re.Match[str]) -> str:
        return _unit_words(language, _unit_kind(match.group(1)), None)

    expanded = _ATTACHED_UNIT.sub(attached, text)
    return _BARE_UNIT.sub(bare, expanded)


def _trim_url(match: re.Match[str]) -> str:
    raw = match.group(0)
    trail = ""
    while raw and raw[-1] in _TRAILING_URL:
        trail = raw[-1] + trail
        raw = raw[:-1]
    return " " + trail


def strip_voice_markup(text: str) -> str:
    """Remove Markdown and raw URLs. Link labels and code contents stay.

    Digits that live only inside a removed URL are removed with that URL.
    Digits outside the URL stay character for character.
    """

    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _FENCE.sub(lambda match: match.group(1), cleaned)
    cleaned = cleaned.replace("```", " ")
    cleaned = _AUTOLINK.sub(" ", cleaned)
    cleaned = _IMAGE.sub(lambda match: match.group(1), cleaned)
    cleaned = _LINK.sub(lambda match: match.group(1), cleaned)
    cleaned = _URL.sub(_trim_url, cleaned)
    cleaned = _BOLD.sub(lambda match: match.group(2), cleaned)
    cleaned = _ITALIC_STAR.sub(lambda match: match.group(1), cleaned)
    cleaned = _ITALIC_UNDER.sub(lambda match: match.group(1), cleaned)
    cleaned = _STRIKE.sub(lambda match: match.group(1), cleaned)
    cleaned = _HEADING.sub("", cleaned)
    cleaned = _QUOTE.sub("", cleaned)
    cleaned = _HR.sub(" ", cleaned)
    cleaned = _UL.sub("", cleaned)
    cleaned = _OL.sub(lambda match: f"{match.group(1)} ", cleaned)
    cleaned = _FOOTNOTE.sub(lambda match: match.group(1), cleaned)
    cleaned = _TABLE_RULE.sub(" ", cleaned)
    cleaned = cleaned.replace("|", " ")
    cleaned = _STRAY_TICKS.sub("", cleaned)
    cleaned = cleaned.replace("**", "").replace("__", "")
    cleaned = _STRAY_STARS.sub("", cleaned)
    cleaned = _STRAY_HASH.sub("", cleaned)
    return cleaned


def _flatten(text: str) -> str:
    kept: list[str] = []
    for character in text:
        if character in "\n\t":
            kept.append(" ")
            continue
        if unicodedata.category(character).startswith("C"):
            continue
        kept.append(character)
    flat = "".join(kept)
    flat = re.sub(r"[ \t]{2,}", " ", flat)
    flat = re.sub(r"\s+([.!?…,;:])", r"\1", flat)
    flat = re.sub(r"([.!?])\1+", r"\1", flat)
    return flat.strip()


def _word_count(text: str) -> int:
    return len(text.split())


def _fits(text: str, max_words: int, max_chars: int) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    return _word_count(stripped) <= max_words and len(stripped) <= max_chars


def _close(text: str) -> str:
    piece = text.strip().rstrip(" \t,;:")
    if not piece:
        return ""
    if piece[-1] not in _CLOSERS:
        piece += "."
    return piece


def _split_sentences(text: str) -> list[str]:
    parts = [part.strip() for part in _SENTENCE_SPLIT.split(text) if part.strip()]
    return parts


def _join_spoken(parts: list[str]) -> str:
    closed = [_close(part) for part in parts]
    return " ".join(part for part in closed if part)


def _take_prefix(parts: list[str], max_words: int, max_chars: int) -> str:
    kept: list[str] = []
    for part in parts:
        candidate = _join_spoken(kept + [part])
        if candidate and _fits(candidate, max_words, max_chars):
            kept.append(part)
            continue
        break
    if not kept:
        return ""
    return _join_spoken(kept)


def _atoms(text: str) -> list[str]:
    return [match.group(0) for match in _ATOM.finditer(text)]


def _token_prefix(text: str, max_words: int, max_chars: int) -> str:
    kept: list[str] = []
    for atom in _atoms(text.strip()):
        trial = _close("".join(kept + [atom]).strip())
        if trial and _fits(trial, max_words, max_chars):
            kept.append(atom)
            continue
        break
    if not kept:
        return ""
    return _close("".join(kept).strip())


def fit_turn(text: str, max_words: int, max_chars: int) -> str:
    """Keep a spoken prefix inside the budget without slicing a numeric token."""

    stripped = text.strip()
    if not stripped:
        return ""
    closed = _close(stripped)
    if _fits(closed, max_words, max_chars):
        return closed
    if _fits(stripped, max_words, max_chars):
        return stripped
    sentences = _split_sentences(stripped)
    chosen = _take_prefix(sentences, max_words, max_chars)
    if chosen:
        return chosen
    first = sentences[0] if sentences else stripped
    clauses = [clause.strip() for clause in _CLAUSE_SPLIT.split(first) if clause.strip()]
    if len(clauses) > 1:
        chosen = _take_prefix(clauses, max_words, max_chars)
        if chosen:
            return chosen
    return _token_prefix(first, max_words, max_chars)


def _issue(code: str, start: int, end: int) -> SpeechIssue:
    return SpeechIssue(code=code, message=_ISSUE_MESSAGES[code], start=start, end=end)


def _spans(pattern: re.Pattern[str], text: str) -> list[tuple[int, int]]:
    found: list[tuple[int, int]] = []
    for match in pattern.finditer(text):
        start, end = match.span()
        if end > start:
            found.append((start, end))
    return found


def _url_spans(text: str) -> list[tuple[int, int]]:
    found: list[tuple[int, int]] = []
    for match in _URL.finditer(text):
        raw = match.group(0)
        end = match.end()
        while raw and raw[-1] in _TRAILING_URL:
            raw = raw[:-1]
            end -= 1
        if end > match.start():
            found.append((match.start(), end))
    for match in _AUTOLINK.finditer(text):
        found.append(match.span())
    return found


class SpeechQualityLinter:
    """Offline lint for one spoken turn. The default language is English."""

    def __init__(
        self,
        *,
        max_words: int = DEFAULT_MAX_WORDS,
        max_chars: int = DEFAULT_MAX_CHARS,
        language: str = "en",
    ) -> None:
        self.max_words, self.max_chars = require_budget(max_words, max_chars)
        self.language = normalize_lang(language)

    def lint(self, text: str, lang: str | None = None) -> SpeechLint:
        """Report artifacts on ``text`` without modifying it."""

        raw = _require_text(text)
        language = self.language if lang is None else normalize_lang(lang)
        stripped = raw.strip()
        issues: list[SpeechIssue] = []
        seen: set[tuple[str, int, int]] = set()

        def add(code: str, start: int, end: int) -> None:
            key = (code, start, end)
            if key in seen:
                return
            seen.add(key)
            issues.append(_issue(code, start, end))

        for pattern in _MARKDOWN_DETECTORS:
            for start, end in _spans(pattern, raw):
                add("markdown", start, end)
        for start, end in _url_spans(raw):
            add("url", start, end)
        attached = _spans(_ATTACHED_UNIT, raw)
        for start, end in attached:
            add("unit", start, end)
        for start, end in _spans(_BARE_UNIT, raw):
            covered = any(
                a_start <= start and end <= a_end for a_start, a_end in attached
            )
            if not covered:
                add("unit", start, end)
        if stripped and (
            _word_count(stripped) > self.max_words or len(stripped) > self.max_chars
        ):
            add("length", 0, len(raw))
        issues.sort(key=lambda item: (item.start, item.code, item.end))
        return SpeechLint(
            language=language,
            word_count=_word_count(stripped),
            char_count=len(stripped),
            max_words=self.max_words,
            max_chars=self.max_chars,
            issues=tuple(issues),
        )


def sanitize_for_tts(
    text: str,
    lang: str,
    *,
    max_words: int = DEFAULT_MAX_WORDS,
    max_chars: int = DEFAULT_MAX_CHARS,
    pronounce: bool = True,
) -> str:
    """Return plain text that can be streamed to ConversationRelay.

    Pipeline: drop Markdown and URLs, expand ``kn`` / ``NM`` / ``nm`` / ``°C``
    / ``°F``, apply the pronunciation alias table, then keep a prefix that
    fits the budget. Numeric tokens are copied unchanged.
    """

    raw = _require_text(text)
    language = normalize_lang(lang)
    word_budget, char_budget = require_budget(max_words, max_chars)
    cleaned = strip_voice_markup(raw)
    cleaned = _flatten(cleaned)
    cleaned = _expand_units(cleaned, language)
    if pronounce:
        cleaned = apply_pronunciation(cleaned, language)
    cleaned = _flatten(cleaned)
    return fit_turn(cleaned, word_budget, char_budget)
