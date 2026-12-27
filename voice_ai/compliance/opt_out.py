"""Tell a spoken "forget me" request from an ordinary sentence, in EN and FR.

``find_request`` accepts a phrase only as a request: at the start of a
sentence, or after words that ask for it ("please", "can you", "je veux que
vous"). "Don't forget me on the boat" and "did you forget me?" are therefore
ordinary speech. ``asks_about_deletion`` spots the remaining sentences about
deleting personal data ("how do I delete my data?"), so that the Captain can
say how to ask instead of leaving the answer to the language model.

Patterns run on folded text: lowercase, no accents, no apostrophes ("m'oublier"
becomes "moublier"). The caller's words are never returned or logged.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# ASCII apostrophe, right and left single quotes, grave, acute, modifier letter apostrophe.
_APOSTROPHE = re.compile(r"['\u2019\u2018\u0060\u00b4\u02bc]")
_CLAUSE_BREAK = re.compile(r"[.!?;:,\n\u2026]+|\s[-\u2013\u2014]+\s")


def fold(text: str) -> str:
    """Case-fold, strip accents, and drop apostrophes so EN and FR share one alphabet."""
    folded = _APOSTROPHE.sub("", text.casefold())
    decomposed = unicodedata.normalize("NFD", folded)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    lowered = re.sub(r"[^a-z0-9]+", " ", stripped)
    return " ".join(lowered.split())


# ─── What may come before the phrase ───

# Words that carry no meaning of their own before a request.
_FILLER = (
    r"(?:hi|hello|hey|captain|please|ok|okay|yes|yeah|no|well|um|uh|so|and|but|then|now|just"
    r"|actually|also|first|finally|thanks|thank you|sorry|alright|all right|right|kindly|simply"
    r"|immediately|bonjour|bonsoir|salut|capitaine|oui|non|daccord|bon|bien|alors|donc|et|mais"
    r"|puis|ensuite|maintenant|enfin|euh|ben|bah|merci|pardon|sil vous plait|sil te plait|svp"
    r"|voila|juste|aussi|immediatement)"
)
# These ask for something wherever they stand in the sentence.
_ASKS = (
    r"(?:please|kindly|will you please"
    r"|(?<!how )(?<!why )(?<!when )(?<!what )(?:can|could|would) you"
    r"|i (?:want|need|would like|ask|am asking) (?:for )?you to|id like (?:for )?you to|im asking you to"
    r"|sil vous plait|sil te plait|svp|veuillez|merci de"
    r"|(?<!comment )(?<!pourquoi )(?<!quand )"
    r"(?:pouvez vous|peux tu|pourriez vous|pourrais tu|voulez vous|veux tu"
    r"|est ce que (?:vous pouvez|tu peux|vous pourriez|tu pourrais))"
    r"|je (?:vous|te) (?:demande|prie) de"
    r"|(?:je veux|je voudrais|jaimerais|je souhaite|je demande|il faut) (?:bien )?(?:que (?:vous|tu)|quon))"
)
# These ask only when they open the sentence: "you can forget me now", not
# "I don't think you should forget me".
_OPENS = (
    r"(?:you (?:can|must|should|may|have to|need to)|go ahead and|lets"
    r"|i (?:want|need|would like|wish) to|i wanna|id like to"
    r"|vous pouvez|tu peux|vous devez|tu dois|il faut|on peut"
    r"|je veux|je voudrais|je souhaite|je demande a|jaimerais)"
)
_JOIN = r"(?:and|but|then|so|et|mais|puis|alors|donc)"
_ASKED = re.compile(rf"\b{_ASKS} (?:{_FILLER} )*$")
_OPENED = re.compile(rf"^(?:{_FILLER} )*(?:{_OPENS} (?:{_FILLER} )*)?$")
_BARE = re.compile(rf"^(?:{_FILLER} )*$")
_JOINED = re.compile(rf"^(?P<before>.*)\b{_JOIN} $")
# "They leave and forget me" and "don't go and forget me" ask for nothing.
_NOT_ASKING = re.compile(
    r"\b(?:dont|do not|never|wont|not|they|he|she|people|everyone|crew|if"
    r"|ne|pas|jamais|ils|elles|il|elle|equipage|si)\b"
)


def _is_asked(before: str) -> bool:
    """True when the words before a phrase make it a request."""
    before = f"{before} " if before else ""
    if _ASKED.search(before) or _OPENED.match(before):
        return True
    joined = _JOINED.match(before)
    return joined is not None and _NOT_ASKING.search(joined["before"]) is None


# ─── The phrases ───

_END_EN = r"(?: (?:please|now|again|ever|ever again|any ?more|back|thanks|thank you))*$"
_END_FR = r"(?: (?:sil vous plait|sil te plait|svp|maintenant|merci|jamais))*$"

_WORD_EN = (
    r"(?:data|information|infos?|details|numbers?|history|records?|file|profile|account|name"
    r"|conversation|call|callback(?: note| request)?)"
)
_MINE_EN = (
    r"(?:my|our|this) (?:(?:personal|private|caller|phone|telephone|mobile|contact|call|saved"
    rf"|stored|own) )*{_WORD_EN}\b"
)
# "everything you know about me", "the information you have on me".
_ABOUT_EN = (
    r"(?:everything|anything|whatever|what|all|(?:the |any |all |all the )?(?:data|information"
    r"|info|details|records?)) (?:that )?(?:(?:you|you have|youve) (?:\w+ ){1,2})?(?:about|on|of) me\b"
)
_OWN_EN = rf"(?:all )?(?:of )?(?:{_MINE_EN}|{_ABOUT_EN})"
_DELETE_EN = r"(?:delete|erase|remove|wipe|clear|get rid of)"

_WORD_FR = (
    r"(?:donnees|informations?|infos?|coordonnees|historique|numeros?|conversation|appel|dossier"
    r"|fiche|profil|compte|nom|traces?|enregistrements?)"
)
_MINE_FR = (
    rf"(?:toutes? |tous )?(?:mes|mon|ma|notre|cette|cet) {_WORD_FR}\b"
)
_ON_ME_FR = r"(?:sur moi|de moi|me concernant|a mon sujet)\b"
_ABOUT_FR = (
    rf"(?:tout ce qui me concerne\b|tout (?:ce (?:que|quil) (?:\w+ ){{1,5}})?{_ON_ME_FR}"
    rf"|(?:toutes )?(?:les|des) (?:donnees|informations|infos)"
    rf" (?:que (?:\w+ ){{1,4}})?{_ON_ME_FR})"
)
_OWN_FR = rf"(?:{_MINE_FR}|{_ABOUT_FR})"
_DELETE_FR = (
    r"(?:supprime[zr]?|supprim(?:iez|es)|efface[zr]?|effac(?:iez|es)|enleve[zr]?|enleviez"
    r"|retire[zr]?|retiriez|detrui(?:s|sez|re|siez))"
)


@dataclass(frozen=True, slots=True)
class OptOutRule:
    """One phrase, and how to read it. ``_is_asked`` checks the words before it."""

    intent: str
    language: str
    rule_id: str
    pattern: re.Pattern[str]
    # True: it needs asking words; at the start of a sentence it is not a request.
    needs_asking: bool = False
    # True: when it is not a request, the Captain explains how to ask.
    explain: bool = True
    # True: checked on everything the caller said, not one sentence at a time.
    whole: bool = False


def _rule(
    intent: str,
    language: str,
    rule_id: str,
    pattern: str,
    *,
    needs_asking: bool = False,
    explain: bool = True,
    whole: bool = False,
) -> OptOutRule:
    return OptOutRule(
        intent, language, rule_id, re.compile(rf"\b{pattern}"), needs_asking, explain, whole
    )


# More specific intents come first.
RULES: tuple[OptOutRule, ...] = (
    _rule(
        "erase_history", "en", "en:erase-history",
        rf"{_DELETE_EN} (?:all )?(?:of )?my (?:call )?history\b",
    ),
    _rule(
        "erase_history", "fr", "fr:erase-history",
        rf"{_DELETE_FR} (?:tout )?mon historique\b",
    ),
    _rule("delete_data", "en", "en:delete-data", rf"{_DELETE_EN} {_OWN_EN}"),
    _rule("delete_data", "en", "en:forget-my-data", rf"forget {_OWN_EN}", explain=False),
    _rule(
        "delete_data", "en", "en:do-not-keep",
        rf"(?:do not|dont|stop) (?:keep|save|store|retain|keeping|saving|storing) {_OWN_EN}",
    ),
    _rule(
        "delete_data", "en", "en:data-deleted",
        rf"(?:i (?:want|need|demand|would like|want to have)|id like|please have) (?:all )?(?:of )?"
        rf"{_MINE_EN} (?:to be )?(?:deleted|erased|removed|wiped|forgotten)\b",
    ),
    _rule(
        "delete_data", "en", "en:deletion-of",
        r"(?:(?:i (?:want|request|demand|ask for|would like|am requesting)|id like|im requesting) )?"
        rf"(?:the )?(?:deletion|erasure|removal) of {_OWN_EN}",
    ),
    # "Delete me a chapter" and "remove me from the boat" are not about data.
    _rule(
        "delete_data", "en", "en:delete-me",
        rf"(?:delete|erase|remove) me(?: from (?:your|the) (?:system|records?|files?|list|app"
        rf"|database|memory))?{_END_EN}",
        explain=False,
    ),
    _rule("delete_data", "fr", "fr:delete-data", rf"{_DELETE_FR} {_OWN_FR}"),
    _rule(
        "delete_data", "fr", "fr:forget-my-data",
        rf"oubli(?:e[zr]?|iez|es) {_OWN_FR}", explain=False,
    ),
    _rule(
        "delete_data", "fr", "fr:delete-me",
        rf"(?:supprime[zr]?|efface[zr]?) moi(?: de (?:votre|vos|ton|tes|la) (?:systeme|fichiers?"
        rf"|liste|application|base|memoire))?{_END_FR}",
        explain=False,
    ),
    _rule(
        "delete_data", "fr", "fr:do-not-keep",
        r"ne (?:gardez|garde|conservez|conserve|enregistrez|enregistre|stockez|stocke)"
        rf" (?:pas|plus|rien|aucune?)(?: (?:(?:donnee|information|info) )?{_ON_ME_FR}| {_OWN_FR})",
    ),
    _rule(
        "delete_data", "fr", "fr:data-deleted",
        r"(?:je veux|je voudrais|jaimerais|je souhaite|je demande|il faut) que "
        rf"{_MINE_FR} (?:\w+ )?soient (?:supprimee?s|effacee?s|oubliee?s)\b",
    ),
    _rule(
        "delete_data", "fr", "fr:deletion-of",
        r"(?:(?:je (?:veux|demande|voudrais|souhaite|exige)|jaimerais) )?(?:la |l)?"
        rf"(?:suppression|effacement) de {_OWN_FR}",
    ),
    _rule(
        "forget_me", "en", "en:forget-me",
        r"forget me\b(?! (?:nots?|at|here|there|like)\b| on (?!your\b))", explain=False,
    ),
    # "Forget about me, tell me about the boat" only changes the subject.
    _rule(
        "forget_me", "en", "en:forget-about-me", rf"forget about me{_END_EN}",
        explain=False, whole=True,
    ),
    _rule("forget_me", "en", "en:do-not-remember", r"(?:do not|dont) remember me\b", explain=False),
    # "Oubliez-moi pas" is "don't forget me" in everyday French.
    _rule("forget_me", "fr", "fr:forget-me", r"oublie[zr]? moi\b(?! pas\b)", explain=False),
    _rule(
        "forget_me", "fr", "fr:to-forget-me",
        r"moubli(?:er|ez|iez|es|e)\b(?! (?:pas|jamais)\b)", needs_asking=True, explain=False,
    ),
    _rule(
        "opt_out", "en", "en:be-forgotten",
        r"(?:i (?:want|need|would like|wish)|id like) to be forgotten\b",
    ),
    _rule(
        "opt_out", "en", "en:right-to-be-forgotten",
        r"(?:(?:i (?:have|want|claim|invoke|exercise|am using|want to (?:use|exercise|claim))"
        r"|im using) )?(?:a |the |my )?right to be forgotten\b",
    ),
    _rule("opt_out", "en", "en:opt-out", r"opt (?:me )?out\b"),
    _rule(
        "opt_out", "en", "en:stop-calling",
        rf"(?:stop calling me|stop contacting me|(?:do not|dont) (?:call|contact) me){_END_EN}",
        explain=False,
    ),
    _rule(
        "opt_out", "fr", "fr:be-forgotten",
        r"(?:je (?:veux|voudrais|souhaite)|jaimerais) etre oublie",
    ),
    _rule(
        "opt_out", "fr", "fr:droit-oubli",
        r"(?:(?:jai|jexerce|jinvoque|je (?:veux|demande|souhaite|voudrais)"
        r"(?: exercer| utiliser| faire valoir)?) )?(?:le |un |mon )?droit a loubli\b",
    ),
    _rule(
        "opt_out", "fr", "fr:stop-calling",
        rf"(?:ne mappele[zr]? plus|ne mappelle plus|arrete[zr]? de mappeler){_END_FR}",
        explain=False,
    ),
)

# Sentences that are about deletion without matching a rule above.
_ABOUT_DELETION = re.compile(
    r"^(?:delete|erase|supprime[zr]?|efface[zr]?) (?:everything|tout)$|"
    rf"\b{_MINE_EN} (?:be |to be |been )?(?:deleted|erased|removed|wiped)\b"
    rf"|\b{_MINE_FR} (?:\w+ ){{0,3}}(?:supprimee?s?|effacee?s?)\b"
    rf"|\b{_DELETE_FR} (?:pas|jamais) {_OWN_FR}"
    r"|\b(?<!how )(?<!why )(?:can|could|would|will|do) you (?:\w+ )?forget me\b"
    r"|\b(?:press|hit|dial|key) 9\b|\b(?:touche|tape[zr]?|appuye[zr]? sur) 9\b"
)


def find_request(utterance: str) -> OptOutRule | None:
    """Return the rule for a spoken request to be forgotten, or ``None``."""
    clauses = [fold(clause) for clause in _CLAUSE_BREAK.split(utterance)]
    everything = [fold(utterance)]
    for rule in RULES:
        for clause in everything if rule.whole else clauses:
            for match in rule.pattern.finditer(clause):
                before = clause[: match.start()].rstrip()
                if rule.needs_asking and _BARE.match(f"{before} " if before else ""):
                    continue
                if _is_asked(before):
                    return rule
    return None


def asks_about_deletion(utterance: str) -> bool:
    """True for a sentence about deleting personal data that is not a request itself."""
    if find_request(utterance) is not None:
        return False
    folded = fold(utterance)
    return _ABOUT_DELETION.search(folded) is not None or any(
        rule.explain and rule.pattern.search(folded) for rule in RULES
    )
