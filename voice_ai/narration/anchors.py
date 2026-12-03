"""Strictly monotonic ``charIdx`` to ``t`` anchors for map sync.

Text edits move anchors with their sentence. A deleted sentence, or a place
that is no longer spoken, drops its anchor. ``charIdx`` stays strictly
increasing and ``t`` never moves backward, for a full narration and for the
condensed 2, 3, 5, and 10 minute windows.

Nothing here opens a socket or reads the clock.
"""

from __future__ import annotations

import difflib
import itertools
import re
from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

FILM_ESTIMATE_CPS = 15
NARRATION_WINDOWS: dict[str, int] = {
    "2": 120,
    "3": 180,
    "5": 300,
    "10": 600,
    "full": 0,
}
_EVENT_TITLE_KINDS = frozenset({"project", "amp", "sci"})
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+")
_LEAD_DATE_FR_RE = re.compile(
    r"^(?:Le |À partir du )?((?:1er|\d{1,2}) (?:janvier|février|mars|avril|mai|juin|"
    r"juillet|août|septembre|octobre|novembre|décembre)(?: \d{4})?), ",
    re.IGNORECASE,
)
_LEAD_DATE_EN_RE = re.compile(
    r"^(?:On )?((?:\d{1,2}) (?:January|February|March|April|May|June|July|"
    r"August|September|October|November|December)(?: \d{4})?), ",
    re.IGNORECASE,
)
_WINDOW_ERROR = "narration window must be 2, 3, 5, or 10 minutes, or full"


def narration_window_seconds(window: str | int | None) -> int:
    """Return seconds for a condensed window. ``0`` is the full narration."""

    if window is None or window == 0:
        return 0
    if isinstance(window, bool):
        raise TypeError(_WINDOW_ERROR)
    if isinstance(window, int):
        return _seconds_from_int(window)
    if not isinstance(window, str):
        raise TypeError("narration window must be a string or an int")
    key = window.strip().lower().replace(" ", "")
    if key.endswith("min"):
        key = key[:-3]
    elif key.endswith("m") and key[:-1].isdigit():
        key = key[:-1]
    if key in NARRATION_WINDOWS:
        return NARRATION_WINDOWS[key]
    if key.isdigit():
        return _seconds_from_int(int(key))
    raise ValueError(_WINDOW_ERROR)


def char_budget(window: str | int | None) -> int:
    """Character ceiling at 15 characters per second. ``0`` means no ceiling."""

    seconds = narration_window_seconds(window)
    if seconds <= 0:
        return 0
    return seconds * FILM_ESTIMATE_CPS


def ms(value: Any) -> int | None:
    """Parse an ISO instant or an epoch millisecond count. ``None`` if unknown."""

    if isinstance(value, bool):
        return None
    if isinstance(value, int | float) and not isinstance(value, bool) and value > 1e11:
        return int(value)
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return int(parsed.timestamp() * 1000)


def iso(millis: int | None) -> str | None:
    """Format epoch milliseconds as a UTC instant. ``None`` stays ``None``."""

    if millis is None:
        return None
    moment = datetime.fromtimestamp(millis / 1000.0, tz=UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def sentences(text: str) -> list[str]:
    """Split spoken prose on sentence punctuation followed by whitespace."""

    return [part.strip() for part in _SENTENCE_SPLIT.split(text or "") if part.strip()]


def sentence_starts(text: str, parts: Sequence[str]) -> list[int]:
    """Character index of each sentence inside ``text``."""

    starts: list[int] = []
    cursor = 0
    source = text or ""
    for sentence in parts:
        found = source.find(sentence, cursor)
        if found < 0:
            found = cursor
        starts.append(found)
        cursor = found + max(1, len(sentence))
    return starts


def snapshot_texts(chapters: Sequence[Mapping[str, Any]]) -> list[tuple[dict[str, Any], str]]:
    """Remember each chapter object and the text it had before an edit."""

    saved: list[tuple[dict[str, Any], str]] = []
    for chapter in chapters:
        if isinstance(chapter, dict):
            saved.append((chapter, str(chapter.get("text") or "")))
    return saved


def strict_increasing_anchors(anchors: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """Return anchors whose ``charIdx`` increases and whose ``t`` never goes backward."""

    ordered = sorted(
        (_plain_anchor(anchor) for anchor in anchors or [] if isinstance(anchor, Mapping)),
        key=lambda anchor: _char_idx(anchor),
    )
    out: list[dict[str, Any]] = []
    last_idx = -1
    last_t: int | None = None
    for anchor in ordered:
        idx = _char_idx(anchor)
        if idx <= last_idx:
            idx = last_idx + 1
        last_idx = idx
        raw_t = anchor.get("t")
        instant = raw_t if isinstance(raw_t, int) and not isinstance(raw_t, bool) else ms(raw_t)
        if last_t is not None and instant is not None and instant < last_t:
            instant = last_t
        if instant is not None:
            last_t = instant
        row = {**anchor, "charIdx": idx}
        if instant is not None:
            if isinstance(raw_t, str) and ms(raw_t) == instant:
                row["t"] = raw_t
            else:
                row["t"] = iso(instant)
        out.append(row)
    return out


def monotonic_points(
    anchors: Sequence[Mapping[str, Any]] | None,
) -> list[tuple[int, int, str]]:
    """``(charIdx, epoch ms, original t)`` after the monotonic pass. Points without ``t`` drop."""

    points: list[tuple[int, int, str]] = []
    for anchor in strict_increasing_anchors(anchors):
        instant = ms(anchor.get("t"))
        if instant is None:
            continue
        label = anchor.get("t")
        text = label if isinstance(label, str) else iso(instant) or ""
        points.append((int(anchor["charIdx"]), instant, text))
    return points


def interpolate_anchor_ms(
    anchors: Sequence[Mapping[str, Any]] | None,
    char_idx: int,
) -> int | None:
    """Linear ``charIdx`` to epoch milliseconds. The result never decreases as ``charIdx`` grows."""

    points = monotonic_points(anchors)
    if not points:
        return None
    index = _char_idx({"charIdx": char_idx})
    if index <= points[0][0]:
        return points[0][1]
    if index >= points[-1][0]:
        return points[-1][1]
    for (left_idx, left_t, _left_label), (right_idx, right_t, _right_label) in itertools.pairwise(
        points
    ):
        if left_idx <= index <= right_idx:
            return _lerp(left_idx, left_t, right_idx, right_t, index)
    return points[-1][1]


def resolve_t_for_char_idx(
    anchors: Sequence[Mapping[str, Any]] | None,
    char_idx: int,
    *,
    t_a: Any = None,
    t_b: Any = None,
) -> str | None:
    """Instant spoken at ``char_idx``. Knots keep their original ``t`` string.

    The clock is clamped to ``[t_a, t_b]`` when both ends parse and ``t_b`` is
    not earlier than ``t_a``. Clamping stays monotonic.
    """

    points = monotonic_points(anchors)
    if not points:
        return None
    index = _char_idx({"charIdx": char_idx})
    instant = interpolate_anchor_ms(points_as_anchors(points), index)
    if instant is None:
        return None
    instant = _clamp_window(instant, t_a, t_b)
    for point_idx, point_t, label in points:
        if point_idx == index and point_t == instant and label:
            return label
    return iso(instant)


def char_idx_at_instant(chapter: Mapping[str, Any], t_ms: int | None) -> int:
    """Inverse lookup: character the narration is speaking at ``t_ms``."""

    text = str(chapter.get("text") or "")
    points = sorted(
        (_char_idx(anchor), parsed)
        for anchor in chapter.get("anchors") or []
        if isinstance(anchor, Mapping) and (parsed := ms(anchor.get("t"))) is not None
    )
    if t_ms is None:
        return 0
    if len(points) < 2:
        start, end = ms(chapter.get("tA")), ms(chapter.get("tB"))
        if start is None or end is None or end <= start:
            return 0
        fraction = max(0.0, min(1.0, (t_ms - start) / (end - start)))
        return round(fraction * max(0, len(text) - 1))
    if t_ms <= points[0][1]:
        return points[0][0]
    for (left_idx, left_t), (right_idx, right_t) in itertools.pairwise(points):
        if left_t <= t_ms <= right_t:
            if right_t == left_t:
                return left_idx
            span = right_t - left_t
            return round(left_idx + (right_idx - left_idx) * (t_ms - left_t) / span)
    return points[-1][0]


def remap_anchors_after_edit(
    anchors: Sequence[Mapping[str, Any]] | None,
    old_text: str,
    new_text: str,
) -> list[dict[str, Any]]:
    """Follow each anchor onto its sentence. A cut sentence or a lost place drops the anchor."""

    old_sentences, new_sentences = sentences(old_text), sentences(new_text)
    old_starts = sentence_starts(old_text, old_sentences)
    new_starts = sentence_starts(new_text, new_sentences)
    target = _sentence_targets(old_sentences, new_sentences)
    moved: list[dict[str, Any]] = []
    for anchor in anchors or []:
        if not isinstance(anchor, Mapping):
            continue
        place = str(anchor.get("place") or "")
        if place and place in old_text and place not in new_text:
            continue
        idx = _char_idx(anchor)
        sentence_index = _sentence_index_at(old_starts, idx)
        if sentence_index is None:
            moved.append({**_plain_anchor(anchor), "charIdx": 0})
            continue
        mapped = target.get(sentence_index)
        if mapped is None or mapped >= len(new_sentences) or mapped >= len(new_starts):
            continue
        offset = idx - old_starts[sentence_index]
        old_len = max(1, len(old_sentences[sentence_index]))
        new_len = len(new_sentences[mapped])
        if old_sentences[sentence_index] != new_sentences[mapped]:
            offset = round(offset * new_len / old_len)
        moved.append(
            {
                **_plain_anchor(anchor),
                "charIdx": new_starts[mapped] + max(0, min(offset, new_len)),
            }
        )
    bounded = [
        anchor
        for anchor in strict_increasing_anchors(moved)
        if int(anchor["charIdx"]) <= len(new_text or "")
    ]
    return bounded


def reindex_edited_chapters(before: Sequence[tuple[dict[str, Any], str]]) -> None:
    """After an edit, follow anchors sentence by sentence and place bubbles on the final text."""

    for chapter, old_text in before:
        if not isinstance(chapter, dict):
            continue
        new_text = str(chapter.get("text") or "")
        current = chapter.get("anchors") or []
        if new_text != old_text:
            chapter["anchors"] = remap_anchors_after_edit(current, old_text, new_text)
        else:
            chapter["anchors"] = strict_increasing_anchors(current)
        place_chapter_events(chapter)


def with_written_text(
    chapter: Mapping[str, Any],
    written_text: str,
    anchors: Sequence[Mapping[str, Any]] | None,
) -> dict[str, Any]:
    """Chapter whose bubbles sit on the written text, not on the raw draft."""

    out = dict(chapter)
    out["text"] = written_text
    out["anchors"] = strict_increasing_anchors(anchors)
    place_chapter_events(out)
    return out


def place_chapter_events(chapter: dict[str, Any]) -> None:
    """Spoken bubble: start of its sentence. Otherwise: the instant the narration reaches."""

    text = str(chapter.get("text") or "")
    last = max(0, len(text) - 1)
    placed: list[dict[str, Any]] = []
    for event in chapter.get("events") or []:
        if not isinstance(event, Mapping):
            continue
        idx = event_spoken_at(text, event)
        if idx < 0:
            card = event.get("card") if isinstance(event.get("card"), Mapping) else {}
            instant = ms(card.get("at") or event.get("t") or event.get("at"))
            idx = char_idx_at_instant(chapter, instant)
        row = _plain_anchor(event)
        row["charIdx"] = max(0, min(int(idx), last))
        placed.append(row)
    placed.sort(key=lambda event: int(event["charIdx"]))
    chapter["events"] = placed


def event_spoken_at(text: str, event: Mapping[str, Any]) -> int:
    """Start of the sentence that speaks the bubble, or ``-1`` when it is not spoken."""

    card = event.get("card") if isinstance(event.get("card"), Mapping) else {}
    fact = str(event.get("fact") or card.get("text") or "").strip()
    needles: list[str] = []
    if fact:
        needles.append(fact[:28])
        lead = _LEAD_DATE_FR_RE.match(fact) or _LEAD_DATE_EN_RE.match(fact)
        if lead:
            rest = fact[lead.end() :]
            if len(rest) >= 16:
                needles.append(rest[:28])
                needles.append((rest[:1].upper() + rest[1:])[:28])
    for needle in needles:
        if len(needle) >= 12:
            found = text.find(needle)
            if found >= 0:
                return found
    title = short_name(str(event.get("title") or ""))
    if str(event.get("kind") or "") in _EVENT_TITLE_KINDS and len(title) >= 6 and title in text:
        return text.index(title)
    return -1


def short_name(name: str) -> str:
    """Drop a trailing Berry qualifier. The rest of the title stays as written."""

    return re.sub(r"\s*\(Berry, Indre\)\s*", "", str(name or "")).strip()


def condense_chapters(
    chapters: Sequence[Mapping[str, Any]],
    window: str | int | None = None,
) -> list[dict[str, Any]]:
    """Fit a script to one narration window and reindex its anchors.

    ``full`` and ``0`` keep the text. A condensed window drops whole sentences
    from the end until the 15 character-per-second ceiling holds, always
    leaving the first sentence of the first chapter. The caller's chapters are
    not mutated.
    """

    prepared: list[dict[str, Any]] = deepcopy(
        [dict(chapter) for chapter in chapters if isinstance(chapter, Mapping)]
    )
    before = snapshot_texts(prepared)
    budget = char_budget(window)
    if budget > 0:
        _trim_chapters(prepared, budget)
    reindex_edited_chapters(before)
    for chapter in prepared:
        text = str(chapter.get("text") or "")
        chapter["sentenceCharIdx"] = sentence_starts(text, sentences(text))
    return prepared


def points_as_anchors(points: Sequence[tuple[int, int, str]]) -> list[dict[str, Any]]:
    """Adapt interpolation points back into anchor rows."""

    return [{"charIdx": idx, "t": label or iso(instant)} for idx, instant, label in points]


def _seconds_from_int(window: int) -> int:
    if window in (2, 3, 5, 10):
        return window * 60
    if window in (120, 180, 300, 600):
        return window
    raise ValueError(_WINDOW_ERROR)


def _char_idx(anchor: Mapping[str, Any]) -> int:
    raw = anchor.get("charIdx", 0)
    if isinstance(raw, bool):
        return 0
    if isinstance(raw, int):
        return max(raw, 0)
    try:
        parsed = int(raw)
    except (TypeError, ValueError):
        return 0
    return max(parsed, 0)


def _plain_anchor(anchor: Mapping[str, Any]) -> dict[str, Any]:
    return {str(key): value for key, value in anchor.items()}


def _sentence_index_at(starts: Sequence[int], char_idx: int) -> int | None:
    earlier = [index for index, start in enumerate(starts) if start <= char_idx]
    if not earlier:
        return None
    return earlier[-1]


def _sentence_targets(old: Sequence[str], new: Sequence[str]) -> dict[int, int | None]:
    target: dict[int, int | None] = {}
    matcher = difflib.SequenceMatcher(a=list(old), b=list(new), autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        for offset, index in enumerate(range(i1, i2)):
            if op == "equal":
                target[index] = j1 + offset
            elif op == "replace":
                span = j2 - j1
                if span <= 0:
                    target[index] = None
                else:
                    target[index] = j1 + min(offset, span - 1)
            else:
                target[index] = None
    return target


def _lerp(left_idx: int, left_t: int, right_idx: int, right_t: int, char_idx: int) -> int:
    if right_idx == left_idx or right_t == left_t:
        return left_t
    span = right_idx - left_idx
    delta = char_idx - left_idx
    if right_t >= left_t:
        instant = left_t + ((right_t - left_t) * delta + span // 2) // span
        return min(right_t, max(left_t, instant))
    instant = left_t + ((right_t - left_t) * delta - span // 2) // span
    return max(right_t, min(left_t, instant))


def _clamp_window(instant: int, t_a: Any, t_b: Any) -> int:
    start, end = ms(t_a), ms(t_b)
    if start is None or end is None or end < start:
        return instant
    return min(end, max(start, instant))


def _trim_chapters(chapters: list[dict[str, Any]], budget: int) -> None:
    guard = 0
    while _script_chars(chapters) > budget and guard < 10000:
        guard += 1
        dropped = False
        for index in range(len(chapters) - 1, -1, -1):
            chapter = chapters[index]
            parts = sentences(str(chapter.get("text") or ""))
            minimum = 1 if index == 0 else 0
            if len(parts) <= minimum:
                continue
            chapter["text"] = " ".join(parts[:-1]).strip()
            dropped = True
            break
        if not dropped:
            return


def _script_chars(chapters: Sequence[Mapping[str, Any]]) -> int:
    return sum(len(str(chapter.get("text") or "")) for chapter in chapters)
