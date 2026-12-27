"""Tell a spoken "forget me" request from everything else, in EN and FR.

``find_request`` deletes on a short list of requests. The caller has to say one
of them and nothing else, apart from polite words. A question also needs a
"please". Any other sentence about the caller's data is unclear:
``asks_about_deletion`` is true, nothing is deleted, and the Captain answers
"just say forget me".

``mentions_erasing`` is wider still. It only blocks a transfer, a ticket or a text.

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
    r"(?:please|captain|just|now|yes|yeah|ok|okay|hi|hey|hello|thanks|thank you|bye|goodbye|um|uh"
    r"|s il (?:vous|te) plait|capitaine|simplement|maintenant|oui|d accord|bonjour|merci"
    r"|au revoir|euh)"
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
_MY_DATA_FR = r"(?:toutes )?mes (?:donnees|infos?|informations)(?: personnelles)?"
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
# The request may be repeated: "forget me, please, forget me".
_RULES = tuple(
    (intent, language, re.compile(rf"(?:{_POLITE} )*({request})(?: {_POLITE}| \1)*"))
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

_DATA = (
    r"(?:data|infos?|informations?|details|number|name|address|account|history|records?|recordings?"
    r"|conversation|chat|email|profile|voice|traces?|lists?|systems?|files?|database|memory"
    r"|donnees|coordonnees|numero|nom|adresse|compte|dossier|profil|historique|enregistrements?"
    r"|appel|voix|listes?|systemes?|fichiers?|memoire)"
)
_MINE = (
    rf"(?:(?:my|our|mon|ma|mes|notre|nos) (?:\w+ )?(?:{_DATA}|call|messages?)|(?:this|the) call"
    r"|(?:this|cette) conversation|cet appel|(?:about|on) me|sur moi"
    r"|anything|rien|everything(?! else)|tout(?! ca))"
)
# Two words anywhere in one sentence. "Delete the data" is about us. "Don't keep the data"
# may be about anything, so there it has to be "my data".
_ERASE = re.compile(
    r"\b(?:(?:delet|eras|remov|wip|suppr|effac|enlev)\w*|get rid of|(?<!s )clear (?:me|my|all)"
    r"|(?:take|get) (?:me|my \w+) (?:off|out of)|taken off|raye[rz]|retir(?:er|ez)"
    r"|retire (?:moi|mon|mes|de))\b"
)
_ERASED = re.compile(rf"\b(?:{_DATA}|{_MINE}|it all)\b")
_DONT_KEEP = re.compile(
    r"\b(?:don t|dont|do not|stop) (?:keep|sav|stor|record|us)(?:e|ing)?\b"
    r"|\b(?:don t|dont|do not) want (?:my|you to (?:have|know|keep|save|store|use|record)"
    r"|(?:\w+ ){1,4}(?:kept|saved|stored|recorded))\b"
    r"|\b(?:ne|n) (?:gard|conserv|enregistr|sauvegard|memoris|utilis|retene|note)\w*"
    r"|\bveux (?:pas|plus) que\b"
)
_KEPT = re.compile(rf"\b{_MINE}\b")
_OTHER_WORDS = re.compile(
    rf"\b(?:delete|erase|remove|(?:supprime|efface)[rz]?) (?:it|them|les?)(?: {_POLITE})*$"
    r"|\b(?:delete|erase|remove) me\b(?! (?:an?|the|this|that|from)\b)"
    r"|\b(?:supprime|efface)[rz]? moi\b(?! (?:une?|l[ae]s?|l|ce|cet|cette|ces|des?|du)\b)"
    r"|\bm (?:effac|supprim|enregistr)\w+|\bt want you to remember me\b"
    r"|\b(?:stop|don t|dont|do not) record(?:ing)?\b"
    r"|\b(?:be|etre) (?:forgotten|erased|deleted|removed|oublie|efface|supprime|enregistre)"
    r"|\bopt (?:me )?out\b|\bdroit a l (?:oubli|effacement)\b|\bright to erasure\b"
    r"|\b(?:gdpr|rgpd|unsubscribe|desinscri|desabonn|(?:my|mon) consent|my data\b|mes donne)"
    r"|\b(?:press|touche|tape[rz]?|appu\w+ sur(?: le)?) (?:9|nine|neuf)\b"
)
_FORGET = re.compile(
    r"\bforget (?:about )?me\b|\boubli\w* moi\b|\bm oubli(?:er|es|ez|iez)\b|\bqu on m oublie\b"
    rf"|\b(?:forget|oubli(?:e|es|er|ez|iez)) (?:about |all |toutes )?(?:my|mon|ma|mes) (?:\w+ )?{_DATA}\b"
    rf"|(?:^|\b(?:{_POLITE}|you|can|could|to|and|vous|tu|pouvez|peux|d|de|et) )"
    rf"(?:forget|oubli(?:e|es|er|ez|iez)) (?:(?:all )?{_MINE}|(?:\w+ ){{1,5}}(?:about me|sur moi)"
    r"|(?:that )?i (?:ever )?called|what i told you|que (?:j|je \w+) ai appele"
    r"|ce que je (?:vous|t) ai dit)\b"
)
_I_DELETED = re.compile(
    r"\bi (?:(?:ve|have|just|already|accidentally) )*(?:deleted|erased|removed|wiped)\b"
    r"|\bai (?:deja )?(?:efface|supprime|enleve)\b"
)
# "I always forget my number", "don't forget my number".
_I_FORGET = re.compile(
    r"\b(?:i|we|always|often|usually|sometimes|never|\w*n t|dont|not) (?:ever )?forget\b"
    r"|\b(?:j|n|ne pas|jamais) oubli\w+|\bai (?:deja |encore |toujours |souvent )?oublie\b"
)
_DONT_FORGET_ME = re.compile(
    r"\b(?:\w*n t|dont|wont|not|never) (?:you |ever )?forget me\b"
    r"|\b(?:ne|pas|jamais) m oubli\w+|^m oublie[sz]? (?:pas|jamais)\b"
)


def asks_about_deletion(utterance: str) -> bool:
    """True when a sentence may be about deleting the caller's own data, clearly or not."""
    without_pauses = re.sub(r"\.{2,}|\u2026", " ", utterance)
    for sentence in re.split(r"[.!?;\n]", without_pauses):
        said = _I_DELETED.sub("", fold(sentence))
        if (
            (_ERASE.search(said) and _ERASED.search(said))
            or (_DONT_KEEP.search(said) and _KEPT.search(said))
            or _OTHER_WORDS.search(said)
        ):
            return True
        # "No, I don't, forget me" is not "don't forget me".
        for clause in sentence.split(","):
            if _FORGET.search(_I_FORGET.sub("", _DONT_FORGET_ME.sub("", fold(clause)))):
                return True
    return False


# ─── Any erase-like word about the caller, however it is said ───

_ERASE_LIKE = re.compile(
    r"\b(?:forget|forgetting|forgot|forgotten|lose|losing|drop|ditch|bin|trash|vanish|disappear"
    r"|(?:delet|eras|remov|wip(?:e|ing)|scrub|purg|expung|destroy|discard|unsubscri|shred)\w*"
    r"|(?:oubli|suppr|effac|enlev|retir|jet(?:e|er|ez|ter|tez)\b|perd(?:s|re|ez)\b|detrui|elimin"
    r"|desinscri|desabonn|disparai|raye|vire)\w*"
    r"|get rid|(?:take|get|throw|cross|strike) (?:\w+ ){1,3}(?:off|out|away)"
    r"|clear (?:me|my|all|every\w*|it))\b"
    # "Don't remember me", but not "I don't remember the link".
    r"|(?<!\bi )\b(?:don t|dont|do not|stop) (?:\w+ ){0,4}(?:remember|keep|sav|stor|record|track)\w*"
    r"|\bi don t want (?:\w+ ){1,3}(?:in your|(?:remember|keep|kept|sav|stor|record)\w*)"
    r"|\b(?:ne|n|pas|arret\w+) (?:\w+ ){0,5}(?:dans vos|(?:souven|gard|enregistr|stock|conserv|memoris)\w*)"
)
_ABOUT_CALLER = re.compile(
    rf"\b(?:me|my|mine|myself|i (?:am|m|be|was)|m|moi|mon|ma|mes"
    r"|be recorded|be remembered|it|them|this|that|all|us|we|said|everything|tout|rien"
    rf"|ca|dit|nous|qui|trace|transcript|deletion|suppression|{_DATA})\b"
)
_FORGET_IT = re.compile(
    r"\bi (?:\w+ )?forgot\b|\bforget (?:about )?(?:it|that|my (?:\w+ )?question)\b(?! (?:all|number))"
    r"|\boublie[rz]? (?:ca|ma (?:\w+ )?question)\b"
)
# The "me" of "text me" or "tell me" is not what would be erased.
_ASKS_ME = re.compile(
    r"\b(?:call|ring|phone|text|send|resend|give|tell|show|get|let|help|connect|transfer|hand"
    r"|put) me\b(?! (?:off|out|delet|eras|remov|forgot))"
    r"|\b(?:rappel|envo|renvo|pass|dit|dis|donn|racont|mett|transfer)\w* moi\b"
    r"|\bme (?:rappel|envo|renvo|pass|dir|donn|racont|mett|transfer)\w*"
)


def mentions_erasing(utterance: str) -> bool:
    """True when a sentence has any erase-like word about the caller or their number."""
    for sentence in re.split(r"[.!?;\n]", utterance):
        said = fold(sentence)
        for ordinary in (_I_DELETED, _DONT_FORGET_ME, _I_FORGET, _FORGET_IT, _ASKS_ME):
            said = ordinary.sub(" ", said)
        if _ERASE_LIKE.search(said) and _ABOUT_CALLER.search(said):
            return True
    return False
