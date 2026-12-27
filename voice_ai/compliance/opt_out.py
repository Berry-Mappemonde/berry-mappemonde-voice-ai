"""Tell a spoken "forget me" request from an ordinary sentence, in EN and FR.

``find_request`` accepts only a clear request: the phrase opens the sentence,
or follows words that ask for it ("please", "can you", "je veux que vous"),
and nothing after it changes the meaning. "Don't forget me on the boat" and
"did you forget me?" are ordinary speech.

``asks_about_deletion`` catches the unclear rest ("how do I delete my data?",
"would you forget me if I fell overboard?"). Nothing is deleted then: the
Captain says how to ask, instead of leaving the answer to the language model.

Patterns run on folded text: lowercase, no accents, French elisions split
("m'oublier" becomes "m oublier"), other apostrophes dropped ("dont"). The
caller's words are never returned or logged.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# ASCII apostrophe, right and left single quotes, grave, acute, modifier letter apostrophe.
_APOSTROPHES = "'\u2019\u2018\u0060\u00b4\u02bc"
_ELISION = re.compile(rf"\b([cdjlmnst]|qu)[{_APOSTROPHES}](?=\w)")
_APOSTROPHE = re.compile(rf"[{_APOSTROPHES}]")
_HESITATION = re.compile(r"\.{2,}|\u2026")
_SENTENCE = re.compile(r"([^.!?\n]+)([.!?\n]*)")
_CLAUSE_BREAK = re.compile(r"[,;:\"\u201c\u201d\u00ab\u00bb]+|\s[-\u2013\u2014]+\s")


def fold(text: str) -> str:
    """Bring EN and FR to one plain alphabet, with single spaces."""
    folded = _APOSTROPHE.sub("", _ELISION.sub(r"\1 ", text.casefold()))
    decomposed = unicodedata.normalize("NFD", folded)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", stripped).split())


# ─── What may come before the phrase ───

_POLITE_FR = r"s il (?:vous|te) plait|svp"
# Words that carry no meaning of their own before a request.
_FILLER = (
    r"(?:hi|hello|hey|captain|please|ok|okay|yes|yeah|yep|yup|no|well|um|uh|so|and|but|then|now"
    r"|just|actually|also|first|finally|thanks|thank you|sorry|alright|all right|right|kindly"
    r"|simply|immediately|goodbye|bye|listen|look|great|im done|i am done|im finished"
    r"|thats all|thats it|oh|sir|maam"
    rf"|bonjour|bonsoir|salut|capitaine|oui|non|d accord|bon|bien|tres bien|alors|donc|et|mais"
    rf"|puis|ensuite|maintenant|enfin|euh|ben|bah|merci|pardon|{_POLITE_FR}|voila|juste|aussi"
    r"|immediatement|au revoir|ecoute[z]?|en fait|j ai fini|c est tout|c est bon"
    r"|ouais|monsieur|madame|(?:monsieur )?le capitaine|je repete)"
)
# These ask for something wherever they stand in the sentence.
_ASKS = (
    r"(?:please|kindly|will you please"
    r"|(?<!how )(?<!why )(?<!when )(?<!what )(?:can|could|would) you|would you mind"
    r"|i (?:want|need|would like|ask|am asking) (?:for )?you to|id like (?:for )?you to"
    r"|im asking you to|make sure(?: that)?(?: you)?"
    rf"|{_POLITE_FR}|veuillez|merci de?|assurez vous de?"
    r"|(?<!comment )(?<!pourquoi )(?<!quand )"
    r"(?:pouvez vous|peux tu|pourriez vous|pourrais tu|voulez vous|veux tu"
    r"|est ce que (?:vous pouvez|tu peux|vous pourriez|tu pourrais))"
    r"|je (?:vous|te) (?:demande|prie) de?|je preferer?ais que (?:vous|tu)"
    r"|je demande a ce que (?:vous|tu)"
    r"|(?:je veux|je voudrais|j aimerais|je souhaite|je demande|il faut) (?:bien )?"
    r"(?:que (?:vous|tu)|qu on))"
)
# These ask only when they open the sentence: "you can forget me now", not
# "I don't think you should forget me".
_OPENS = (
    r"(?:you (?:can|must|should|may|have to|need to)|go ahead and|lets"
    r"|i (?:want|need|would like|wish) to|i wanna|id like to|(?:id|i would) rather you"
    r"|i (?:just |already )?(?:said|told you(?: to)?|asked you to)"
    r"|vous pouvez|tu peux|vous pourriez|tu pourrais|vous devez|tu dois|il faut|on peut"
    r"|(?:je veux|je voudrais|je souhaite|j aimerais)(?: faire)?|je prefere que (?:vous|tu)"
    r"|j ai (?:deja )?dit|je (?:vous|t) ai (?:deja )?(?:dit|demande)(?: de?)?)"
)
# "Stop the story and forget me" asks for both. "You will sail around the world
# and forget me" does not.
_ENDS = (
    r"(?:stop|end|hang up|cut|quit|finish|close|cancel|delete|erase|remove|goodbye|bye"
    r"|arrete[zr]?|raccroche[zr]?|coupe[zr]?|termine[zr]?|annule[zr]?|efface[zr]?"
    r"|supprime[zr]?|au revoir)"
)
_ASKED = re.compile(rf"^(?P<head>.*?)\b{_ASKS} (?:{_FILLER} )*$")
_OPENED = re.compile(rf"^(?:{_FILLER} )*{_OPENS} (?:{_FILLER} )*$")
_BARE = re.compile(rf"^(?:{_FILLER} )*$")
_JOINED = re.compile(
    rf"^(?:{_FILLER} )*(?:{_ASKS} )?(?:{_FILLER} )*{_ENDS}\b.* (?:and|then|et|puis) "
    rf"(?:{_FILLER} )*$"
)
# "What does please forget me mean?", "she says please forget me", "don't please
# forget me".
_TURNED = re.compile(
    r"\b(?:dont|do not|never|ne|jamais|what|if|whether|says?|said|tells?|told|he|she|they|goes|song|songs|sings?"
    r"|si|dit|dire|ils?|elles?|chansons?)\b"
)
# An earlier part of the same sentence that turns the phrase around.
_NEGATION_ALONE = re.compile(
    rf"^(?:{_FILLER} )*(?:you )?(?:(?:dont|do not)(?: you)?(?: (?:ever|dare))?|never|ever"
    r"|never ever|ne|jamais)$"
)
_SPEECH = re.compile(
    r"\b(?:says?|said|saying|tells?|told|asks?|asked|dis|dit|dire|disait|disent|demande)"
    r"(?: (?:me|him|her|them|you|us|to|that|que|lui|leur))*$"
)


# ─── What may come after the phrase ───

# Anything else changes its meaning: "forget me on an island", "remove my name tag".
_AFTER_EN = (
    r"(?= (?:please|now|right now|immediately|completely|entirely|totally|forever|for good"
    r"|permanently|at once|too|as well|again|thanks|thank you|captain|sir|goodbye|bye|and|or"
    r"|then|but|because|before|i|im|its|this is"
    r"|after (?:this|the|my|our) (?:call|conversation)|when (?:i|we|you) hang up"
    r"|(?:from|in|on|off|out of) your|from now on|from the (?:system|app|records?|database"
    r"|memory|list$))\b|$)"
)
_AFTER_FR = (
    rf"(?= (?:{_POLITE_FR}|maintenant|tout de suite|immediatement|completement|totalement"
    r"|definitivement|pour toujours|aussi|merci|capitaine|(?:monsieur )?le capitaine|monsieur"
    r"|madame|au revoir|et|ou|mais|puis|avant|parce que|car|je|j|c est"
    r"|apres (?:cet|l|notre|mon) appel|quand (?:je|on|nous) raccroch\w+|a partir de maintenant"
    r"|(?:de|dans) (?:votre|vos|ton|tes)|(?:du|dans le) systeme|de l application"
    r"|de la (?:base|memoire|liste$))\b|$)"
)
# "Forget me, tell me about the boat" may only change the subject.
_REDIRECTS = re.compile(
    rf"^(?:{_FILLER} )*(?:how|what|where|who|when|comment|ou|qui|quand|quel(?:le)?s?|c est quoi)\b"
    r"|\b(?:tell me|lets talk|(?:talk|hear|know|learn) (?:\w+ )?about|about you"
    r"|(?:parle[zr]?|raconte[zr]?|dites|dis) moi|parlons|parler de)\b"
)


# ─── The phrases ───

_END_EN = r"(?: (?:please|now|again|ever|ever again|any ?more|thanks|thank you))*$"
_END_FR = rf"(?: (?:{_POLITE_FR}|maintenant|merci|jamais))*$"

_KNOWN_EN = r"(?:data|information|infos?|details|numbers?|history)"
_WORD_EN = (
    rf"(?:{_KNOWN_EN}|records?|recordings?|file|profile|account|name|conversation|chat|call"
    r"|callback(?: note| request)?)"
)
_KIND_EN = r"(?:(?:personal|private|caller|phone|telephone|mobile|contact|call|voice|saved|stored|own) )*"
_MINE_EN = (
    rf"(?:(?:my|our) {_KIND_EN}{_WORD_EN}|(?:this|the) (?:call|chat|conversation|recordings?))\b"
)
# "everything you know about me", "the information you have on me".
_ABOUT_EN = (
    r"(?:everything|anything|whatever|what|all|(?:the |any |all |all the )?(?:data|information"
    r"|info|details|records?)) (?:that )?(?:(?:you|i)(?: have|ve)? (?:\w+ ){1,2})?"
    r"(?:about|on|of) me\b"
)
_OWN_EN = rf"(?:(?:all|any) )?(?:of )?(?:{_MINE_EN}|{_ABOUT_EN})"
_DELETE_EN = r"(?:delete|erase|remove|wipe|clear(?! my name)|get rid of)"
_DELETING_EN = r"(?:deleting|erasing|removing|wiping)"
_KEEP_EN = r"(?:keep|save|store|retain)"

# "Mes données personnelles", "mon numéro de téléphone".
_KNOWN_FR = (
    r"(?:donnees|informations?|infos?|coordonnees|historique|numeros?|traces?)"
    r"(?: personnel(?:le)?s?| de (?:telephone|portable))?"
)
_WORD_FR = (
    rf"(?:{_KNOWN_FR}|conversation|appel|dossier|fiche|profil|compte|nom|enregistrements?)"
)
_MINE_FR = (
    rf"(?:(?:toutes? |tous )?(?:mes|mon|ma|notre) {_WORD_FR}"
    r"|(?:la|l|cette|cet) (?:conversation|appel))\b"
)
_ON_ME_FR = r"(?:sur moi|de moi|me concernant|a mon sujet)\b"
_ABOUT_FR = (
    rf"(?:tout ce qui me concerne\b|tout {_ON_ME_FR}"
    rf"|(?:tout )?ce (?:que|qu il) (?:\w+ ){{1,5}}{_ON_ME_FR}"
    r"|(?:toutes )?(?:les|des) (?:donnees|informations|infos)"
    rf" (?:que (?:\w+ ){{1,4}})?{_ON_ME_FR})"
)
_OWN_FR = rf"(?:{_MINE_FR}|{_ABOUT_FR})"
_DELETE_FR = (
    r"(?:supprime[zr]?|supprim(?:iez|es)|efface[zr]?|effac(?:iez|es)|enleve[zr]?|enleviez"
    r"|retire[zr]?|retiriez|detrui(?:s|sez|re|siez))"
)
_KEEP_FR = r"(?:garde[zr]?|conserve[zr]?|enregistre[zr]?|stocke[zr]?|retenez)"
_KEPT_FR = r"(?:gardiez|gardes|conserviez|conserves|enregistriez|enregistres|stockiez|reteniez)"


@dataclass(frozen=True, slots=True)
class OptOutRule:
    """One phrase. The words around it decide whether it is a request."""

    intent: str
    language: str
    rule_id: str
    pattern: re.Pattern[str]
    # Asking words are required: opening the sentence is not enough.
    needs_asking: bool = False
    # Read against everything the caller said, not one clause at a time.
    whole: bool = False


def _rule(
    intent: str,
    language: str,
    rule_id: str,
    pattern: str,
    *,
    needs_asking: bool = False,
    whole: bool = False,
) -> OptOutRule:
    return OptOutRule(
        intent, language, rule_id, re.compile(rf"\b{pattern}"), needs_asking, whole
    )


# More specific intents come first.
RULES: tuple[OptOutRule, ...] = (
    _rule(
        "erase_history", "en", "en:erase-history",
        rf"{_DELETE_EN} (?:all )?(?:of )?my (?:call )?history{_AFTER_EN}",
    ),
    _rule(
        "erase_history", "fr", "fr:erase-history",
        rf"{_DELETE_FR} (?:tout )?mon historique{_AFTER_FR}",
    ),
    _rule("delete_data", "en", "en:delete-data", rf"{_DELETE_EN} {_OWN_EN}{_AFTER_EN}"),
    _rule(
        "delete_data", "en", "en:mind-deleting",
        rf"(?:{_DELETING_EN} {_OWN_EN}|forgetting me){_AFTER_EN}", needs_asking=True,
    ),
    # "Forget my name, call me Sailor" is a joke, so names are left out here.
    # "I want to forget my number" is about the speaker, not about us.
    _rule(
        "delete_data", "en", "en:forget-my-data",
        rf"(?<!want to )(?<!like to )(?<!need to )(?<!wish to )(?<!wanna )forget (?:all )?(?:of )?"
        rf"(?:my {_KIND_EN}{_KNOWN_EN}\b|{_ABOUT_EN}){_AFTER_EN}",
    ),
    _rule(
        "delete_data", "en", "en:do-not-keep",
        rf"(?:(?:i )?(?:do not|dont)(?: want you to)? {_KEEP_EN}|stop (?:keeping|saving|storing))"
        rf" {_OWN_EN}{_AFTER_EN}",
    ),
    _rule(
        "delete_data", "en", "en:data-deleted",
        r"(?:i (?:want|need|demand|would like)|id like|please)(?: to)?(?: have| for)? (?:all )?"
        rf"(?:of )?{_MINE_EN} (?:to be )?(?:deleted|erased|removed|wiped|forgotten)\b",
    ),
    _rule(
        "delete_data", "en", "en:deletion-of",
        r"(?:(?:i (?:want|request|demand|ask for|would like|am requesting)|id like|im requesting) )?"
        rf"(?:the )?(?:deletion|erasure|removal) of {_OWN_EN}{_AFTER_EN}",
    ),
    # "Delete me a chapter" and "remove me from the boat" are not about data.
    _rule(
        "delete_data", "en", "en:delete-me",
        r"(?:(?:delete|erase|remove) me(?: from (?:your|the) (?:system|records?|files?|list|app"
        rf"|database|memory))?|take (?:me|my {_KIND_EN}{_WORD_EN}) (?:off|out of) your"
        rf" (?:list|records?|system)){_END_EN}",
    ),
    _rule("delete_data", "fr", "fr:delete-data", rf"{_DELETE_FR} {_OWN_FR}{_AFTER_FR}"),
    _rule(
        "delete_data", "fr", "fr:forget-my-data",
        r"(?<!veux )(?<!voudrais )(?<!souhaite )(?<!aimerais )oubli(?:e[zr]?|iez|es)"
        rf" (?:(?:toutes? )?(?:mes|mon|ma) {_KNOWN_FR}\b|{_ABOUT_FR}){_AFTER_FR}",
    ),
    _rule(
        "delete_data", "fr", "fr:delete-me",
        r"(?:supprime[zr]?|efface[zr]?|enleve[zr]?|retire[zr]?) moi"
        r"(?: de (?:votre|vos|ton|tes|la) (?:systeme|fichiers?|liste|application|base|memoire))?"
        rf"{_END_FR}",
    ),
    _rule(
        "delete_data", "fr", "fr:do-not-keep",
        rf"(?:(?:ne |n )?{_KEEP_FR} (?:pas|plus|rien|aucune?)"
        rf"|je (?:ne )?veux (?:pas|plus) que (?:vous|tu) {_KEPT_FR})"
        rf"(?: (?:(?:donnee|information|info|trace) )?{_ON_ME_FR}| {_OWN_FR}){_AFTER_FR}",
    ),
    _rule(
        "delete_data", "fr", "fr:data-deleted",
        r"(?:je veux|je voudrais|j aimerais|je souhaite|je demande|il faut) que "
        rf"{_MINE_FR} (?:\w+ )?soi(?:t|ent) (?:supprimee?s?|effacee?s?|oubliee?s?)\b",
    ),
    _rule(
        "delete_data", "fr", "fr:deletion-of",
        r"(?:(?:je (?:veux|demande|voudrais|souhaite|exige)|j aimerais) )?(?:la |l )?"
        rf"(?:suppression|effacement) de {_OWN_FR}{_AFTER_FR}",
    ),
    _rule("forget_me", "en", "en:forget-me", rf"forget me{_AFTER_EN}"),
    # "Forget this conversation, tell me the story" only changes the subject.
    _rule(
        "forget_me", "en", "en:forget-this-call",
        rf"forget (?:this|our) (?:call|conversation){_AFTER_EN}", needs_asking=True,
    ),
    _rule(
        "forget_me", "fr", "fr:forget-this-call",
        rf"oubli(?:e[zr]?|iez|es) (?:cet appel|(?:cette|notre) conversation){_AFTER_FR}",
        needs_asking=True,
    ),
    # "Forget about me, tell me about the boat" only changes the subject.
    _rule(
        "forget_me", "en", "en:forget-about-me", rf"forget about me{_END_EN}", whole=True
    ),
    _rule(
        "forget_me", "en", "en:do-not-remember",
        rf"(?:i )?(?:do not|dont)(?: want you to)? remember me{_END_EN}",
    ),
    _rule("forget_me", "fr", "fr:forget-me", rf"oublie[zr]? moi{_AFTER_FR}"),
    _rule(
        "forget_me", "fr", "fr:to-forget-me",
        rf"m oubli(?:er|ez|iez|es|e){_AFTER_FR}", needs_asking=True,
    ),
    _rule(
        "opt_out", "en", "en:be-forgotten",
        rf"(?:i (?:want|need|would like|wish)|id like) to be forgotten{_AFTER_EN}",
    ),
    _rule(
        "opt_out", "en", "en:right-to-be-forgotten",
        r"(?:(?:i (?:have|want|claim|invoke|exercise|am using)|im using"
        r"|(?:i (?:want|wish|would like)|id like) to (?:use|exercise|claim)) )?"
        rf"(?:a |the |my )?right to be forgotten{_AFTER_EN}",
    ),
    _rule("opt_out", "en", "en:opt-out", rf"opt (?:me )?out{_AFTER_EN}"),
    _rule(
        "opt_out", "en", "en:stop-calling",
        rf"(?:stop (?:calling|contacting) me|(?:do not|dont|never) (?:call|contact) me){_END_EN}",
    ),
    _rule(
        "opt_out", "fr", "fr:be-forgotten",
        rf"(?:je (?:veux|voudrais|souhaite|demande a)|j aimerais) etre oubliee?{_AFTER_FR}",
    ),
    _rule(
        "opt_out", "fr", "fr:droit-oubli",
        r"(?:(?:j ai|j exerce|j invoque|je (?:veux|demande|souhaite|voudrais)"
        rf"(?: exercer| utiliser| faire valoir)?) )?(?:le |un |mon )?droit a l oubli{_AFTER_FR}",
    ),
    _rule(
        "opt_out", "fr", "fr:stop-calling",
        r"(?:(?:ne )?m appel(?:le|e[zr]) plus|ne me (?:contacte|telephone)[zr]? plus"
        rf"|arrete[zr]? de m appeler){_END_FR}",
    ),
)

# Sentences about the caller's data that ask for nothing clear.
_ABOUT_DELETION = re.compile(
    rf"^(?:{_FILLER} )*(?:delete|erase|forget|supprime[zr]?|efface[zr]?|oublie[zr]?)"
    rf" (?:everything|tout)(?: {_FILLER})*$"
    rf"|\b(?:{_DELETE_EN}|{_DELETING_EN}|{_KEEP_EN}) {_OWN_EN}"
    rf"|\b(?:deletion|erasure|removal) of {_OWN_EN}"
    rf"|\b{_MINE_EN} (?:is |are |be |to be |been )?(?:deleted|erased|removed|wiped|stored|kept)\b"
    rf"|\b(?:{_DELETE_FR}|{_KEEP_FR}|{_KEPT_FR}) (?:(?:pas|plus|jamais) )?{_OWN_FR}"
    rf"|\b(?:suppression|effacement) de {_OWN_FR}"
    rf"|\b{_MINE_FR} (?:\w+ ){{0,3}}(?:supprimee?s?|effacee?s?)\b"
    r"|\bright to be forgotten\b|\bopt(?:ing)? (?:me )?out\b|\bdroit a l oubli\b"
    r"|\b(?:dont|do not) call me back\b|\bne me rappele[zr]? (?:pas|plus)\b"
    r"|\b(?:press|dial)(?:ing)? (?:the )?(?:9|nine)\b|\btape[zr]? (?:9|neuf)\b"
    # Words that ask for something close, but not for a deletion we can name.
    r"|\bforget (?:everything|what) (?:i|ive)(?: \w+){1,4}$|\b(?:dont|do not) record me\b"
    r"|\b(?:lose|throw away) my (?:phone )?number\b|\bunsubscribe\b"
    r"|\boublie[zr]? (?:tout ce que j|tout ce que je|qui je suis|que j)\b"
    r"|\bpossible (?:de|que (?:vous|tu)) m oubli\w+|\bdes(?:inscri|abonne)\w*"
    r"|\btouche (?:9|neuf)\b|\bappu(?:ie|yer|yez) sur (?:le |la touche )?(?:9|neuf)\b"
)
# "Forget me" that is neither a clear request nor plain conversation.
_FORGET_ME = re.compile(
    r"(?<!and )\bforget me\b(?! nots?\b)|\bto be forgotten\b"
    r"|\boublie[zr]? moi\b|(?<!et )\bm oublier\b|\betre oubliee?\b"
)
_CONVERSATION = re.compile(
    r"\b(?:dont|do not|never|wont|not|cant|cannot|did|didnt|how could|why would|he|she|they"
    r"|people|everyone|nobody|crew|always|(?<!what )will(?! you)|youll|song"
    r"|ne|n|pas|jamais|ils?|elles?|equipage|toujours|allez|vas|va|vont|comment"
    r"|chanson)\b"
)


@dataclass(frozen=True, slots=True)
class _Sentence:
    clauses: list[str]
    question: bool


def _split(utterance: str) -> list[_Sentence]:
    return [
        _Sentence(
            [clause for part in _CLAUSE_BREAK.split(text) if (clause := fold(part))],
            "?" in mark,
        )
        for text, mark in _SENTENCE.findall(_HESITATION.sub(",", utterance))
    ]


def _is_asked(rule: OptOutRule, before: str, earlier: list[str], *, surprised: bool) -> bool:
    """True when the words before a phrase make it a request."""
    opening = f"{before} " if before else ""
    if _BARE.match(opening):
        if any(_NEGATION_ALONE.match(clause) for clause in earlier):
            return False
        # "She told me: forget me" quotes someone. "I said, forget me" insists.
        said = earlier[-1] if earlier else ""
        if _SPEECH.search(said) and not _OPENED.match(f"{said} "):
            return False
        return not (rule.needs_asking or surprised) or _ASKED.match(opening) is not None
    if _OPENED.match(opening) or _JOINED.match(opening):
        return True
    asked = _ASKED.match(opening)
    return asked is not None and _TURNED.search(asked["head"]) is None


def find_request(utterance: str) -> OptOutRule | None:
    """Return the rule for a clear spoken request to be forgotten, or ``None``."""
    spoken = _split(utterance)
    everything = [_Sentence([fold(utterance)], question=False)]
    for rule in RULES:
        sentences = everything if rule.whole else spoken
        for number, sentence in enumerate(sentences):
            later = [clause for other in sentences[number + 1 :] for clause in other.clauses]
            for index, clause in enumerate(sentence.clauses):
                following = sentence.clauses[index + 1 :]
                # "Forget me?" repeats the words in surprise. "Forget me, please?" asks.
                surprised = sentence.question and "please" not in following
                for match in rule.pattern.finditer(clause):
                    rest = [clause[match.end() :].strip(), *following, *later]
                    if rule.intent == "forget_me" and any(map(_REDIRECTS.search, rest)):
                        continue
                    before = clause[: match.start()].rstrip()
                    if _is_asked(
                        rule, before, sentence.clauses[:index], surprised=surprised
                    ):
                        return rule
    return None


def asks_about_deletion(utterance: str) -> bool:
    """True for words about deleting personal data that are not a clear request."""
    if find_request(utterance) is not None:
        return False
    folded = fold(utterance)
    if _ABOUT_DELETION.search(folded) is not None:
        return True
    return _FORGET_ME.search(folded) is not None and _CONVERSATION.search(folded) is None
