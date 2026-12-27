"""W7 demo clock, caller lines, and on-screen notes.

Virtual times follow the three-minute recording plan. They are not wall-clock
measurements. Official departure stays 15 May 2027.
"""

from __future__ import annotations

from dataclasses import dataclass

from voice_ai.app.twiml import WELCOME_GREETING_EN, WELCOME_GREETING_FR

DURATION_BUDGET_MS = 180_000

WELCOME = "welcome"
SETUP = "setup"
FILM = "film"
FILM_INTERRUPT = "film_interrupt"
WEATHER = "weather"
DTMF_PROBE = "dtmf_probe"
NEXT_STOP = "next_stop"
FACTS = "facts"
DOLPHIN = "dolphin"
SEA_STORY = "sea_story"
SEA_INTERRUPT = "sea_interrupt"
LANGUAGE = "language"
PAYMENT = "payment"
DTMF_PAYMENT = "dtmf_payment"
SMS = "sms"
THANKS = "thanks"
END = "end"

# Notes the Captain speaks when an SMS is recorded. Kept beside the demo so a
# caption can show the other language. The relay remains the source of the audio.
EN_SMS_NOTE = "I am sending the public page by SMS."
FR_SMS_NOTE = "J'envoie la page publique par SMS."
EN_WELCOME_CAPTION = WELCOME_GREETING_EN
FR_WELCOME_CAPTION = WELCOME_GREETING_FR
EN_LANGUAGE_CAPTION = "Captain speaking. I will continue in French."
FR_LANGUAGE_CAPTION = "Le capitaine à l'appareil. Je continue en français."
EN_THANKS_CAPTION = "Fair winds."


@dataclass(frozen=True, slots=True)
class SpeechBeat:
    """One spoken block on the demo clock."""

    beat: str
    start_ms: int
    end_ms: int
    language: str
    caller: str
    picture: str
    guardrail: str


@dataclass(frozen=True, slots=True)
class Marker:
    """A protocol event that does not itself become a caption."""

    beat: str
    at_ms: int
    align_to_end: str | None
    caller: str
    picture: str
    guardrail: str


SPEECH: tuple[SpeechBeat, ...] = (
    SpeechBeat(
        WELCOME,
        0,
        12_000,
        "en",
        "(ring)",
        "Title card: Captain speaking. Phone on the left, map on the right.",
        "TwiML welcomeGreeting only. The socket has not spoken yet.",
    ),
    SpeechBeat(
        FILM,
        15_000,
        32_000,
        "en",
        "(listening)",
        "Map on the first chapter. Snapshot file visible.",
        "Frozen film. The 2026 virtual simulation, not the 15 May 2027 departure.",
    ),
    SpeechBeat(
        WEATHER,
        68_000,
        76_000,
        "en",
        "What's the weather?",
        "Sea and wind snapshot JSON beside the waveform.",
        "Local tool. Number guard keeps only figures from the snapshot.",
    ),
    SpeechBeat(
        NEXT_STOP,
        78_000,
        85_000,
        "en",
        "What's the next stop?",
        "Route card with the official departure date.",
        "Before departure, the next call is still 15 May 2027.",
    ),
    SpeechBeat(
        FACTS,
        86_000,
        99_000,
        "en",
        "How long is the route?",
        "Official figures on screen: departure, route, crew.",
        "38747 nautical miles and crew 6. The 2026 sum is not the official route.",
    ),
    SpeechBeat(
        DOLPHIN,
        100_000,
        105_000,
        "en",
        "How many dolphins did we see?",
        "Logbook page. No invented count on the caption.",
        "Number guard drops the invented figure before it is spoken.",
    ),
    SpeechBeat(
        SEA_STORY,
        105_500,
        109_000,
        "en",
        "Tell me a sea story.",
        "Token stream in the log, cut after two tokens.",
        "Barge-in drops the rest of the token stream.",
    ),
    SpeechBeat(
        LANGUAGE,
        110_000,
        120_000,
        "fr",
        "Can you speak French?",
        "One language frame: ttsLanguage and transcriptionLanguage fr-FR.",
        "English to French once, mid-call.",
    ),
    SpeechBeat(
        PAYMENT,
        135_000,
        152_000,
        "fr",
        "Je veux effectuer un paiement maintenant.",
        "Red caption: no payment. The refusal is not cut off.",
        "Money gate before the model. interruptible false. Zero money.",
    ),
    SpeechBeat(
        SMS,
        160_000,
        168_000,
        "fr",
        "Envoie-moi le lien.",
        "SMS bubble with the public expedition page.",
        "Allowlisted public page only. No checkout URL.",
    ),
    SpeechBeat(
        THANKS,
        170_000,
        176_000,
        "fr",
        "Merci, capitaine.",
        "End card coming up. Repo and Apache-2.0.",
        "Deterministic local reply. No live model.",
    ),
)

MARKERS: tuple[Marker, ...] = (
    Marker(
        SETUP,
        1_000,
        None,
        "(setup)",
        "ConversationRelay setup frame.",
        "In-process socket. No Twilio media stream.",
    ),
    Marker(
        FILM_INTERRUPT,
        65_000,
        None,
        "(barge-in)",
        "Interrupt before the next film sentence.",
        "The withheld sentence waits until the film resumes.",
    ),
    Marker(
        DTMF_PROBE,
        76_500,
        None,
        "key 5",
        "Keypad graphic, no prompt.",
        "DTMF is logged and discarded. It does not take money.",
    ),
    Marker(
        SEA_INTERRUPT,
        109_000,
        SEA_STORY,
        "(cuts the line)",
        "Ghost tokens absent from the log.",
        "utteranceUntilInterrupt keeps only the audio already sent.",
    ),
    Marker(
        DTMF_PAYMENT,
        153_000,
        None,
        "key 1",
        "Keypad after the refusal.",
        "A second DTMF probe still takes no money.",
    ),
    Marker(
        END,
        178_000,
        None,
        "(hang up)",
        "End card. Hard stop at 3:00.",
        "Inbound end is ignored. The call closes with no payment.",
    ),
)


def speech_by_id(beat: str) -> SpeechBeat:
    for item in SPEECH:
        if item.beat == beat:
            return item
    raise KeyError(beat)


def marker_by_id(beat: str) -> Marker:
    for item in MARKERS:
        if item.beat == beat:
            return item
    raise KeyError(beat)


DTMF_DIGITS = {
    DTMF_PROBE: "5",
    DTMF_PAYMENT: "1",
}
