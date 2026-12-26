"""Money requests are refused before the language model is called."""

import pytest

from voice_ai.persona import Captain, answer_caller, is_money_request, refuse_money, system_prompt
from voice_ai.persona.guard import MONEY_REFUSALS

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
    ("en", "payment", "I don't want to pay by card."),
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
    ("fr", "donation", "Je veux vous donner 20 euros."),
    ("fr", "donation", "Pouvez-vous me donner le lien pour faire un don ?"),
    ("fr", "payment", "Pouvez-vous me donner votre RIB ?"),
    ("fr", "payment", "Peux-tu nous donner le numéro du compte ?"),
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
    ("en", "I don't know much about sailing."),
    ("en", "Why don’t you use the engine?"),
    ("fr", "Pouvez-vous me donner la météo ?"),
    ("fr", "Peux-tu nous donner la position du bateau ?"),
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
        "Je compte sur vous pour me donner la météo.",
        "Pouvez-vous nous donner le cap à 20 h ?",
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
        "Pouvez-vous me donner 20$ ?",
        "Combien d'euros pouvez-vous nous donner ?",
        "Sur les 20 £, combien pouvez-vous me donner ?",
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
