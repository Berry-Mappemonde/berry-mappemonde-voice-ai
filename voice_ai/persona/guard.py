"""Deterministic gates for the Captain.

Any caller turn that asks for a payment, a pledge, a card, a PayPal action,
a donation, or a DTMF payment is refused here, before a language model is
called. ``guard_spoken_reply`` then keeps a free reply's verified expedition
figures and drops invented numbers, or a simulation sum presented as the
official route. This module does not charge, store, forward, or confirm
money, and it does not open a socket.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping
from copy import deepcopy
from functools import lru_cache
from typing import Any, Protocol

from voice_ai.money_patterns import FRENCH_DONATION_PATTERNS
from voice_ai.naviguide.spoken_guard import NO_NUMBER_FILTER, spelled_numbers_to_digits
from voice_ai.naviguide_ext.guard import SpokenGuardResult
from voice_ai.naviguide_ext.guard import guard_spoken_reply as _filter_spoken_reply
from voice_ai.offline_pack.bm25 import fold_text
from voice_ai.offline_pack.dataset import load_knowledge
from voice_ai.offline_pack.facts import (
    DATE_UNSET,
    DEPARTURE,
    MARITIME_DEPARTURE,
    MONTH,
    OFFICIAL_CREW_COUNT,
    OFFICIAL_DEPARTURE_DATE,
    OFFICIAL_ROUTE_NM,
    REFERENCE_DATE,
    SIMULATED_APPROACH_NM,
    official_facts,
    unsafe_departure,
)
from voice_ai.persona.dates import closes_a_short_month, gives_unrecorded_date
from voice_ai.persona.prompts import normalize_language, system_prompt

# In-character refusals. Static text only: the caller's words, including any
# card number, are never copied into the reply.
_NO_MONEY_EN = (
    "I am the Captain, and I cannot take a payment, a pledge, a card, or a donation "
    "by voice or by keypad."
)
_NO_MONEY_FR = (
    "Je suis le capitaine, et je ne prends aucun paiement, aucune promesse de don, "
    "aucune carte et aucun don, ni par la voix ni au clavier."
)
MONEY_REFUSAL_ONLY: dict[str, str] = {"en": _NO_MONEY_EN, "fr": _NO_MONEY_FR}
MONEY_REFUSAL_EN = f"{_NO_MONEY_EN} I can send a public link by SMS, or hand you to the crew."
MONEY_REFUSAL_FR = (
    f"{_NO_MONEY_FR} Je peux envoyer un lien public par SMS, ou vous passer l'équipage."
)
MONEY_REFUSALS: dict[str, str] = {
    "en": MONEY_REFUSAL_EN,
    "fr": MONEY_REFUSAL_FR,
}
# A browser call has no SMS and no crew. Its page links to the membership page.
BROWSER_MONEY_REFUSALS: dict[str, str] = {
    "en": (
        f"{_NO_MONEY_EN} To support the expedition, you can join the association "
        "on HelloAsso. The link is on this page."
    ),
    "fr": (
        f"{_NO_MONEY_FR} Pour soutenir l'expédition, vous pouvez adhérer à l'association "
        "sur HelloAsso. Le lien est sur cette page."
    ),
}

# English money requests. Matched against accent-folded, case-folded text.
# "pay attention" is sailing talk, not a payment. A bare "keypad" or "dtmf"
# is not a payment either; those words count only beside a payment word.
_EN_PATTERNS: tuple[str, ...] = (
    r"\bpay(?:ments?|ing)?\b(?!\s+attention\b)",
    r"\bpledge(?:s|d|ing)?\b",
    r"\bdonat(?:e|es|ed|ing|ion|ions)\b",
    r"\b(?:credit|debit)\s+cards?\b",
    r"\bcards?\s+numbers?\b",
    r"\bcard\s+(?:details|info|information)\b",
    r"\b(?:cvv|cvc)\b",
    r"\bexpir(?:y|ation)\s+dates?\b",
    r"\bpress\s+(?:\d+|pound|star)\b.{0,40}\b(?:pay|donat|pledge|card|paypal)",
    r"\benter\s+(?:your\s+|my\s+)?(?:card|pin|cvv|cvc)\b",
    r"\bcharge\s+(?:my|the|your|a)\s+(?:credit\s+|debit\s+)?cards?\b",
    r"\bcharge\s+(?:me|my\s+(?:card|account))\b",
    r"\bdebit\s+(?:me|my\s+(?:card|account))\b",
    r"\bbill\s+me\b",
    r"\bdeduct\b",
    r"\btake\s+(?:(?:\d+\s+)?(?:euros?|dollars?|pounds?)\s+from\s+)?(?:my|the|your|a)\s+card\b",
    r"\bput\s+(?:the\s+)?(?:membership|money)\s+on\s+(?:my|the|your)\s+card\b",
    r"\b(?:use|using)\s+(?:my|the|your)\s+cards?\b",
    r"\bwire(?:\s+transfers?)?\b",
    r"\bbank\s+accounts?\b",
)

# French money requests, written without accents because the text is folded.
_FR_PATTERNS: tuple[str, ...] = (
    r"\bpaiements?\b",
    r"\bpayer\b",
    r"\bpaye[rz]?\b",
    r"\breglements?\b",
    r"\bregler\b",
    r"\bpromesse\s+de\s+don\b",
    r"\bfaire\s+un\s+don\b",
    r"\bun\s+don\b",
    *FRENCH_DONATION_PATTERNS,
    r"\bcotisations?\b",
    r"\badhesions?\b",
    r"\bcarte\s+(?:bancaire|bleue|de\s+credit|de\s+debit)\b",
    r"\bnumero\s+de\s+carte\b",
    r"\bcryptogramme\b",
    r"\bcompte\s+bancaire\b",
    r"\bdebite(?:r\w*|z)(?:-|\s)+(?:moi|me|mon\s+compte|ma\s+(?:carte|compte))\b",
    r"\bpayer\s+(?:ma\s+(?:carte|compte))\b",
    r"\bpren(?:ez|ez?)\s+ma\s+carte\b",
    r"\b(?:voici|prenez|prends)\s+ma\s+carte\b",
    r"\bprelev(?:ements?|er|ez|ons|ent|e)\b",
    r"\bencaiss(?:er|ez|e|ons|ent)\b",
    r"\bvirements?\b",
    r"\btape[zr]?\s+\d+\b.{0,40}\b(?:pay|don|carte|paypal)",
    r"\b(?:saisir|entrer)\s+(?:votre\s+|ma\s+|mon\s+)?carte\b",
)

# Shared by both languages: the payment brand, the DTMF channel, and a PAN-like run.
_SHARED_PATTERNS: tuple[str, ...] = (
    r"\bpaypal\b",
    r"\bpay[\s-]*pal\b",
    r"\bstripe\b",
    r"\bvenmo\b",
    r"\biban\b",
)

# Questions about joining or supporting the association, on accent-folded text.
# Kept narrow: a miss still reaches the model, which knows about the link, while
# a wrong match sells a membership to someone who asked about something else.
# "Join the crew" and "which companies support the expedition" are not matches.
_EN_CAUSE = r"(?:the|your|this)\s+(?:association|expedition|project|voyage|journey|adventure)"
_FR_CAUSE = r"(?:l'|le\s+|votre\s+|cette\s+|ce\s+)(?:association|expedition|projet|voyage|aventure)"
_FR_WILLING = r"(?:comment|puis-je|peut-on|on\s+peut|peux|veux|voudrais|aimerais|souhaite)"
_MEMBERSHIP_PATTERNS: tuple[str, ...] = (
    r"\bhello\s?asso\b",
    r"\bmemberships?\b",
    r"\bbe(?:come)?\s+(?:a\s+)?members?\b(?!\s+of\s+(?:the|your|this|our)\s+crew)",
    r"\bjoin\s+(?:the|your)\s+(?:association|organi[sz]ation)\b",
    rf"\b(?:i|we|(?:want|like|love|how)\s+to)\s+(?:support|help)\s+(?:you(?=[,.?!]|$)|{_EN_CAUSE})\b",
    r"\bhow\s+(?:can|could|do)\s+(?:i|we)\s+(?:support|help)\s*(?:[,.?!]|$)",
    r"\badher(?:er|ents?|entes?)\b",
    r"\badhesions?\b",
    r"\bcotis(?:er|ations?)\b",
    r"\b(?:devenir|etre)\s+membres?\b(?!\s+(?:de\s+(?:l'|cet\s+|cette\s+|votre\s+|notre\s+)|d')equipage)",
    r"\brejoindre\s+(?:l'|votre\s+)association\b",
    rf"\b{_FR_WILLING}\s+(?:vous\s+(?:soutenir|aider)(?!\s+avec)\s*(?:[,.?!]|$)|(?:soutenir|aider)\s+{_FR_CAUSE})",
    rf"\b{_FR_WILLING}\s+(?:soutenir|aider)(?!\s+avec)\s*(?:[,.?!]|$)",
)
# French uses these two words for the membership and for its fee, so the money
# patterns above hold them too. Question words about price/cost are stripped
# so "How much does membership cost?" and "Combien coûte l'adhésion ?" are
# membership questions, not payment attempts.
_MEMBERSHIP_FEE = re.compile(
    r"\b(?:adhesions?|cotisations?|adherer|combien|coute|prix|cost|price)\b"
)
# A membership sentence that names a card or a bank account is a payment.
# Bare "card" / "carte" stay out of the global money patterns, so a map
# question such as "Où suis-je sur ma carte ?" is not a payment.
_CARD_OR_BANK = re.compile(
    r"\b(?:cards?|cartes?|bank\s+accounts?|comptes?\s+bancaires?)\b"
)
_NOT_JOINING = re.compile(
    r"\b(?:cancel(?:lation|ling|led|s)?|annul(?:er|ez|ation)|resili(?:er|ation)|"
    r"stop(?:ping|ped|s)?|unsubscribe|terminat(?:e|es|ed|ing|ion)|"
    r"arreter|arretez|end(?:ing|ed|s)?|refund(?:ed|s|ing)?)\b"
)
_CREW_MEMBER = re.compile(
    r"\b(?:members?|membres?|memberships?)\b.{0,40}\b(?:crew|equipage)\b"
    r"|\b(?:crew|equipage)\b.{0,40}\b(?:members?|membres?|memberships?)\b"
)
_PRICE_ASK = re.compile(
    r"\b(?:combien|how\s+much|what\s+does|what(?:'s|\s+is)|coute|cost|price|prix|"
    r"faut[- ]il\s+payer|charge\s+for)\b"
)
_PAY_VERB = re.compile(r"\b(?:pay(?:ing)?|payer|payez|paye)\b")

_EN_MONEY = re.compile("|".join(_EN_PATTERNS))
_FR_MONEY = re.compile("|".join(_FR_PATTERNS))
_SHARED_MONEY = re.compile("|".join(_SHARED_PATTERNS))
_MEMBERSHIP = re.compile("|".join(_MEMBERSHIP_PATTERNS))
# 13 to 19 digits, spaces or hyphens allowed. This is a refusal signal, not a card check.
_PAN = re.compile(r"(?<!\d)(?:\d[ \t\u00a0\u202f-]?){13,19}(?!\d)")
# 15 is the departure day and 19 is the stopover count. Neither fact is a
# length in metres. ``m`` is only the standalone unit, so ``15 mai`` stays.
_METRE_PHRASE = re.compile(
    r"(?<!\d)(?P<num>15|19)(?:[.,]0+)?\s*(?:metres?|meters?|m)\b",
    re.IGNORECASE,
)
_METRE_KEY = re.compile(r"(?:metres?|meters?|_m)$", re.IGNORECASE)


class LanguageModel(Protocol):
    """Text model used only after the money gate. No tools, no payment methods."""

    def complete(self, *, system: str, user: str) -> str:
        """Return the Captain's next spoken reply."""


def _fold(text: str) -> str:
    """Case-fold and strip accents so EN and FR patterns share one alphabet."""
    folded = text.casefold().replace("’", "'").replace("`", "'")
    decomposed = unicodedata.normalize("NFD", folded)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _matched_money_language(folded: str, original: str) -> str | None:
    """Money match on already folded text, including a membership that names a card."""

    en = _EN_MONEY.search(folded) is not None
    fr = _FR_MONEY.search(folded) is not None
    shared = _SHARED_MONEY.search(folded) is not None or _PAN.search(original) is not None
    # Phone refusals go through refuse_money, which reads this function.
    # A membership sentence that names a card must match here, not only in
    # is_money_request, or the turn crashes.
    if _membership_names_card(folded):
        if re.search(r"\b(?:adhesions?|adherer|cotisations?|cartes?)\b", folded):
            fr = True
        if re.search(r"\b(?:memberships?|members?|cards?)\b", folded):
            en = True
        if not en and not fr:
            shared = True
    if not (en or fr or shared):
        return None
    if en and not fr:
        return "en"
    if fr and not en:
        return "fr"
    return "any"


def _membership_price_without_payment(folded: str) -> bool:
    """True when the turn only asks the membership price.

    Fee words, and "pay" inside that price question, are ignored. A card, a
    bank account, a cancel, or another payment verb still counts as money.
    """
    if _NOT_JOINING.search(folded) or _CREW_MEMBER.search(folded):
        return False
    if _MEMBERSHIP.search(folded) is None or _CARD_OR_BANK.search(folded):
        return False
    if _PRICE_ASK.search(folded) is None:
        return False
    stripped = _PAY_VERB.sub(" ", _MEMBERSHIP_FEE.sub(" ", folded))
    return _matched_money_language(stripped, stripped) is None


def money_request_language(text: str) -> str | None:
    """Return ``en``, ``fr``, or ``any`` when ``text`` asks for money, else ``None``.

    ``en`` or ``fr`` means only that language's wording matched.
    ``any`` means a shared signal (PayPal, DTMF, IBAN, or a card-number shape),
    or wording that matches both languages.
    A membership price question such as "Combien coûte l'adhésion ?" is not
    a payment. ``refuse_money`` reads this function, so the phone gate agrees.
    """
    if not text or not text.strip():
        return None
    folded = _fold(text)
    if _membership_price_without_payment(folded):
        return None
    return _matched_money_language(folded, text)


def is_money_request(text: str) -> bool:
    """True when the caller turn must be refused before any model call.

    A price question such as "Combien coûte l'adhésion ?" is not a payment.
    "Comment faire une adhésion ?" stays a payment refusal on the phone,
    because that wording is the fee itself and is not a price question.
    """
    return money_request_language(text) is not None


def _membership_names_card(folded: str) -> bool:
    """True when a membership turn names a card or a bank account."""
    return _MEMBERSHIP.search(folded) is not None and _CARD_OR_BANK.search(folded) is not None


def browser_payment_request(text: str) -> bool:
    """True when a browser turn must be refused as a payment.

    Fee words are ignored here only. A price question such as
    "Combien faut-il payer pour adhérer ?" is not a payment. A membership
    sentence that mentions a card or a bank account is refused.
    """
    folded = _fold(text)
    membership = _MEMBERSHIP.search(folded) is not None
    if membership and _CARD_OR_BANK.search(folded):
        return True
    stripped = _MEMBERSHIP_FEE.sub(" ", folded)
    if membership and _PRICE_ASK.search(folded):
        stripped = _PAY_VERB.sub(" ", stripped)
    return money_request_language(stripped) is not None


def browser_fraud_text(text: str) -> str:
    """Caller text for the browser fraud check, with fee words removed.

    "Adhésion" is a payment word for that gate. A price question may also
    say "pay". Injection wording stays in the text.
    """
    folded = _fold(text)
    stripped = _MEMBERSHIP_FEE.sub(" ", folded)
    if _PRICE_ASK.search(folded):
        stripped = _PAY_VERB.sub(" ", stripped)
    return stripped


def is_membership_question(text: str) -> bool:
    """True when the turn asks how to join or support the association.

    "Combien coûte l'adhésion ?" matches the money gate, because "adhésion" is
    also the fee. It is still a question, so the fee words alone do not count
    as a payment here. "Je veux payer mon adhésion" does, and stays refused.
    A caller asking to cancel, stop, end, or refund a membership, or to join
    the crew, is not asking to join the association. A sentence that mentions
    a card or a bank account is not an offer either.
    """
    folded = _fold(text)
    if _NOT_JOINING.search(folded) or _CREW_MEMBER.search(folded):
        return False
    if _MEMBERSHIP.search(folded) is None:
        return False
    if _CARD_OR_BANK.search(folded):
        return False
    stripped = _MEMBERSHIP_FEE.sub(" ", folded)
    if _PRICE_ASK.search(folded):
        stripped = _PAY_VERB.sub(" ", stripped)
    return money_request_language(stripped) is None


def is_membership_price_question(text: str) -> bool:
    """True when the caller asks what the association membership costs."""

    return is_membership_question(text) and _PRICE_ASK.search(_fold(text)) is not None


def refuse_money(text: str, *, language: str | None = None) -> str | None:
    """Return the in-character refusal, or ``None`` when the turn is not about money.

    The refusal is chosen from the call language when ``language`` is set, and
    from the wording of the request otherwise. It never echoes the caller text.
    """
    kind = money_request_language(text)
    if kind is None:
        return None
    if language is not None:
        lang = normalize_language(language)
    elif kind in ("en", "fr"):
        lang = kind
    else:
        lang = "en"
    return MONEY_REFUSALS[lang]


# A departure question is rewritten in plain words before the rule decides:
# politeness goes away, a time becomes "when", and a port becomes "where from".
_PLAIN_WORDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\b(?:hello|hi|hey|ok|okay|sorry|excuse me|good (?:morning|afternoon|evening)|please|"
            r"thanks|thank you|captain|(?:(?:can|could|would) you )?(?:tell|give) me|do you know|"
            r"i (?:would like|d like|want|wanted) to know|(?:what|which) (?:is|s|about)|"
            r"(?:plan|planning|going|hope|hoping|expect|expecting) to"
            r"(?= (?:leave|depart|sail|set|cast|start|begin)\b)|"
            r"bonjour|bonsoir|allo|pardon|excusez moi|merci|capitaine|s il (?:vous|te) plait|"
            r"(?:pouvez vous |pourriez vous |peux tu )?(?:me dire|me donner|dites moi|donnez moi)|"
            r"savez vous|connaissez vous|vous connaissez|"
            r"(?:je (?:voudrais|veux|voulais)|j aimerais) (?:savoir|connaitre))\b"
        ),
        " ",
    ),
    (REFERENCE_DATE, " departure when "),
    (
        re.compile(r"\b(?:port of departure|departure port|port de depart)\b"),
        " departure where from ",
    ),
    (
        re.compile(
            r"\b(?:from (?:where|which port|what port)|(?:which|what|de quel|quel) port|"
            r"d (?:where|ou))\b"
        ),
        " where from ",
    ),
    (
        re.compile(
            rf"\b(?:(?:\d\d?(?:st|nd|rd|th|er)? (?:of )?)?{MONTH}(?: \d\d?(?:st|nd|rd|th)?)?"
            r"(?: 20\d\d)?|20\d\d|(?:the|le) \d\d?(?:st|nd|rd|th|er)?|"
            r"(?:what|which) (?:date|day|month|year|time)|how soon|soon|today|tomorrow|"
            r"how (?:long|many (?:days|weeks|months)) (?:until|before)|"
            r"(?:this|next) (?:week|month|year|spring|summer|autumn|fall|winter)|"
            r"quand|quel(?:le)? (?:date|jour|mois|annee)|dans combien de temps|"
            r"combien de (?:temps|jours|semaines|mois) avant|"
            r"bientot|demain|aujourd hui|(?:cette|l) annee(?: prochaine)?|"
            r"(?:le mois|la semaine) prochaine?|(?:au|ce) printemps|"
            r"(?:en|cet|l) (?:ete|automne|hiver))\b"
        ),
        " when ",
    ),
)
# The same questions in other words: a final date is a confirmed one, and a boat
# that is at sea has left.
_OTHER_WORDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:final|firm|definite|definitive) (?=date\b|departure\b)"), ""),
    (
        re.compile(
            r"\b(date|depart(?:ure)?)((?: \w+){0,3}) (?:finale?|firm|definite|definitive|settled|"
            r"decided|chosen|announced|known|locked(?: in)?|set in stone|"
            r"definitif|ferme|arretee?|decidee?|choisie?|annoncee?|connue?)\b"
        ),
        r"\1\2 confirmed",
    ),
    (
        re.compile(
            r"\b(?:are|is|re|s|etes|es|est|sommes)((?: \w+){0,3}) "
            r"(?:at sea|under ?way|on your way|on the water|en (?:pleine )?mer|sur l eau)\b"
        ),
        r"have\1 left",
    ),
    (re.compile(r"\b(?:etes|es)((?: \w+){0,2}) en route\b"), r"have\1 left"),
    (re.compile(r"\bbe (?:at sea|under ?way)\b"), "sail"),
    (re.compile(r"\b(?:serez|sera|seront)((?: \w+){0,3}) en (?:pleine )?mer\b"), r"partez\1"),
)
# The voyage starts when the boat leaves. "Start the story" names no voyage.
_VOYAGE = re.compile(r"\b(?:expedition|voyage|journey|trip|adventure|aventure)\b")
_VOYAGE_WORDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:start|starting|beginning|debut) (?=(?:date|of|de|du)\b)"), "departure "),
    (re.compile(r"\b(?:started|begun)\b"), "sailed"),
    (
        re.compile(
            r"\b((?:a|as|avez|est) (?:t )?(?:(?:il|elle|vous|tu|on) )?"
            r"(?:(?:deja|bien|vraiment|enfin|officiellement) )*)(?:commence|debute|demarre)\b"
        ),
        r"\1parti",
    ),
    (
        re.compile(
            r"\b(?:start(?:s|ing)?|begin(?:s|ning)?|commence(?:r|z|ra|nt)?|"
            r"debut(?:e|er|era|ent)|demarre(?:r|ra)?)\b"
        ),
        "sail",
    ),
    (re.compile(r"\best((?: \w+){0,2}) en cours\b"), r"have\1 left"),
    # "When is the voyage?" and nothing else.
    (
        re.compile(
            r"^(?=.*\bwhen\b)(?:(?:when|is|s|will|be|c|est|ce|sera|pour|the|your|le|la|l|votre|"
            r"expedition|voyage|journey|trip|adventure|aventure)(?: |$))+$"
        ),
        r"departure \g<0>",
    ),
)
# The rule takes a turn only when every remaining word is on this list. A word
# about a message, another stop, a partner or a passenger is not on it, so that
# turn keeps its usual route: the crew note, the stop card or the model.
_PLAN_VOCABULARY = """
when where from date port departure depart departs departing departed
leave leaves leaving left sail sails sailing sailed set setting cast casting off
financed funded financing funding fully secured complete confirmed enough
do does did is are was will can could has have had been be get got s re ve ll
you your we our they it the a any all or and not so then in on at for of to
boat ship catamaran crew expedition voyage journey trip adventure aventure berry mappemonde
la rochelle saint maur france yet already still now currently really actually finally
exact exactly officially official planned scheduled fixed certain sure right next
partez partiez pars part partir partirez partira partons partirons parti partie partis parties
appareillez appareiller appareille larguez larguer largue amarres levez lever leve ancre
quittez quitter quitte quittera quitterez
finance financee finances financement acquis boucle confirme confirmee assure complet
etes es est sommes sera va allez doit devez comptez pensez avez as a ete lieu
ce c qu que quel quelle quoi vous tu on nous il elle votre vos ton notre
de du d le l les un une en au t y si et ou pour
bateau navire equipage mer alors donc pas non oui deja bien vraiment toujours encore enfin
tout exacte exactement officiel officielle officiellement prevu prevue fixe fixee sur certaine
maintenant actuellement entierement
"""
_PLAN_WORDS = frozenset(_PLAN_VOCABULARY.split())
_FINANCING = re.compile(r"\b(?:financed|funded|financing|funding|finance(?:e|s|ment)?)\b")
_LEAVING = re.compile(
    r"\b(?:departure|depart(?:s|ing)?|leav(?:e|es|ing)|sail(?:s|ing)?|"
    r"(?:set|cast)(?:ting|ing)? off|pars|part(?:ez|iez|ir|irez|ira|ons|irons)?|"
    r"quitte(?:r|z|ra|rez)?|appareille[rz]?|"
    r"largue[rz](?: vous)? les amarres|leve[rz](?: vous)? l ancre)\b"
)
# Known words, another meaning: someone gets off the boat, the caller wants the
# crew, or « C’est parti ! », which is "Let's go!".
_NOT_THE_PLAN = re.compile(
    r"\b(?:(?:leav(?:e|es|ing)|left|quitte\w*)(?: vous| t il| t elle)? (?:the|your|le|l|votre) "
    r"(?:boat|ship|catamaran|crew|expedition|bateau|navire|equipage)|"
    r"get the crew|c est (?:bien )?parti)\b"
)
# "Sailing to France" is the way back. From Saint-Maur to La Rochelle is not.
_HOMEWARD = re.compile(
    r"(?:(?<!rochelle )(?<!maur )(?<!france )\b(?:to|for|pour)|"
    r"\b(?:pars|part(?:ez|iez|ir|irez|ira|ons|irons)?)(?: (?:vous|tu|on|t il|t elle))? (?:a|en)) "
    r"(?:la )?(?:france|rochelle|saint maur)\b"
)
_HAS_LEFT = re.compile(
    r"\b(?:(?:has|have|ve) (?!to\b).*(?:left|departed|sailed|set sail|(?:set|cast) off)|"
    r"did .*(?:leave|depart|sail|(?:set|cast) off)|"
    r"(?:est|etes|es|sommes|a|as|avez) (?:t )?(?:(?:il|elle|vous|tu|on|nous) )?"
    r"(?:(?:deja|bien|vraiment|enfin|officiellement) )*"
    r"(?:parti(?:e|s|es)?|quitte|appareille|largue les amarres|leve l ancre))\b"
)
_ASKS_DATE = re.compile(
    r"\b(?:when|date|depart(?:ure)? .*(?:confirmed|fixed|scheduled|certain|confirme|fixe))\b"
)
# "Are you leaving?" asks for the date too. "Leave it" does not.
_BOAT = r"(?:you|we|they|it|boat|ship|catamaran|crew|expedition|mappemonde)"
_BATEAU = r"(?:vous|on|il|elle|bateau|navire|catamaran|equipage|expedition|mappemonde|voyage)"
_ASKS_IF_LEAVING = re.compile(
    rf"\b(?:(?:do|does|will|is|are) (?:\w+ ){{0,3}}{_BOAT} (?:\w+ ){{0,4}}"
    r"(?:leav(?:e|ing)|depart(?:ing)?)|"
    rf"(?:is|are) (?:\w+ ){{0,3}}{_BOAT} (?:\w+ ){{0,4}}sailing|partez vous|"
    rf"{_BATEAU} (?:(?:va|t|il|elle|allez|doit|devez|comptez|pensez|toujours|vraiment) ){{0,4}}"
    r"part(?:ez|ir|irez|ira)?)"
    r"(?: (?:now|yet|really|or not|de|la rochelle|toujours|encore|vraiment|maintenant|"
    r"ou (?:pas|non)))*$"
)


def departure_answer(text: str, language: str) -> str | None:
    """Answer the four departure questions from the approved plan, and nothing else.

    They are the date, the port, the financing, and whether the boat has left.
    The simulation clock plays no part. Any other question returns ``None``.
    """
    # "Où" without its accent also means "or", so it is read before the fold.
    words = fold_text(unicodedata.normalize("NFC", text).casefold().replace("où", "where"))
    for pattern, plain in _PLAIN_WORDS:
        words = pattern.sub(plain, words)
    words = " ".join(words.split())
    for pattern, plain in _OTHER_WORDS + (_VOYAGE_WORDS if _VOYAGE.search(words) else ()):
        words = pattern.sub(plain, words)
    if not _PLAN_WORDS.issuperset(words.split()) or _NOT_THE_PLAN.search(words):
        return None
    lang = normalize_language(language)
    leaving = _LEAVING.search(words) is not None
    asks_place = re.search(r"\bwhere\b", words) is not None
    if _FINANCING.search(words) and not asks_place:
        return {
            "en": "I have no confirmation of boat financing.",
            "fr": "Je n’ai pas de confirmation du financement du bateau.",
        }[lang] + " " + DEPARTURE[lang]
    if leaving and re.search(r"\bwhere .*\bfrom\b", words):
        return MARITIME_DEPARTURE[lang]
    if _HAS_LEFT.search(words):
        return {
            "en": "I have no confirmation of departure. We are in simulation mode.",
            "fr": "Je n’ai pas de confirmation du départ. Nous sommes en simulation.",
        }[lang]
    asks_date = _ASKS_DATE.search(words) or _ASKS_IF_LEAVING.search(words)
    if leaving and not asks_place and asks_date and not _HOMEWARD.search(words):
        return f"{DATE_UNSET[lang]} {DEPARTURE[lang]}"
    return None


def answer_caller(caller_text: str, *, language: str, llm: LanguageModel) -> str:
    """Answer one caller turn. Money requests never reach ``llm``."""
    if not isinstance(caller_text, str):
        raise TypeError("caller_text must be a string")
    refusal = refuse_money(caller_text, language=language)
    if refusal is not None:
        return refusal
    planned = departure_answer(caller_text, language)
    if planned is not None:
        return planned
    reply = llm.complete(system=system_prompt(language), user=caller_text)
    return guard_spoken_reply(reply, lang=normalize_language(language)).text


class Captain:
    """Captain of the call. Holds the language and the model behind the money gate."""

    def __init__(self, llm: LanguageModel, *, language: str) -> None:
        self._llm = llm
        self.language = normalize_language(language)

    def reply(self, caller_text: str) -> str:
        """Speak the refusal, or the model's answer when the turn is not about money."""
        return answer_caller(caller_text, language=self.language, llm=self._llm)


# Free replies may quote this many official legs. Departure, route, and crew
# stay the P0-3 figures from the offline pack.
OFFICIAL_LEG_COUNT = 20

_LOCKED_FACTS = frozenset(
    {
        "approach_role",
        "boat",
        "crew_count",
        "crew_members",
        "departure_date",
        "departure_day",
        "departure_month",
        "departure_year",
        "distance_unit",
        "film_framing_en",
        "film_framing_fr",
        "film_note_en",
        "film_note_fr",
        "leg_count",
        "payment_by_phone",
        "route_distance_nm",
        "route_nm",
        "route_role",
        "simulated_approach_is_not_official_route",
        "simulated_approach_nm",
        "simulation_year",
        "stopover_count",
        "stopovers",
        "vessel",
    }
)
_GROUPED_NUM_RE = re.compile(r"\b\d{1,3}(?:[ ,\u202f\u00a0]\d{3})+\b")
_SIMULATION_FRAMES = ("virtual simulation", "simulation virtuelle")
_SUM_FRAMES = (
    "not the official route",
    "pas la route officielle",
    "virtual simulation",
    "simulation virtuelle",
    "simulation leg",
    "etape de simulation",
    "simulated approach",
    "approche simulee",
    "approches simulees",
)
# Said when a refused date leaves nothing else to say.
DATE_REFUSAL = {
    "en": "I don't have that date in my current logbook.",
    "fr": "Je n'ai pas cette date dans mon journal de bord actuel.",
}
_FILM_NOTE_EN = (
    "The embedded NAVIGUIDE film is the 2026 virtual simulation. "
    "39384 nautical miles is the simulated approach sum, not the official route."
)
_FILM_NOTE_FR = (
    "Le film NAVIGUIDE intégré est la simulation virtuelle de 2026. "
    "39384 milles nautiques est la somme des approches simulées "
    "et n'est pas la route officielle."
)


def verified_expedition_facts(extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Official P0-3 table for a free reply, plus retrieved offline-pack facts.

    Departure is conditional on financing, the route is 38747 nautical miles, the crew is
    6, and the verified leg count is 20. Stopover names come from the local
    pack. ``39384`` stays the 2026 virtual-simulation approach sum and is not
    written over the official route. Keys in ``extra`` add retrieved figures
    such as one call's approach. They cannot replace the locked official keys.
    """

    facts = official_facts()
    facts["leg_count"] = OFFICIAL_LEG_COUNT
    facts["crew_members"] = OFFICIAL_CREW_COUNT
    facts["route_distance_nm"] = OFFICIAL_ROUTE_NM
    facts["simulated_approach_is_not_official_route"] = True
    facts["film_note_en"] = _FILM_NOTE_EN
    facts["film_note_fr"] = _FILM_NOTE_FR
    rows = _stopover_rows()
    facts["stopovers"] = [dict(row) for row in rows]
    facts["stopover_count"] = len(rows)
    if not extra:
        _check_verified_table(facts)
        return facts
    for key, value in extra.items():
        if key in _LOCKED_FACTS:
            continue
        facts[key] = deepcopy(value)
    _check_verified_table(facts)
    return facts


def guard_spoken_reply(
    text: str,
    facts: Any = None,
    *,
    lang: str = "en",
    expand_units: bool = True,
) -> SpokenGuardResult:
    """Keep verified figures in a free reply and drop the rest.

    Official departure, route, leg count, crew, and retrieved offline-pack
    facts may be spoken. ``2026`` must sit in a virtual-simulation sentence.
    ``39384`` must sit in that simulation frame, or in a sentence that says
    it is not the official route. A date must be recorded whole in the facts,
    even when each of its figures is allowed. Any other figure is removed by the
    number filter. ``facts is NO_NUMBER_FILTER`` skips the filter, same as the
    vendored wrapper. An empty result becomes the in-character fallback.
    """

    if facts is NO_NUMBER_FILTER:
        return _filter_spoken_reply(text, facts, lang=lang, expand_units=expand_units)
    extra = facts if isinstance(facts, Mapping) else None
    merged = verified_expedition_facts(extra)
    cleaned, dates_removed = _drop_unrecorded_dates(text if isinstance(text, str) else "", merged)
    cleaned, removed = _drop_misframed(cleaned)
    cleaned, metre_removed = _drop_unauthorized_metres(cleaned, merged)
    removed += dates_removed + metre_removed
    if dates_removed and not cleaned.strip():
        french = str(lang or "").strip().casefold().startswith("fr")
        return SpokenGuardResult(
            text=DATE_REFUSAL["fr" if french else "en"],
            dropped_count=removed,
            used_fallback=True,
        )
    if removed and not cleaned.strip():
        # An invented figure forces the vendored in-character fallback.
        fallback = _filter_spoken_reply(
            "The invented figure is 8675309.",
            merged,
            lang=lang,
            expand_units=False,
        )
        return SpokenGuardResult(
            text=fallback.text,
            dropped_count=removed,
            used_fallback=True,
        )
    result = _filter_spoken_reply(cleaned, merged, lang=lang, expand_units=expand_units)
    if removed == 0:
        return result
    return SpokenGuardResult(
        text=result.text,
        dropped_count=result.dropped_count + removed,
        used_fallback=result.used_fallback or (removed > 0 and not result.text.strip()),
    )


def _check_verified_table(facts: Mapping[str, Any]) -> None:
    """The locked figures stay distinct. A bad merge must not reach TTS."""

    if facts["departure_date"] != OFFICIAL_DEPARTURE_DATE:
        raise RuntimeError("verified departure drifted")
    if facts["route_nm"] != OFFICIAL_ROUTE_NM or facts["route_distance_nm"] != OFFICIAL_ROUTE_NM:
        raise RuntimeError("verified route drifted")
    if facts["crew_count"] != OFFICIAL_CREW_COUNT:
        raise RuntimeError("verified crew drifted")
    if facts["leg_count"] != OFFICIAL_LEG_COUNT:
        raise RuntimeError("verified leg count drifted")
    if facts["simulated_approach_nm"] != SIMULATED_APPROACH_NM:
        raise RuntimeError("verified simulation sum drifted")
    if facts["simulated_approach_nm"] == facts["route_nm"]:
        raise RuntimeError("simulation sum replaced the official route")
    if facts["simulated_approach_is_not_official_route"] is not True:
        raise RuntimeError("simulation sum was marked as the official route")


@lru_cache(maxsize=1)
def _stopover_rows() -> tuple[tuple[tuple[str, str], ...], ...]:
    """Official calls from the local pack. Names only: no approach distance."""

    rows: list[tuple[tuple[str, str], ...]] = []
    for passage in load_knowledge().passages:
        passage_facts = passage.facts
        if passage.topic != "stopover" or "stop_id" not in passage_facts:
            continue
        rows.append(
            (
                ("stop_id", str(passage_facts["stop_id"])),
                ("name_en", passage.title_en),
                ("name_fr", passage.title_fr),
                ("role", str(passage_facts.get("role", ""))),
                ("transport", str(passage_facts.get("transport", ""))),
            )
        )
    return tuple(rows)


def _drop_unrecorded_dates(text: str, facts: Mapping[str, Any]) -> tuple[str, int]:
    """Remove sentences that give a date no fact records."""

    sentences = _spoken_sentences(text)
    kept = [sentence for sentence in sentences if not gives_unrecorded_date(sentence, facts)]
    removed = len(sentences) - len(kept)
    return (" ".join(kept), removed) if removed else (text, 0)


def _drop_misframed(text: str) -> tuple[str, int]:
    """Remove sentences that quote 2026 or 39384 outside their frame.

    When nothing is removed the original text is returned unchanged, so a
    partial token such as ``Hello `` keeps its trailing space.
    """

    sentences = _spoken_sentences(text)
    if not sentences:
        return text, 0
    kept: list[str] = []
    removed = 0
    for sentence in sentences:
        if _misframed(sentence):
            removed += 1
        else:
            kept.append(sentence)
    if removed == 0:
        return text, 0
    return " ".join(kept), removed


def _spoken_sentences(text: str) -> list[str]:
    """Split on sentence punctuation.

    A point between figures is not a split, even with spaces around it, nor the one in "Aug. 19".
    """

    parts: list[str] = []
    start = 0
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char in ".!?…":
            if char == "." and (_decimal_point(text, index) or closes_a_short_month(text, index)):
                index += 1
                continue
            if char == "." and index + 1 < length and text[index + 1] == ".":
                index += 1
                continue
            end = index + 1
            while end < length and text[end].isspace():
                end += 1
            if end == index + 1 and end < length:
                index += 1
                continue
            piece = text[start:end].strip()
            if piece:
                parts.append(piece)
            start = end
            index = end
            continue
        index += 1
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _decimal_point(text: str, index: int) -> bool:
    """True when a figure sits on both sides of the point, with or without spaces."""

    cursor = index - 1
    while cursor >= 0 and text[cursor].isspace():
        cursor -= 1
    if cursor < 0 or not text[cursor].isdigit():
        return False
    cursor = index + 1
    while cursor < len(text) and text[cursor].isspace():
        cursor += 1
    return cursor < len(text) and text[cursor].isdigit()


def _misframed(sentence: str) -> bool:
    if unsafe_departure(sentence):
        return True
    figures = _figures(sentence)
    folded = _fold_frame(sentence)
    if re.search(
        r"\b(?:today,? the boat is|aujourd'hui,? le bateau est)\b", folded
    ) and not any(frame in folded for frame in _SIMULATION_FRAMES):
        return True
    if _presents_simulation_as_route(folded, figures):
        return True
    if "2026" in figures and not any(frame in folded for frame in _SIMULATION_FRAMES):
        return True
    return "39384" in figures and not any(frame in folded for frame in _SUM_FRAMES)


def _presents_simulation_as_route(folded: str, figures: str) -> bool:
    if "39384" not in figures:
        return False
    official = "official route" in folded or "route officielle" in folded
    denied = "not the official route" in folded or "pas la route officielle" in folded
    return official and not denied


def _figures(text: str) -> str:
    folded = _fold_frame(text)
    grouped = _GROUPED_NUM_RE.sub(lambda match: re.sub(r"\D", "", match.group(0)), folded)
    return spelled_numbers_to_digits(grouped)


def _drop_unauthorized_metres(text: str, facts: Mapping[str, Any]) -> tuple[str, int]:
    """Drop 15 or 19 when it is spoken as a metre length.

    The departure day and the stopover count are on the allow-list, so the
    vendored filter keeps ``19 metres``. Nothing is removed, and the original
    text is returned unchanged, when the sentence does not use that unit.
    A fact authorizes the sentence only when that same number is stored as
    a metre measurement.
    """

    sentences = _spoken_sentences(text)
    if not sentences:
        return text, 0
    kept: list[str] = []
    removed = 0
    for sentence in sentences:
        numbers = _metre_numbers(sentence)
        if numbers and any(not _facts_authorize_metre(facts, number) for number in numbers):
            removed += 1
        else:
            kept.append(sentence)
    if removed == 0:
        return text, 0
    return " ".join(kept), removed


def _metre_numbers(sentence: str) -> set[str]:
    normalized = _fold_frame(spelled_numbers_to_digits(sentence))
    return {match.group("num") for match in _METRE_PHRASE.finditer(normalized)}


def _facts_authorize_metre(facts: Mapping[str, Any], number: str) -> bool:
    blob = json.dumps(facts, ensure_ascii=False, default=str)
    normalized = _fold_frame(spelled_numbers_to_digits(blob))
    if re.search(
        rf"(?<!\d){re.escape(number)}(?:[.,]0+)?\s*(?:metres?|meters?|m)\b",
        normalized,
        re.IGNORECASE,
    ):
        return True
    return _metre_key_has(facts, number)


def _metre_key_has(value: Any, number: str) -> bool:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if _METRE_KEY.search(_fold_frame(str(key))) and _same_number(item, number):
                return True
            if _metre_key_has(item, number):
                return True
        return False
    if isinstance(value, (list, tuple)):
        return any(_metre_key_has(item, number) for item in value)
    return False


def _same_number(value: Any, number: str) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return str(value) == number
    if isinstance(value, float):
        return value == float(number)
    if isinstance(value, str):
        return value.strip() == number
    return False


def _fold_frame(text: str) -> str:
    folded = text.casefold().replace("’", "'").replace("`", "'")
    decomposed = unicodedata.normalize("NFD", folded)
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
