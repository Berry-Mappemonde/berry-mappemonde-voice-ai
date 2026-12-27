"""Crew handoff and contact redaction on the normal Captain path."""

from __future__ import annotations

import json

import pytest

from tests.orchestrator.conftest import CALL_ID, CALLER_ID
from voice_ai.app.llm import FakeLLMProvider
from voice_ai.orchestrator.captain import (
    CALLBACK_UNAVAILABLE,
    MONEY_HISTORY_PLACEHOLDER,
    CaptainOrchestrator,
    redact_stored_text,
)
from voice_ai.persona import MONEY_REFUSALS
from voice_ai.resilience import PAYMENT_COERCION

EMAIL = "ada@example.com"
PHONE = "+15555550123"
PII_UTTERANCE = f"Please note {EMAIL} or call {PHONE} about the breeze."
EN_ACK = CALLBACK_UNAVAILABLE["en"]
FR_ACK = CALLBACK_UNAVAILABLE["fr"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "language", "fact"),
    [
        ("How many crew members are on board?", "en", "The crew is 6."),
        ("Combien de membres d’équipage sont à bord ?", "fr", "L'équipage compte 6 personnes."),
        ("Call me back and tell me the crew size.", "en", "The crew is 6."),
    ],
)
async def test_crew_facts_take_the_deterministic_tool_path(
    orchestrator: CaptainOrchestrator, text: str, language: str, fact: str
) -> None:
    orchestrator.switch_language(language)
    turn = await orchestrator.handle_utterance(text, caller_id=CALLER_ID, call_id=CALL_ID)
    assert fact in turn.text
    assert turn.tool_name == "get_expedition_facts"
    assert not orchestrator.handoff.tickets
    assert not turn.llm_invoked


def _blob(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "language", "ack"),
    [
        ("Please hand me to the crew", "en", EN_ACK),
        ("Can I talk to a human?", "en", EN_ACK),
        ("Passez-moi l'équipage", "fr", FR_ACK),
        ("Je veux parler à quelqu'un", "fr", FR_ACK),
        ("Please call me back", "en", EN_ACK),
        ("Rappelez-moi, s'il vous plaît", "fr", FR_ACK),
    ],
)
async def test_crew_requests_do_not_reach_the_model_and_keep_nothing(
    orchestrator: CaptainOrchestrator,
    fake_llm: FakeLLMProvider,
    text: str,
    language: str,
    ack: str,
) -> None:
    if language == "fr":
        orchestrator.switch_language("fr")
    before = len(fake_llm.calls)
    turn = await orchestrator.handle_utterance(
        text,
        caller_id=CALLER_ID,
        call_id=CALL_ID,
    )
    assert turn.llm_invoked is False
    assert turn.money_refused is False
    assert orchestrator.llm_calls == 0
    assert len(fake_llm.calls) == before
    assert orchestrator.persona_completions == 0
    assert turn.text == ack
    assert orchestrator.handoff.tickets == []
    assert orchestrator.history[-2]["content"] == text
    assert orchestrator.history[-1]["content"] == ack


@pytest.mark.asyncio
async def test_a_crew_request_drops_email_and_phone_from_history(
    orchestrator: CaptainOrchestrator,
    fake_llm: FakeLLMProvider,
) -> None:
    text = f"Please hand me to the crew. My email is {EMAIL} and my phone is {PHONE}."
    turn = await orchestrator.handle_utterance(
        text,
        caller_id=CALLER_ID,
        call_id=CALL_ID,
    )
    assert turn.llm_invoked is False
    assert fake_llm.calls == []
    stored = _blob(orchestrator.history)
    assert EMAIL not in stored
    assert PHONE not in stored
    assert "[redacted]" in stored
    assert EMAIL not in turn.text
    assert PHONE not in turn.text


@pytest.mark.asyncio
async def test_email_and_phone_are_redacted_before_the_model_and_history(
    orchestrator: CaptainOrchestrator,
    fake_llm: FakeLLMProvider,
) -> None:
    safe = redact_stored_text(PII_UTTERANCE)
    assert safe != PII_UTTERANCE
    assert EMAIL not in safe
    assert PHONE not in safe
    assert "[redacted]" in safe

    first = await orchestrator.handle_utterance(
        PII_UTTERANCE,
        caller_id=CALLER_ID,
        call_id=CALL_ID,
    )
    assert first.llm_invoked is True
    assert len(fake_llm.calls) == 1
    assert fake_llm.calls[0]["user"] == safe
    assert EMAIL not in _blob(fake_llm.calls)
    assert PHONE not in _blob(fake_llm.calls)
    assert orchestrator.history[0]["content"] == safe

    await orchestrator.handle_utterance(
        "What did I just tell you?",
        caller_id=CALLER_ID,
        call_id=CALL_ID,
    )
    passed = fake_llm.calls[1]["history"]
    assert isinstance(passed, list)
    assert passed[0]["content"] == safe
    assert EMAIL not in _blob(passed)
    assert PHONE not in _blob(orchestrator.history)
    assert "[redacted]" in orchestrator.history[0]["content"]


@pytest.mark.asyncio
async def test_money_refusal_still_wins_over_a_crew_request(
    orchestrator: CaptainOrchestrator,
    fake_llm: FakeLLMProvider,
) -> None:
    text = f"I want to donate and talk to the crew. Email {EMAIL}."
    turn = await orchestrator.handle_utterance(
        text,
        caller_id=CALLER_ID,
        call_id=CALL_ID,
    )
    assert turn.money_refused is True
    assert turn.llm_invoked is False
    assert fake_llm.calls == []
    assert MONEY_REFUSALS["en"] in turn.text
    assert EN_ACK not in turn.text
    assert orchestrator.handoff.tickets == []
    assert orchestrator.history[0]["content"] == MONEY_HISTORY_PLACEHOLDER
    assert EMAIL not in _blob(orchestrator.history)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "Pouvez-vous me donner 20 € ?",
        "Combien d’argent pouvez-vous nous donner ?",
    ],
)
async def test_french_money_requests_are_refused_and_redacted(
    orchestrator: CaptainOrchestrator,
    fake_llm: FakeLLMProvider,
    text: str,
) -> None:
    orchestrator.switch_language("fr")
    turn = await orchestrator.handle_utterance(text, caller_id=CALLER_ID, call_id=CALL_ID)

    assert turn.money_refused is True
    assert MONEY_REFUSALS["fr"] in turn.text
    assert turn.fraud_allowed is False
    assert turn.fraud_reasons == (PAYMENT_COERCION,)
    assert turn.llm_invoked is False
    assert fake_llm.calls == []
    assert orchestrator.history[0]["content"] == MONEY_HISTORY_PLACEHOLDER
    assert text not in _blob(orchestrator.history)


@pytest.mark.asyncio
async def test_a_call_full_of_dont_is_never_refused_or_paused(
    orchestrator: CaptainOrchestrator,
    fake_llm: FakeLLMProvider,
) -> None:
    """Three payment signals in a row pause the caller, and "don't" is not one."""
    for text in (
        "I don't know much about sailing.",
        "Sorry, I don't understand.",
        "Why don't you use the engine?",
        "Tell me about life on board.",
    ):
        turn = await orchestrator.handle_utterance(
            text, caller_id=CALLER_ID, call_id=CALL_ID, sms_to=CALLER_ID
        )
        assert turn.money_refused is False
        assert turn.sms is None
        assert turn.llm_invoked is True
        assert orchestrator.history[-2]["content"] == text
    assert len(fake_llm.calls) == 4


@pytest.mark.asyncio
async def test_unrelated_words_still_reach_the_model(
    orchestrator: CaptainOrchestrator,
    fake_llm: FakeLLMProvider,
) -> None:
    turn = await orchestrator.handle_utterance(
        "Use a screwdriver on the hatch.",
        caller_id=CALLER_ID,
        call_id=CALL_ID,
    )
    assert turn.llm_invoked is True
    assert fake_llm.calls[-1]["user"] == "Use a screwdriver on the hatch."
    assert orchestrator.handoff.tickets == []
