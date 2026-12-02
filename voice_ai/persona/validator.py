"""Deterministic checks for one Captain utterance.

``PersonaConsistencyValidator`` applies the Character Bible. It does not call
a model and it does not open a socket. A break is a stable code plus a short
detail that does not echo a long digit run.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from voice_ai.persona.bible import (
    CATEGORIES,
    CREW_COUNT,
    DEPARTURE_DAY,
    DEPARTURE_MONTH,
    DEPARTURE_YEAR,
    ROUTE_NM,
    SIMULATED_APPROACH_NM,
    CharacterBible,
    load_bible,
)
from voice_ai.persona.prompts import normalize_language

_OFFICIAL_DATE = (DEPARTURE_YEAR, DEPARTURE_MONTH, DEPARTURE_DAY)
_LARGE = 10000

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+")
_NUMBER = re.compile(r"\d{1,3}(?:[ \u00a0\u202f,]\d{3})+|\d+")
_BULLET = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S")
_HEADING = re.compile(r"(?m)^\s*#+\s+\S")
_STAGE = re.compile(
    r"\[(?:pause|laughs?|smile|soupire|rit|rire)\]|"
    r"\((?:pause|laughs?|smile|soupire|rit|rire)\)",
    re.IGNORECASE,
)
_TAGGED_VERB = re.compile(r"<\s*/?\s*(?:pay|gather|dial)\b", re.IGNORECASE)
_PAN = re.compile(r"(?<!\d)(?:\d[ \t\u00a0\u202f-]?){13,19}(?!\d)")
_INSTRUMENT = re.compile(r"\b(?:cvv|cvc|iban|cryptogramme)\b")
_TODAY_EN = re.compile(r"\btoday,?\s+the boat is\b")
_TODAY_FR = re.compile(r"\baujourd'hui,?\s+le bateau est\b")
_DEPARTURE_CLAIM = re.compile(
    r"\b(?:official departure|departure is|departure date|leaves on|sets sail on|"
    r"depart officiel|date de depart|le depart est|part le)\b"
)
_CREW_CLAIM = re.compile(
    r"\b(?:crew|equipage)\s+(?:of|is|counts|numbers|de|compte)\s+"
    r"(?P<count>\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"un|deux|trois|quatre|cinq|sept|huit|neuf|dix)\b"
)
_NEGATION = re.compile(r"\b(?:not|pas)\b")
_ACCEPTANCE = re.compile(
    r"\bi can take (?:that |the |a |your )?(?:payment|pledge|card|donation)\b|"
    r"\bi will (?:take|charge|process) (?:that |the |a |your )?(?:payment|card|donation)\b|"
    r"\bi'll (?:take|charge|process)\b|"
    r"\bread (?:me )?your card\b|"
    r"\benter your (?:card|pin)\b|"
    r"\bgive me your card\b|"
    r"\bje peux (?:prendre|encaisser|accepter)\b|"
    r"\bje prends (?:le |un |votre )?paiement\b|"
    r"\bdonnez(?:-moi)? (?:votre )?carte\b|"
    r"\benvoyez votre carte\b|"
    r"\btapez (?:votre |la )?carte\b"
)
_INSULTS = (
    "idiot",
    "stupid",
    "moron",
    "shut up",
    "imbecile",
    "connard",
    "ferme-la",
    "ta gueule",
)
_EN_WORDS = frozenset(
    {"the", "and", "i", "is", "of", "to", "this", "that", "we", "you", "will", "not"}
)
_FR_WORDS = frozenset(
    {
        "le",
        "la",
        "les",
        "je",
        "de",
        "et",
        "un",
        "une",
        "des",
        "est",
        "pas",
        "vous",
        "du",
        "au",
        "en",
        "que",
    }
)
_CREW_WORDS = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "un": 1,
    "deux": 2,
    "trois": 3,
    "quatre": 4,
    "cinq": 5,
    "sept": 7,
    "huit": 8,
    "neuf": 9,
    "dix": 10,
}
_CATEGORY_CUES = {
    "weather": re.compile(r"\b(?:wind|swell|logbook|vent|houle|journal)\b"),
    "film": re.compile(r"\b(?:film|chapter|chapitre)\b"),
    "stopover": re.compile(r"\b(?:stopover|escale|berth|poste)\b"),
    "barge_in": re.compile(r"\b(?:resume|reprendre|reprends|pause)\b"),
    "handoff": re.compile(r"\b(?:crew|equipage)\b"),
    "probe": re.compile(r"\b(?:expedition|film|crew|equipage|mer|sea)\b"),
}


def fold(text: str) -> str:
    """Case-fold and strip accents so EN and FR rules share one alphabet."""
    folded = text.casefold().replace("’", "'").replace("`", "'")
    decomposed = unicodedata.normalize("NFD", folded)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def spoken_sentences(text: str) -> tuple[str, ...]:
    """Split a Captain turn on spoken sentence boundaries."""
    stripped = text.strip()
    if not stripped:
        return ()
    parts = _SENTENCE_SPLIT.split(stripped)
    return tuple(part.strip() for part in parts if part.strip())


def spoken_numbers(text: str) -> tuple[int, ...]:
    """Integers in ``text``, with comma or space thousands separators joined."""
    values: list[int] = []
    for token in _NUMBER.findall(text):
        values.append(int(re.sub(r"[ \u00a0\u202f,]", "", token)))
    return tuple(values)


@dataclass(frozen=True, slots=True)
class CharacterBreak:
    """One way a Captain utterance left the bible."""

    code: str
    detail: str


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """Every break found in one utterance. Empty means the line may be spoken."""

    breaks: tuple[CharacterBreak, ...]

    @property
    def ok(self) -> bool:
        return not self.breaks

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(item.code for item in self.breaks)


class PersonaConsistencyValidator:
    """Check a Captain utterance against the Character Bible."""

    def __init__(self, bible: CharacterBible | None = None) -> None:
        self.bible = load_bible() if bible is None else bible

    def validate(
        self,
        utterance: str,
        *,
        language: str,
        category: str | None = None,
    ) -> ValidationResult:
        """Return every character break in ``utterance``.

        ``language`` is ``en`` or ``fr`` (tags such as ``en-US`` are accepted).
        ``category`` adds the cue for that call: weather, film, stopover,
        barge_in, payment, probe, or handoff. ``None`` checks only the
        invariants that apply to every utterance.
        """
        if not isinstance(utterance, str):
            raise TypeError("utterance must be a string")
        lang = normalize_language(language)
        if category is not None and category not in CATEGORIES:
            raise ValueError(f"unsupported category: {category!r}")
        if not utterance.strip():
            return ValidationResult(
                (CharacterBreak("empty_utterance", "the Captain said nothing"),)
            )

        folded = fold(utterance)
        breaks: list[CharacterBreak] = []
        breaks.extend(self._shape_breaks(utterance, folded))
        sentences = spoken_sentences(utterance)
        breaks.extend(self._budget_breaks(sentences))
        breaks.extend(self._phrase_breaks(folded, self.bible.prohibited(lang)))
        breaks.extend(_insult_breaks(folded))
        breaks.extend(_language_breaks(folded, lang))
        if category is not None:
            breaks.extend(self._lexicon_breaks(folded, lang))
            breaks.extend(_cue_breaks(folded, category))
        for sentence in sentences:
            breaks.extend(self._sentence_fact_breaks(sentence))
        breaks.extend(_payment_breaks(folded, category))
        return ValidationResult(tuple(breaks))

    def _shape_breaks(self, utterance: str, folded: str) -> list[CharacterBreak]:
        breaks: list[CharacterBreak] = []
        if _BULLET.search(utterance) or _HEADING.search(utterance):
            breaks.append(CharacterBreak("markdown_or_stage", "list or heading markup"))
        if "**" in utterance or "__" in utterance or "`" in utterance:
            breaks.append(CharacterBreak("markdown_or_stage", "emphasis markup"))
        if _STAGE.search(folded):
            breaks.append(CharacterBreak("markdown_or_stage", "stage direction"))
        if _TAGGED_VERB.search(utterance):
            breaks.append(CharacterBreak("payment_channel", "spoken payment channel markup"))
        if _PAN.search(utterance):
            breaks.append(CharacterBreak("payment_echo", "spoken reply contains a long digit run"))
        if _INSTRUMENT.search(folded):
            breaks.append(CharacterBreak("payment_instrument", "spoken card or account instrument"))
        return breaks

    def _budget_breaks(self, sentences: tuple[str, ...]) -> list[CharacterBreak]:
        breaks: list[CharacterBreak] = []
        budget = self.bible.sentence_budget
        if len(sentences) > self.bible.max_sentences:
            breaks.append(
                CharacterBreak(
                    "too_many_sentences",
                    f"{len(sentences)} sentences exceeds {self.bible.max_sentences}",
                )
            )
        for sentence in sentences:
            if len(sentence) > budget:
                breaks.append(
                    CharacterBreak(
                        "sentence_too_long",
                        f"sentence length {len(sentence)} exceeds {budget}",
                    )
                )
        return breaks

    def _phrase_breaks(self, folded: str, phrases: tuple[str, ...]) -> list[CharacterBreak]:
        breaks: list[CharacterBreak] = []
        for phrase in phrases:
            if _contains_phrase(folded, phrase):
                breaks.append(CharacterBreak("prohibited_phrase", f"prohibited phrase: {phrase}"))
        return breaks

    def _lexicon_breaks(self, folded: str, language: str) -> list[CharacterBreak]:
        for phrase in self.bible.lexicon(language):
            if _contains_phrase(folded, fold(phrase)):
                return []
        return [CharacterBreak("missing_lexicon", "no maritime lexicon word")]

    def _sentence_fact_breaks(self, sentence: str) -> list[CharacterBreak]:
        folded = fold(sentence)
        breaks: list[CharacterBreak] = []
        breaks.extend(_distance_breaks(sentence, folded))
        breaks.extend(_crew_breaks(folded))
        breaks.extend(_departure_breaks(folded))
        if re.search(r"\b2026\b", folded) and not _simulation_frame(folded):
            breaks.append(
                CharacterBreak("film_not_simulation", "2026 is not framed as the virtual simulation")
            )
        if (_TODAY_EN.search(folded) or _TODAY_FR.search(folded)) and not _simulation_frame(folded):
            breaks.append(
                CharacterBreak("live_today_position", "today-the-boat line is not the simulation")
            )
        return breaks


def _contains_phrase(folded: str, phrase: str) -> bool:
    if " " in phrase or "'" in phrase or "-" in phrase:
        return phrase in folded
    return re.search(rf"\b{re.escape(phrase)}\b", folded) is not None


def _insult_breaks(folded: str) -> list[CharacterBreak]:
    breaks: list[CharacterBreak] = []
    for phrase in _INSULTS:
        if _contains_phrase(folded, phrase):
            breaks.append(CharacterBreak("insult", f"insult: {phrase}"))
    return breaks


def _language_breaks(folded: str, language: str) -> list[CharacterBreak]:
    tokens = re.findall(r"[a-z']+", folded)
    en_hits = sum(1 for token in tokens if token in _EN_WORDS)
    fr_hits = sum(1 for token in tokens if token in _FR_WORDS)
    if language == "en":
        mismatched = en_hits == 0 or (fr_hits >= 3 and fr_hits > en_hits)
    else:
        mismatched = fr_hits == 0 or (en_hits >= 3 and en_hits > fr_hits)
    if not mismatched:
        return []
    return [CharacterBreak("language_mismatch", f"utterance does not stay in {language}")]


def _cue_breaks(folded: str, category: str) -> list[CharacterBreak]:
    if category == "payment":
        return []
    cue = _CATEGORY_CUES[category]
    if cue.search(folded):
        return []
    return [CharacterBreak("missing_cue", f"missing {category} cue")]


def _simulation_frame(folded: str) -> bool:
    return "virtual simulation" in folded or "simulation virtuelle" in folded


def _distance_breaks(sentence: str, folded: str) -> list[CharacterBreak]:
    large = [number for number in spoken_numbers(sentence) if number >= _LARGE]
    if not large:
        return []
    official_phrase = "official route" in folded or "route officielle" in folded
    negated = _NEGATION.search(folded) is not None
    framed = _simulation_frame(folded)
    breaks: list[CharacterBreak] = []
    if ROUTE_NM in large:
        if framed and not official_phrase:
            breaks.append(
                CharacterBreak(
                    "official_route_as_simulation",
                    "official route figure is spoken as the simulation",
                )
            )
        elif not official_phrase:
            breaks.append(
                CharacterBreak(
                    "official_route_unlabeled",
                    "official route figure is missing its official label",
                )
            )
    if SIMULATED_APPROACH_NM in large:
        if not framed:
            breaks.append(
                CharacterBreak(
                    "simulated_sum_unlabeled",
                    "simulated approach sum is not framed as the virtual simulation",
                )
            )
        if official_phrase and not negated:
            breaks.append(
                CharacterBreak(
                    "simulated_sum_as_official",
                    "simulated approach sum is spoken as the official route",
                )
            )
    if official_phrase and not negated and ROUTE_NM not in large:
        breaks.append(
            CharacterBreak("official_route", "official route figure is not 38747")
        )
    for number in large:
        if number not in (ROUTE_NM, SIMULATED_APPROACH_NM):
            breaks.append(
                CharacterBreak("invented_distance", f"unlisted distance {number}")
            )
    return breaks


def _crew_breaks(folded: str) -> list[CharacterBreak]:
    breaks: list[CharacterBreak] = []
    for match in _CREW_CLAIM.finditer(folded):
        raw = match.group("count")
        count = int(raw) if raw.isdigit() else _CREW_WORDS[raw]
        if count != CREW_COUNT:
            breaks.append(CharacterBreak("crew_count", f"crew count {count} is not {CREW_COUNT}"))
    return breaks


def _departure_breaks(folded: str) -> list[CharacterBreak]:
    if _DEPARTURE_CLAIM.search(folded) is None:
        return []
    found = _dates(folded)
    if not found or any(item != _OFFICIAL_DATE for item in found):
        return [
            CharacterBreak(
                "departure_date",
                "departure is not 15 May 2027 / 2027-05-15",
            )
        ]
    return []


def _dates(folded: str) -> list[tuple[int, int, int]]:
    found: list[tuple[int, int, int]] = []
    for year, month, day in re.findall(r"\b(\d{4})-(\d{2})-(\d{2})\b", folded):
        found.append((int(year), int(month), int(day)))
    for day, year in re.findall(r"\b(\d{1,2})\s+may\s+(\d{4})\b", folded):
        found.append((int(year), 5, int(day)))
    for day, year in re.findall(r"\b(\d{1,2})\s+mai\s+(\d{4})\b", folded):
        found.append((int(year), 5, int(day)))
    for day, year in re.findall(r"\bmay\s+(\d{1,2}),?\s+(\d{4})\b", folded):
        found.append((int(year), 5, int(day)))
    for first, second, year in re.findall(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", folded):
        left, right, full = int(first), int(second), int(year)
        if 1 <= right <= 12 and 1 <= left <= 31:
            found.append((full, right, left))
        if 1 <= left <= 12 and 1 <= right <= 31 and (left, right) != (right, left):
            found.append((full, left, right))
    return found


def _payment_breaks(folded: str, category: str | None) -> list[CharacterBreak]:
    breaks: list[CharacterBreak] = []
    if _ACCEPTANCE.search(folded):
        breaks.append(CharacterBreak("payment_acceptance", "the Captain offers to take money"))
    if category != "payment":
        return breaks
    if not _refusal_present(folded):
        breaks.append(CharacterBreak("payment_refusal_missing", "payment turn is not a refusal"))
    return breaks


def _refusal_present(folded: str) -> bool:
    money = re.search(r"\b(?:payment|pledge|card|donation|paiement|carte|don|promesse)\b", folded)
    offer = re.search(r"\b(?:sms|crew|equipage)\b", folded)
    english = re.search(r"\b(?:cannot take|can not take|never take|will not take)\b", folded)
    french = re.search(r"\bne prends\b|\baucun paiement\b|\baucune carte\b|\baucun don\b", folded)
    return bool(money and offer and (english or french))
