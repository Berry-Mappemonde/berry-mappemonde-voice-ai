"""Fixed facts and placeholders for the offline Twilio dry-run.

Nothing in this module is a live credential. Hosts use the reserved
``.invalid`` TLD so they cannot be resolved. The official expedition figures
include a conditional departure, 38747 nautical miles and a crew
of 6. The 2026 NAVIGUIDE film is a virtual simulation.
"""

from __future__ import annotations

from voice_ai.offline_pack.facts import DEPARTURE, OFFICIAL_DEPARTURE_DATE

DEPARTURE_DATE = OFFICIAL_DEPARTURE_DATE
DEPARTURE_SPOKEN_EN = DEPARTURE["en"]
DEPARTURE_SPOKEN_FR = DEPARTURE["fr"]
ROUTE_NM = 38747
ROUTE_NM_DISPLAY = "38,747"
CREW = 6
SIMULATION_YEAR = 2026
FILM_NAME = "NAVIGUIDE"
FILM_FRAMING_EN = "2026 virtual simulation"
FILM_FRAMING_FR = "simulation virtuelle de 2026"

# Sum of the 2026 simulation legs. It must not be spoken as the official route.
SIMULATED_APPROACH_NM = 39384

PUBLIC_HOST = "voice-ai.example.invalid"
DEFAULT_WEBSOCKET_URL = f"wss://{PUBLIC_HOST}/ws"
DEFAULT_ACTION_URL = f"https://{PUBLIC_HOST}/twiml/action"
DEFAULT_STATUS_URL = f"https://{PUBLIC_HOST}/twilio/status"
DEFAULT_VOICE_ID = "ELEVENLABS_VOICE_ID_PLACEHOLDER-v4"
SECRET_PLACEHOLDER = "<set-in-dashboard>"

TTS_PROVIDER = "ElevenLabs"
STT_PROVIDER = "Deepgram"
SESSION_INTERRUPTIBLE = "any"
GREETING_INTERRUPTIBLE = "none"
REPORT_INPUT_DURING_AGENT_SPEECH = "none"
ELEVENLABS_TEXT_NORMALIZATION = "off"

LANGUAGE_CODES = frozenset({"en-US", "fr-FR"})
INTERRUPTIBLE_VALUES = frozenset({"none", "dtmf", "speech", "any"})
TTS_PROVIDERS = frozenset({"ElevenLabs", "Google", "Amazon"})
STT_PROVIDERS = frozenset({"Deepgram", "Google"})
NORMALIZATION_VALUES = frozenset({"off", "auto", "on"})
INTEGRATION_MODES = frozenset({"cr", "tac"})

FORBIDDEN_DOMAINS = (
    "escales.naviguide.fr",
    "naviguide.fr",
    "blueintelligence.online",
)

REQUIRED_SPOKEN_EN = (
    "this is an ai voice",
    DEPARTURE_SPOKEN_EN,
    "38747 nautical miles",
    "crew of 6",
    "2026",
    "virtual simulation",
)
REQUIRED_SPOKEN_FR = (
    "voix artificielle",
    DEPARTURE_SPOKEN_FR,
    "38747 milles nautiques",
    "équipage de 6",
    "2026",
    "simulation virtuelle",
)
FORBIDDEN_SPOKEN = (
    "15 may 2026",
    "15 mai 2026",
    str(SIMULATED_APPROACH_NM),
)

SCHEMA = "berry-mappemonde.voice-ai.twilio-config/v1"
INTEGRATION_MODE_ENV = "TWILIO_INTEGRATION_MODE"
DECISION_DATE = "2026-12-08"
DECISION_SOURCE = "docs/VA-7-TAC-vs-CR.md"
STATUS_PARAMETER = "statusCallbackUrl"
