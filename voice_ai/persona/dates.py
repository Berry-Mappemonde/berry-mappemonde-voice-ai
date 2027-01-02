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
# "15.05" stays a figure. A bare space, including a no-break space, and a
# comma with a space, are dates too: "15 05", "15, 05" and "15 , 05".
# "38,747" stays a grouped figure, because no space follows that comma.
_FIGURE_SEP = r"[-/\u2010-\u2015\u2212\u2044\u2215\uff0f]"
_YEAR_SEP = r"[-/.\u2010-\u2015\u2212\u2044\u2215\uff0f]"
_IN_FIGURES = re.compile(
    r"(?<!\d)(?:"
    rf"\d{{4}}\s*{_YEAR_SEP}\s*\d{{1,2}}\s*{_YEAR_SEP}\s*\d{{1,2}}|"
    rf"\d{{1,2}}\s*{_YEAR_SEP}\s*\d{{1,2}}\s*{_YEAR_SEP}\s*\d{{4}}|"
    rf"\d{{1,2}}\s*{_FIGURE_SEP}\s*\d{{1,2}}|"
    r"\d{1,2}(?:\.\s+|\s+\.\s*)\d{1,2}|"
    r"\d{1,2}(?:\s+|,\s+|\s+,\s*)\d{1,2}"
    r")(?!\d)"
)
# Spoken day and month, with no month name: "fifteen oh five", "fifteen 05",
# "the fifteenth of the fifth", "quinze du cinq". A compound such as
# "twenty-six" or "quatre-vingt" stays one number.
_ONES = {
    "zero": 0, "zéro": 0, "oh": 0, "o": 0,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
    "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5,
    "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12,
    "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16,
}
_TEENS_FR = {
    "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14,
    "quinze": 15, "seize": 16,
}
_ZERO_MARK = {"oh", "o", "zero", "zéro", "0"}
_MONTH_TAIL = {"of", "the", "du", "de"}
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
    spoken = _spoken_day_months(sentence)
    if not (months or years or in_figures or spoken) or fold_text(sentence) in _APPROVED:
        return False
    recorded = _recorded_dates(facts)
    return (
        not all(_month_is_recorded(words, index, recorded) for index in months)
        or not years <= {year for year, _, _ in recorded}
        or not all(_figures_are_recorded(written, recorded) for written in in_figures)
        or not all(_day_month_is_recorded(day, month, recorded) for day, month in spoken)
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
    if words and (words[-1][0].isdigit() or words[-1] == "neuf"):
        return True
    # "fifteen oh" and "quinze zéro" can still become a day and a month.
    spoken = _spoken_tokens(sentence)
    return (
        len(spoken) >= 2
        and spoken[-1] in _ZERO_MARK
        and _day_value(spoken[-2]) is not None
    )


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


def _day_month_is_recorded(
    day: int, month: int, recorded: set[tuple[int, int, int]]
) -> bool:
    """True when this day and month, in either order, is a recorded date."""

    figures = sorted((day, month))
    return any(figures == sorted(date[-2:]) for date in recorded)


def _spoken_day_months(sentence: str) -> list[tuple[int, int]]:
    """Day and month named without a month name, in figures or in words."""

    tokens = _spoken_tokens(sentence)
    found: list[tuple[int, int]] = []
    index = 0
    while index < len(tokens):
        day, width = _read_day(tokens, index)
        if day is None:
            index += 1
            continue
        cursor = index + width
        month_at = _month_after_day(tokens, cursor)
        if month_at is not None:
            month, end = month_at
            if _figures_name_a_date(f"{day} {month}") and not _count_follows(tokens, end):
                found.append((day, month))
        index += width
    return found


def _month_after_day(tokens: list[str], cursor: int) -> tuple[int, int] | None:
    """Month that follows a day, or ``None`` when the next tokens are not a month."""

    marked = False
    if cursor < len(tokens) and tokens[cursor] in _ZERO_MARK:
        cursor += 1
        marked = True
    elif tokens[cursor : cursor + 2] == ["of", "the"]:
        cursor += 2
        marked = True
    elif cursor < len(tokens) and tokens[cursor] in {"of", "du"}:
        cursor += 1
        marked = True
    month, width = _read_day(tokens, cursor)
    if month is None or width == 0 or not 1 <= month <= 31:
        return None
    # Two bare figures, as in "15 05", are already read by ``_IN_FIGURES``.
    if (
        not marked
        and cursor > 0
        and tokens[cursor - 1].isdigit()
        and tokens[cursor].isdigit()
    ):
        return None
    return month, cursor + width


def _count_follows(tokens: list[str], index: int) -> bool:
    """True when a noun after the month makes it a count, as in "the 6 crew"."""

    if index >= len(tokens):
        return False
    word = tokens[index]
    return word.isalpha() and word not in _MONTH_TAIL and word not in _ZERO_MARK


def _read_day(tokens: list[str], index: int) -> tuple[int | None, int]:
    """Day or month at ``index``, and how many tokens it uses."""

    if index >= len(tokens):
        return None, 0
    token = tokens[index]
    if token in {"twenty", "thirty", "vingt", "trente"} and index + 1 < len(tokens):
        unit = _ONES.get(tokens[index + 1])
        if unit is not None and 1 <= unit <= 9:
            base = {"twenty": 20, "thirty": 30, "vingt": 20, "trente": 30}[token]
            return base + unit, 2
    if token == "quatre" and tokens[index + 1 : index + 2] == ["vingt"]:
        return 80, 2
    return _day_value(token), 1


def _day_value(token: str) -> int | None:
    """Numeric day or month, or ``None`` when ``token`` is not one."""

    if token.isdigit():
        value = int(token)
        return value if 0 <= value <= 31 else None
    if "-" in token:
        left, _, right = token.partition("-")
        if left in {"twenty", "thirty", "vingt", "trente"} and right in _ONES:
            unit = _ONES[right]
            if 1 <= unit <= 9:
                base = {"twenty": 20, "thirty": 30, "vingt": 20, "trente": 30}[left]
                return base + unit
        if left == "dix" and right in _ONES and 7 <= _ONES[right] <= 9:
            return 10 + _ONES[right]
    return _ONES.get(token)


def _spoken_tokens(text: str) -> list[str]:
    """Words and figures, with ordinals turned into digits and hyphens kept."""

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
    return [token.casefold() for token in re.findall(r"\d+|[^\W\d_]+(?:-[^\W\d_]+)*", plain)]


def _recorded_dates(facts: Mapping[str, Any]) -> set[tuple[int, int, int]]:
    written = set(_RECORDED.findall(json.dumps(facts, default=str))) - {OFFICIAL_DEPARTURE_DATE}
    return {(int(date[:4]), int(date[5:7]), int(date[8:])) for date in written}
