"""Build Conversation Relay TwiML for the Captain.

ElevenLabs speaks, Deepgram transcribes. The session starts in ``en-US`` and
offers ``fr-FR``. The WebSocket URL carries a per-call token issued by ``/twiml``.

``/twiml`` accepts an optional ``lang`` query or form value (``en``, ``en-US``,
``fr``, ``fr-FR``, any case). A recognized value selects that welcome line and
makes it the primary ``<Language>``. Omitted, blank, and unrecognized values
keep the existing English document.

Every welcome line says that the Captain is an AI and that the call is
transcribed. ``voice_ai.orchestrator.relay`` repeats that notice to a caller who
interrupts it.

``build_captain_twiml`` is the live Captain document: ElevenLabs v4 bilingual
voices from ``ELEVENLABS_VOICE_ID_EN`` / ``ELEVENLABS_VOICE_ID_FR``, Deepgram
``nova-3-general``, and the maritime STT hints (see ``voice_ai.voice.profile``).
``build_conversation_relay_twiml`` is the older raw-voice-id document.
"""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Mapping
from urllib.parse import parse_qsl, quote, urlsplit
from xml.etree import ElementTree

from starlette.requests import Request
from starlette.websockets import WebSocket

from voice_ai.cost_guard.call_budget import effective_max_call_seconds
from voice_ai.cost_guard.twiml import (
    assert_crew_dial_twiml,
    configured_crew_dial_number,
    is_e164,
)
from voice_ai.voice import profile as voice_profile

AI_DISCLOSURE_EN = "I am an AI, and this call is transcribed."
AI_DISCLOSURE_FR = "Je suis une IA, et cet appel est transcrit."
WELCOME_GREETING_EN = f"Captain speaking. {AI_DISCLOSURE_EN} Welcome aboard Berry-Mappemonde."
WELCOME_GREETING_FR = (
    f"Le capitaine à l'appareil. {AI_DISCLOSURE_FR} Bienvenue à bord de Berry-Mappemonde."
)
# No usable ``lang``: the session opens with the en-US voice and transcription.
WELCOME_GREETING = WELCOME_GREETING_EN
# PSTN two-step menu. Step 1 asks the language, English first, in both languages.
LANGUAGE_MENU_OPTIONS = (
    "Do you want to talk in English? Press 1. "
    "Vous voulez parler en français ? Appuyez sur le 2."
)
# Step 2, in the chosen language only: 1 to chat, 2 for the story.
MENU_OPTIONS_EN = "Speak or press 1 to chat, or say story or press 2."
MENU_OPTIONS_FR = (
    "Parlez ou tapez 1 pour discuter, ou dites récit ou appuyez sur 2."
)
WELCOME_MENU_EN = f"{WELCOME_GREETING_EN} {MENU_OPTIONS_EN}"
WELCOME_MENU_FR = f"{WELCOME_GREETING_FR} {MENU_OPTIONS_FR}"
WELCOME_LANGUAGE_MENU = f"{WELCOME_GREETING_EN} {LANGUAGE_MENU_OPTIONS}"
TTS_PROVIDER = "ElevenLabs"
STT_PROVIDER = "Deepgram"
PRIMARY_LANGUAGE = "en-US"
SECONDARY_LANGUAGE = "fr-FR"
_XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8"?>'
_SESSION_LANGUAGES = frozenset({"en", "fr"})
_CALL_MODES = frozenset({"chat", "story"})
_STORY_DURATIONS = frozenset({"2", "3", "5", "10", "integral"})
CREW_TRANSFER_ACTION = "/twiml/crew-transfer"
CREW_DIAL_RESULT_ACTION = "/twiml/crew-transfer/result"
_CREW_DIAL_TIMEOUT_SECONDS = 20
_MIN_CREW_CONVERSATION_SECONDS = 30


VOICE_ID_EN_ENV = "ELEVENLABS_VOICE_ID_EN"
VOICE_ID_FR_ENV = "ELEVENLABS_VOICE_ID_FR"
LEGACY_VOICE_ID_ENV = "ELEVENLABS_VOICE_ID"
PUBLIC_BASE_URL_ENV = "PUBLIC_BASE_URL"
PSTN_WELCOME_MENU_NUMBER_ENV = "PSTN_WELCOME_MENU_NUMBER"
_VOICE_SETTING_ENVS = (
    ("ELEVENLABS_STABILITY", "stability"),
    ("ELEVENLABS_SIMILARITY", "similarity"),
    ("ELEVENLABS_SPEED", "speed"),
)


def conversation_relay_websocket_url(request: Request, token: str) -> str:
    """Return ``ws(s)://<public host>/ws?token=...`` for this call."""
    configured = _env(PUBLIC_BASE_URL_ENV)
    if configured:
        return _configured_websocket_url(configured, token)
    safe_token = quote(token, safe="")
    scheme = "wss" if request.url.scheme == "https" else "ws"
    return f"{scheme}://{request.url.netloc}/ws?token={safe_token}"


def _configured_websocket_url(configured: str, token: str) -> str:
    return f"{_configured_websocket_endpoint(configured)}?token={quote(token, safe='')}"


def _configured_websocket_endpoint(configured: str) -> str:
    base = configured.rstrip("/")
    if "://" not in base:
        base = f"https://{base}"
    parsed = urlsplit(base)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    prefix = parsed.path.rstrip("/")
    return f"{scheme}://{parsed.netloc}{prefix}/ws"


def signed_relay_url(websocket: WebSocket) -> str:
    """Use the configured public endpoint and preserve the exact signed query."""
    configured = _env(PUBLIC_BASE_URL_ENV)
    if not configured:
        return str(websocket.url)
    endpoint = _configured_websocket_endpoint(configured)
    query = websocket.url.query
    return f"{endpoint}?{query}" if query else endpoint


def load_captain_voices() -> voice_profile.BilingualCaptainVoices:
    """Load the v4 bilingual profiles.

    English: ``ELEVENLABS_VOICE_ID_EN``, else ``ELEVENLABS_VOICE_ID``.
    French: ``ELEVENLABS_VOICE_ID_FR``, else the English voice id above, so a
    configured English voice is never paired with the French placeholder.
    """
    voices = voice_profile.load_bilingual_voices()
    english_id = _env(VOICE_ID_EN_ENV) or _env(LEGACY_VOICE_ID_ENV)
    english = voices.english
    if english_id and not _env(VOICE_ID_EN_ENV):
        english = dataclasses.replace(english, voice_id=english_id)
    french = voices.french
    if english_id and not _env(VOICE_ID_FR_ENV):
        french = dataclasses.replace(french, voice_id=english_id)
    return voice_profile.BilingualCaptainVoices(english=english, french=french)


def resolve_twiml_lang(lang: str | None) -> str | None:
    """Return ``en`` or ``fr`` for a ``/twiml`` ``lang`` value.

    Surrounding whitespace is ignored. ``en-US``, ``FR-fr``, ``fr_FR``, and any
    case are accepted. ``None``, a blank value, and any other tag return
    ``None``, which keeps the existing ``en-US`` document.
    """
    if not isinstance(lang, str):
        return None
    token = lang.strip().replace("_", "-")
    if not token:
        return None
    primary = token.split("-", 1)[0].casefold()
    if primary in _SESSION_LANGUAGES:
        return primary
    return None


def _first_form_field(body: bytes, name: str) -> str | None:
    try:
        text = body.decode("utf-8")
    except UnicodeError:
        return None
    for key, value in parse_qsl(text, keep_blank_values=True):
        if key == name:
            return value
    return None


async def lang_from_request(request: Request) -> str | None:
    """Read ``lang`` from the query string, otherwise from the form body.

    A non-blank query value wins, including when it is unrecognized. A blank
    query value falls through to the form. The return value is ``en``, ``fr``,
    or ``None`` for the existing English document.
    """
    query = request.query_params.get("lang")
    if isinstance(query, str) and query.strip():
        return resolve_twiml_lang(query)
    return resolve_twiml_lang(_first_form_field(await request.body(), "lang"))


def call_parameters(values: Mapping[str, object]) -> dict[str, str]:
    """Normalize the supported preferences and discard unrelated parameters."""
    params = {}
    lang = values.get("lang")
    if isinstance(lang, str) and (language := resolve_twiml_lang(lang)):
        params["lang"] = language
    mode = values.get("mode")
    if isinstance(mode, str) and mode in _CALL_MODES:
        params["mode"] = mode
    duration = values.get("duration")
    if mode == "story" and isinstance(duration, str) and duration in _STORY_DURATIONS:
        params["duration"] = duration
    return params


async def call_parameters_from_request(request: Request) -> dict[str, str]:
    """Read call preferences from query values and form fields."""
    body = await request.body()
    values = {}
    for key in ("lang", "mode", "duration"):
        query = request.query_params.get(key)
        values[key] = query if query and query.strip() else _first_form_field(body, key)
    return call_parameters(values)


def configured_welcome_menu_number() -> str | None:
    """Return the ``PSTN_WELCOME_MENU_NUMBER`` setting, or ``None`` unless it is E.164."""
    number = _env(PSTN_WELCOME_MENU_NUMBER_ENV)
    return number if is_e164(number) else None


def use_pstn_welcome_menu(
    *,
    called: object,
    caller: object,
    mode: str | None,
    call_type: object = None,
) -> bool:
    """True when this inbound PSTN call should wait for the DTMF welcome menu.

    The menu is only for the ``PSTN_WELCOME_MENU_NUMBER`` setting when ``mode`` is
    absent. ``/call`` always sends ``mode``, and every other number keeps the direct
    start. So does every call when the setting is blank or not E.164.
    """

    if mode is not None or call_type not in (None, "PSTN"):
        return False
    return (
        isinstance(called, str)
        and called == configured_welcome_menu_number()
        and isinstance(caller, str)
        and is_e164(caller)
    )


def welcome_greeting(lang: str | None, *, menu: bool = False) -> str:
    """The first words of a call for a resolved ``lang`` (``en``, ``fr``, or ``None``).

    A menu call with no language yet starts at step 1, the bilingual language
    question. With a resolved language it starts at step 2, in that language only.
    """
    if menu:
        if lang == "fr":
            return WELCOME_MENU_FR
        if lang == "en":
            return WELCOME_MENU_EN
        return WELCOME_LANGUAGE_MENU
    if lang == "fr":
        return WELCOME_GREETING_FR
    return WELCOME_GREETING_EN if lang == "en" else WELCOME_GREETING


def call_seconds(params: Mapping[str, str], baseline: float) -> int:
    """Resolve the same hangup budget for the WebRTC page and the relay."""
    duration = params.get("duration")
    if duration == "integral":
        return effective_max_call_seconds(mode="full", floor_seconds=int(baseline))
    if duration is not None:
        return effective_max_call_seconds(target_minutes=int(duration), floor_seconds=int(baseline))
    return effective_max_call_seconds(floor_seconds=int(baseline))


def build_captain_twiml(
    *,
    websocket_url: str,
    lang: str | None = None,
    mode: str | None = None,
    duration: str | None = None,
    crew_transfer: bool = False,
    called: str | None = None,
    caller: str | None = None,
) -> str:
    """Return the live Captain TwiML built from the v4 bilingual voice profile.

    A recognized ``lang`` selects that welcome line, the primary
    ``<ConversationRelay>`` language, and the primary ``<Language>``. The other
    language stays on the following ``<Language>`` element. The validated call
    preferences are forwarded in Twilio's ``setup.customParameters``.

    A mode-less inbound call to ``PSTN_WELCOME_MENU_NUMBER`` hears the two-step
    menu: step 1 chooses the language (1 English, 2 French), then step 2 chooses
    chat or story in that language (1 chat, 2 story). ``/call`` passes ``mode``
    and keeps the direct greeting.
    """
    profiles = load_captain_voices()
    params = call_parameters({"lang": lang, "mode": mode, "duration": duration})
    code = params.get("lang")
    menu = use_pstn_welcome_menu(called=called, caller=caller, mode=params.get("mode"))
    if code == "fr":
        primary, secondary = profiles.french, profiles.english
    else:
        primary, secondary = profiles.english, profiles.french
    attributes = voice_profile.conversation_relay_attributes(
        websocket_url=websocket_url,
        profiles=profiles,
        welcome_greeting=welcome_greeting(code, menu=menu),
    )
    attributes["language"] = primary.locale
    attributes["voice"] = primary.voice_attribute()
    if menu:
        # A nested French voice alone leaves the first transcript English-only.
        attributes["transcriptionLanguage"] = "multi"
        attributes["reportInputDuringAgentSpeech"] = "any"
        attributes["partialPrompts"] = "true"
    response = ElementTree.Element("Response")
    connect = ElementTree.SubElement(response, "Connect")
    if crew_transfer:
        connect.set("action", CREW_TRANSFER_ACTION)
    relay = ElementTree.SubElement(connect, "ConversationRelay", attributes)
    for profile in (primary, secondary):
        ElementTree.SubElement(relay, "Language", voice_profile.language_attributes(profile))
    for name, value in params.items():
        ElementTree.SubElement(relay, "Parameter", {"name": name, "value": value})
    body = ElementTree.tostring(response, encoding="unicode", short_empty_elements=True)
    return _XML_DECLARATION + body


def build_crew_dial_twiml(*, caller_id: str, remaining_seconds: int) -> str | None:
    """Build the only permitted live transfer using the configured destination."""
    number = configured_crew_dial_number()
    time_limit = remaining_seconds - _CREW_DIAL_TIMEOUT_SECONDS
    if number is None or not is_e164(caller_id) or time_limit < _MIN_CREW_CONVERSATION_SECONDS:
        return None
    response = ElementTree.Element("Response")
    crew_dial_element = ElementTree.SubElement(
        response,
        "Dial",
        {
            "action": CREW_DIAL_RESULT_ACTION,
            "callerId": caller_id,
            "timeout": str(_CREW_DIAL_TIMEOUT_SECONDS),
            "answerOnBridge": "true",
            "timeLimit": str(time_limit),
        },
    )
    ElementTree.SubElement(crew_dial_element, "Number").text = number
    xml = _XML_DECLARATION + ElementTree.tostring(response, encoding="unicode")
    assert_crew_dial_twiml(xml)
    return xml


def build_crew_hangup_twiml(
    *, unavailable: bool = False, goodbye: str = "", language: str = "en"
) -> str:
    response = ElementTree.Element("Response")
    if goodbye:
        locale = "fr-FR" if language.startswith("fr") else "en-US"
        ElementTree.SubElement(response, "Say", {"language": locale}).text = goodbye
    if unavailable:
        ElementTree.SubElement(response, "Say", {"language": "en-US"}).text = (
            "The crew is not available right now. Please call again later."
        )
        ElementTree.SubElement(response, "Say", {"language": "fr-FR"}).text = (
            "L'équipage n'est pas disponible pour le moment. Rappelez plus tard."
        )
    ElementTree.SubElement(response, "Hangup")
    return _XML_DECLARATION + ElementTree.tostring(response, encoding="unicode")


def captain_twiml_problems() -> list[str]:
    """Name every setting that would break or degrade the live Captain TwiML.

    Messages name the setting and never include its value. An empty list means
    ``build_captain_twiml`` succeeds with the current environment.
    """
    problems: list[str] = []
    for name in (VOICE_ID_EN_ENV, VOICE_ID_FR_ENV, LEGACY_VOICE_ID_ENV):
        raw = _env(name)
        if raw and not _is_voice_id(raw):
            problems.append(f"{name} is not an ElevenLabs voice id (8 to 40 letters or digits)")
    if not _env(VOICE_ID_EN_ENV) and not _env(LEGACY_VOICE_ID_ENV):
        problems.append(
            f"{VOICE_ID_EN_ENV} and {LEGACY_VOICE_ID_ENV} are both unset, "
            "so calls would use a placeholder voice"
        )
    model = _env("ELEVENLABS_MODEL").casefold() or voice_profile.DEFAULT_MODEL
    if model not in voice_profile.V4_MODELS:
        problems.append("ELEVENLABS_MODEL must be v4 or v4_turbo")
    for name, field in _VOICE_SETTING_ENVS:
        raw = _env(name)
        if not raw:
            continue
        try:
            settings = voice_profile.VoiceSettings(**{field: float(raw)})
        except (TypeError, ValueError):
            problems.append(f"{name} is not a number inside the Conversation Relay range")
            continue
        if field == "speed" and abs(settings.speed - 1.0) > 1e-9:
            problems.append(f"{name} must be 1.0 for ElevenLabs v4")
    problems.extend(_public_base_url_problems())
    if not problems:
        try:
            build_captain_twiml(websocket_url="wss://voice.invalid/ws?token=probe")
        except (TypeError, ValueError) as exc:
            problems.append(f"the ElevenLabs voice profile cannot be built ({exc})")
    if _env(PSTN_WELCOME_MENU_NUMBER_ENV) and configured_welcome_menu_number() is None:
        problems.append(
            f"{PSTN_WELCOME_MENU_NUMBER_ENV} is not an E.164 number, so calls skip the menu"
        )
    return problems


def _public_base_url_problems() -> list[str]:
    configured = _env(PUBLIC_BASE_URL_ENV)
    if not configured:
        return [f"{PUBLIC_BASE_URL_ENV} is unset; Twilio needs an https:// origin"]
    placeholder = voice_profile.BilingualCaptainVoices(
        english=voice_profile.CaptainVoiceProfile(
            lang="en", voice_id=voice_profile.PLACEHOLDER_VOICE_ID_EN
        ),
        french=voice_profile.CaptainVoiceProfile(
            lang="fr", voice_id=voice_profile.PLACEHOLDER_VOICE_ID_FR
        ),
    )
    try:
        voice_profile.conversation_relay_attributes(
            websocket_url=_configured_websocket_url(configured, "probe"),
            profiles=placeholder,
        )
    except (TypeError, ValueError):
        return [f"{PUBLIC_BASE_URL_ENV} must be an https:// origin with a host and no credentials"]
    return []


def _is_voice_id(value: str) -> bool:
    try:
        voice_profile.CaptainVoiceProfile(lang="en", voice_id=value)
    except ValueError:
        return False
    return True


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def build_conversation_relay_twiml(
    *,
    websocket_url: str,
    voice_id: str | None = None,
    lang: str | None = None,
) -> str:
    """Return TwiML that connects the call to ``websocket_url``.

    This is the older single-voice document. A recognized ``lang`` selects the
    welcome line and which language is primary. Omitted, blank, and unrecognized
    values keep ``en-US`` and the English welcome line.
    """
    code = resolve_twiml_lang(lang)
    if code == "fr":
        primary = SECONDARY_LANGUAGE
        secondary = PRIMARY_LANGUAGE
    else:
        primary = PRIMARY_LANGUAGE
        secondary = SECONDARY_LANGUAGE
    response = ElementTree.Element("Response")
    connect = ElementTree.SubElement(response, "Connect")
    attributes = {
        "url": websocket_url,
        "welcomeGreeting": welcome_greeting(code),
        "language": primary,
        "ttsProvider": TTS_PROVIDER,
        "transcriptionProvider": STT_PROVIDER,
        "applicationReconnect": "true",
    }
    if voice_id:
        attributes["voice"] = voice_id
    relay = ElementTree.SubElement(connect, "ConversationRelay", attributes)
    language = {
        "code": secondary,
        "ttsProvider": TTS_PROVIDER,
        "transcriptionProvider": STT_PROVIDER,
    }
    if voice_id:
        language["voice"] = voice_id
    ElementTree.SubElement(relay, "Language", language)
    body = ElementTree.tostring(response, encoding="unicode", short_empty_elements=True)
    return _XML_DECLARATION + body
