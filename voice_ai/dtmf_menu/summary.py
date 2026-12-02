"""Offline post-call summary.

The shape follows a Conversation Intelligence summary without calling a
service. Every stored string is passed through ``redact_text`` first.
Emails, phone numbers, and card-like digit runs are not kept.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from voice_ai.dtmf_menu.language import normalize_language
from voice_ai.dtmf_menu.redact import redact_text
from voice_ai.dtmf_menu.router import REASON_INVALID, DtmfRoute

_UNSET = object()


@dataclass(frozen=True, slots=True)
class CallSummary:
    """Zero-PII post-call summary. Highlights are already redacted."""

    topics_covered: tuple[str, ...]
    languages_used: tuple[str, ...]
    stops_discussed: tuple[str, ...]
    film_chapter_reached: str | None
    sms_sent: bool
    handoff_requested: bool
    refusal_count: int
    highlights: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "topics_covered": list(self.topics_covered),
            "languages_used": list(self.languages_used),
            "stops_discussed": list(self.stops_discussed),
            "film_chapter_reached": self.film_chapter_reached,
            "sms_sent": self.sms_sent,
            "handoff_requested": self.handoff_requested,
            "refusal_count": self.refusal_count,
            "highlights": list(self.highlights),
        }

    def to_json(self) -> str:
        """Deterministic JSON. Keys are sorted. French text is not escaped."""
        return json.dumps(self.to_dict(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"

    def to_markdown(self) -> str:
        """English labels and one bullet per redacted highlight."""
        lines = [
            "# Post-call summary",
            "",
            f"- Topics covered: {_render_list(self.topics_covered)}",
            f"- Languages used: {_render_list(self.languages_used)}",
            f"- Stops discussed: {_render_list(self.stops_discussed)}",
            f"- Film chapter reached: {self.film_chapter_reached or 'none'}",
            f"- SMS sent: {_yes_no(self.sms_sent)}",
            f"- Handoff requested: {_yes_no(self.handoff_requested)}",
            f"- Refusal count: {self.refusal_count}",
            "",
            "## Highlights",
            "",
        ]
        if not self.highlights:
            lines.append("- none")
        else:
            for item in self.highlights:
                lines.append(f"- {item}")
        lines.append("")
        return "\n".join(lines)


class CallSummaryGenerator:
    """Build a ``CallSummary`` from keypad decisions and optional caller text."""

    def generate(
        self,
        source: Sequence[DtmfRoute] | Sequence[str] | str | None = None,
        *,
        utterances: Sequence[str] = (),
        topics: Sequence[str] = (),
        languages: Sequence[str] = (),
        stops: Sequence[str] = (),
        film_chapter: Any = _UNSET,
        sms_sent: bool = False,
        handoff_requested: bool | None = None,
    ) -> CallSummary:
        """Summarize ``source``. Free text is redacted before it is stored."""
        routes, source_utterances = _coerce_source(source)
        extra_utterances = _require_strings(utterances, "utterances")
        if not isinstance(sms_sent, bool):
            raise TypeError("sms_sent must be a bool")
        if handoff_requested is not None and not isinstance(handoff_requested, bool):
            raise TypeError("handoff_requested must be a bool")

        topic_values = [route.action for route in routes if route.accepted]
        topic_values.extend(_require_strings(topics, "topics"))
        language_values = [route.language for route in routes]
        language_values.extend(_require_strings(languages, "languages"))
        stop_values: list[str] = []
        for route in routes:
            if route.accepted:
                stop_values.extend(route.stops)
        stop_values.extend(_require_strings(stops, "stops"))

        derived_chapter: str | None = None
        for route in routes:
            if route.accepted and route.film_chapter:
                derived_chapter = route.film_chapter
        if film_chapter is not _UNSET:
            if film_chapter is None:
                derived_chapter = None
            elif isinstance(film_chapter, str):
                derived_chapter = film_chapter
            else:
                raise TypeError("film_chapter must be a string")

        refusal_count = sum(1 for route in routes if not route.accepted)
        handoff = (
            any(route.handoff_requested for route in routes)
            if handoff_requested is None
            else handoff_requested
        )

        highlight_values = [_route_highlight(route) for route in routes]
        highlight_values.extend(source_utterances)
        highlight_values.extend(extra_utterances)

        return CallSummary(
            topics_covered=_labels(topic_values),
            languages_used=_languages(language_values),
            stops_discussed=_labels(stop_values),
            film_chapter_reached=_chapter(derived_chapter),
            sms_sent=sms_sent,
            handoff_requested=handoff,
            refusal_count=refusal_count,
            highlights=_highlights(highlight_values),
        )

    summarize = generate


def _coerce_source(
    source: Sequence[DtmfRoute] | Sequence[str] | str | None,
) -> tuple[tuple[DtmfRoute, ...], tuple[str, ...]]:
    if source is None:
        return (), ()
    if isinstance(source, DtmfRoute):
        return (source,), ()
    if isinstance(source, str):
        return (), (source,)
    if isinstance(source, Sequence) and not isinstance(source, (bytes, bytearray)):
        if all(isinstance(item, DtmfRoute) for item in source):
            return tuple(item for item in source if isinstance(item, DtmfRoute)), ()
        if all(isinstance(item, str) for item in source):
            return (), tuple(item for item in source if isinstance(item, str))
    raise TypeError("source must be routes or text")


def _require_strings(values: Sequence[str], label: str) -> tuple[str, ...]:
    if isinstance(values, str) or not isinstance(values, Sequence):
        raise TypeError(f"{label} must be a sequence of strings")
    cleaned: list[str] = []
    for item in values:
        if not isinstance(item, str):
            raise TypeError(f"{label} must be a sequence of strings")
        cleaned.append(item)
    return tuple(cleaned)


def _labels(values: Sequence[str]) -> tuple[str, ...]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = _collapse(value)
        if not text or text in seen:
            continue
        seen.add(text)
        cleaned.append(text)
    return tuple(cleaned)


def _languages(values: Sequence[str]) -> tuple[str, ...]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for value in values:
        try:
            language = normalize_language(value)
        except (TypeError, ValueError):
            continue
        if language in seen:
            continue
        seen.add(language)
        cleaned.append(language)
    return tuple(cleaned)


def _chapter(value: str | None) -> str | None:
    if value is None:
        return None
    text = _collapse(value)
    if not text:
        return None
    return text


def _highlights(values: Sequence[str]) -> tuple[str, ...]:
    cleaned: list[str] = []
    for value in values:
        text = _collapse(value)
        if text:
            cleaned.append(text)
    return tuple(cleaned)


def _collapse(value: str) -> str:
    return " ".join(redact_text(value).split())


def _route_highlight(route: DtmfRoute) -> str:
    if route.accepted:
        return route.spoken
    reason = REASON_INVALID if route.refusal is None else route.refusal.reason
    count = 0 if route.refusal is None else route.refusal.digit_count
    if route.language == "fr":
        return f"Séquence au clavier refusée ({reason}, digit_count={count})."
    return f"Keypad sequence refused ({reason}, digit_count={count})."


def _render_list(values: Sequence[str]) -> str:
    if not values:
        return "none"
    return ", ".join(values)


def _yes_no(flag: bool) -> str:
    if flag:
        return "yes"
    return "no"
