"""Shorten a written plan by dropping whole sentences. No new numbers."""

from __future__ import annotations

import copy
from typing import Any

from voice_ai.narrative.budget import (
    film_char_budget,
    film_estimated_seconds,
    resolve_duration,
    script_chars,
    sentences,
)


def condense_written_plan(full_plan: dict, seconds: Any, *, lang: str = "fr") -> dict:
    """Fit ``full_plan`` to the character budget.

    The full story (``seconds`` of 0 or ``full``) is returned unchanged apart
    from its length fields. A shorter cut deletes whole sentences, then whole
    middle chapters. It never rewrites a digit and never calls out.
    """

    del lang
    plan = copy.deepcopy(full_plan)
    length = resolve_duration(seconds)
    chapters = [chapter for chapter in (plan.get("chapters") or []) if isinstance(chapter, dict)]
    if length > 0:
        _trim_to_budget(chapters, film_char_budget(length))
    for chapter in chapters:
        chapter["anchors"] = []
    plan["chapters"] = chapters
    plan["chars"] = script_chars(chapters)
    plan["targetSeconds"] = length
    plan["estimatedSeconds"] = film_estimated_seconds(plan["chars"])
    plan["source"] = plan.get("source") or "rules"
    return plan


_ENDING_MARKERS = (
    "bateau est à la rochelle",
    "boat is in la rochelle",
)


def _protected_sentence(sentence: str) -> bool:
    folded = sentence.casefold()
    return any(marker in folded for marker in _ENDING_MARKERS)


def _trim_to_budget(chapters: list[dict], budget: int) -> None:
    if budget <= 0:
        return
    guard = 0
    while script_chars(chapters) > budget and guard < 500:
        guard += 1
        target, index = _longest_drop(chapters)
        if target is not None and index is not None:
            parts = sentences(str(target.get("text") or ""))
            del parts[index]
            target["text"] = " ".join(parts).strip()
            continue
        if len(chapters) > 2:
            middle = max(
                range(1, len(chapters) - 1),
                key=lambda item: len(str(chapters[item].get("text") or "")),
            )
            del chapters[middle]
            continue
        if (
            len(chapters) == 2
            and not _chapter_has_ending(chapters[1])
            and script_chars(chapters[:1]) <= budget
        ):
            del chapters[1]
            continue
        break


def _chapter_has_ending(chapter: dict) -> bool:
    return _protected_sentence(str(chapter.get("text") or ""))


def _drop_index(parts: list[str]) -> int | None:
    candidates = [
        index
        for index, sentence in enumerate(parts)
        if index != 0 and not _protected_sentence(sentence)
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda index: len(parts[index]))


def _longest_drop(chapters: list[dict]) -> tuple[dict | None, int | None]:
    chosen: dict | None = None
    chosen_index: int | None = None
    chosen_length = -1
    for chapter in chapters:
        parts = sentences(str(chapter.get("text") or ""))
        index = _drop_index(parts)
        if index is None:
            continue
        length = len(str(chapter.get("text") or ""))
        if length > chosen_length:
            chosen = chapter
            chosen_index = index
            chosen_length = length
    return chosen, chosen_index
