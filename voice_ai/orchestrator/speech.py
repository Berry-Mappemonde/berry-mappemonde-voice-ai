"""Prepare guarded Captain speech for Conversation Relay."""

from __future__ import annotations

import datetime
import re
from collections.abc import Iterator

from voice_ai.speech_qa import sanitize_for_tts
from voice_ai.speech_qa.lint import strip_voice_markup
from voice_ai.voice.glossary import apply_maritime_glossary, normalize_lang

_WORD = re.compile(r"\S+")
_WORD_BOUNDARY = re.compile(r"(\S+)\s+")
_CLAUSE_END = re.compile(r"[^\W\d_][.!?…]$")
_URL_TAIL = re.compile(r"\b(?:www\.|https?://)\S*$", re.IGNORECASE)
_COORD_COMMA = re.compile(
    r"""(?<=\d),(?=\d+\s*[°'′’"″”]\s*(?:\d|[NSEW]\b))""",
    re.IGNORECASE,
)
_LINK = re.compile(r"!?\[[^\]\n]*(?:\]\([^\n)]*(?:\)|$)|\]?$)")
_FIGURE_PART = re.compile(r"""(?:[+-]?\d[\d.,°º'′’"″”:()-]*|\(\d+\)|[°º'′’"″”]+|[+-])""")
_MONTHS = (
    "january", "february", "march", "april", "may", "june", "july", "august",
    "september", "october", "november", "december",
)
_MONTH = "|".join(_MONTHS)
_EN_DATE = re.compile(
    rf"\b(?P<date>(?:[0-9]{{1,2}}\s+(?:{_MONTH})|(?:{_MONTH})\s+[0-9]{{1,2}}),?\s+)"
    r"(?P<year>[12][0-9]{3})(?![.,][0-9]|\w)",
    re.IGNORECASE,
)
_FR_MONTHS = (
    "janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
    "septembre", "octobre", "novembre", "décembre",
)
# A whole YYYY-MM-DD token. A timestamp such as 2027-05-15T08:00Z does not match.
_ISO_DATE = re.compile(
    r"(?<![\w.,+-])(?P<year>[12][0-9]{3})-(?P<month>[0-9]{2})-(?P<day>[0-9]{2})"
    r"(?![\w-]|[.,][0-9])"
)
_FR_A_LA_DATE = re.compile(r"(?<!\w)à\s+la\s+date\s+$", re.IGNORECASE)
# The text already has an article right before the date, so the date starts at its day.
_ARTICLE_BEFORE_DATE = {
    "fr": re.compile(r"(?<!\w)(?:le|du|au|jusqu['’]au)\s+$", re.IGNORECASE),
    "en": re.compile(r"(?<!\w)the\s+$", re.IGNORECASE),
}
# French contracts "de le" to "du" and "à le" to "au": "à partir du quinze mai".
_FR_PREPOSITION_BEFORE_DATE = re.compile(r"(?<!\w)(de|à|jusqu['’]à)(\s+)$", re.IGNORECASE)
_FR_CONTRACTED = {"de": "du", "à": "au"}
# Enough spoken text to hold the longest article, its space and the character before it.
_SPOKEN_TAIL = 32
_CLOCK_TIME = re.compile(r"(?<![\w:])([01]?[0-9]|2[0-3]):([0-5][0-9])(?![\w:])")
_LABELLED_ID = re.compile(
    r"\b(?P<label>argo(?:\s+float)?|id|mmsi|imo|phone(?:\s+number)?|téléphone|identifiant)"
    r"(?::\s*|\s+)(?P<digits>\+?(?:[0-9]+|\([0-9]+\))(?:[ .-](?:[0-9]+|\([0-9]+\)))*)(?!\w)",
    re.IGNORECASE,
)
_SIGNED_GROUPED = re.compile(r"\+[0-9]{1,3}(?: [0-9]{3})+")
_PHONE = re.compile(
    r"(?<!\w)(?:\+[1-9][0-9]{7,14}|"
    r"\+[1-9][0-9]{0,2}(?:[ -](?:\([0-9]{2,4}\)|[0-9]{1,4})){2,6}|"
    r"(?:\([0-9]{3}\)|[0-9]{3})[ -][0-9]{3}-[0-9]{4}|"
    r"0[1-9](?:[ -][0-9]{2}){4})(?!\w)"
)
_FIGURE_UNITS = {
    "kn", "kt", "kts", "knot", "knots", "nœud", "nœuds", "noeud", "noeuds",
    "nm", "nmi", "nautical", "mille", "milles", "°c", "°f", "ºc", "ºf",
    "℃", "℉", "c", "f", "n", "s", "e", "w", "beaufort",
}
_PHRASES = {
    "territoires": {"ultramarins", "ultramarin"},
    "territoire": {"ultramarin", "ultramarins"},
    "les": {"ultramarins"},
    "berry": {"mappemonde"},
    # Hold "à la date" with the date after it, so the date is spoken as "du …".
    "à": {"la"},
    "la": {"rochelle", "date"},
    "mata": {"utu"},
    "cap": {"horn"},
    "nautical": {"mile", "miles"},
    "mille": {"nautique"},
    "milles": {"nautiques"},
    "beaufort": {"scale", "force"},
    "échelle": {"de"},
    "de": {"beaufort"},
    "argo": {"float"},
    "phone": {"number"},
}
_BEFORE_NUMBER = {
    "beaufort", "scale", "force", "bft", "bf",
    "argo", "float", "id", "mmsi", "imo", "phone", "number", "téléphone", "identifiant",
    "date", *_MONTHS,
    # Held with a date after them, so French can say "du" or "au" for "de le" or "à le".
    "de", "à", "jusqu'à", "jusqu’à",
}

_SMALL = {
    "en": (
        "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
        "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
        "seventeen", "eighteen", "nineteen",
    ),
    "fr": (
        "zéro", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf",
        "dix", "onze", "douze", "treize", "quatorze", "quinze", "seize",
        "dix-sept", "dix-huit", "dix-neuf",
    ),
}
_TENS = {
    "en": ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"),
    "fr": ("vingt", "trente", "quarante", "cinquante", "soixante"),
}
_NUMBERS = {
    lang: re.compile(
        rf"(?<!\w)(?P<sign>[+-]?)(?P<whole>{grouped}|[0-9]+)"
        r"(?P<fraction>[.,][0-9]+)?(?P<ordinal>st|nd|rd|th|er|ère|ème|e)?(?!\w)",
        re.IGNORECASE,
    )
    for lang, grouped in {
        "en": r"[0-9]{1,3}(?:[, \u00a0\u202f][0-9]{3})+",
        "fr": r"[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+",
    }.items()
}
_EN_ORDINALS = {
    "one": "first", "two": "second", "three": "third", "five": "fifth",
    "eight": "eighth", "nine": "ninth", "twelve": "twelfth",
}


def _cardinal(value: int, lang: str) -> str:
    if value < 20:
        return _SMALL[lang][value]
    tens, ones = divmod(value, 10)
    if value < 100:
        if lang == "fr":
            if value == 80:
                return "quatre-vingts"
            if value >= 80:
                return f"quatre-vingt-{_SMALL[lang][value - 80]}"
            base = _TENS[lang][min(tens, 6) - 2]
            rest = value - min(tens, 6) * 10
            if rest in (1, 11):
                return f"{base} et {_SMALL[lang][rest]}"
        else:
            base, rest = _TENS[lang][tens - 2], ones
        return f"{base}-{_SMALL[lang][rest]}" if rest else base
    if value < 1000:
        count, rest = divmod(value, 100)
        if lang == "fr":
            base = "cent" if count == 1 else f"{_SMALL[lang][count]} cent"
            if count > 1 and not rest:
                base += "s"
        else:
            base = f"{_SMALL[lang][count]} hundred"
    else:
        scales = (
            ("milliard", "million", "mille") if lang == "fr"
            else ("billion", "million", "thousand")
        )
        for magnitude, scale in zip((10**9, 10**6, 1000), scales, strict=True):
            if value >= magnitude:
                count, rest = divmod(value, magnitude)
                break
        if lang == "fr" and scale == "mille":
            # Cent and quatre-vingt stay singular before mille.
            base = "mille" if count == 1 else f"{_cardinal(count, lang).removesuffix('s')} mille"
        else:
            if lang == "fr" and count > 1:
                scale += "s"
            base = f"{_cardinal(count, lang)} {scale}"
    return f"{base} {_cardinal(rest, lang)}" if rest else base


def _spoken_digits(text: str, lang: str) -> str:
    digits = " ".join(_SMALL[lang][int(digit)] for digit in text if digit.isdecimal())
    return f"plus {digits}" if text.startswith("+") else digits


def _spell_phone(match: re.Match[str], lang: str) -> str:
    text = match[0]
    if text.startswith("+") and (
        not 8 <= sum(char.isdecimal() for char in text) <= 15
        or _SIGNED_GROUPED.fullmatch(text)
    ):
        return text
    return _spoken_digits(text, lang)


def _english_year(year: int) -> str:
    century, rest = divmod(year, 100)
    if year % 1000 < 10:
        return _cardinal(year, "en")
    if rest == 0:
        return f"{_cardinal(century, 'en')} hundred"
    separator = " oh " if rest < 10 else " "
    return f"{_cardinal(century, 'en')}{separator}{_cardinal(rest, 'en')}"


def _spell_english_year(match: re.Match[str]) -> str:
    return f"{match['date']}{_english_year(int(match['year']))}"


def _english_ordinal(number: str) -> str:
    end = re.search(r"[a-z]+$", number)
    if end is None:
        return number
    word = end.group()
    suffix = f"{word[:-1]}ieth" if word.endswith("y") else f"{word}th"
    return number[:end.start()] + _EN_ORDINALS.get(word, suffix)


def _spell_iso_date(
    match: re.Match[str], lang: str, before: str = "", *, contracted: bool = False
) -> str:
    """Speak a calendar date. A date that does not exist stays as written.

    French reads "le quinze mai", or "du quinze mai" after "à la date". When the
    word before the date is already an article ("le", "du", "au", "jusqu'au",
    or "the"), the date starts at its day so the article is not said twice.
    ``before`` is text already spoken just before this text, as in a stream.
    ``contracted`` means the caller already turned "de" or "à" into "du" or "au".
    """

    date = _calendar_date(match)
    if date is None:
        return match[0]
    has_article = contracted or _ARTICLE_BEFORE_DATE[lang].search(
        before + match.string[:match.start()]
    )
    if lang == "fr":
        article = "du" if _FR_A_LA_DATE.search(match.string, 0, match.start()) else "le"
        day = "premier" if date.day == 1 else _cardinal(date.day, lang)
        spoken = f"{day} {_FR_MONTHS[date.month - 1]} {_cardinal(date.year, lang)}"
        return spoken if has_article else f"{article} {spoken}"
    day = _english_ordinal(_cardinal(date.day, lang))
    month = _MONTHS[date.month - 1].capitalize()
    spoken = f"{day} of {month}, {_english_year(date.year)}"
    return spoken if has_article else f"the {spoken}"


def _calendar_date(match: re.Match[str]) -> datetime.date | None:
    try:
        return datetime.date(int(match["year"]), int(match["month"]), int(match["day"]))
    except ValueError:
        return None


def _contract_before_date(text: str) -> str | None:
    """Return French text ending in "de"/"à" with that word contracted, or None."""

    preposition = _FR_PREPOSITION_BEFORE_DATE.search(text)
    if preposition is None:
        return None
    word = preposition[1]
    base = word[-1:].casefold() if word.casefold().startswith("jusqu") else word.casefold()
    contracted = _FR_CONTRACTED[base]
    if word.casefold().startswith("jusqu"):
        contracted = word[:-1] + contracted
    elif word[0].isupper():
        contracted = contracted.capitalize()
    return text[:preposition.start()] + contracted + preposition[2]


def _spell_clock(match: re.Match[str], lang: str) -> str:
    hour, minute = map(int, match.groups())
    if hour == minute == 0:
        return "minuit" if lang == "fr" else "midnight"
    hours = _cardinal(hour, lang)
    minutes = _cardinal(minute, lang)
    if lang == "fr":
        time = "une heure" if hour == 1 else f"{hours} heures"
        return f"{time} {minutes}" if minute else time
    if not minute:
        return f"{hours} o'clock" if hour <= 12 else f"{hours} hundred"
    return f"{hours} oh {minutes}" if minute < 10 else f"{hours} {minutes}"


def _spell_number(match: re.Match[str], lang: str) -> str:
    digits = re.sub(r"\D", "", match["whole"])
    read_digits = (
        len(digits) > 12
        or (len(digits) > 1 and digits.startswith("0"))
        or (len(digits) >= 10 and digits == match["whole"] and not match["fraction"])
    )
    number = _spoken_digits(digits, lang) if read_digits else _cardinal(int(digits), lang)
    if fraction := match["fraction"]:
        separator = "virgule" if lang == "fr" else "point"
        decimal = _spoken_digits(fraction[1:], lang)
        number = f"{number} {separator} {decimal}"
    elif ordinal := match["ordinal"]:
        if lang == "fr":
            if number == "un":
                number = "première" if ordinal.casefold() == "ère" else "premier"
            elif number.endswith("q"):
                number += "uième"
            elif number.endswith("neuf"):
                number = f"{number[:-1]}vième"
            else:
                number = f"{number.removesuffix('s').removesuffix('e')}ième"
        else:
            number = _english_ordinal(number)
    if match["sign"]:
        sign = {"+": "plus", "-": "moins" if lang == "fr" else "minus"}[match["sign"]]
        number = f"{sign} {number}"
    return number


def clean_speech(text: str, language: str, *, fragment: bool = False, before: str = "") -> str:
    """Normalize TTS text without clipping content or closing interim fragments.

    ``before`` is cleaned text already spoken just before ``text`` in the same turn.
    """

    lang = normalize_lang(language)
    # Remove URLs before the glossary can introduce spaces inside them.
    plain = strip_voice_markup(text)
    if lang == "en":
        # A comma within a coordinate is a decimal separator in either call language.
        plain = _COORD_COMMA.sub(".", plain)
    else:
        plain = re.sub(
            r"\b(territoires?)\s+ultramarins?\b",
            r"\1 d'outre-mer",
            plain,
            flags=re.IGNORECASE,
        )
        plain = re.sub(
            r"\b(les)\s+ultramarins\b",
            r"\1 territoires d'outre-mer",
            plain,
            flags=re.IGNORECASE,
        )
    expanded = apply_maritime_glossary(plain, lang)
    # The sanitizer otherwise closes each fragment and drops trailing clause punctuation.
    if fragment:
        expanded = expanded.rstrip() + "…"
    # Upstream sets the reply length. Leave room for the sanitizer's expansions.
    cleaned = sanitize_for_tts(
        expanded,
        lang,
        max_words=max(80, len(expanded)),
        max_chars=max(420, 16 * len(expanded)),
    )
    if fragment:
        cleaned = cleaned.removesuffix("…").rstrip()
    cleaned = _LABELLED_ID.sub(
        lambda match: f"{match['label']} {_spoken_digits(match['digits'], lang)}", cleaned
    )
    cleaned = _PHONE.sub(lambda match: _spell_phone(match, lang), cleaned)
    cleaned = _CLOCK_TIME.sub(lambda match: _spell_clock(match, lang), cleaned)
    if lang == "en":
        cleaned = _EN_DATE.sub(_spell_english_year, cleaned)
    return _spell_numbers(cleaned, lang, before)


def _spell_numbers(text: str, lang: str, before: str = "") -> str:
    """Spell numbers outside ISO dates. Each ISO date is spoken whole, or kept if invalid."""

    spoken: list[str] = []
    last = 0
    for date in _ISO_DATE.finditer(text):
        segment = text[last:date.start()]
        contracted = None
        if lang == "fr" and _calendar_date(date) is not None:
            contracted = _contract_before_date(segment)
        if contracted is not None:
            segment = contracted
        spoken.append(_NUMBERS[lang].sub(lambda m: _spell_number(m, lang), segment))
        spoken.append(_spell_iso_date(date, lang, before, contracted=contracted is not None))
        last = date.end()
    spoken.append(_NUMBERS[lang].sub(lambda m: _spell_number(m, lang), text[last:]))
    return "".join(spoken)


def _ready_prefix(text: str) -> int:
    """Find the last confirmed word boundary outside a speech expression."""

    ready = 0
    links: Iterator[re.Match[str]] = _LINK.finditer(text)
    link = next(links, None)
    for boundary in _WORD_BOUNDARY.finditer(text):
        start = boundary.end(1)
        while link is not None and link.end() <= start:
            link = next(links, None)
        if link is not None and link.start() < start < link.end():
            continue
        word = boundary[1].strip('([{"“‘*_`').casefold()
        following = _WORD.match(text, boundary.end())
        complete = following is not None and following.end() < len(text)
        next_piece = following.group().casefold().lstrip("*_`") if following else ""
        next_word = next_piece.rstrip('.,;:!?)]}"”*_\x60')
        figure = (
            _FIGURE_PART.fullmatch(boundary[1])
            or _FIGURE_PART.fullmatch(word)
            or _LABELLED_ID.fullmatch(word)
        )
        before_number = word.rstrip(".:") in _BEFORE_NUMBER
        expected = _PHRASES.get(word, ())
        if figure or before_number or expected:
            if not complete:
                continue
            next_figure = _FIGURE_PART.fullmatch(next_piece) or _FIGURE_PART.fullmatch(next_word)
            if (
                (figure and (next_figure or next_word in _FIGURE_UNITS or next_word in _MONTHS))
                or (before_number and next_figure)
                or next_word in expected
            ):
                continue
        ready = boundary.end()
    if (
        _CLAUSE_END.search(text)
        and not _URL_TAIL.search(text)
        and (link is None or link.end() < len(text))
    ):
        return len(text)
    return ready


class SpeechBuffer:
    """Per-turn lookahead for deltas that may split words or maritime figures."""

    def __init__(self, language: str) -> None:
        self._language = language
        self._pending = ""
        self._needs_space = False
        # The end of the cleaned text already spoken, so a date can see its article.
        self._spoken_tail = ""
        self.received = False

    def feed(self, delta: str) -> str:
        self.received = True
        self._pending += delta
        cut = _ready_prefix(self._pending)
        ready, self._pending = self._pending[:cut], self._pending[cut:]
        return self._clean(ready)

    def finish(self) -> str:
        ready, self._pending = self._pending, ""
        return self._clean(ready)

    def _clean(self, raw: str) -> str:
        if not raw:
            return ""
        clean = clean_speech(raw, self._language, fragment=True, before=self._spoken_tail)
        if self._needs_space and raw[0].isspace():
            clean = " " + clean
        if clean.strip() and raw[-1].isspace():
            clean += " "
        if clean:
            self._needs_space = not clean.endswith(" ")
        # Cleaned text has no markup or links, as in what clean_speech checks for an article.
        self._spoken_tail = (self._spoken_tail + clean)[-_SPOKEN_TAIL:]
        return clean
