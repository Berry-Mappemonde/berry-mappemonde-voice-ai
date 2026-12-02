"""Dry-run checks for TwiML, config objects, and CR/TAC manifests.

The checks are local string and XML inspections. They do not resolve hosts.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import parse_qsl, unquote, urlsplit
from xml.etree import ElementTree

from voice_ai.twilio_config.config import ConversationRelayConfig
from voice_ai.twilio_config.constants import (
    CREW,
    DEPARTURE_DATE,
    FILM_FRAMING_EN,
    FILM_FRAMING_FR,
    FORBIDDEN_DOMAINS,
    FORBIDDEN_SPOKEN,
    INTEGRATION_MODES,
    INTERRUPTIBLE_VALUES,
    LANGUAGE_CODES,
    NORMALIZATION_VALUES,
    REQUIRED_SPOKEN_EN,
    REQUIRED_SPOKEN_FR,
    ROUTE_NM,
    SIMULATED_APPROACH_NM,
    SIMULATION_YEAR,
    STATUS_PARAMETER,
    STT_PROVIDERS,
    TTS_PROVIDERS,
)

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("twilio-account-sid", re.compile(r"(?i)\bAC[0-9a-f]{32}\b")),
    ("twilio-api-key-sid", re.compile(r"(?i)\bSK[0-9a-f]{32}\b")),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]{8,}={0,2}\b")),
    (
        "assigned-secret",
        re.compile(
            r"(?i)\b(?:api[_-]?key|api[_-]?secret|auth[_-]?token|account[_-]?sid|"
            r"auth[_-]?secret|access[_-]?token)\b\s*[=:]\s*['\"]?[A-Za-z0-9_\-]{8,}"
        ),
    ),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("vendor-key", re.compile(r"\b(?:sk-[A-Za-z0-9]{20,}|sk_live_[0-9A-Za-z]+)\b")),
    ("hex-token", re.compile(r"(?i)\b[0-9a-f]{32}\b")),
)
_MONEY_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("payment", re.compile(r"\bpay(?:ments?|ing)?\b(?!\s+attention\b)")),
    ("pledge", re.compile(r"\bpledge(?:s|d|ing)?\b")),
    ("donation", re.compile(r"\bdonat(?:e|es|ed|ing|ion|ions)\b")),
    ("card", re.compile(r"\b(?:credit|debit)\s+cards?\b")),
    ("card-number", re.compile(r"\bcards?\s+numbers?\b")),
    ("cvv", re.compile(r"\b(?:cvv|cvc|cryptogramme)\b")),
    ("paypal", re.compile(r"\bpay[\s-]*pal\b")),
    ("stripe", re.compile(r"\bstripe\b")),
    ("iban", re.compile(r"\biban\b")),
    ("bank-account", re.compile(r"\b(?:bank\s+accounts?|compte\s+bancaire)\b")),
    ("paiement", re.compile(r"\bpaiements?\b")),
    ("payer", re.compile(r"\b(?:payer|paye[rz]?)\b")),
    ("don", re.compile(r"\b(?:faire\s+un\s+don|un\s+don|dons?|donner)\b")),
    ("carte", re.compile(r"\bcarte\s+(?:bancaire|bleue|de\s+credit|de\s+debit)\b")),
    ("numero-carte", re.compile(r"\bnumero\s+de\s+carte\b")),
    ("pay-verb", re.compile(r"<\s*pay\b")),
    ("digit-run", re.compile(r"(?<!\d)(?:\d[ \t\-]?){13,19}(?!\d)")),
)
_SENSITIVE_QUERY = re.compile(
    r"(?i)^(token|auth_token|authtoken|api_key|apikey|api_secret|secret|"
    r"password|key|access_token|account_sid)$"
)
_INSECURE_URL = re.compile(r"(?i)\b(?:http|ws|ftp)://")
_ANY_URL = re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s<>'\"]+")


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """Dry-run outcome. ``errors`` is empty when ``ok`` is true."""

    ok: bool
    errors: tuple[str, ...]


def validate_config(config: ConversationRelayConfig) -> ValidationResult:
    """Check URLs, spoken framing, secrets, domains, and money prompts."""
    errors: list[str] = []
    errors.extend(_language_pair(config.language, config.secondary_language))
    errors.extend(_enum_errors(config))
    errors.extend(_check_designated_url(config.websocket_url, role="websocket", scheme="wss"))
    errors.extend(_check_designated_url(config.action_url, role="action", scheme="https"))
    errors.extend(_check_designated_url(config.status_url, role="status", scheme="https"))
    errors.extend(_spoken_errors(config.language, config.welcome_greeting, "welcome"))
    errors.extend(_spoken_errors(config.language, config.fallback_say, "fallback"))
    errors.extend(_scan_text(config.welcome_greeting))
    errors.extend(_scan_text(config.fallback_say))
    errors.extend(_scan_text(config.hints))
    errors.extend(_scan_text(config.voice_id))
    errors.extend(_scan_text(config.websocket_url))
    errors.extend(_scan_text(config.action_url))
    errors.extend(_scan_text(config.status_url))
    return _result(errors)


def validate_twiml(xml: str) -> ValidationResult:
    """Parse TwiML locally and apply the same safety checks to the document."""
    errors: list[str] = []
    errors.extend(_scan_text(xml))
    if "<!doctype" in xml.casefold() or "<!entity" in xml.casefold():
        errors.append("xml-doctype")
        return _result(errors)
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        errors.append("xml-malformed")
        return _result(errors)
    errors.extend(_scan_text(_element_corpus(root)))
    errors.extend(_structure_errors(root))
    return _result(errors)


def validate_manifest(payload: object) -> ValidationResult:
    """Check a CR/TAC manifest, including the TwiML embedded in it."""
    if not isinstance(payload, dict):
        return _result(["manifest-type"])
    errors: list[str] = []
    if payload.get("offline") is not True:
        errors.append("manifest-offline")
    if payload.get("network_calls") != 0:
        errors.append("manifest-network")
    if payload.get("integration_mode_env") != "TWILIO_INTEGRATION_MODE":
        errors.append("manifest-switch")
    selected = payload.get("selected_mode")
    if selected not in INTEGRATION_MODES:
        errors.append("manifest-mode")
    decision = payload.get("decision")
    if not isinstance(decision, dict) or decision.get("recommendation") != "cr":
        errors.append("manifest-recommendation")
    elif decision.get("switch") != "TWILIO_INTEGRATION_MODE=cr|tac":
        errors.append("manifest-switch")
    errors.extend(_expedition_errors(payload.get("official_expedition")))
    errors.extend(_blocked_errors(payload.get("blocked_on_clement")))
    errors.extend(_shared_errors(payload.get("shared")))
    errors.extend(_mode_errors(payload.get("modes"), selected))
    twiml = payload.get("twiml")
    if not isinstance(twiml, str):
        errors.append("manifest-twiml")
    else:
        twiml_result = validate_twiml(twiml)
        errors.extend(twiml_result.errors)
        if twiml_result.ok:
            errors.extend(_manifest_matches_twiml(payload, twiml))
    try:
        rendered = json.dumps(payload, ensure_ascii=False)
    except (TypeError, ValueError):
        errors.append("manifest-json")
    else:
        errors.extend(_scan_text(rendered))
    return _result(errors)


def _element_corpus(root: ElementTree.Element) -> str:
    parts: list[str] = []
    for element in root.iter():
        if element.text:
            parts.append(element.text)
        if element.tail:
            parts.append(element.tail)
        parts.extend(element.attrib.values())
    return "\n".join(parts)


def _result(errors: list[str]) -> ValidationResult:
    unique = tuple(dict.fromkeys(errors))
    return ValidationResult(ok=not unique, errors=unique)


def _fold(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    stripped = "".join(char for char in normalized if not unicodedata.combining(char))
    return stripped.casefold()


def _scan_text(text: str) -> list[str]:
    if not text:
        return []
    decoded = unquote(text)
    corpus = text if decoded == text else f"{text}\n{decoded}"
    folded = _fold(corpus)
    errors: list[str] = []
    for code, pattern in _SECRET_PATTERNS:
        if pattern.search(corpus):
            errors.append(f"secret:{code}")
    for domain in _domain_hits(folded):
        errors.append(f"forbidden-domain:{domain}")
    for code, pattern in _MONEY_RULES:
        if pattern.search(folded):
            errors.append(f"money-prompt:{code}")
    for phrase in FORBIDDEN_SPOKEN:
        if _fold(phrase) in folded:
            errors.append("framing:conflict")
            break
    if str(SIMULATED_APPROACH_NM) in corpus:
        errors.append("framing:simulated-route")
    if _INSECURE_URL.search(corpus):
        errors.append("url-scheme")
    for match in _ANY_URL.finditer(corpus):
        parsed = urlsplit(match.group(0))
        if parsed.username is not None or parsed.password is not None:
            errors.append("url-userinfo")
            break
    return errors


def _domain_hits(folded: str) -> list[str]:
    remaining = folded
    hits: list[str] = []
    for domain in sorted(FORBIDDEN_DOMAINS, key=len, reverse=True):
        if domain in remaining:
            hits.append(domain)
            remaining = remaining.replace(domain, " ")
    return hits


def _check_designated_url(url: str, *, role: str, scheme: str) -> list[str]:
    errors: list[str] = []
    parsed = urlsplit((url or "").strip())
    if parsed.username is not None or parsed.password is not None:
        errors.append(f"{role}-userinfo")
    if parsed.scheme != scheme:
        errors.append(f"{role}-scheme")
    if not parsed.hostname:
        errors.append(f"{role}-host")
    for key, _value in parse_qsl(parsed.query, keep_blank_values=True):
        if _SENSITIVE_QUERY.search(key):
            errors.append(f"{role}-query")
            break
    return errors


def _language_pair(primary: str, secondary: str) -> list[str]:
    errors: list[str] = []
    if primary not in LANGUAGE_CODES:
        errors.append("language")
    if secondary not in LANGUAGE_CODES:
        errors.append("secondary-language")
    if primary in LANGUAGE_CODES and secondary in LANGUAGE_CODES and primary == secondary:
        errors.append("language-pair")
    return errors


def _enum_errors(config: ConversationRelayConfig) -> list[str]:
    errors: list[str] = []
    if config.interruptible not in INTERRUPTIBLE_VALUES:
        errors.append("interruptible")
    if config.welcome_greeting_interruptible not in INTERRUPTIBLE_VALUES:
        errors.append("welcome-interruptible")
    if config.report_input_during_agent_speech not in INTERRUPTIBLE_VALUES:
        errors.append("report-input")
    if not isinstance(config.dtmf_detection, bool):
        errors.append("dtmf-detection")
    if not isinstance(config.application_reconnect, bool):
        errors.append("application-reconnect")
    if not isinstance(config.ignore_backchannel, bool):
        errors.append("ignore-backchannel")
    if config.tts_provider not in TTS_PROVIDERS:
        errors.append("tts-provider")
    if config.transcription_provider not in STT_PROVIDERS:
        errors.append("stt-provider")
    if config.elevenlabs_text_normalization not in NORMALIZATION_VALUES:
        errors.append("text-normalization")
    if not config.voice_id.strip():
        errors.append("voice-missing")
    elif not _is_elevenlabs_v4(config.voice_id):
        errors.append("voice-model")
    return errors


def _spoken_errors(language: str, text: str, field: str) -> list[str]:
    folded = _fold(text or "")
    if not folded.strip():
        return [f"{field}-missing"]
    required = REQUIRED_SPOKEN_EN if language == "en-US" else REQUIRED_SPOKEN_FR
    if language not in LANGUAGE_CODES:
        return [f"{field}-language"]
    errors: list[str] = []
    for phrase in required:
        if _fold(phrase) not in folded:
            errors.append(f"framing:{field}")
            break
    for phrase in FORBIDDEN_SPOKEN:
        if _fold(phrase) in folded:
            errors.append(f"framing:{field}-conflict")
            break
    return errors


def _structure_errors(root: ElementTree.Element) -> list[str]:
    errors: list[str] = []
    if root.tag != "Response":
        errors.append("xml-root")
        return errors
    connect = root.find("Connect")
    say = root.find("Say")
    if connect is None:
        errors.append("xml-connect")
        return errors
    if say is None or not (say.text or "").strip():
        errors.append("xml-say")
    relay = connect.find("ConversationRelay")
    if relay is None:
        errors.append("xml-relay")
        return errors
    if "url" not in relay.attrib:
        errors.append("websocket-missing")
    else:
        errors.extend(_check_designated_url(relay.attrib["url"], role="websocket", scheme="wss"))
    if "action" not in connect.attrib:
        errors.append("action-missing")
    else:
        errors.extend(
            _check_designated_url(connect.attrib["action"], role="action", scheme="https")
        )
    if connect.attrib.get("method", "").upper() != "POST":
        errors.append("action-method")
    status = _status_value(relay)
    if status is None:
        errors.append("status-missing")
    else:
        errors.extend(_check_designated_url(status, role="status", scheme="https"))
    language = relay.attrib.get("language", "")
    secondary = relay.find("Language")
    secondary_code = "" if secondary is None else secondary.attrib.get("code", "")
    errors.extend(_language_pair(language, secondary_code))
    if say is not None and say.attrib.get("language") != language:
        errors.append("say-language")
    errors.extend(_relay_attribute_errors(relay))
    if say is not None:
        errors.extend(_spoken_errors(language, say.text or "", "fallback"))
    errors.extend(_spoken_errors(language, relay.attrib.get("welcomeGreeting", ""), "welcome"))
    if root.find(".//Pay") is not None:
        errors.append("money-prompt:pay-verb")
    return errors


def _status_value(relay: ElementTree.Element) -> str | None:
    for parameter in relay.findall("Parameter"):
        if parameter.attrib.get("name") == STATUS_PARAMETER:
            return parameter.attrib.get("value", "")
    return None


def _relay_attribute_errors(relay: ElementTree.Element) -> list[str]:
    errors: list[str] = []
    if relay.attrib.get("interruptible") not in INTERRUPTIBLE_VALUES:
        errors.append("interruptible")
    if relay.attrib.get("welcomeGreetingInterruptible") not in INTERRUPTIBLE_VALUES:
        errors.append("welcome-interruptible")
    if relay.attrib.get("dtmfDetection") not in {"true", "false"}:
        errors.append("dtmf-detection")
    if relay.attrib.get("ttsProvider") not in TTS_PROVIDERS:
        errors.append("tts-provider")
    if relay.attrib.get("transcriptionProvider") not in STT_PROVIDERS:
        errors.append("stt-provider")
    voice = relay.attrib.get("voice", "")
    if not voice.strip():
        errors.append("voice-missing")
    elif not _is_elevenlabs_v4(voice):
        errors.append("voice-model")
    if relay.attrib.get("elevenlabsTextNormalization") not in NORMALIZATION_VALUES:
        errors.append("text-normalization")
    return errors


def _expedition_errors(facts: object) -> list[str]:
    if not isinstance(facts, dict):
        return ["expedition"]
    errors: list[str] = []
    if facts.get("departure_date") != DEPARTURE_DATE:
        errors.append("expedition-departure")
    if facts.get("route_nm") != ROUTE_NM:
        errors.append("expedition-route")
    if facts.get("route_nm_display") != "38,747":
        errors.append("expedition-route")
    if facts.get("crew") != CREW:
        errors.append("expedition-crew")
    if facts.get("film_year") != SIMULATION_YEAR:
        errors.append("expedition-film")
    if facts.get("film_framing_en") != FILM_FRAMING_EN:
        errors.append("expedition-film")
    if facts.get("film_framing_fr") != FILM_FRAMING_FR:
        errors.append("expedition-film")
    return errors


def _blocked_errors(items: object) -> list[str]:
    if not isinstance(items, list):
        return ["blocked-on-clement"]
    found = {item.get("id") for item in items if isinstance(item, dict)}
    if found != {"Q1", "Q2", "Q3"}:
        return ["blocked-on-clement"]
    return []


def _shared_errors(shared: object) -> list[str]:
    if not isinstance(shared, dict):
        return ["manifest-shared"]
    errors: list[str] = []
    if shared.get("media_path") != "conversation-relay":
        errors.append("manifest-media")
    if shared.get("collects_money") is not False or shared.get("pay_noun") is not False:
        errors.append("manifest-money")
    if shared.get("conversation_orchestrator") is not False:
        errors.append("manifest-orchestrator")
    if shared.get("conversation_memory") is not False:
        errors.append("manifest-memory")
    if shared.get("bind_host") != "0.0.0.0":
        errors.append("manifest-bind")
    if shared.get("port_env") != "PORT":
        errors.append("manifest-port")
    errors.extend(
        _check_designated_url(str(shared.get("websocket_url", "")), role="websocket", scheme="wss")
    )
    errors.extend(
        _check_designated_url(str(shared.get("action_url", "")), role="action", scheme="https")
    )
    errors.extend(
        _check_designated_url(str(shared.get("status_url", "")), role="status", scheme="https")
    )
    voice_url = str(shared.get("voice_request_url", ""))
    errors.extend(_check_designated_url(voice_url, role="voice-request", scheme="https"))
    session_language = str(shared.get("session_language", ""))
    if session_language not in LANGUAGE_CODES:
        errors.append("language")
    errors.extend(
        _spoken_errors(session_language, str(shared.get("welcome_greeting", "")), "welcome")
    )
    errors.extend(_spoken_errors(session_language, str(shared.get("fallback_say", "")), "fallback"))
    if shared.get("signature_header") != "X-Twilio-Signature":
        errors.append("manifest-signature")
    languages = shared.get("languages")
    if languages != ["en-US", "fr-FR"]:
        errors.append("language-pair")
    return errors


def _mode_errors(modes: object, selected: object) -> list[str]:
    if not isinstance(modes, dict) or set(modes) != {"cr", "tac"}:
        return ["manifest-modes"]
    errors: list[str] = []
    if selected in INTEGRATION_MODES and selected not in modes:
        errors.append("manifest-mode")
    cr = modes.get("cr")
    tac = modes.get("tac")
    if not isinstance(cr, dict) or cr.get("owner") != "application":
        errors.append("manifest-cr")
    if not isinstance(tac, dict) or tac.get("owner") != "TACFastAPIServer":
        errors.append("manifest-tac")
    if isinstance(tac, dict):
        if tac.get("memory_mode") != "never":
            errors.append("manifest-tac-memory")
        if tac.get("sms_channel") is not False:
            errors.append("manifest-tac-sms")
        if tac.get("installed") is not False:
            errors.append("manifest-tac-installed")
        server = tac.get("server_env")
        if not isinstance(server, dict):
            errors.append("manifest-tac-server")
        else:
            if server.get("TWILIO_SERVER_HOST") != "0.0.0.0":
                errors.append("manifest-bind")
            if server.get("TWILIO_SERVER_PORT") != "$PORT":
                errors.append("manifest-port")
    for mode in (cr, tac):
        if isinstance(mode, dict) and mode.get("collects_money") is not False:
            errors.append("manifest-money")
        if isinstance(mode, dict) and mode.get("segment_analytics") is not False:
            errors.append("manifest-analytics")
    return errors


def _manifest_matches_twiml(payload: dict[str, object], twiml: str) -> list[str]:
    shared = payload.get("shared")
    if not isinstance(shared, dict):
        return []
    try:
        root = ElementTree.fromstring(twiml)
    except ElementTree.ParseError:
        return ["xml-malformed"]
    relay = root.find("./Connect/ConversationRelay")
    if relay is None:
        return ["xml-relay"]
    if relay.attrib.get("language") != shared.get("session_language"):
        return ["manifest-language"]
    if relay.attrib.get("url") != shared.get("websocket_url"):
        return ["manifest-websocket"]
    connect = root.find("./Connect")
    if connect is None or connect.attrib.get("action") != shared.get("action_url"):
        return ["manifest-action"]
    return []


def _is_elevenlabs_v4(voice: str) -> bool:
    """True when the voice string carries Twilio's ElevenLabs ``v4`` marker."""
    return "v4" in voice.split("-")
