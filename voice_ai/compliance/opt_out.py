"""Tell a spoken "forget me" request from an ordinary sentence, in EN and FR.

``find_request`` accepts a sentence only when all of it is a request we know:
greetings, words that ask ("can you", "je veux que vous"), the request, and an
ending such as "please" or "from your system". One word that fits nowhere and
nothing is deleted. "Forget me, she said" and "forget me before the trip" are
ordinary speech.

``asks_about_deletion`` is broad on purpose. It catches the unclear rest ("how
do I delete my data?", "forget me here"). Nothing is deleted then: the Captain
says how to ask, instead of leaving the answer to the language model.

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


def fold(text: str) -> str:
    """Bring EN and FR to one plain alphabet, with single spaces."""
    folded = _APOSTROPHE.sub("", _ELISION.sub(r"\1 ", text.casefold()))
    decomposed = unicodedata.normalize("NFD", folded)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", stripped).split())


# ─── English ───

# May open a sentence without changing what follows. No entry may start with
# another one: the repeats below never step back, which keeps them fast.
_OPEN_EN = (
    r"(?:hi|hello|hey|there|captain|sir|maam|please|ok|okay|yes|yeah|yep|yup|no|well|um|uh|oh|so"
    r"|and|but|then|now|just|really|seriously|actually|also|first|finally|sorry|alright"
    r"|all right|right|kindly|simply|immediately|goodbye|bye|listen|look|great|dont worry"
    r"|good (?:morning|afternoon|evening|night)|see you|thats (?:all|it)|i changed my mind"
    r"|(?:thanks|thank you)(?: for (?:the|your|this) (?:story|film|call|help|time))?"
    r"|(?:im|i am) (?:done|finished)(?: with (?:the|this|your) (?:film|story|call|movie))?)"
)
_CLOSE_EN = (
    r"(?:please|now|right (?:now|away)|immediately|completely|entirely|totally|permanently"
    r"|forever|for good|at once|already|ok|okay|captain|sir|goodbye|bye"
    r"|thanks|thank you(?: (?:very|so) much)?|from now on"
    r"|(?:when|once|after|as soon as) (?:i|we|you) hang up|(?:when|once) (?:we are|were) done"
    r"|(?:when|once|after) (?:the|this|our) call (?:ends|is over)"
    r"|after (?:the|this|our|my) (?:call|conversation)|at the end of (?:the|this|our) call"
    r"|(?:from|in|on|off|out of) (?:your|the) (?:systems?|records?|app|database|memory|lists?"
    r"|files?|servers?)"
    r"|and (?:hang up|goodbye|end the call|thank you))"
)
_ASK_YOU_EN = (
    r"(?:(?:can|could|would) you|will you please|can i ask you to|go ahead and"
    r"|you (?:can|may|must|should|have to|need to)"
    r"|i (?:want|need|would like|wish|prefer|would prefer|ask|am asking|told|asked)(?: for)? you to"
    r"|(?:id (?:like|prefer)|im asking)(?: for)? you to|(?:id|i would) rather you|i(?: just)? said"
    r"|(?:(?:can|could|would) you )?(?:please )?make sure (?:that )?(?:you|to))"
)
_ASK_SELF_EN = r"(?:(?:i (?:want|need|would like|wish)|id like) to)"
# "Stop the story and forget me" asks for both.
_STOP_EN = (
    r"(?:(?:(?:stop|end|finish|cut)(?: (?:the|this) (?:story|film|movie|call|conversation))?"
    r"|hang up) and )"
)

_KNOWN_EN = r"(?:data|information|infos?|details|numbers?|history)"
_WORD_EN = (
    rf"(?:{_KNOWN_EN}|records?|recordings?|file|profile|account|name|conversation|chat|call"
    r"|callback(?: note| request)?)"
)
_KIND_EN = r"(?:(?:personal|private|caller|phone|telephone|mobile|contact|voice|own) )*+"
_THIS_CALL_EN = r"(?:(?:this|the|our) (?:conversation|call|chat|recordings?))"
_HELD_EN = (
    r"(?:(?:that )?(?:you|youve|you have) (?:know|have|got|hold|keep|kept|stored?|saved|recorded"
    r"|collected|remember) )"
)
_ABOUT_EN = (
    rf"(?:(?:everything|anything|whatever|what|all) {_HELD_EN}?(?:about|on|of) me"
    r"|everything i(?: have|ve)? told you about me"
    r"|(?:(?:all|any) )?(?:the )?(?:data|information|info|details|records?|traces?)"
    rf" {_HELD_EN}?(?:about|on|of) me)"
)
_MINE_EN = rf"(?:(?:(?:all|any) )?(?:of )?(?:my|our) (?:call )?{_KIND_EN}{_WORD_EN})"
_OWN_EN = rf"(?:{_MINE_EN}(?: and {_MINE_EN})?|{_THIS_CALL_EN}|{_ABOUT_EN})"
_DELETE_EN = r"(?:delete|erase|remove|wipe|clear(?! my name)|destroy|get rid of)"
_GONE_EN = r"(?:deleted|erased|removed|wiped|forgotten|gone)"
_KEEP_EN = r"(?:keep|save|store|retain|record)"

# ─── French ───

_POLITE_FR = r"s il (?:vous|te) plait|svp"
_OPEN_FR = (
    r"(?:bonjour|bonsoir|salut|bonne (?:journee|soiree|nuit)|capitaine|le capitaine|monsieur"
    r"|madame|oui|ouais|non|oh|ah|d accord|bon|bien|tres bien|alors|donc|et|mais|puis|ensuite"
    rf"|maintenant|enfin|euh|ben|bah|pardon|{_POLITE_FR}|voila|juste|aussi|immediatement"
    r"|au revoir|ecoutez?|en fait|j ai (?:fini|termine|change d avis)|c est (?:tout|bon|fini)"
    r"|je repete|merci(?! de?\b)(?: pour (?:l|votre|ton|cette) (?:histoire|appel|aide))?)"
)
_CLOSE_FR = (
    rf"(?:{_POLITE_FR}|maintenant|tout de suite|immediatement|completement|totalement"
    r"|definitivement|pour toujours|pour de bon|une bonne fois pour toutes|vraiment"
    r"|serieusement|merci(?: beaucoup)?|capitaine|le capitaine|monsieur|madame|au revoir"
    r"|a partir de maintenant|apres (?:cet|l|notre|mon) appel|apres (?:cette|la|notre) conversation"
    r"|a la fin de l appel"
    r"|(?:quand|des que|une fois que) (?:je|j ai|j aurai|on|on a|on aura|nous avons) raccroch\w+"
    r"|(?:de|dans) (?:votre|vos|ton|tes) (?:systemes?|fichiers?|listes?|application|base"
    r"(?: de donnees)?|memoire|dossiers?|serveurs?)"
    r"|du systeme|de l application|de la (?:base(?: de donnees)?|memoire|liste)"
    r"|et (?:raccroche[zr]?|au revoir|merci))"
)
_YOU_FR = r"(?:vous|tu)"
# Followed by an infinitive.
_ASK_YOU_FR = (
    r"(?:veuillez|merci de?|assurez vous de?|priere de?|(?:il )?faut|il faudrait"
    r"|(?:est ce que )?(?:vous (?:pouvez|pourriez|devez|devriez|voulez bien)"
    r"|tu (?:peux|pourrais|dois|devrais|veux bien))"
    r"|(?:pouvez|pourriez|voulez) vous(?: bien)?|(?:peux|pourrais|veux) tu(?: bien)?"
    r"|je (?:vous|te) (?:demande|prie) de?|je (?:vous|t) ai (?:deja )?(?:dit|demande) de?)"
)
_WISH_FR = (
    r"(?:je (?:veux|voudrais|souhaite|souhaiterais|desire|demande|prefere|preferer?ais)"
    r"|j (?:aimerais|exige))(?: bien)?"
)
_ASK_SELF_FR = rf"(?:{_WISH_FR}(?: faire)?)"
# Followed by a subjunctive.
_ASK_THAT_FR = rf"(?:(?:{_WISH_FR}|(?:il )?faut|il faudrait)(?: a ce)? (?:que {_YOU_FR}|qu on))"
_SAID_FR = r"(?:j ai (?:deja )?dit|je (?:vous|te) dis)"
_STOP_FR = (
    r"(?:(?:(?:arrete|coupe|termine)[zr]?(?: (?:l histoire|le film|le recit|l appel))?"
    r"|raccroche[zr]?) et )"
)

_KNOWN_FR = (
    r"(?:(?:donnees|informations?|infos?|coordonnees|historique|numeros?|traces?)"
    r"(?: personnel(?:le)?s?| de (?:telephone|portable))?)"
)
_WORD_FR = (
    rf"(?:{_KNOWN_FR}|conversation|appel|dossier|fiche|profil|compte|nom|enregistrements?)"
)
_MINE_FR = rf"(?:(?:toutes? |tous |tout )?(?:mes|mon|ma|notre) {_WORD_FR})"
_THIS_CALL_FR = r"(?:(?:la|cette|notre) conversation|(?:l |cet |notre )appel)"
_ON_ME_FR = r"(?:sur moi|de moi|me concernant|a mon sujet)"
_HELD_FR = (
    r"(?:(?:que )?(?:vous (?:savez|avez|gardez)|tu (?:sais|as|gardes))"
    r"(?: (?:enregistre|garde|stocke|conserve|note)(?:e?s)?)?)"
)
_ABOUT_FR = (
    rf"(?:tout ce qui me concerne|tout {_ON_ME_FR}|(?:tout )?ce {_HELD_FR} {_ON_ME_FR}"
    rf"|(?:toutes )?(?:les|des) (?:donnees|informations|infos)(?: {_HELD_FR})? {_ON_ME_FR})"
)
_OWN_FR = rf"(?:{_MINE_FR}(?: et {_MINE_FR})?|{_THIS_CALL_FR}|{_ABOUT_FR})"
_DELETE_FR = (
    r"(?:supprime[zr]?|supprim(?:iez|es)|efface[zr]?|effac(?:iez|es)|enleve[zr]?|enleviez"
    r"|retire[zr]?|retiriez|raye[zr]?|detrui(?:s|sez|re|siez))"
)
_GONE_FR = r"(?:supprime|efface|oublie|retire|enleve)e?s?"
_KEEP_FR = (
    r"(?:garde[zr]?|conserve[zr]?|enregistre[zr]?|stocke[zr]?|sauvegarde[zr]?|memorise[zr]?"
    r"|retenez|retiens)"
)
_KEPT_FR = (
    r"(?:gardiez|gardes?|conserviez|conserves?|enregistriez|enregistres?|stockiez"
    r"|sauvegardiez|memorisiez|reteniez)"
)
_FORGET_FR = r"oubli(?:e[zr]?|iez|es)"


# ─── The requests ───


@dataclass(frozen=True, slots=True)
class OptOutRule:
    """One request. ``pattern`` has to match the whole sentence."""

    intent: str
    language: str
    rule_id: str
    pattern: re.Pattern[str]
    # Said to the Captain, so it can be asked ("can you") or quoted.
    command: bool
    # "Forget this conversation" may only change the subject. "Please" settles it.
    needs_asking: bool = False


# Commands: said to the Captain, with or without "can you" in front.
_DO_EN: tuple[tuple[str, str], ...] = (
    ("en:erase-history", rf"{_DELETE_EN} (?:all )?(?:of )?my (?:call )?history"),
    ("en:forget-me", r"forget (?:about )?me"),
    ("en:delete-data", rf"{_DELETE_EN} {_OWN_EN}"),
    # "Forget my name, call me Sailor" is a joke, so names are left out here.
    (
        "en:forget-my-data",
        rf"forget (?:{_ABOUT_EN}|(?:all )?(?:of )?(?:my|our) {_KIND_EN}{_KNOWN_EN})",
    ),
    (
        "en:delete-me",
        rf"(?:(?:delete|erase|remove|wipe) me|take (?:me|{_MINE_EN})(?= (?:off|out of)\b))",
    ),
    (
        "en:do-not-keep",
        # Not "don't remember my number": that is the caller who forgot.
        (rf"(?:(?:do not|dont) (?:{_KEEP_EN} {_OWN_EN}|remember (?:me|anything about me)"
        r"|keep any (?:record|trace) of me)"
        rf"|stop (?:keeping|saving|storing) {_OWN_EN})"),
    ),
)
# Whole statements, which need nothing in front.
_SELF_EN: tuple[tuple[str, str], ...] = (
    (
        "en:data-deleted",
        (rf"(?:i (?:want|need|demand|would like)|id like)(?: to have| for)? {_OWN_EN}"
        rf" (?:to be )?{_GONE_EN}"),
    ),
    (
        "en:deletion-of",
        (r"(?:(?:i (?:want|request|demand|ask for|would like|am (?:requesting|asking for))|id like"
        rf"|im requesting) )?(?:the )?(?:deletion|erasure|removal) of {_OWN_EN}"),
    ),
    ("en:mind-deleting", rf"would you mind (?:(?:deleting|erasing|removing) {_OWN_EN}|forgetting me)"),
    (
        "en:do-not-keep",
        rf"i (?:do not|dont) want you to (?:{_KEEP_EN} {_OWN_EN}|remember (?:me|{_OWN_EN}))",
    ),
    (
        "en:be-forgotten",
        rf"{_ASK_SELF_EN} be (?:deleted|erased|forgotten|(?:removed|wiped)(?= from\b))",
    ),
    ("en:opt-out", rf"(?:{_ASK_SELF_EN} )?opt (?:me )?out"),
    (
        "en:right-to-be-forgotten",
        (r"(?:(?:i (?:have|want|claim|invoke|exercise|am using)|im using"
        r"|(?:i (?:want|wish|would like)|id like) to (?:use|exercise|claim)) )?"
        r"(?:a |the |my )?right to be forgotten"),
    ),
    (
        "en:stop-calling",
        (r"(?:stop (?:calling|contacting) me|(?:do not|dont|never) (?:call|contact) me)"
        r"(?: again| ever again| any ?more)?(?! (?:captain|sir)\b)"),
    ),
)
_DO_FR: tuple[tuple[str, str], ...] = (
    ("fr:erase-history", rf"{_DELETE_FR} (?:tout )?mon historique"),
    ("fr:forget-me", r"oublie[zr]? moi"),
    ("fr:delete-data", rf"{_DELETE_FR} {_OWN_FR}"),
    (
        "fr:forget-my-data",
        rf"{_FORGET_FR} (?:(?:toutes? )?(?:mes|mon|ma) {_KNOWN_FR}|{_ABOUT_FR})",
    ),
    # "Enlevez-moi !" alone means "carry me off".
    (
        "fr:delete-me",
        r"(?:(?:supprime|efface|raye)[zr]? moi|(?:enleve|retire)[zr]? moi(?= (?:de|du)\b))",
    ),
    (
        "fr:do-not-keep",
        (rf"(?:ne |n )?{_KEEP_FR} (?:(?:pas|plus) {_OWN_FR}|rien {_ON_ME_FR}"
        rf"|aucune? (?:donnee|information|info|trace) {_ON_ME_FR})"),
    ),
)
_SELF_FR: tuple[tuple[str, str], ...] = (
    ("fr:to-forget-me", rf"(?P<ask>{_ASK_YOU_FR}) m oublier"),
    ("fr:to-forget-me", rf"{_ASK_THAT_FR} m oubli(?:ez|iez|es|e)"),
    ("fr:to-forget-me", rf"{_YOU_FR} m oubli(?:ez|es) (?:{_POLITE_FR})"),
    ("fr:delete-data", rf"{_ASK_THAT_FR} (?:{_DELETE_FR}|{_FORGET_FR}) {_OWN_FR}"),
    ("fr:delete-data", rf"{_ASK_SELF_FR} {_DELETE_FR} {_OWN_FR}"),
    (
        "fr:do-not-keep",
        rf"je (?:ne )?veux (?:pas|plus) que {_YOU_FR} {_KEPT_FR} {_OWN_FR}",
    ),
    ("fr:data-deleted", rf"{_WISH_FR} que {_OWN_FR} soi(?:t|ent) {_GONE_FR}"),
    ("fr:deletion-of", rf"(?:{_WISH_FR} )?(?:la |l )?(?:suppression|effacement) de {_OWN_FR}"),
    (
        "fr:be-forgotten",
        rf"{_WISH_FR}(?: a)? etre (?:(?:supprime|efface|oublie)e?|(?:retire|enleve)e?(?= (?:de|du)\b))",
    ),
    (
        "fr:droit-oubli",
        (rf"(?:(?:j ai|j exerce|j invoque|{_WISH_FR}(?: exercer| utiliser| faire valoir)?) )?"
        r"(?:le |un |mon )?droit a l oubli"),
    ),
    (
        "fr:stop-calling",
        (r"(?:(?:ne )?m appel(?:le|e[zr]) plus|(?:ne )?me (?:contacte|telephone)[zr]? plus"
        r"|arrete[zr]? de m appeler)(?: jamais)?(?! (?:le )?(?:capitaine|monsieur|madame)\b)"),
    ),
)
_INTENTS = {
    "erase-history": "erase_history",
    "forget-me": "forget_me",
    "to-forget-me": "forget_me",
    "forget-this-call": "forget_me",
    "be-forgotten": "opt_out",
    "opt-out": "opt_out",
    "right-to-be-forgotten": "opt_out",
    "droit-oubli": "opt_out",
    "stop-calling": "opt_out",
}
# "I want to delete my data" asks. "I want to forget my number" does not.
_NOT_ABOUT_ONESELF = ("en:forget-me", "en:forget-my-data", "en:do-not-keep")


def _build_rules() -> tuple[OptOutRule, ...]:
    rules: list[OptOutRule] = []

    def add(rule_id: str, core: str, *, command: bool, needs_asking: bool = False) -> None:
        language, name = rule_id.split(":")
        english = language == "en"
        opened, closed = (_OPEN_EN, _CLOSE_EN) if english else (_OPEN_FR, _CLOSE_FR)
        joins, others = ("and|then", _DO_EN) if english else ("et|puis", _DO_FR)
        if command:
            asking = [_ASK_YOU_EN] if english else [_ASK_YOU_FR, _SAID_FR]
            if english and rule_id not in _NOT_ABOUT_ONESELF:
                asking.append(_ASK_SELF_EN)
            stop = _STOP_EN if english else _STOP_FR
            core = (
                rf"(?:(?P<ask>{'|'.join(asking)}) (?:{opened} )*+)?{stop}?(?:{opened} )*+(?:{core})"
            )
        another = "|".join(pattern for _, pattern in others)
        pattern = (
            rf"(?:{opened} )*+(?:{core})(?: {closed}\b)*+"
            rf"(?: (?:{joins}) (?:{another})(?: {closed}\b)*+)?"
        )
        intent = _INTENTS.get(name, "delete_data")
        rules.append(
            OptOutRule(intent, language, rule_id, re.compile(pattern), command, needs_asking)
        )

    for rule_id, core in (*_DO_EN, *_DO_FR):
        add(rule_id, core, command=True)
    for rule_id, core in (*_SELF_EN, *_SELF_FR):
        add(rule_id, core, command=False)
    add("en:forget-this-call", rf"forget {_THIS_CALL_EN}", command=True, needs_asking=True)
    add("fr:forget-this-call", rf"{_FORGET_FR} {_THIS_CALL_FR}", command=True, needs_asking=True)
    return tuple(rules)


RULES = _build_rules()

_POLITE = re.compile(rf"\b(?:please|{_POLITE_FR}|veuillez)\b")
# Sentences that add nothing: "Forget me. Now! Thank you, Captain."
_SMALL_TALK = re.compile(
    rf"(?:(?:{_OPEN_EN}|{_CLOSE_EN}|stop|hang up|forget me)(?: |$))+"
    rf"|(?:(?:{_OPEN_FR}|{_CLOSE_FR}|arretez?|stop|raccrochez|oublie[zr]? moi)(?: |$))+"
)
# What somebody else said: "She told me one thing. Forget me." Also "Never. Forget me."
_SPEECH = r"(?:says?|said|told|whispered|shouted|wrote|sang|dit|disait|murmure|crie|ecrit|chante)"
_TURNS_NEXT = re.compile(
    rf"(?!.*\b(?:i|j ai|je (?:vous|t|te) ai) (?:just |already |deja )?{_SPEECH}\b).*\b{_SPEECH}\b.*"
    r"|(?:.* )?(?:dont|do not|never|jamais|surtout pas)"
)
# "Please forget me, I am Jane Doe, call 555 0199.", but not "I am only joking".
_WHO_ASKS = re.compile(
    r" (?:(?:my name is|je m appelle|mon nom est)(?: \w+){1,3}?"
    r"|(?:i am|je suis)(?! (?:not|only|just|so|very|too|really|a|the|pas|trop|tres|un|une|le|la)\b)"
    r"(?: (?!\w+ing\b)\w+){2,3}?)(?: (?:call|appelez)[ \d]+)?$"
)
# "Don't forget me, but delete my data": only the last part counts.
_NOT_THAT_BUT = re.compile(
    rf"(?:(?:{_OPEN_EN}|{_OPEN_FR}) )*+(?:dont|do not|never|ne|n) .*? (?:but|mais) (?P<rest>.*)"
)
# "Can you" asks. "You have to delete my data?" and "would you forget me?" wonder.
_CAN_YOU = re.compile(
    r"(?:can|could) (?:you|i ask you to)\b.*|(?:please )?make sure\b.*"
    r"|(?:pouvez|pourriez|voulez) vous\b.*|(?:peux|pourrais|veux) tu\b.*"
    r"|est ce que (?:vous (?:pouvez|pourriez|voulez)|tu (?:peux|pourrais|veux))\b.*"
)
_OFFERS = re.compile(
    r"would you|vous (?:pouvez|pourriez|voulez bien)|tu (?:peux|pourrais|veux bien)"
    rf"|{_ASK_SELF_EN}"
)
_WONDERS = re.compile(r"\b(?:really|already|forever|for good|vraiment|pour toujours|pour de bon)\b")
# "Ah, oublié mon numéro" tells what happened. Folding would hide the accent.
_HAPPENED = re.compile(
    r"\b(?:oubli|supprim|effac|enlev|retir|ray)\u00e9e?s? (?:toute?s? )?(?:mes|mon|ma|notre|cette|cet)\b"
)


@dataclass(frozen=True, slots=True)
class _Said:
    """What came around one sentence."""

    question: bool
    after_question: bool
    others: tuple[str, ...]


def _matches(rule: OptOutRule, text: str, said: _Said) -> bool:
    found = rule.pattern.fullmatch(text)
    if found is None:
        return False
    if _POLITE.search(text) is not None:
        return True
    ask = found.groupdict().get("ask")
    about_me = rule.intent == "forget_me"
    if ask is not None:
        asks = _CAN_YOU.fullmatch(ask) is not None
        if (said.question or asks) and _WONDERS.search(text) is not None:
            return False
        if about_me and ask == "would you":
            return False
        return not said.question or asks or (not about_me and _OFFERS.fullmatch(ask) is not None)
    if not rule.command:
        return True
    # A bare "forget me". With "?" it repeats the words in surprise, and right after
    # a question it may be the answer. Next to anything but small talk it may be a
    # quote, a song title, or a change of subject.
    if said.question or said.after_question or rule.needs_asking:
        return False
    return not about_me or all(map(_SMALL_TALK.fullmatch, said.others))


def find_request(utterance: str) -> OptOutRule | None:
    """Return the rule for a clear spoken request to be forgotten, or ``None``."""
    spoken = [
        (folded, "?" in mark)
        for text, mark in _SENTENCE.findall(_HESITATION.sub(" ", utterance))
        if (folded := fold(text))
    ]
    happened = _HAPPENED.search(unicodedata.normalize("NFC", utterance.casefold())) is not None
    for index, (text, question) in enumerate(spoken):
        before, after_question = spoken[index - 1] if index else ("", False)
        if _TURNS_NEXT.fullmatch(before):
            continue
        others = tuple(other for at, (other, _) in enumerate(spoken) if at != index)
        said = _Said(question, after_question, others)
        unnamed = _WHO_ASKS.sub("", text) if _POLITE.search(text) else text
        negated = _NOT_THAT_BUT.fullmatch(text)
        for rule in RULES:
            if happened and rule.command and rule.language == "fr":
                continue
            if _matches(rule, unnamed, said) or (
                negated is not None
                and rule.intent in ("delete_data", "erase_history")
                and _matches(rule, negated["rest"], said)
            ):
                return rule
    return None


# ─── Unclear sentences, answered with how to ask ───

_ANY_DELETE_EN = r"(?:delet|eras|remov|wip|get rid of|clear(?! my name))\w*"
_ANY_KEEP_EN = r"(?:keep|kept|sav|stor|retain|record)\w*"
_HELD_WORD_EN = rf"(?:(?:my|our|all) {_KIND_EN}{_WORD_EN}|{_THIS_CALL_EN}|{_ABOUT_EN})"
_ANY_DELETE_FR = r"(?:supprim|effac|enlev|retir|detrui|raye)\w*"
_ANY_KEEP_FR = r"(?:gard|conserv|enregistr|stock|sauvegard|memoris|reten|retien)\w*"
_HELD_WORD_FR = rf"(?:(?:mes|mon|ma|notre) {_WORD_FR}|{_THIS_CALL_FR}|{_ON_ME_FR}|ma voix)"
_UPTO3 = r"(?:\w+ ){0,3}?"
_ABOUT_DELETION = re.compile(
    rf"\b(?:{_ANY_DELETE_EN}|{_ANY_KEEP_EN}|deletion of) {_UPTO3}{_HELD_WORD_EN}\b"
    rf"|\b{_HELD_WORD_EN} {_UPTO3}(?:deleted|erased|removed|wiped|stored|saved|kept|gone)\b"
    rf"|\b{_ANY_DELETE_EN} (?:it all|all of it|everything)\b"
    rf"|\beverything (?:\w+ ){{0,6}}?{_GONE_EN}\b"
    r"|\b(?:delete|erase|remove|wipe) me(?: (?:from|out of) your\b|$)"
    r"|\bbe (?:deleted|erased|forgotten|remembered|recorded)\b"
    r"|\b(?:dont|do not) (?:record (?:me$|this|my)|remember (?:this|my))|\bstop recording\b"
    r"|\bnothing about me\b|\bif you forgot me\b|\bcancel (?:my|the) call ?back\b"
    r"|\b(?:in|from|out of) your (?:systems?|records?|database|lists?|files?)\b"
    r"|\b(?:delete|erase) (?:all )?(?:the )?data$"
    r"|\b(?:forget|delete|erase) (?:everything|what)(?: (?:i|we)(?: have|ve)? \w+(?: you| about)?)?$"
    r"|\b(?:dont|do not) (?:keep|save|store|record) any(?:thing)?\b"
    rf"|\b{_ANY_DELETE_EN} (?:my|our) (?:messages?|address|e ?mail|words|voice|stuff)\b"
    r"|\b(?:dont|do not) (?:want you to )?(?:use|using|know|knowing|have|having) my"
    r" (?:phone )?number\b"
    r"|\bi (?:dont|do not) want you knowing my number\b"
    r"|\bforget us$|\bpretend i never called\b"
    r"|\bforget who i am\b"
    r"|\bforget (?:that )?(?:i|ive|i have) (?:ever )?(?:called|phoned)\b"
    r"|\bforget (?:this|our) (?:call|conversation)(?: ever| \w*happened|$)"
    r"|\b(?:lose|throw away) my (?:phone )?number\b|\bunsubscribe\b|\bdata deletion\b"
    r"|\b(?:withdraw|revoke) my consent\b|\bopt(?:ing)? (?:me )?out\b"
    r"|\b(?:dont|do not) call me back\b"
    r"|\b(?:press|dial)(?:ing)? (?:the )?(?:9|nine)\b"
    rf"|\b(?:{_ANY_DELETE_FR}|{_ANY_KEEP_FR}|suppression de|effacement de) {_UPTO3}{_HELD_WORD_FR}\b"
    rf"|\b{_HELD_WORD_FR} {_UPTO3}(?:{_ANY_DELETE_FR}|{_ANY_KEEP_FR})"
    r"|\btout (?:effacer|supprimer|soit (?:efface|supprime))"
    r"|\b(?:efface|effaciez|supprime|supprimiez|oublie)[zr]? tout(?: ce que j\w*\b.*)?$"
    r"|\b(?:supprime|efface|enleve|retire|raye)[zr]? moi(?: de (?:votre|vos|ton|tes)\b|$)"
    rf"|\b{_ANY_KEEP_FR} rien\b|\bm enregistr\w+|\betre (?:efface|oublie|enregistre|supprime)e?\b"
    r"|\boublie[zr]? (?:tout ce que j\w*|qui je suis|que j\w*|cet appel$|(?:notre|cette) conversation$)"
    r"|\b(?:oublie|efface|supprime)[zr]? (?:tout )?ce que (?:j ai|je (?:vous|t) ai) \w+$"
    rf"|\b{_ANY_DELETE_FR} nos\b"
    rf"|\b{_ANY_DELETE_FR} (?:mes|mon) (?:messages?|adresses?|mots|paroles)\b"
    r"|\b(?:gdpr|rgpd)\b"
    r"|\b(?:ayez|aies|utilise[zr]?|utilisiez) (?:pas )?mon numero\b"
    r"|\bm (?:efface[zr]?|effaciez|supprime[zr]?|supprimiez)\b|\bnotez rien\b"
    r"|\bsouven\w+ pas de moi\b|\boublie[zr]? nous$|\bannule[zr]? (?:le|mon) rappel\b"
    r"|\b(?:de|dans) (?:votre|vos|ton|tes) (?:systemes?|base|listes?|fichiers?|memoire)\b"
    r"|\b(?:efface|supprime)[zr]? (?:toutes )?les donnees$|\bcomment (?:faire|je fais|vous demander) .*m oubli\w+"
    r"|\bmon consentement\b|\bdroit a l oubli\b|\bdes(?:inscri|abonne)\w*"
    r"|\bne me rappele[zr]? (?:pas|plus)\b"
    r"|\btape[zr]? (?:9|neuf)\b|\btouche (?:9|neuf)\b"
    r"|\bappu(?:ie|yer|yez) sur (?:le |la touche )?(?:9|neuf)\b"
)
# "Forget me" that is neither a clear request nor plain conversation.
_FORGET_ME = re.compile(
    r"(?<!and )\bforget me\b(?! nots?\b)|\b(?:favou?r|please) and forget me\b"
    rf"|\bforget my {_KIND_EN}{_KNOWN_EN}\b"
    r"|\boublie[zr]? moi\b|(?<!et )\bm oubli(?:er|ez|iez|es)\b"
    rf"|(?<!et )(?<!ai )\b{_FORGET_FR} (?:mes|mon) {_KNOWN_FR}\b"
)
_CONVERSATION = re.compile(
    r"\b(?:dont|do not|never(?! mind)|wont|not|cant|cannot|did|didnt|how could|why would|he|she"
    r"|they|people|everyone|nobody|crew|always|(?<!what )will(?! you)|youll|song"
    r"|ne|n|pas|jamais|ils?|elles?|equipage|toujours|allez|vas|va|vont|comment"
    r"|chanson)\b(?! possible\b)"
)


def asks_about_deletion(utterance: str) -> bool:
    """True for words about deleting personal data that are not a clear request."""
    if find_request(utterance) is not None:
        return False
    folded = fold(utterance)
    if _ABOUT_DELETION.search(folded) is not None:
        return True
    folded = _POLITE.sub("", folded)  # "s'il vous plaît" contains "il"
    return _FORGET_ME.search(folded) is not None and _CONVERSATION.search(folded) is None
