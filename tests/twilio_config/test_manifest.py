"""CR and TAC manifests stay aligned apart from the selected mode."""

from __future__ import annotations

import json
import re

from voice_ai.twilio_config.config import ConversationRelayConfig
from voice_ai.twilio_config.manifest import TacVsCrManifestBuilder
from voice_ai.twilio_config.validate import validate_manifest


def _pair(language: str) -> tuple[dict[str, object], dict[str, object]]:
    builder = TacVsCrManifestBuilder(ConversationRelayConfig.for_language(language))
    return builder.build("cr"), builder.build("tac")


def test_mode_switch_changes_only_selected_mode() -> None:
    cr, tac = _pair("en")
    assert cr["selected_mode"] == "cr"
    assert tac["selected_mode"] == "tac"
    cr_rest = {key: value for key, value in cr.items() if key != "selected_mode"}
    tac_rest = {key: value for key, value in tac.items() if key != "selected_mode"}
    assert cr_rest == tac_rest
    assert cr["twiml"] == tac["twiml"]
    assert validate_manifest(cr).ok
    assert validate_manifest(tac).ok


def test_languages_share_transport_and_keep_official_facts() -> None:
    en_cr, _en_tac = _pair("en")
    fr_cr, fr_tac = _pair("fr")
    assert en_cr["modes"] == fr_cr["modes"] == fr_tac["modes"]
    assert en_cr["official_expedition"] == fr_cr["official_expedition"]
    facts = en_cr["official_expedition"]
    assert isinstance(facts, dict)
    assert facts["departure_date"] == "2027-05-15"
    assert facts["route_nm"] == 38747
    assert facts["route_nm_display"] == "38,747"
    assert facts["crew"] == 6
    assert facts["film_year"] == 2026
    assert facts["film_framing_en"] == "2026 virtual simulation"
    assert facts["film_framing_fr"] == "simulation virtuelle de 2026"
    shared = fr_cr["shared"]
    assert isinstance(shared, dict)
    assert shared["session_language"] == "fr-FR"
    assert shared["secondary_language"] == "en-US"
    assert shared["languages"] == ["en-US", "fr-FR"]
    assert shared["voice_id"] == "ELEVENLABS_VOICE_ID_PLACEHOLDER-v4"
    assert shared["collects_money"] is False
    assert shared["pay_noun"] is False
    assert shared["conversation_orchestrator"] is False
    assert shared["conversation_memory"] is False
    assert shared["signature_header"] == "X-Twilio-Signature"
    decision = en_cr["decision"]
    assert isinstance(decision, dict)
    assert decision["recommendation"] == "cr"
    assert decision["date"] == "2026-12-08"
    assert decision["switch"] == "TWILIO_INTEGRATION_MODE=cr|tac"
    blocked = {item["id"] for item in en_cr["blocked_on_clement"]}  # type: ignore[index]
    assert blocked == {"Q1", "Q2", "Q3"}


def test_tac_is_a_single_env_switch_and_is_not_installed() -> None:
    cr, _tac = _pair("en")
    modes = cr["modes"]
    assert isinstance(modes, dict)
    raw = modes["cr"]
    agent = modes["tac"]
    assert raw["owner"] == "application"
    assert raw["sdk"] is None
    assert agent["owner"] == "TACFastAPIServer"
    assert agent["installed"] is False
    assert agent["sdk"]["installed"] is False
    assert agent["sdk"]["pin"] == "2.6.0"
    assert agent["memory_mode"] == "never"
    assert agent["sms_channel"] is False
    assert agent["conversation_memory_store"] is None
    assert agent["segment_analytics"] is False
    assert agent["server_env"] == {
        "TWILIO_SERVER_HOST": "0.0.0.0",
        "TWILIO_SERVER_PORT": "$PORT",
        "TWILIO_VOICE_PUBLIC_DOMAIN": "voice-ai.example.invalid",
    }
    assert raw["listen"] == agent["listen"] == "0.0.0.0:$PORT"
    assert raw["routes"] == agent["routes"]
    assert set(agent["secret_values"].values()) == {"<set-in-dashboard>"}
    rendered = json.dumps(cr)
    assert re.search(r"\bAC[0-9a-fA-F]{32}\b", rendered) is None
    assert re.search(r"\bSK[0-9a-fA-F]{32}\b", rendered) is None
    lowered = rendered.casefold()
    assert "naviguide.fr" not in lowered
    assert "blueintelligence.online" not in lowered
    assert "39384" not in rendered
