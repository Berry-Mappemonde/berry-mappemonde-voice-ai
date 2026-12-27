"""Closed vocabulary fact guard for the offline film.

A sheet is built before selection. A take can only instantiate a bilingual
frame with the named slots of that sheet. Reordering, adding or swapping
even otherwise valid facts is rejected at the playback boundary.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from string import Formatter

from voice_ai.narrative.film_routes import Sheet
from voice_ai.naviguide.spoken_guard import expand_spoken_units, split_short_sentences

_DISTANCE = re.compile(r"\b(?:milles?|miles?|nm|kilom[eè]tres?|km)\b", re.IGNORECASE)
_DATE = re.compile(
    r"\b(?:\d{4}-\d\d-\d\d|\d{1,2}(?:er)?\s+(?:janvier|février|mars|avril|mai|juin|juillet|"
    r"août|septembre|octobre|novembre|décembre|january|february|march|april|may|june|july|"
    r"august|september|october|november|december)(?:\s+\d{4})?)\b",
    re.IGNORECASE,
)
_NUM = re.compile(r"\d+(?:[ ,.\u00a0\u202f]\d+)*")
_WATER = re.compile(r"\b(?:eaux|waters|high seas|haute mer)\b", re.IGNORECASE)
_NAME = re.compile(r"\b[A-ZÀ-ÖØ-Þ][\w’'-]*")
_SPELLED = re.compile(
    r"\b(?:deux|trois|quatre|cinq|six|sept|huit|neuf|dix|vingt|trente|quarante|cinquante|"
    r"(?<!pour )cent|mille|two|three|four|five|seven|eight|nine|ten|twenty|thirty|forty|fifty|"
    r"hundred|thousand)\b",
    re.IGNORECASE,
)


_OPENERS = frozenset(
    [
        "Après",
        "Au",
        "Avant",
        "Bien",
        "Ces",
        "Dans",
        "De",
        "Depuis",
        "En",
        "Ici",
        "La",
        "Le",
        "Les",
        "Lors",
        "L’arrivée",
        "L’escale",
        "Notre",
        "On",
        "Plus",
        "Pour",
        "Sur",
        "À",
        "Along",
        "At",
        "Back",
        "Before",
        "Crews",
        "Farther",
        "From",
        "Here",
        "In",
        "Leaving",
        "Long",
        "Near",
        "Off",
        "Offshore",
        "On",
        "One",
        "Our",
        "The",
        "There",
        "These",
        "This",
        "To",
        "We",
        "Avant",
        "Quand",
        "Cette",
        "Ce",
        "Côté",
        "Même",
        "What",
        "You",
        "As",
        "For",
        "Even",
        "Out",
        "Près",
        "Across",
        "Those",
        "Nous",
        "Un",
        "Une",
        "With",
        "After",
        "A",
    ]
)


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text).replace("\u2011", "-").replace("\u2010", "-")


@dataclass(frozen=True)
class Cue:
    """One semantic unit and its two spoken forms. Weight is editorial priority."""

    key: str
    kind: str
    weight: int
    fr: str
    en: str

    def slots(self, lang: str) -> tuple[str, ...]:
        return tuple(name for _, name, _, _ in Formatter().parse(getattr(self, lang)) if name)

    def line(self, sheet: Sheet, lang: str) -> str:
        if lang not in ("fr", "en"):
            raise ValueError(lang)
        bindings = {k: sheet.at(k, lang) for k in self.slots(lang)}
        return expand_spoken_units(getattr(self, lang).format_map(bindings), lang)

    def check(self, sheet: Sheet) -> None:
        if set(self.slots("fr")) != set(self.slots("en")) or not self.slots("fr"):
            raise ValueError(f"Unpaired facts in {self.key}")
        for lang in ("fr", "en"):
            # Fixed prose may not introduce measurements, datelines or proper names.
            for index, (literal, field, spec, conversion) in enumerate(
                Formatter().parse(getattr(self, lang))
            ):
                if spec or conversion or (field is not None and field not in sheet.facts):
                    raise ValueError(f"Invalid fact slot in {self.key}")
                if _NUM.search(literal) or _SPELLED.search(literal) or _WATER.search(literal):
                    raise ValueError(f"Unbound fact in {self.key}")
                names = _NAME.findall(literal)
                if names and (index or names[0] not in _OPENERS or len(names) > 1):
                    raise ValueError(f"Unbound name in {self.key}: {literal}")
            line = self.line(sheet, lang)
            if not line.endswith(".") or len(line) > 160 or ". " in line:
                raise ValueError(f"Invalid spoken sentence in {self.key}: {line}")
            if sheet.transport != "sea" and _DISTANCE.search(line):
                raise ValueError(f"Distance on {sheet.transport} leg")


class FactError(ValueError):
    def __init__(self, chapter: str, reason: str):
        super().__init__(f"{chapter}: {reason}")
        self.chapter = chapter
        self.reason = reason


def guard(sheet: Sheet, selection: tuple[Cue, ...], lang: str, text: str) -> None:
    """Validate final speech, including names at sentence starts and numbers in words.

    Selection comes from the engine, never from an edited or reloaded payload.
    A matching bag of tokens is insufficient. Exact binding keeps the right
    unit, place and date together and rejects unseen wording by default.
    """
    if not selection or selection[0].kind != "route" or not text.strip():
        raise FactError(sheet.id, "missing route")
    if len({cue.key for cue in selection}) != len(selection):
        raise FactError(sheet.id, "repeated cue")
    for cue in selection:
        cue.check(sheet)
    expected = _norm(" ".join(cue.line(sheet, lang) for cue in selection))
    actual = _norm(text)
    if sheet.transport != "sea" and _DISTANCE.search(actual):
        raise FactError(sheet.id, "non-marine distance")
    if actual != expected:
        for rx, reason in (
            (_DATE, "date"),
            (_NUM, "number"),
            (_SPELLED, "number in words"),
            (_WATER, "water"),
            (_NAME, "name"),
        ):
            if rx.findall(actual) != rx.findall(expected):
                raise FactError(sheet.id, reason)
        raise FactError(sheet.id, "unbound wording or reassigned fact")
    if split_short_sentences(actual) != actual:
        raise FactError(sheet.id, "speech normalization changed the text")
