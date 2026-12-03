"""Zero-PII call telemetry. Contact values here are fixtures."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging

import pytest

from voice_ai.security.pii import hash_pii, scrub_text
from voice_ai.security.telemetry import CallTelemetry, CallTelemetryLogger

CALL_SID = "CA0123456789abcdef0123456789abcdef"
PHONE = "+33612345678"
EMAIL = "ada.lovelace@example.com"
NAME = "Ada Lovelace"
LOGGER = "voice_ai.security.telemetry"


def _token(kind: str, normalized: str, pepper: str = "") -> str:
    material = f"voice-ai-telemetry-v1|{kind}|{normalized}".encode()
    if pepper:
        digest = hmac.new(pepper.encode("utf-8"), material, hashlib.sha256).hexdigest()
    else:
        digest = hashlib.sha256(material).hexdigest()
    return f"{kind}:{digest}"


def _logger() -> CallTelemetryLogger:
    return CallTelemetryLogger()


def _emitted(caplog: pytest.LogCaptureFixture) -> list[dict[str, object]]:
    return [json.loads(record.getMessage()) for record in caplog.records]


def test_lifecycle_events_are_structured_json(caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.INFO, logger=LOGGER)
    logger = _logger()
    turn = logger.emit(
        CallTelemetry(
            event="call.turn",
            call_sid=CALL_SID,
            turn_latency_ms=840,
            barge_in_count=3,
        )
    )
    barge = logger.emit(CallTelemetry(event="call.barge_in", barge_in_count=1))
    tool = logger.emit(
        CallTelemetry(event="call.tool", tool_name="weather_snapshot", tool_status="ok")
    )
    switch = logger.emit(
        CallTelemetry(event="call.language_switch", from_language="en-US", to_language="fr-FR")
    )
    fallback = logger.emit(CallTelemetry(event="call.fallback", fallback_tier="canned"))
    fraud = logger.emit(CallTelemetry(event="call.antifraud", antifraud_trigger="prompt_injection"))
    assert turn == {
        "barge_in_count": 3,
        "call_sid": CALL_SID,
        "event": "call.turn",
        "turn_latency_ms": 840,
    }
    assert barge["barge_in_count"] == 1
    assert tool["tool_name"] == "weather_snapshot"
    assert tool["tool_status"] == "ok"
    assert switch["from_language"] == "en-US"
    assert switch["to_language"] == "fr-FR"
    assert fallback["fallback_tier"] == "canned"
    assert fraud["antifraud_trigger"] == "prompt_injection"
    assert _emitted(caplog) == [turn, barge, tool, switch, fallback, fraud]


def test_contact_fields_are_hashed_and_absent_from_the_log(caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.INFO, logger=LOGGER)
    detail = (
        f"Speak to {NAME} at +33 6 12 34 56 78 or Ada.Lovelace@Example.com about Nouméa. "
        "The leg is 38747 nautical miles."
    )
    payload = _logger().emit(
        CallTelemetry(
            event="call.turn",
            turn_latency_ms=120,
            caller_phone="+33 6 12 34 56 78",
            caller_email="Ada.Lovelace@Example.com",
            caller_name="  Ada   Lovelace ",
            detail=detail,
        )
    )
    phone = _token("phone", PHONE)
    email = _token("email", EMAIL)
    name = _token("name", "ada lovelace")
    assert payload["caller_phone"] == phone
    assert payload["caller_email"] == email
    assert payload["caller_name"] == name
    assert payload["caller_phone"] == hash_pii("phone", PHONE, pepper="")
    rendered = json.dumps(payload, ensure_ascii=False)
    assert phone in payload["detail"]
    assert email in payload["detail"]
    assert name in payload["detail"]
    assert "Nouméa" in payload["detail"]
    assert "38747" in payload["detail"]
    for raw in (PHONE, "+33 6 12 34 56 78", EMAIL, "Ada.Lovelace@Example.com", NAME, "Ada   Lovelace"):
        assert raw not in rendered
        assert raw not in caplog.text
    assert "@" not in str(payload["detail"])


def test_the_same_contact_always_hashes_to_the_same_token():
    first = phone_view("+1 (555) 123-4567")
    second = phone_view("+15551234567")
    other = phone_view("+15557654321")
    assert first == second
    assert first != other
    assert name_view("Zoé Martin") == name_view("  zoé   martin ")
    assert name_view("Jean-Luc Picard") == name_view("jean-luc picard")


def test_a_pepper_changes_the_token_and_stays_out_of_the_log(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    pepper = "telemetry-pepper-test"
    monkeypatch.setenv("VOICE_AI_TELEMETRY_PEPPER", pepper)
    caplog.set_level(logging.INFO, logger=LOGGER)
    payload = _logger().emit(
        CallTelemetry(event="call.started", caller_phone=PHONE, caller_name=NAME)
    )
    assert payload["caller_phone"] == _token("phone", PHONE, pepper)
    assert payload["caller_phone"] != _token("phone", PHONE)
    assert pepper not in caplog.text
    assert PHONE not in caplog.text
    assert NAME not in caplog.text


def test_long_digit_runs_are_removed_and_tokens_are_stable():
    digits = "9" * 16
    payload = _logger().emit(
        CallTelemetry(
            event="call.started",
            detail=f"reference {digits} and leg 38747",
        )
    )
    assert digits not in str(payload["detail"])
    assert "[redacted]" in str(payload["detail"])
    assert "38747" in str(payload["detail"])
    token = _token("phone", "+15551234567")
    assert scrub_text(f"caller {token}") == f"caller {token}"
    assert scrub_text("phone:" + ("1" * 64)) == "phone:" + ("1" * 64)


def test_a_direct_log_is_scrubbed(caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.INFO, logger=LOGGER)
    _logger()
    logging.getLogger(LOGGER).info("reach %s", f"{EMAIL} and {PHONE}")
    assert EMAIL not in caplog.text
    assert PHONE not in caplog.text
    assert "email:" in caplog.text
    assert "phone:" in caplog.text


def test_unusable_contact_values_are_not_echoed():
    payload = _logger().emit(
        CallTelemetry(
            event="call.started",
            caller_phone="bob",
            caller_email="not-an-email",
            caller_name="Ada 12",
            call_sid=PHONE,
        )
    )
    rendered = json.dumps(payload)
    assert payload["caller_phone"] == "phone:unusable"
    assert payload["caller_email"] == "email:unusable"
    assert payload["caller_name"] == "name:unusable"
    assert payload["call_sid"].startswith("call:")
    for raw in ("bob", "not-an-email", "Ada 12", PHONE):
        assert raw not in rendered


def test_the_event_repr_omits_contact_fields():
    event = CallTelemetry(
        event="call.started",
        caller_phone=PHONE,
        caller_email=EMAIL,
        caller_name=NAME,
        detail=f"Call {NAME} on {PHONE}",
    )
    rendered = repr(event)
    assert PHONE not in rendered
    assert EMAIL not in rendered
    assert NAME not in rendered
    assert "call.started" in rendered


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"event": "nope"}, "event"),
        ({"event": "call.turn"}, "turn_latency_ms"),
        ({"event": "call.turn", "turn_latency_ms": -1}, "out of range"),
        ({"event": "call.turn", "turn_latency_ms": True}, "integer"),
        ({"event": "call.tool", "tool_name": "Weather", "tool_status": "ok"}, "tool_name"),
        ({"event": "call.tool", "tool_name": "weather", "tool_status": "OK"}, "tool_status"),
        ({"event": "call.language_switch", "from_language": "de", "to_language": "fr"}, "from_language"),
        ({"event": "call.fallback"}, "fallback_tier"),
        ({"event": "call.antifraud"}, "antifraud_trigger"),
        ({"event": "call.started", "detail": "x" * 2001}, "detail"),
    ],
)
def test_malformed_events_are_rejected(kwargs: dict[str, object], message: str):
    with pytest.raises((TypeError, ValueError), match=message):
        CallTelemetry(**kwargs)  # type: ignore[arg-type]


def phone_view(value: str) -> str:
    payload = _logger().emit(CallTelemetry(event="call.started", caller_phone=value))
    return str(payload["caller_phone"])


def name_view(value: str) -> str:
    payload = _logger().emit(CallTelemetry(event="call.started", caller_name=value))
    return str(payload["caller_name"])
