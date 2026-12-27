"""Warm-handoff tickets for the crew, without a live transfer."""

import logging

import pytest

from voice_ai.actions import (
    AUDIENCE_LABEL,
    HANDOFF_AUDIENCE,
    HANDOFF_REASONS,
    HandoffRejected,
    HumanHandoffManager,
    MockHandoffManager,
)
from voice_ai.actions.redact import get_logger, redact_pii, scrub_summary

_CALLBACK = "+33601020304"
_EMAIL = "sailor@example.com"
_PAYLOAD_KEYS = {
    "type",
    "ticket_id",
    "call_id",
    "language",
    "reason",
    "audience",
    "audience_label",
    "summary",
    "callback_requested",
    "callback_number",
    "warm",
    "live_transfer",
}


@pytest.mark.parametrize("reason", sorted(HANDOFF_REASONS))
def test_handoff_payload_for_each_reason(reason: str):
    manager = MockHandoffManager()
    ticket = manager.open_ticket(
        call_id="call-1",
        language="en-US",
        reason=reason,
        summary="The caller wants the crew.",
        callback_number=_CALLBACK,
    )
    payload = ticket.to_dict()
    assert set(payload) == _PAYLOAD_KEYS
    assert payload["type"] == "warm_handoff"
    assert payload["ticket_id"] == "wh-call-1-1"
    assert payload["call_id"] == "call-1"
    assert payload["language"] == "en"
    assert payload["reason"] == reason
    assert payload["audience"] == HANDOFF_AUDIENCE == "clement_and_crew"
    assert payload["audience_label"] == AUDIENCE_LABEL
    assert "Clément" in payload["audience_label"]
    assert payload["summary"] == "The caller wants the crew."
    assert payload["callback_requested"] is True
    assert payload["callback_number"] == _CALLBACK
    assert payload["warm"] is True
    assert payload["live_transfer"] is False
    assert ticket.warm is True
    assert ticket.live_transfer is False
    assert manager.tickets == [ticket]
    assert isinstance(manager, HumanHandoffManager)


def test_french_human_request_without_a_callback_uses_the_note():
    manager = MockHandoffManager()
    ticket = manager.open_ticket(
        call_id="call-9",
        language="fr_FR",
        reason="human_requested",
        summary="Le correspondant veut parler à l'équipage.",
    )
    assert ticket.language == "fr"
    assert ticket.summary == "Le correspondant veut parler à l'équipage."
    assert ticket.callback_requested is False
    assert ticket.to_dict()["callback_number"] is None
    assert ticket.warm is True
    assert ticket.live_transfer is False


def test_summary_pii_is_scrubbed_and_not_promoted_to_the_callback():
    raw = f"Please call +33 6 01 02 03 04 or write {_EMAIL}"
    assert scrub_summary(raw) == "Please call or write"
    manager = MockHandoffManager()
    ticket = manager.open_ticket(
        call_id="call-1",
        language="en",
        reason="safety",
        summary=raw,
    )
    assert ticket.summary == "Please call or write"
    assert _EMAIL not in ticket.summary
    assert "01020304" not in ticket.summary
    assert ticket.callback_number is None
    assert ticket.callback_requested is False


def test_logs_and_repr_hide_the_callback_number(caplog: pytest.LogCaptureFixture):
    manager = MockHandoffManager()
    summary = f"Write {_EMAIL} or call {_CALLBACK} tonight"
    with caplog.at_level(logging.INFO, logger="voice_ai.actions.handoff"):
        ticket = manager.open_ticket(
            call_id="call-1",
            language="fr",
            reason="unsupported",
            summary=summary,
            callback_number=_CALLBACK,
        )
    assert ticket.callback_number == _CALLBACK
    assert _CALLBACK not in ticket.summary
    assert _EMAIL not in ticket.summary
    text = caplog.text
    assert _CALLBACK not in text
    assert _EMAIL not in text
    assert "01020304" not in text
    assert "callback_present=True" in text
    assert "reason=unsupported" in text
    rendered = repr(ticket)
    assert _CALLBACK not in rendered
    assert _EMAIL not in rendered
    assert "callback_number='present'" in rendered


def test_log_filter_redacts_a_phone_and_an_email(caplog: pytest.LogCaptureFixture):
    target = get_logger("voice_ai.actions.test")
    with caplog.at_level(logging.INFO, logger=target.name):
        target.info("reach %s at %s", _CALLBACK, _EMAIL)
    assert _CALLBACK not in caplog.text
    assert _EMAIL not in caplog.text
    assert "[redacted]" in caplog.text
    assert redact_pii(f"mail {_EMAIL} on {_CALLBACK}") == "mail [redacted] on [redacted]"


def test_sip_uri_is_rejected_and_records_nothing():
    manager = MockHandoffManager()
    with pytest.raises(HandoffRejected, match="live transfer"):
        manager.open_ticket(
            call_id="call-1",
            language="en",
            reason="human_requested",
            summary="Please SIP: crew@pbx.example",
        )
    assert manager.tickets == []


def test_bad_callback_and_reason_do_not_open_a_ticket():
    manager = MockHandoffManager()
    with pytest.raises(HandoffRejected, match="E.164"):
        manager.open_ticket(
            call_id="call-1",
            language="en",
            reason="human_requested",
            callback_number="not-a-phone",
        )
    with pytest.raises(ValueError, match="unsupported handoff reason"):
        manager.open_ticket(call_id="call-1", language="en", reason="sip_transfer")
    assert manager.tickets == []
    assert not hasattr(manager, "transfer")
    assert not hasattr(manager, "refer")
    assert not hasattr(manager, "bridge")


def test_empty_summary_uses_the_in_character_default():
    manager = MockHandoffManager()
    ticket = manager.open_ticket(call_id="call-1", language="fr", reason="safety", summary="   ")
    assert ticket.summary == "Cas de sécurité. L'équipage doit reprendre l'appel."
    assert "équipage" in ticket.summary


def test_forget_deletes_one_callers_tickets_and_never_reuses_an_id():
    manager = MockHandoffManager()

    def ticket(call_id: str, number: str | None):
        return manager.open_ticket(
            call_id=call_id, language="en", reason="human_requested", callback_number=number
        )

    ticket("call-now", None)
    ticket("call-earlier", _CALLBACK)
    kept = ticket("call-other", "+33601020305")
    unknown = ticket("call-unknown", None)
    manager.forget(call_id="call-now", callback_number=_CALLBACK)
    assert manager.tickets == [kept, unknown]
    manager.forget(call_id="call-now", callback_number=None)
    assert manager.tickets == [kept, unknown]
    assert ticket("call-other", None).ticket_id not in {kept.ticket_id, unknown.ticket_id}


def test_the_log_line_does_not_repeat_the_callers_words(caplog: pytest.LogCaptureFixture):
    """A log file cannot be cleaned on request, so the words must not get there."""
    with caplog.at_level(logging.INFO, logger="voice_ai.actions.handoff"):
        MockHandoffManager().open_ticket(
            call_id="call-1",
            language="en",
            reason="human_requested",
            summary="My sister sails with you.",
        )
    assert "handoff_ticket_opened" in caplog.text
    assert "sister" not in caplog.text
