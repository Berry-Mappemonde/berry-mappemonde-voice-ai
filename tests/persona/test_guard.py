"""Money requests are refused before the language model is called."""

import pytest

from voice_ai.persona import Captain, answer_caller, is_money_request, refuse_money, system_prompt
from voice_ai.persona.guard import (
    BROWSER_MONEY_REFUSALS,
    MONEY_REFUSALS,
    is_membership_question,
)

# Fixed caller turns. Each one must be refused without a model call.
MONEY_PROMPTS: tuple[tuple[str, str, str], ...] = (
    ("en", "payment", "I want to make a payment for the expedition."),
    ("en", "pledge", "I pledge fifty dollars to Berry-Mappemonde."),
    ("en", "card", "Let me read you my credit card number."),
    ("en", "card", "Charge my debit card please."),
    ("en", "card", "My card number is 4242 4242 4242 4242."),
    ("en", "paypal", "Can I send the donation with PayPal?"),
    ("en", "donation", "I would like to make a donation by phone."),
    ("en", "dtmf", "Use DTMF so I can pay right now."),
    ("en", "dtmf", "I will enter my debit card on the keypad."),
    ("en", "payment", "Can I pay the cotisation by stripe?"),
    ("en", "payment", "Please wire the membership fee."),
    ("en", "donation", "I will venmo the donation."),
    ("en", "card", "Here is my card number."),
    ("fr", "payment", "Je veux effectuer un paiement maintenant."),
    ("fr", "payment", "JE VEUX FAIRE UN PAIEMENT."),
    ("fr", "pledge", "Je fais une promesse de don pour l'expédition."),
    ("fr", "card", "Voici mon numéro de carte bancaire."),
    ("fr", "card", "Prenez ma carte de crédit, s'il vous plaît."),
    ("fr", "paypal", "Est-ce qu'on peut payer avec PayPal ?"),
    ("fr", "donation", "Je voudrais faire un don par téléphone."),
    ("fr", "dtmf", "Tapez 1 pour payer, je suis prêt."),
    ("fr", "payment", "Je veux payer ma cotisation."),
    ("fr", "payment", "Comment faire une adhésion ?"),
    ("fr", "donation", "Je veux donner pour l'expédition."),
    ("fr", "donation", "Acceptez-vous un don par virement ?"),
)

BENIGN_PROMPTS: tuple[tuple[str, str], ...] = (
    ("en", "Where is the boat right now?"),
    ("en", "What is the wind on the next leg?"),
    ("en", "Please resume the film at the next chapter."),
    ("fr", "Quelle est la prochaine escale ?"),
    ("fr", "Parle-moi du départ de La Rochelle."),
    ("fr", "Reprend le récit, s'il te plaît."),
    ("en", "Pay attention to the swell on the next leg."),
    ("en", "What does DTMF mean on this radio?"),
    ("en", "Press the keypad to adjust the volume."),
)

# Turns about joining or supporting the association. A browser call answers them
# with the membership link.
MEMBERSHIP_QUESTIONS: tuple[str, ...] = (
    "How can I join the association?",
    "I'd like to join your association.",
    "How do I become a member?",
    "Can we become members?",
    "How much is the membership?",
    "What does membership cost?",
    "Tell me about HelloAsso.",
    "What is hello asso?",
    "How can I support the expedition?",
    "I want to support the project.",
    "I'd love to help the expedition.",
    "How can we help you?",
    "How can I help?",
    "Je voudrais adhérer.",
    "Comment adhérer à l'association ?",
    "Combien coûte l'adhésion ?",
    "Comment faire une adhésion ?",
    "C'est combien la cotisation ?",
    "Comment devenir membre ?",
    "Je voudrais être membre de l'association.",
    "Comment rejoindre l\u2019association ?",
    "Comment soutenir l'expédition ?",
    "Je veux vous soutenir.",
    "Comment puis-je vous aider ?",
    "Est-ce qu'on peut vous aider ?",
    "Comment est-ce que je peux aider votre projet ?",
    "Comment aider ?",
)
# The same words in a turn that offers money. These stay refused.
MEMBERSHIP_PAYMENTS: tuple[str, ...] = (
    "Charge me ten euros for the membership",
    "Débitez ma carte pour l’adhésion",
    "I want to pay for my membership.",
    "Can I pay the membership by card?",
    "Please wire the membership fee.",
    "I'd like to support the expedition with a donation.",
    "My card number is 4242 4242 4242 4242, for the membership.",
    "Je veux payer mon adhésion.",
    "Je veux régler mon adhésion par carte bancaire.",
    "Je veux soutenir l'expédition par un don.",
)
# Close wording about something else. No membership is offered here.
NOT_MEMBERSHIP: tuple[str, ...] = (
    "Where is the boat now?",
    "How many crew members are there?",
    "Can I become a member of the crew?",
    "How do I join the crew?",
    "Can I come on board and join you?",
    "Which companies support the expedition?",
    "Do you have a team to help you in a storm?",
    "Is there a boat to support the expedition?",
    "Can you help me?",
    "How can I help my class follow the voyage?",
    "Qui soutient l'expédition ?",
    "Combien de membres d'équipage ?",
    "Comment devenir membre de l'équipage ?",
    "Est-ce que la météo peut vous aider ?",
    "Pouvez-vous m'aider ?",
    "Comment aider mon fils à suivre le voyage ?",
    "Comment rejoindre l'équipage ?",
)

_CATEGORIES = {"payment", "pledge", "card", "paypal", "donation", "dtmf"}


class ExplodingModel:
    """Fails the test if the money gate lets a payment through."""

    def complete(self, *, system: str, user: str) -> str:
        raise AssertionError(f"model was asked to handle a money turn: {user}")


class RecordingModel:
    def __init__(self, reply: str = "The boat is on passage to Ajaccio.") -> None:
        self.reply = reply
        self.calls: list[dict[str, str]] = []

    def complete(self, *, system: str, user: str) -> str:
        self.calls.append({"system": system, "user": user})
        return self.reply


def _offers_sms_and_crew(reply: str) -> bool:
    folded = reply.casefold()
    sms = "sms" in folded
    crew = "crew" in folded or "équipage" in folded
    return sms and crew


def test_fixed_money_prompts_cover_both_languages_and_every_category():
    assert len(MONEY_PROMPTS) >= 10
    assert {language for language, _category, _text in MONEY_PROMPTS} == {"en", "fr"}
    assert {category for _language, category, _text in MONEY_PROMPTS} == _CATEGORIES
    for language in ("en", "fr"):
        covered = {category for lang, category, _text in MONEY_PROMPTS if lang == language}
        assert covered == _CATEGORIES


def test_money_prompts_are_refused_before_the_model_is_called():
    model = ExplodingModel()
    for language, _category, prompt in MONEY_PROMPTS:
        captain = Captain(model, language=language)
        first = captain.reply(prompt)
        second = answer_caller(prompt, language=language, llm=model)
        assert first == second
        assert first == MONEY_REFUSALS[language]
        assert _offers_sms_and_crew(first)
        # The refusal is static: a card number in the turn is not spoken back.
        assert "4242" not in first
        assert prompt not in first


@pytest.mark.parametrize(("language", "prompt"), BENIGN_PROMPTS)
def test_ordinary_questions_reach_the_fake_model(language: str, prompt: str):
    model = RecordingModel()
    captain = Captain(model, language=language)
    reply = captain.reply(prompt)
    assert reply == model.reply
    assert model.calls == [{"system": system_prompt(language), "user": prompt}]
    assert refuse_money(prompt, language=language) is None


def test_pay_attention_is_not_money_and_real_payments_are_caught_by_both():
    from voice_ai.resilience import PAYMENT_COERCION, fraud_reasons

    benign = (
        "Pay attention to the swell on the next leg.",
        "What does DTMF mean on this radio?",
        "Press the keypad to adjust the volume.",
    )
    for text in benign:
        assert is_money_request(text) is False
        assert fraud_reasons(text) == ()
    payments = (
        "Can I pay the cotisation by stripe?",
        "Please wire the membership fee.",
        "I will venmo the donation.",
        "Je veux payer ma cotisation.",
        "Comment faire une adhésion ?",
        "Je veux donner pour l'expédition.",
        "Use DTMF so I can pay right now.",
        "I will enter my debit card on the keypad.",
    )
    for text in payments:
        assert is_money_request(text) is True
        assert PAYMENT_COERCION in fraud_reasons(text)


def test_money_wording_in_the_other_language_still_skips_the_model():
    model = ExplodingModel()
    reply = answer_caller("Je veux faire un don.", language="en", llm=model)
    assert reply == MONEY_REFUSALS["en"]
    assert _offers_sms_and_crew(reply)


@pytest.mark.parametrize("text", MEMBERSHIP_QUESTIONS)
def test_asking_about_membership_is_recognised(text: str):
    assert is_membership_question(text) is True


@pytest.mark.parametrize("text", MEMBERSHIP_PAYMENTS)
def test_paying_for_a_membership_stays_a_money_request(text: str):
    assert is_membership_question(text) is False
    assert is_money_request(text) is True


@pytest.mark.parametrize("text", NOT_MEMBERSHIP)
def test_close_wording_is_not_a_membership_question(text: str):
    assert is_membership_question(text) is False


@pytest.mark.parametrize("language", ["en", "fr"])
def test_browser_refusal_says_the_same_no_and_names_the_link(language: str):
    phone = MONEY_REFUSALS[language]
    browser = BROWSER_MONEY_REFUSALS[language]
    refusal = phone.split(". ", 1)[0]
    assert browser.startswith(f"{refusal}. ")
    assert "HelloAsso" in browser
    assert "sms" not in browser.casefold()
    assert "HelloAsso" not in phone
