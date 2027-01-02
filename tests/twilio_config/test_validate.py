"""Dry-run rejection of secrets, domains, schemes, and money prompts."""

from __future__ import annotations

from dataclasses import replace

from voice_ai.twilio_config.config import FALLBACK_FR, WELCOME_EN, ConversationRelayConfig
from voice_ai.twilio_config.twiml import TwiMLBuilder
from voice_ai.twilio_config.validate import validate_config, validate_twiml


def _sid(prefix: str, nibble: str) -> str:
    return prefix + (nibble * 16)


def test_defaults_pass() -> None:
    for language in ("en", "fr", "en-US", "fr-FR"):
        config = ConversationRelayConfig.for_language(language)
        xml = TwiMLBuilder(config).build()
        assert validate_config(config).ok
        assert validate_twiml(xml).ok


def test_account_sid_api_key_sid_bearer_and_hex_token_are_rejected() -> None:
    base = ConversationRelayConfig.for_language("en")
    cases = (
        ("secret:twilio-account-sid", replace(base, hints=base.hints + " " + _sid("AC", "ab"))),
        ("secret:twilio-api-key-sid", replace(base, voice_id=_sid("SK", "cd") + "-v4")),
        ("secret:bearer", replace(base, hints="Bearer " + ("zz" * 8))),
        ("secret:hex-token", replace(base, fallback_say=base.fallback_say + " " + ("ef" * 16))),
        (
            "secret:assigned-secret",
            replace(base, hints=base.hints + " api_key=" + ("n" * 12)),
        ),
    )
    for code, config in cases:
        config_errors = validate_config(config).errors
        twiml_errors = validate_twiml(TwiMLBuilder(config).build()).errors
        assert code in config_errors
        assert code in twiml_errors


def test_forbidden_domains_and_insecure_urls_are_rejected() -> None:
    base = ConversationRelayConfig.for_language("en")
    domain_cases = (
        (
            "forbidden-domain:naviguide.fr",
            replace(base, status_url="https://naviguide.fr/status"),
        ),
        (
            "forbidden-domain:escales.naviguide.fr",
            replace(base, action_url="https://escales.naviguide.fr/action"),
        ),
        (
            "forbidden-domain:blueintelligence.online",
            replace(base, websocket_url="wss://blueintelligence.online/ws"),
        ),
    )
    for code, config in domain_cases:
        assert code in validate_config(config).errors
        assert code in validate_twiml(TwiMLBuilder(config).build()).errors

    insecure = replace(base, action_url="http://voice-ai.example.invalid/twiml/action")
    assert "action-scheme" in validate_config(insecure).errors
    assert "url-scheme" in validate_twiml(TwiMLBuilder(insecure).build()).errors

    socket_url = replace(base, websocket_url="ws://voice-ai.example.invalid/ws")
    assert "websocket-scheme" in validate_config(socket_url).errors

    userinfo = replace(base, websocket_url="wss://user:pw@voice-ai.example.invalid/ws")
    assert "websocket-userinfo" in validate_config(userinfo).errors
    assert "url-userinfo" in validate_twiml(TwiMLBuilder(userinfo).build()).errors

    query = replace(base, status_url="https://voice-ai.example.invalid/twilio/status?token=abc")
    assert "status-query" in validate_config(query).errors


def test_money_prompts_and_bad_expedition_framing_are_rejected() -> None:
    english = ConversationRelayConfig.for_language("en")
    paypal = replace(english, welcome_greeting=WELCOME_EN + " PayPal")
    assert "money-prompt:paypal" in validate_config(paypal).errors

    pay_verb = replace(english, fallback_say=english.fallback_say + " <Pay>")
    assert "money-prompt:pay-verb" in validate_twiml(TwiMLBuilder(pay_verb).build()).errors

    french = ConversationRelayConfig.for_language("fr")
    paiement = replace(french, fallback_say=FALLBACK_FR + " paiement")
    assert "money-prompt:paiement" in validate_config(paiement).errors

    simulated = replace(english, welcome_greeting=WELCOME_EN.replace("38747", "39384"))
    assert "framing:simulated-route" in validate_config(simulated).errors

    missing_condition = replace(
        english,
        welcome_greeting=WELCOME_EN.replace(", once the boat is financed", ""),
    )
    assert not validate_config(missing_condition).ok

    wrong_year = replace(
        english,
        welcome_greeting=WELCOME_EN.replace("15 May 2027", "15 May 2026"),
    )
    assert "framing:conflict" in validate_config(wrong_year).errors

    missing_voice_model = replace(english, voice_id="ELEVENLABS_VOICE_ID_PLACEHOLDER")
    assert "voice-model" in validate_config(missing_voice_model).errors


def test_malformed_xml_and_doctype_fail_closed() -> None:
    assert validate_twiml("<Response><Connect></Response>").errors == ("xml-malformed",)
    doctype = validate_twiml("<!DOCTYPE foo [<!ENTITY x 'y'>]><Response/>")
    assert "xml-doctype" in doctype.errors
    assert doctype.ok is False


def test_a_document_without_the_status_parameter_fails() -> None:
    xml = TwiMLBuilder(ConversationRelayConfig.for_language("en")).build()
    stripped = xml.replace(
        '<Parameter name="statusCallbackUrl" '
        'value="https://voice-ai.example.invalid/twilio/status" />',
        "",
    )
    assert "status-missing" in validate_twiml(stripped).errors
