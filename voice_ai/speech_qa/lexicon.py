"""Bilingual maritime pronunciation hints for the Captain.

Each row is a local stand-in for an ElevenLabs v4 pronunciation-dictionary
rule. ``alias`` is plain text safe to place in a Twilio ConversationRelay
``text`` token. ``ipa`` is the phoneme a dictionary rule would store for
``eleven_v4``. Nothing here uploads a dictionary or opens a socket.

Eleven v4 does not speak SSML ``<phoneme>`` tags. ConversationRelay forwards
plain text, so the sanitizer substitutes ``alias`` and leaves the IPA in
this table.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from voice_ai.speech_qa.language import normalize_lang

_ALIAS_MARKUP = re.compile(r"[\d<>`#*/\\]|https?://|www\.", re.IGNORECASE)
_DASHES = re.compile(r"[\u2010\u2011\u2012\u2013\u2014\u2212-]+")
_EDGE = ".,;:!?…\"'()[]{}"


@dataclass(frozen=True, slots=True)
class PronunciationHint:
    """One grapheme, its ConversationRelay alias, and its Eleven v4 IPA."""

    grapheme: str
    language: str
    alias: str
    ipa: str
    pattern: str
    alphabet: str = "ipa"

    def alias_rule(self) -> dict[str, str]:
        """Alias row. The alias is what the plain-text stream should carry."""

        return {
            "alias": self.alias,
            "grapheme": self.grapheme,
            "language": self.language,
            "model": "eleven_v4",
            "stream": "conversation-relay-plain-text",
            "type": "alias",
        }

    def phoneme_rule(self) -> dict[str, str]:
        """Phoneme row for an offline Eleven v4 dictionary. Not streamed."""

        return {
            "alphabet": self.alphabet,
            "grapheme": self.grapheme,
            "language": self.language,
            "model": "eleven_v4",
            "phoneme": self.ipa,
            "type": "phoneme",
        }


def _hint(
    grapheme: str,
    language: str,
    alias: str,
    ipa: str,
    pattern: str,
) -> PronunciationHint:
    return PronunciationHint(
        grapheme=grapheme,
        language=language,
        alias=alias,
        ipa=ipa,
        pattern=pattern,
    )


# Longer graphemes are applied first so "escales" is not clipped to "escale".
_BERRY = (
    r"(?<![\w])Berry[\s\u00a0\u202f\u2010\u2011\u2012\u2013\u2014\u2212-]+Mappemonde(?![\w])"
)
_ESCALE = r"(?<![\w])escale(?![\w])"
_ESCALES = r"(?<![\w])escales(?![\w])"
_BREST = r"(?<![\w])Brest(?![\w])"
_USHUAIA = r"(?<![\w])Ushuaia(?![\w])"
_CAP_HORN = r"(?<![\w])Cap\s+Horn(?![\w])"
_AZORES = r"(?<![\w])Azores(?![\w])"
_ACORES = r"(?<![\w])Açores(?![\w])"
_LA_ROCHELLE = r"(?<![\w])La\s+Rochelle(?![\w])"

LEXICON: tuple[PronunciationHint, ...] = (
    _hint("Berry-Mappemonde", "en", "Berry Map-monde", "/bɛ.ʁi map.mɔ̃d/", _BERRY),
    _hint("escale", "en", "ess-kal", "/ɛsˈkɑl/", _ESCALE),
    _hint("escales", "en", "ess-kal", "/ɛsˈkɑl/", _ESCALES),
    _hint("Brest", "en", "Brest", "/brɛst/", _BREST),
    _hint("Ushuaia", "en", "Oo-swah-ya", "/uˈswa.ja/", _USHUAIA),
    _hint("Cap Horn", "en", "Cape Horn", "/keɪp hɔːrn/", _CAP_HORN),
    _hint("Azores", "en", "Azores", "/əˈzɔːrz/", _AZORES),
    _hint("Açores", "en", "Azores", "/əˈzɔːrz/", _ACORES),
    _hint("La Rochelle", "en", "La Roh-shell", "/la ʁɔ.ʃɛl/", _LA_ROCHELLE),
    _hint("Berry-Mappemonde", "fr", "Berry Mappemonde", "/bɛ.ʁi map.mɔ̃d/", _BERRY),
    _hint("escale", "fr", "escale", "/ɛs.kal/", _ESCALE),
    _hint("escales", "fr", "escales", "/ɛs.kal/", _ESCALES),
    _hint("Brest", "fr", "Brest", "/bʁɛst/", _BREST),
    _hint("Ushuaia", "fr", "Ouchouaïa", "/u.swa.ja/", _USHUAIA),
    _hint("Cap Horn", "fr", "Cap Orne", "/kap ɔʁn/", _CAP_HORN),
    _hint("Azores", "fr", "Açores", "/a.sɔʁ/", _AZORES),
    _hint("Açores", "fr", "Açores", "/a.sɔʁ/", _ACORES),
    _hint("La Rochelle", "fr", "La Rochelle", "/la ʁɔ.ʃɛl/", _LA_ROCHELLE),
)


def _key(text: str) -> str:
    trimmed = text.strip().strip(_EDGE)
    spaced = _DASHES.sub(" ", trimmed.casefold())
    return " ".join(spaced.split())


def _check_lexicon(rows: tuple[PronunciationHint, ...]) -> None:
    seen: set[tuple[str, str]] = set()
    for hint in rows:
        if hint.language not in {"en", "fr"}:
            raise RuntimeError(f"pronunciation language must be en or fr: {hint.grapheme}")
        if hint.alphabet != "ipa":
            raise RuntimeError(f"pronunciation alphabet must be ipa: {hint.grapheme}")
        if not hint.ipa.startswith("/") or not hint.ipa.endswith("/"):
            raise RuntimeError(f"IPA must be slash-delimited: {hint.grapheme}")
        if any(character.isdigit() for character in hint.ipa):
            raise RuntimeError(f"IPA must not contain a digit: {hint.grapheme}")
        if _ALIAS_MARKUP.search(hint.alias):
            raise RuntimeError(f"alias is not plain text: {hint.grapheme}")
        if _ALIAS_MARKUP.search(hint.grapheme):
            raise RuntimeError(f"grapheme is not plain text: {hint.grapheme}")
        key = (hint.language, _key(hint.grapheme))
        if key in seen:
            raise RuntimeError(f"duplicate pronunciation hint: {key}")
        seen.add(key)


_check_lexicon(LEXICON)

_BY_KEY: dict[tuple[str, str], PronunciationHint] = {
    (hint.language, _key(hint.grapheme)): hint for hint in LEXICON
}

_COMPILED: dict[str, tuple[tuple[re.Pattern[str], str], ...]] = {}
for _language in ("en", "fr"):
    _ordered = sorted(
        (hint for hint in LEXICON if hint.language == _language),
        key=lambda hint: (-len(hint.grapheme), hint.grapheme),
    )
    _COMPILED[_language] = tuple(
        (re.compile(hint.pattern, re.IGNORECASE | re.UNICODE), hint.alias) for hint in _ordered
    )


def _surface_alias(surface: str, alias: str) -> str:
    """Keep the alias stable, and keep an all-caps or capitalized source."""

    if surface == alias:
        return surface
    letters = [character for character in surface if character.isalpha()]
    if letters and all(character.isupper() for character in letters):
        shouted = alias.upper()
        return shouted if shouted != surface else surface
    if surface[:1].isupper() and alias[:1].islower():
        return alias[:1].upper() + alias[1:]
    return alias


def lookup_pronunciation(term: str, lang: str) -> PronunciationHint | None:
    """Return the hint for a written grapheme in ``lang``, or ``None``.

    Matching ignores case, hyphen style, and surrounding punctuation.
    ``Berry Mappemonde`` finds the ``Berry-Mappemonde`` row. The alias is not
    a lookup key unless it is the same written form as the grapheme.
    """

    if not isinstance(term, str):
        raise TypeError("term must be a str")
    language = normalize_lang(lang)
    return _BY_KEY.get((language, _key(term)))


def apply_pronunciation(text: str, lang: str) -> str:
    """Substitute plain-text aliases. Digits in ``text`` are not rewritten."""

    if not isinstance(text, str):
        raise TypeError("text must be a str")
    language = normalize_lang(lang)
    result = text
    for pattern, alias in _COMPILED[language]:

        def _replace(match: re.Match[str], alias: str = alias) -> str:
            return _surface_alias(match.group(0), alias)

        result = pattern.sub(_replace, result)
    return result


def pronunciation_rules(lang: str | None = None) -> tuple[dict[str, str], ...]:
    """Return alias and phoneme rows for one language, or for both.

    The rows describe an Eleven v4 dictionary. They are data. Building them
    does not call ElevenLabs.
    """

    if lang is None:
        selected = LEXICON
    else:
        language = normalize_lang(lang)
        selected = tuple(hint for hint in LEXICON if hint.language == language)
    rows: list[dict[str, str]] = []
    for hint in selected:
        rows.append(hint.alias_rule())
        rows.append(hint.phoneme_rule())
    return tuple(rows)
