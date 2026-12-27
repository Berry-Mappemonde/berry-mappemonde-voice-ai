"""Tell a spoken "forget me" request from everything else, in EN and FR.

``find_request`` deletes on a short list of requests. The caller has to say one
of them and nothing else, apart from polite words. A question also needs a
"please". Any other sentence about the caller's data is unclear:
``asks_about_deletion`` is true, nothing is deleted, and the Captain answers
"just say forget me".

Patterns run on folded text: lowercase, no accents, and one space for anything
that is not a letter or a digit ("don't" becomes "don t"). The caller's words
are never returned or logged.
"""

from __future__ import annotations

import re
import unicodedata


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.casefold())
    plain = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain).split())


# ─── Clear requests ───

_POLITE = (
    r"(?:please|captain|now|yes|ok|okay|hi|hello|thanks|thank you|goodbye|um|uh"
    r"|s il (?:vous|te) plait|capitaine|maintenant|oui|d accord|bonjour|merci|au revoir|euh)"
)
_WANT_EN = r"(?:i (?:want|would like)|i d like)"
_WANT_FR = r"(?:je (?:veux|voudrais)|j aimerais)"
_CAN_YOU = (
    r"(?:(?:can|could) you|(?:pouvez|pourriez) vous|(?:peux|pourrais) tu"
    r"|est ce que (?:vous pouvez|tu peux))"
)
_ASK_EN = rf"(?:{_CAN_YOU}|{_WANT_EN} (?:you )?to)(?: {_POLITE})*"
_ASK_FR = rf"(?:{_CAN_YOU}|{_WANT_FR} que (?:vous|tu)|veuillez|merci de?)(?: {_POLITE})*"
_DELETE_EN = rf"(?:{_ASK_EN} )?(?:delete|erase|remove|wipe|clear)"
# "effacer", "effacez" and "effacé" sound the same, so the transcript may hold any of them.
_DELETE_FR = rf"(?:(?:{_ASK_FR}|{_WANT_FR}) )?(?:supprim|effac)(?:e|er|es|ez|iez)"

_MY_DATA_EN = r"(?:all )?(?:of )?my (?:personal )?(?:data|info|information|(?:phone )?number)"
_MY_DATA_FR = r"(?:toutes )?mes (?:donnees|informations)(?: personnelles)?"
_KNOWN_EN = r"everything (?:you (?:have|know) )?(?:about|on) me"
_KNOWN_FR = r"tout ce que (?:vous (?:avez|savez)|tu (?:as|sais)) sur moi"

# Intent, language, and the whole request.
_REQUESTS = (
    ("forget_me", "en", rf"(?:{_ASK_EN} )?forget me"),
    ("forget_me", "en", rf"{_WANT_EN} to be forgotten"),
    ("delete_data", "en", rf"{_DELETE_EN} (?:{_MY_DATA_EN}|{_KNOWN_EN})"),
    ("erase_history", "en", rf"{_DELETE_EN} my history"),
    ("opt_out", "en", rf"(?:{_WANT_EN} to )?opt out"),
    ("opt_out", "en", r"i have (?:a|the) right to be forgotten"),
    ("forget_me", "fr", rf"oublie[rz]? moi|{_ASK_FR} m oubli(?:er|es|ez|iez)"),
    ("forget_me", "fr", rf"{_WANT_FR} etre oubliee?"),
    ("delete_data", "fr", rf"{_DELETE_FR} (?:{_MY_DATA_FR}|{_KNOWN_FR})"),
    ("delete_data", "fr", rf"{_DELETE_FR} mon numero(?: de telephone)?"),
    ("erase_history", "fr", rf"{_DELETE_FR} mon historique"),
    ("opt_out", "fr", r"(?:j ai (?:le )?)?droit a l oubli"),
)
_RULES = tuple(
    (intent, language, re.compile(rf"(?:{_POLITE} )*(?:{request})(?: {_POLITE})*"))
    for intent, language, request in _REQUESTS
)
_QUESTION = re.compile(rf"\b{_CAN_YOU}\b")
_PLEASE = re.compile(r"\b(?:please|s il (?:vous|te) plait)\b")


def find_request(utterance: str) -> tuple[str, str] | None:
    """Return the intent and language of a clear request to be forgotten, or ``None``."""
    folded = fold(utterance)
    # "Can you forget me?" may be a real question. With "please" it is a request.
    if ("?" in utterance or _QUESTION.search(folded)) and not _PLEASE.search(folded):
        return None
    for intent, language, pattern in _RULES:
        if pattern.fullmatch(folded):
            return intent, language
    return None


# ─── Unclear sentences, answered with how to ask ───

_ERASE = r"(?:(?:delet|eras|remov|wip|suppr|effac|enlev|retir)\w*|clear|get rid of)"
_KEEP = (
    r"(?:(?:keep|record|gard|conserv|enregistr|sauvegard)\w*|kept|stor(?:e|ed|ing)"
    r"|sav(?:e|ed|ing))"
)
_MINE = (
    r"(?:(?:my|our|this) (?:\w+ )?(?:data|info|information|details|number|name|address|history"
    r"|records?|recordings?|voice|account|call|conversation|chat|messages?)|(?:about|on|of) me"
    r"|(?:mes|mon|ma|nos|notre|cet|cette) (?:donnees|informations?|coordonnees|numero|nom|adresse"
    r"|historique|enregistrements?|voix|compte|appel|conversation|messages?)|sur moi"
    r"|(?:your|votre) (?:systeme?|list|liste|database|base|memory|memoire))"
)
_FORGET_ME = r"(?:forget (?:about )?me|oublie[rz]? moi|m oubli(?:er|es|ez|iez))"
_ABOUT_MY_DATA = re.compile(
    rf"\b(?:{_ERASE}|{_KEEP}) (?:\w+ ){{0,5}}?{_MINE}\b"
    rf"|\b{_MINE} (?:\w+ ){{0,3}}?(?:{_ERASE}|{_KEEP})\b"
    rf"|\b{_ERASE} (?:everything|it all|tout)\b|\b(?:everything|tout) {_ERASE}\b"
    rf"|\b{_ERASE} (?:me|moi)(?: {_POLITE})*$|\b{_KEEP} (?:anything|rien)\b"
    r"|\brecord\w* me\b|\bm enregistr\w*|\btake (?:me|my \w+) (?:off|out of) your\b"
    # "Forget this call" at the start is about the call. "I forget my number" is not.
    rf"|^(?:{_POLITE} )*(?:forget|oublie[rz]?) (?:{_MINE}|everything$|tout$|(?:that )?i called\b"
    r"|que je (?:vous|t) ai appele\b|(?:\w+ ){1,5}(?:about me|sur moi)\b"
    r"|(?:everything |what )i told you|(?:tout )?ce que je (?:vous|t) ai dit\b)"
    r"|\b(?:to be|etre) (?:forgotten|erased|deleted|oublie|efface|supprime)"
    r"|\bopt (?:me )?out\b|\bdroit a l oubli\b|\b(?:my|mon) consent"
    r"|\b(?:press|touche|tape[rz]?|appu\w+ sur(?: le)?) (?:9|nine|neuf)\b"
)
# "Don't forget me on the boat", "will the crew forget me?"
_PLAIN_TALK = re.compile(
    r"\b(?:\w*n t|dont|wont|not|never|did|will(?! you)|how could|they"
    r"|n|ne|pas|va|vas|vont|allez|comment)"
    rf" (?!worry |mind )(?:\w+ ){{0,3}}{_FORGET_ME}\b|\b{_FORGET_ME} (?:nots?|pas|jamais)\b"
)


def asks_about_deletion(utterance: str) -> bool:
    """True for words about the caller's own data that are not a clear request."""
    if find_request(utterance) is not None:
        return False
    folded = fold(utterance)
    if _ABOUT_MY_DATA.search(folded):
        return True
    return bool(re.search(rf"\b{_FORGET_ME}\b", folded)) and not _PLAIN_TALK.search(folded)
