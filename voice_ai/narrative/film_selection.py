"""Tour 1. Choose facts afresh for each play, with a common FR/EN sentence cursor.

Adapted from the MIT film_choice_bag and select_chapter_changes rules.
A take is a local variation index. Identical inputs always replay identically.
"""

from __future__ import annotations

import itertools
from collections import Counter
from collections.abc import Mapping, Sequence
from hashlib import blake2b

from voice_ai.narration.anchors import sentence_starts
from voice_ai.narrative.budget import film_char_budget, resolve_duration, script_chars
from voice_ai.narrative.film_facts import Cue, FactError, guard
from voice_ai.narrative.film_lines import candidates
from voice_ai.narrative.film_routes import Sheet
from voice_ai.persona.film import FilmNarration

LANGUAGES = ("fr", "en")
_DEPENDS_ON = {
    "frequency": "compare",
    "period": "seasons",
    "swell": "seasons",
    "winter": "swell",
    "meaning": "swell",
    "limit": "period",
    "climate-record": "rose-turn",
    "compare-ports": "rose",
    "scale": "grid",
    "final-swell": "grid",
    "winter-sea": "open",
    "threshold": "summer",
    "change": "rose-turn",
}
# No provider or network is opened here. Only ranked, chapter-scoped IDs can enter.
PRIMARY = "Azure DeepSeek / France Central"
RESERVE = "Nebius Nemotron"


def _check_route(route: Sequence[Sheet]) -> None:
    if not route or len({s.id for s in route}) != len(route):
        raise ValueError("Empty route or duplicate chapter IDs")
    for left, right in itertools.pairwise(route):
        if left.end and right.start and left.end > right.start:
            raise ValueError("Overlapping route clocks")
        if any(left.at("dest", lang) != right.at("origin", lang) for lang in LANGUAGES):
            raise ValueError(f"Discontinuous route before {right.id}")


def _choice(sheet: Sheet, cue: Cue, take: int) -> int:
    if not take:
        return 0
    identity = f"{take}/{sheet.id}/{cue.key}".encode()
    return int.from_bytes(blake2b(identity, digest_size=2).digest(), "big") % 47 - 23


def _preferences(offers: Mapping[str, Sequence[str]], valid: set[str]) -> dict[str, int]:
    # Reject an entire ranking on malformed output. Do not log model text.
    for provider in (PRIMARY, RESERVE):
        ids = offers.get(provider)
        if (
            isinstance(ids, (list, tuple))
            and 0 < len(ids) <= len(valid)
            and all(isinstance(x, str) and x in valid for x in ids)
            and len(set(ids)) == len(ids)
        ):
            return {key: max(0, 80 - index) for index, key in enumerate(ids)}
    return {}


def select(
    route: Sequence[Sheet],
    seconds: int,
    *,
    take: int = 0,
    offers: Mapping[str, Sequence[str]] | None = None,
) -> tuple[tuple[Cue, ...], ...]:
    """Reserve every passage, then balance novelty, coverage, evidence and cost.

    Both budgets must fit before accepting a cue. Full means a complete route
    with distinct supporting facts, never an unfiltered dump of the atlas.
    """
    _check_route(route)
    bags = [candidates(s) for s in route]
    chosen = [set() for _ in route]
    remaining = [film_char_budget(seconds)] * 2
    used: set[tuple[str, str]] = set()
    kinds: Counter[str] = Counter()
    options = {}
    for i, (sheet, bag) in enumerate(zip(route, bags, strict=True)):
        for cue in bag:
            lines = tuple(cue.line(sheet, lang) for lang in LANGUAGES)
            cost = tuple(len(line) + int(cue.kind != "route") for line in lines)
            if cue.kind in {"route", "arrival"}:
                for j, n in enumerate(cost):
                    remaining[j] -= n
                chosen[i].add(cue.key)
                used.add((cue.fr, cue.en))
            else:
                options[f"{sheet.id}/{cue.key}"] = (i, cue, cost)
    if seconds and min(remaining) < 0:
        raise ValueError("Insufficient time for the named passages and arrival")
    preference = _preferences(offers or {}, set(options))
    order = {
        key: cue.weight + _choice(route[i], cue, take) + preference.get(key, 0)
        for key, (i, cue, cost) in options.items()
    }
    while options:

        def priority(key: str) -> tuple[float, str]:
            i, cue, cost = options[key]
            return (
                order[key] - 17 * (len(chosen[i]) - 1) - 4 * kinds[cue.kind] - sum(cost) / 24,
                key,
            )

        eligible = [
            key
            for key, (i, cue, _) in options.items()
            if cue.key not in _DEPENDS_ON or _DEPENDS_ON[cue.key] in chosen[i]
        ]
        if not eligible:
            break
        key = max(eligible, key=priority)
        i, cue, cost = options.pop(key)
        if (cue.fr, cue.en) in used:
            continue
        if cue.kind == "water" and (
            kinds["water"] >= 3 or any(c.kind == "water" and c.key in chosen[i] for c in bags[i])
        ):
            continue
        if cue.key.startswith("water_") and kinds["water-generic"]:
            continue
        if seconds and any(n > remaining[j] for j, n in enumerate(cost)):
            continue
        chosen[i].add(cue.key)
        used.add((cue.fr, cue.en))
        kinds[cue.kind] += 1
        if cue.key.startswith("water_"):
            kinds["water-generic"] += 1
        for j, n in enumerate(cost):
            remaining[j] -= n
    return tuple(
        tuple(c for c in bag if c.key in keep) for bag, keep in zip(bags, chosen, strict=True)
    )


def _chapter(sheet: Sheet, picked: tuple[Cue, ...], lang: str) -> dict:
    lines = [c.line(sheet, lang) for c in picked]
    text = " ".join(lines)
    origin, dest = (sheet.at(k, lang) for k in ("origin", "dest"))
    anchors = []
    for kind, name, when in (("depart", origin, sheet.start), ("arrive", dest, sheet.end)):
        # Never invent clock instants for road arrivals or undated witnesses.
        pos = text.find(name) if kind == "depart" else text.rfind(name)
        if when and pos >= 0 and (not anchors or pos > anchors[-1]["charIdx"]):
            anchors.append({"kind": kind, "charIdx": pos, "t": when, "place": name})
    return {
        "id": sheet.id,
        "fromName": origin,
        "toName": dest,
        "transport": sheet.transport,
        "tA": sheet.start,
        "tB": sheet.end,
        "anchors": anchors,
        "text": text,
        "sentenceCharIdx": sentence_starts(text, lines),
        "cueIds": [c.key for c in picked],
    }


def verify(route: Sequence[Sheet], picked: Sequence[tuple[Cue, ...]], films: dict) -> None:
    """Re-read through the existing phone iterator, keeping trusted selection separate."""
    _check_route(route)
    if set(films) != set(LANGUAGES) or films["fr"]["targetSeconds"] != films["en"]["targetSeconds"]:
        raise ValueError("Inconsistent bilingual pair")
    for lang in LANGUAGES:
        plan = films[lang]
        chapters = plan["chapters"]
        if len(chapters) != len(route) or len(picked) != len(route):
            raise ValueError("Missing chapter")
        if plan["lang"] != lang:
            raise ValueError("Wrong language")
        if plan["targetSeconds"] and script_chars(chapters) > film_char_budget(
            plan["targetSeconds"]
        ):
            raise ValueError("Over budget")
        spoken = iter(FilmNarration.from_payload(plan, language=lang))
        for row, sheet, cues in zip(chapters, route, picked, strict=True):
            expected = _chapter(sheet, cues, lang)
            guard(sheet, cues, lang, row["text"])
            if row != expected:
                raise FactError(sheet.id, "changed chapter metadata")
            lines = []
            for index in range(len(cues)):
                line = next(spoken, None)
                if line is None or (line.chapter_id, line.sentence_index) != (sheet.id, index):
                    raise FactError(sheet.id, "broken speech cursor")
                lines.append(line.text)
            guard(sheet, cues, lang, " ".join(lines))
        if next(spoken, None) is not None:
            raise ValueError("Unmatched speech")


def generate(
    route: Sequence[Sheet],
    seconds: int | str = 150,
    *,
    take: int = 0,
    offers: Mapping[str, Sequence[str]] | None = None,
) -> dict:
    """Emit an offline bilingual snapshot pair, leaving the active worker untouched."""
    length = resolve_duration(seconds)
    picked = select(route, length, take=take, offers=offers)
    films = {}
    for lang in LANGUAGES:
        rows = [_chapter(s, cues, lang) for s, cues in zip(route, picked, strict=True)]
        films[lang] = {
            "lang": lang,
            "style": "spoken",
            "targetSeconds": length,
            "source": "offline-tour-1",
            "chapters": rows,
        }
    verify(route, picked, films)
    return films
