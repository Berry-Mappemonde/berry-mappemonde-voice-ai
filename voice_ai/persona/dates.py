"""Dates in a free reply: only the ones the facts record.

The number guard reads one figure at a time. 19 is the number of calls and 2027
is the departure year, so it keeps "19 August 2027", a date no source gives.
Here a date is read whole. A month, a calendar date, or a year from 2027 on is
kept only when the facts of the answer record that date as ``YYYY-MM-DD``.

The departure date is recorded too, but it is conditional. Only the approved
sentences may give it.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

from voice_ai.naviguide.spoken_guard import spelled_numbers_to_digits
from voice_ai.offline_pack.bm25 import fold_text
from voice_ai.offline_pack.facts import DEPARTURE, MARITIME_DEPARTURE, OFFICIAL_DEPARTURE_DATE

_APPROVED = {
    fold_text(line) for lines in (DEPARTURE, MARITIME_DEPARTURE) for line in lines.values()
}
_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            "january janvier janv jan",
            "february fevrier fevr feb",
            "march mars mar",
            "april avril avr apr",
            "may mai",
            "june juin jun",
            "july juillet juil jul",
            "august aout aug",
            "september septembre sep",
            "october octobre oct",
            "november novembre nov",
            "december decembre dec",
        ),
        start=1,
    )
    for name in names.split()
}
# Written this way, these are also a verb, a noun, an adjective and a planet.
_ALSO_WORDS = {"may", "march", "august", "Mars"}
_BEFORE_A_MONTH = {
    "in", "by", "of", "from", "early", "mid", "late", "until", "since", "before", "during", "around",
    "en",
}
# "sept" is seven in French. Next to a figure, as in "Sept. 19" or "19 sept.", it is the month.
_SEPT = re.compile(r"(?:(?<=\d )|(?<=\d[a-z]{2} ))sept\b|\bsept(?=\.? \d)", re.IGNORECASE)
_SHORT_MONTH = re.compile(
    r"\b(?:jan|janv|feb|f[ée]vr|mar|apr|avr|jun|jul|juil|aug|sept?|oct|nov|d[ée]c)$", re.IGNORECASE
)
# "May I help you?" and "May the wind hold." are not about the month.
_AFTER_A_WISH = {
    "i", "we", "you", "he", "she", "it", "they", "the", "this", "that", "these", "those", "there",
    "my", "your", "our", "his", "her", "its", "their", "all", "every", "each", "no", "god", "fair",
}
_ORDINALS = {
    word: number
    for number, word in enumerate(
        (
            "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth",
            "tenth", "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth",
            "seventeenth", "eighteenth", "nineteenth", "twentieth",
        ),
        start=1,
    )
} | {"thirtieth": 30, "premier": 1}
_ORDINAL = re.compile(rf"\b(?:(twenty|thirty)[\s-]+)?({'|'.join(_ORDINALS)})\b", re.IGNORECASE)
_DAY = re.compile(r"(\d{1,2})(?:st|nd|rd|th|er|e)?")
_YEAR = re.compile(r"\d{4}")
_LATER_YEAR = re.compile(r"20(?:2[7-9]|[3-9]\d)")
_DISTANCE = re.compile(r"(?:nautical|miles?|milles?|nm|km|kilomet\w*|met\w*|m)")
# "from 14 to 17 July", "le 14 ou le 15 juillet", "July the 14th"
_BETWEEN_DAYS = {"of", "the", "to", "and", "or", "le", "du", "au", "et", "ou"}
# A year may be written, or left out. Spaces may sit around the separator, and
# the separator may be a slash, a dash, or one of their Unicode forms.
# "15/05", "15 - 05", "15–05" and "05/15" are dates. A point is a date when a
# space sits on either side, as in "15. 05", "15 .05" and "15 . 05".
# "15.05" stays a figure.
_FIGURE_SEP = r"[-/\u2010-\u2015\u2212\u2044\u2215\uff0f]"
_YEAR_SEP = r"[-/.\u2010-\u2015\u2212\u2044\u2215\uff0f]"
_IN_FIGURES = re.compile(
    r"(?<!\d)(?:"
    rf"\d{{4}}\s*{_YEAR_SEP}\s*\d{{1,2}}\s*{_YEAR_SEP}\s*\d{{1,2}}|"
    rf"\d{{1,2}}\s*{_YEAR_SEP}\s*\d{{1,2}}\s*{_YEAR_SEP}\s*\d{{4}}|"
    rf"\d{{1,2}}\s*{_FIGURE_SEP}\s*\d{{1,2}}|"
    r"\d{1,2}(?:\.\s+|\s+\.\s*)\d{1,2}"
    r")(?!\d)"
)
_RECORDED = re.compile(r'"(\d{4}-\d\d-\d\d)"')
_ASKS_WHEN = re.compile(
    r"\b(?:when|time|dates?|days?|weeks?|months?|years?|seasons?|spring|summer|autumn|winter|"
    r"soon|how long|schedule|calendar|arriv\w*|"
    r"quand|heures?|jours?|semaines?|mois|annees?|saisons?|printemps|ete|automne|hiver|"
    r"bientot|combien de temps|programme|calendrier)\b"
)


def gives_unrecorded_date(sentence: str, facts: Mapping[str, Any]) -> bool:
    """True when ``sentence`` gives a date that no fact records."""

    words = _words(sentence)
    months = [index for index in range(len(words)) if _month(words, index)]
    years = {
        int(word)
        for index, word in enumerate(words)
        if _LATER_YEAR.fullmatch(word)
        and not any(_DISTANCE.fullmatch(unit) for unit in words[index + 1 : index + 2])
    }
    in_figures = [
        written for written in _IN_FIGURES.findall(sentence) if _figures_name_a_date(written)
    ]
    if not (months or years or in_figures) or fold_text(sentence) in _APPROVED:
        return False
    recorded = _recorded_dates(facts)
    return (
        not all(_month_is_recorded(words, index, recorded) for index in months)
        or not years <= {year for year, _, _ in recorded}
        or not all(_figures_are_recorded(written, recorded) for written in in_figures)
    )


def names_a_month(text: str) -> bool:
    """True when ``text`` names a month, in English or in French."""

    words = _words(text)
    return any(_month(words, index) for index in range(len(words)))


def date_is_open(sentence: str) -> bool:
    """True while an unfinished sentence can still turn into a date.

    The day or the year can follow a month, and a month can follow "15" or "15 to".
    """

    if names_a_month(sentence):
        return True
    words = [word.casefold() for word in _words(sentence)]
    while words and words[-1] in _BETWEEN_DAYS:
        words.pop()
    # The number words leave "neuf" alone, because it also means new.
    return bool(words) and (words[-1][0].isdigit() or words[-1] == "neuf")


def closes_a_short_month(text: str, index: int) -> bool:
    """True when the point at ``index`` ends "Aug." and no new sentence starts after it."""

    return (
        text[index] == "."
        and not text[index + 1 :].lstrip()[:1].isupper()
        and _SHORT_MONTH.search(text[max(0, index - 6) : index]) is not None
    )


def asks_when(question: str) -> bool:
    """True when the caller asks about time, so the answer is likely to hold a date."""

    return _ASKS_WHEN.search(fold_text(question)) is not None or names_a_month(question)


def _words(text: str) -> list[str]:
    """Words and figures of ``text``, without accents. The case is kept for "May"."""

    plain = "".join(
        char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char)
    )
    plain = _SEPT.sub("september", plain)
    plain = _ORDINAL.sub(
        lambda match: str(
            {"twenty": 20, "thirty": 30}.get((match[1] or "").casefold(), 0)
            + _ORDINALS[match[2].casefold()]
        ),
        plain,
    )
    return re.findall(r"[A-Za-z0-9]+", spelled_numbers_to_digits(plain))


def _month(words: Sequence[str], index: int) -> int | None:
    """Number of the month named at ``index``, or ``None`` when it names none."""

    word = words[index]
    month = _MONTHS.get(word.casefold())
    if month is None or not (word in _ALSO_WORDS or word == "May"):
        return month
    before = words[index - 1].casefold() if index else ""
    after = [following.casefold() for following in words[index + 1 : index + 3]]
    if any(following[0].isdigit() for following in after[:1] + after[1:] * (after[:1] == ["the"])):
        return month
    if word == "May":
        return None if not before and after and after[0] in _AFTER_A_WISH else month
    # "The crew of 6 may change." is not about 6 May.
    return month if before in _BEFORE_A_MONTH or (before[:1].isdigit() and not after) else None


def _month_is_recorded(
    words: Sequence[str], index: int, recorded: set[tuple[int, int, int]]
) -> bool:
    """True when the month at ``index``, with its day and year, is a recorded date."""

    days: set[int] = set()
    years: set[int] = set()
    for step in (-1, 1):
        cursor = index + step
        while 0 <= cursor < len(words):
            word = words[cursor].casefold()
            if day := _DAY.fullmatch(word):
                days.add(int(day[1]))
            elif _YEAR.fullmatch(word):
                years.add(int(word))
            elif word not in _BETWEEN_DAYS:
                break
            cursor += step
    return any(
        month == _month(words, index) and days <= {day} and years <= {year}
        for year, month, day in recorded
    )


def _figures_name_a_date(written: str) -> bool:
    """True when the figures can be a calendar date.

    A pair is a date when one side is a month, 1 to 12, and the other a day,
    1 to 31. "19-20" is a range of calls, not a date.
    """

    figures = [int(part) for part in re.split(r"\D", written) if part]
    if len(figures) != 2:
        return True
    first, second = figures
    return (1 <= first <= 31 and 1 <= second <= 12) or (
        1 <= first <= 12 and 1 <= second <= 31
    )


def _figures_are_recorded(written: str, recorded: set[tuple[int, int, int]]) -> bool:
    """True when "25/01/2027", or "25/01" without the year, is a recorded date."""

    figures = sorted(int(part) for part in re.split(r"\D", written) if part)
    return any(figures == sorted(date[-len(figures) :]) for date in recorded)


def _recorded_dates(facts: Mapping[str, Any]) -> set[tuple[int, int, int]]:
    written = set(_RECORDED.findall(json.dumps(facts, default=str))) - {OFFICIAL_DEPARTURE_DATE}
    return {(int(date[:4]), int(date[5:7]), int(date[8:])) for date in written}
