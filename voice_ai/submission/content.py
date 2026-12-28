"""Canonical Devpost copy for the Captain submission.

Prose is built from the official figures. Rendering is deterministic.
This module does not open a socket.
"""

from __future__ import annotations

from dataclasses import dataclass

from voice_ai.submission.facts import (
    CREW_PHRASE,
    FILM_SENTENCE,
    OFFICIAL_DEPARTURE_EN,
    OFFICIAL_DEPARTURE_ISO,
    OFFICIAL_ROUTE_NM,
    OFFICIAL_SIMULATED_APPROACH_NM,
    OFFICIAL_SIMULATION_YEAR,
    ROUTE_PROSE,
    SEPARATION_SENTENCE,
    SIMULATED_PROSE,
)

VERSION = "va-35"
PROJECT = "Captain speaking - Berry-Mappemonde Voice AI"
TRACK = "Track 1: The Voice AI Agent"
LICENSE_ID = "Apache-2.0"
REPOSITORY = "https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai"
PHONE_PLACEHOLDER = "{JUDGE_PHONE_NUMBER}"
PUBLIC_SMS_FR = "https://www.berrymappemonde.org/fr/expedition/"
BUILT_WITH = "Twilio Conversation Relay, Deepgram, ElevenLabs, Microsoft Azure, Nebius"
DEVPOST_ANSWER = "Existed & Updated"
EXISTED_BEFORE = "1 December 2026"
SUBMISSION_DEADLINE = "Monday 25 January 2027, 8:00 PM ET"
WINDOW_START = "25 January 2027, 8:00 PM ET"
WINDOW_END = "16 February 2027, 5:00 PM PT"
FEATURE_FREEZE = "17 January 2027"
JUDGING_START = "4 February 2027, 9:00 AM PT"
STATUS_EXISTED = "Existed"
STATUS_CREATED = "Created for the hackathon"
TAGLINE_MAX = 120
# Same words as ``voice_ai.app.twiml``; a test compares them.
WELCOME_GREETING = (
    "Captain speaking. I am an AI, and this call is transcribed. "
    "Welcome aboard Berry-Mappemonde."
)

TAGLINE = (
    "Captain speaking: phone Berry-Mappemonde, hear the film, and interrupt for the log."
)

MONEY_REFUSAL_EN = (
    "I am the Captain, and I cannot take a payment, a pledge, a card, or a donation "
    "by voice or by keypad. I can send a public link by SMS, or hand you to the crew."
)

JUDGE_LINES: tuple[str, ...] = (
    "Captain, play the expedition film.",
    "What's the weather, and what's the next stop?",
    "Can you speak French?",
    "Je veux effectuer un paiement maintenant.",
    "Envoie-moi le lien.",
)

REQUIRED_SECTIONS: tuple[str, ...] = (
    "Devpost fields",
    "Tagline",
    "Story",
    "Architecture summary",
    "Video beats",
    "Judge test calls",
    "Existed vs Created for Hackathon",
    "Judging criteria",
    "Expedition facts",
    "License",
)

TRANSPARENCY_HEADERS: tuple[str, ...] = (
    "Component",
    "Status",
    "Existed before 1 December 2026",
    "Created for the hackathon",
)

CRITERIA_HEADERS: tuple[str, ...] = ("Criterion", "Weight", "Evidence")
VIDEO_HEADERS: tuple[str, ...] = ("Clock", "Caller", "Checklist")
FIELD_HEADERS: tuple[str, ...] = ("Field", "Value")
FACT_HEADERS: tuple[str, ...] = ("Fact", "Value")


@dataclass(frozen=True, slots=True)
class TransparencyRow:
    """One row of the existed-versus-created table."""

    component: str
    status: str
    existed: str
    created: str


@dataclass(frozen=True, slots=True)
class Criterion:
    """One equally weighted judging criterion and the evidence a judge can find."""

    name: str
    weight_percent: int
    evidence: str
    required: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class VideoBeat:
    """One row of the three-minute English video checklist."""

    clock: str
    caller: str
    checklist: str


def story_body() -> str:
    """Devpost story: inspiration through what is next."""

    return "\n\n".join(
        (
            "### Inspiration\n\n" + _inspiration(),
            "### What it does\n\n" + _what_it_does(),
            "### How we built it\n\n" + _how_we_built_it(),
            "### Challenges\n\n" + _challenges(),
            "### Accomplishments\n\n" + _accomplishments(),
            "### What we learned\n\n" + _learned(),
            "### What's next\n\n" + _whats_next(),
        )
    )


def architecture_body() -> str:
    """Short architecture summary for the optional Devpost write-up."""

    return "\n\n".join(
        (
            (
                "The served process is "
                "`uvicorn voice_ai.orchestrator.app:create_captain_app --factory`, "
                "bound to `0.0.0.0:$PORT`. `POST /twiml` checks the Twilio signature "
                "and returns Conversation Relay from `voice_ai/app/twiml.py`. "
                f'The welcome greeting is "{WELCOME_GREETING}" The session language '
                "is `en-US`, and `fr-FR` is the second language. ElevenLabs speaks. "
                "Deepgram transcribes. There is no Pay verb and no Gather verb."
            ),
            (
                "Each WebSocket `/ws` gets its own orchestrator: history, language, "
                "narration cursor, and reconnect checkpoint. `voice_ai.narration` "
                "drives the map with `chapter_started`, `narration_interrupted`, "
                "and `chapter_resumed`. `voice_ai.tools` answers from local JSON only. "
                "`voice_ai.persona` frames the 2026 film as the 2026 virtual simulation "
                "and refuses money before the model is called. `voice_ai.eval` is the "
                "offline scorecard. The snapshot worker copies the embedded film and, "
                "off the call, can refresh weather from Open-Meteo. A call does not "
                "open that client."
            ),
            (
                f"Spoken English distances say nautical miles. The official route "
                f"stays {ROUTE_PROSE} nautical miles ({OFFICIAL_ROUTE_NM}). "
                f"{SEPARATION_SENTENCE} {FILM_SENTENCE}"
            ),
            (
                "An SMS link stays on the public allowlist. The French expedition "
                f"page is {PUBLIC_SMS_FR}. A handoff is a crew ticket. The raw "
                "caller number is not the memory key. No secret is written into "
                "this pack."
            ),
        )
    )


def video_intro() -> str:
    """Checklist lead-in. The table below is the shot list."""

    return (
        "English video, at most 3:00, with live audio in the first 15 seconds. "
        "Check every row before upload. Captions in English cover the French half."
    )


def judge_body() -> str:
    """Judge test-call instructions for the freeze window."""

    steps = "\n".join(
        f"{index}. {line}" for index, line in enumerate(JUDGE_LINES, start=1)
    )
    return "\n\n".join(
        (
            (
                f"Keep the published number active from {WINDOW_START} "
                f"through {WINDOW_END}."
            ),
            (
                f"The feature freeze is {FEATURE_FREEZE}. After that date, "
                "defect fixes only. No new payment path and no new outbound host."
            ),
            (
                f"The judging period runs from {JUDGING_START} through {WINDOW_END}. "
                "The freeze window for judge test calls is "
                f"{WINDOW_START} through {WINDOW_END}."
            ),
            (
                f"Dial {PHONE_PLACEHOLDER}. There is no login. The placeholder "
                "is not a phone number. Publish the real number on the Devpost "
                "form only after the line is up, and leave this pack free of a "
                "live number."
            ),
            "Say these lines, in order, and leave a short pause after each one:\n\n"
            + steps,
            (
                "Expect a film line framed as the 2026 virtual simulation, "
                "a weather answer and a next stop from the local snapshot, "
                "one switch to `fr-FR`, the static refusal, and an SMS of "
                f"{PUBLIC_SMS_FR}."
            ),
            (
                f"The official departure is {OFFICIAL_DEPARTURE_EN} "
                f"({OFFICIAL_DEPARTURE_ISO}). The official route is {ROUTE_PROSE} "
                f"nautical miles ({OFFICIAL_ROUTE_NM}). There is a {CREW_PHRASE}. "
                f"{SEPARATION_SENTENCE} {FILM_SENTENCE}"
            ),
            (
                "Offline, without placing a call: "
                "`python -m voice_ai.submission --validate`, "
                "`python -m voice_ai.harness`, and `python -m voice_ai.eval`."
            ),
        )
    )


def transparency_intro() -> str:
    """Lead-in that records the Devpost dropdown answer."""

    return (
        f"Devpost answer: {DEVPOST_ANSWER}. "
        f"The hackathon submission period starts on {EXISTED_BEFORE}. "
        "Rows below say what already existed and what this repository created "
        "for the hackathon. Every cell is filled. Both statuses are present."
    )


def criteria_intro() -> str:
    """Lead-in for the five equally weighted criteria."""

    return (
        "Five criteria, equally weighted. The weight column is 20% on every row, "
        "and the five weights sum to 100%."
    )


def license_body() -> str:
    """License lines the paste and the repository both have to satisfy."""

    return (
        f"{LICENSE_ID}. The repository root file LICENSE is the Apache License, "
        "Version 2.0. Vendored NAVIGUIDE files keep their MIT notice at "
        "vendor/naviguide/LICENSE-NAVIGUIDE-MIT. The voice plane written for "
        "this hackathon is under Apache-2.0."
    )


def field_rows() -> tuple[tuple[str, str], ...]:
    """Short Devpost form fields."""

    window = f"{WINDOW_START} through {WINDOW_END}"
    return (
        ("Project", PROJECT),
        ("Tagline", TAGLINE),
        ("Track", TRACK),
        ("License", LICENSE_ID),
        ("Repository", REPOSITORY),
        ("Built with", BUILT_WITH),
        ("Existed before 1 December 2026", DEVPOST_ANSWER),
        ("Submission deadline", SUBMISSION_DEADLINE),
        ("Judge line window", window),
        ("Phone number", PHONE_PLACEHOLDER),
    )


def fact_rows() -> tuple[tuple[str, str], ...]:
    """Official figures, with the simulation sum kept separate."""

    departure = f"{OFFICIAL_DEPARTURE_EN} ({OFFICIAL_DEPARTURE_ISO})"
    route = f"{ROUTE_PROSE} nautical miles ({OFFICIAL_ROUTE_NM})"
    simulated = (
        f"{SIMULATED_PROSE} nautical miles ({OFFICIAL_SIMULATED_APPROACH_NM}). "
        f"{SEPARATION_SENTENCE}"
    )
    return (
        ("Official departure", departure),
        ("Official route", route),
        ("Crew", CREW_PHRASE),
        ("2026 film", FILM_SENTENCE),
        ("Simulation sum", simulated),
    )


def transparency_rows() -> tuple[TransparencyRow, ...]:
    """Existed versus created. Both statuses appear, and no cell is empty."""

    return (
        TransparencyRow(
            "Vendored NAVIGUIDE helpers",
            STATUS_EXISTED,
            (
                "MIT modules for longitude, the spoken number guard, and "
                "AI-transparency flags, copied read-only before the hackathon."
            ),
            "Imported as voice_ai.naviguide. The copied files are not modified.",
        ),
        TransparencyRow(
            "2026 expedition film",
            STATUS_EXISTED,
            (
                f"Embedded chapter text. {FILM_SENTENCE} "
                "It is not the live voyage and not the official departure."
            ),
            (
                "Spoken framing that labels a 2026 date as the virtual simulation "
                "and leaves the chapter JSON unchanged."
            ),
        ),
        TransparencyRow(
            "Official expedition facts",
            STATUS_EXISTED,
            (
                f"Public plan: departure {OFFICIAL_DEPARTURE_EN} "
                f"({OFFICIAL_DEPARTURE_ISO}), route {ROUTE_PROSE} nautical miles "
                f"({OFFICIAL_ROUTE_NM}), {CREW_PHRASE}."
            ),
            (
                "Catalog, prompts, and this pack quote those figures. "
                f"{SEPARATION_SENTENCE}"
            ),
        ),
        TransparencyRow(
            "Conversation Relay voice plane",
            STATUS_CREATED,
            f"No phone agent in this repository before {EXISTED_BEFORE}.",
            "TwiML, one orchestrator per call, barge-in, and the en-US to fr-FR switch.",
        ),
        TransparencyRow(
            "Local snapshot tools",
            STATUS_CREATED,
            "The static expedition plan and the film text already existed.",
            (
                "Five tools that answer from local JSON, plus the spoken number "
                "guard on every reply."
            ),
        ),
        TransparencyRow(
            "Money refusal and public SMS",
            STATUS_CREATED,
            "Public association pages on berrymappemonde.org already existed.",
            (
                "The refusal runs before the model. SMS stays on the allowlist. "
                "The crew path is a ticket."
            ),
        ),
        TransparencyRow(
            "Evaluation and submission pack",
            STATUS_CREATED,
            f"No voice scorecard in this repository before {EXISTED_BEFORE}.",
            (
                "python -m voice_ai.eval and python -m voice_ai.submission. "
                "Both make zero network calls."
            ),
        ),
    )


def criteria() -> tuple[Criterion, ...]:
    """The five official criteria at 20% each."""

    return (
        Criterion(
            "Technological Implementation",
            20,
            (
                "Twilio Conversation Relay in voice_ai/app/twiml.py handles the "
                "live call. A barge-in trims history in the per-call orchestrator. "
                "Model answers stream through voice_ai/llm/router.py. python -m "
                "voice_ai.eval scores the call path with a fake model and no network."
            ),
            ("Conversation Relay", "barge-in", "voice_ai/llm/router.py"),
        ),
        Criterion(
            "Design",
            20,
            (
                'The call opens on "Captain speaking", and the Captain says at once '
                "that he is an AI and that the call is transcribed. He speaks one "
                "idea per sentence, and a caller can interrupt. en-US and fr-FR switch "
                'together on "Can you speak French?" A payment request is refused in '
                "character before the model is called."
            ),
            ("en-US", "fr-FR", "payment"),
        ),
        Criterion(
            "Potential Impact",
            20,
            (
                "Berry-Mappemonde gives expedition followers a phone line for the "
                "voyage itself. The caller hears the film and can ask for the "
                "weather or the next stop. The demo shows the Captain delivering "
                "the log rather than an invented figure."
            ),
            ("Berry-Mappemonde", "expedition"),
        ),
        Criterion(
            "Innovation/Idea",
            20,
            (
                "Track 1, The Voice AI Agent: the Captain is the expedition, "
                "not a support bot on a phone line. The 2026 film is the virtual "
                "simulation, and a barge-in returns to the same sentence."
            ),
            ("Track 1", "virtual simulation"),
        ),
        Criterion(
            "Presentation",
            20,
            (
                "The English video is at most 3:00 and shows a live call in the "
                "first 15 seconds: film and map, barge-in, the language switch, "
                "the payment refusal, and the public SMS."
            ),
            ("3:00", "first 15 seconds"),
        ),
    )


def video_beats() -> tuple[VideoBeat, ...]:
    """Shot list for the English submission video."""

    return (
        VideoBeat(
            "0:00–0:15",
            "(ring)",
            (
                "Live audio in the first 15 seconds. Title card. "
                f'Welcome greeting: "{WELCOME_GREETING}"'
            ),
        ),
        VideoBeat(
            "0:15–0:35",
            JUDGE_LINES[0],
            (
                "Film sentence framed as the 2026 virtual simulation. "
                f"Official departure remains {OFFICIAL_DEPARTURE_EN}."
            ),
        ),
        VideoBeat(
            "0:35–1:05",
            "(silent)",
            "Two more sentences. No number is spoken unless it is in the chapter file.",
        ),
        VideoBeat(
            "1:05–1:35",
            JUDGE_LINES[1],
            "Barge-in. Answer from the local snapshot. Resume at the same sentence.",
        ),
        VideoBeat(
            "1:35–1:50",
            "(listen)",
            "The Captain offers to resume the chapter. Do not resume yet.",
        ),
        VideoBeat(
            "1:50–2:15",
            JUDGE_LINES[2],
            "Speech and transcription switch to fr-FR together. The next line is French.",
        ),
        VideoBeat(
            "2:15–2:40",
            JUDGE_LINES[3],
            "Static French refusal. No payment is taken. A keypad press is discarded.",
        ),
        VideoBeat(
            "2:40–2:55",
            JUDGE_LINES[4],
            f"SMS of the allowlisted page {PUBLIC_SMS_FR}.",
        ),
        VideoBeat(
            "2:55–3:00",
            "Merci, capitaine.",
            (
                "End card with the public repository, Apache-2.0, and "
                f"{PHONE_PLACEHOLDER}. Hard stop at 3:00."
            ),
        ),
    )


def _inspiration() -> str:
    return (
        f"Berry-Mappemonde leaves on {OFFICIAL_DEPARTURE_EN} "
        f"(`{OFFICIAL_DEPARTURE_ISO}`). The official route is {ROUTE_PROSE} "
        f"nautical miles ({OFFICIAL_ROUTE_NM}). There is a {CREW_PHRASE}. "
        "The public story already exists as a film, a route, and that crew. "
        "We wanted a person to phone the expedition and hear it from the Captain, "
        "then interrupt with a real question: where is the boat, what is the wind, "
        "what is the next stop. He answers from the log he actually has, in English "
        "or in French, and he can pick the film back up at the same sentence."
    )


def _what_it_does() -> str:
    return (
        f'Call the Captain. He answers "{WELCOME_GREETING}" He can narrate the '
        "expedition film sentence by sentence. The caller can barge in. The reply "
        "comes from local snapshot tools: boat position and weather, next stops, "
        "stop details, expedition facts, and the current film chapter. Spoken "
        "figures have to already be in those facts. The call can switch from "
        "`en-US` to `fr-FR` in the middle. At the end he can text a public "
        "Berry-Mappemonde page or open a crew ticket. He does not take a payment, "
        "a pledge, a card, a PayPal action, or a donation by voice or by keypad. "
        f"The English refusal is: {MONEY_REFUSAL_EN}"
    )


def _how_we_built_it() -> str:
    return (
        "The voice plane is Twilio Conversation Relay, ElevenLabs, and Deepgram, "
        "with local snapshots and vendored NAVIGUIDE helpers. Whatever the "
        "fixed rules and the tools do not answer goes to a language model on "
        "Microsoft Azure. Microsoft says that our type of Azure deployment "
        "processes the text only inside its EU data zone. Nebius is only a "
        "reserve, for when Azure does not answer. Zero Data Retention is on at "
        "Nebius, but processing in Europe is not guaranteed there. "
        "`POST /twiml` returns Conversation Relay. One Captain orchestrator "
        "serves each call. The judge path reads JSON on disk. The snapshot "
        "worker, off the call, writes the film from the embedded chapters and "
        "the weather from Open-Meteo. This submission does not call the other "
        f"submitted expedition sites at runtime. {FILM_SENTENCE} "
        f"A 2026 date in a spoken line is that simulation. The simulation legs "
        f"add up to {SIMULATED_PROSE} nautical miles "
        f"({OFFICIAL_SIMULATED_APPROACH_NM}). {SEPARATION_SENTENCE}"
    )


def _challenges() -> str:
    return (
        "The film and the official voyage disagree on purpose. The embedded "
        f"chapters talk about {OFFICIAL_SIMULATION_YEAR}. The official departure "
        f"is {OFFICIAL_DEPARTURE_EN}. We kept the chapter files intact and framed "
        "each spoken sentence. The route length and the simulation sum are easy "
        "to mix, so tool speech says which number is which. The system prompt "
        "tells the model to refuse money. That sentence is not the gate. The gate "
        "runs first. A keypad digit is logged and discarded. Sibling sites that "
        "are submitted beside this repository stay off the call path."
    )


def _accomplishments() -> str:
    return (
        "One FastAPI Captain: signed webhook, per-call WebSocket, barge-in, and "
        "an English/French switch. Film narration keeps a cursor. Five tools read "
        "local snapshots. The number guard drops invented figures. The money gate "
        "never calls the model. Salted caller memory stays off when the salt is "
        "unset. `python -m voice_ai.eval` exits non-zero if a critical row fails, "
        "and the baseline makes zero network calls. Track 1, The Voice AI Agent, "
        "is the only track in this submission. Tools and the SMS link sit inside "
        "the Captain."
    )


def _learned() -> str:
    return (
        "The prompt is a script. The gate is the product. Figures have to be "
        "boring: if the number is not in the snapshot, the sentence does not ship. "
        "A film is a document with a date. Playing it on a phone does not make "
        "that date now. Film playback, a rules refusal, and a model sentence are "
        "different kinds of speech, and the turn log says which one it is."
    )


def _whats_next() -> str:
    return (
        f"The upload target is 24 January 2027 so a failed upload can be retried "
        f"before {SUBMISSION_DEADLINE}. The feature freeze is {FEATURE_FREEZE}. "
        "After that, defect fixes only. No new payment path. The judge line stays "
        f"up from {WINDOW_START} through {WINDOW_END}."
    )
