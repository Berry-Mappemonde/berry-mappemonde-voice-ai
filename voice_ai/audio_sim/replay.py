"""Replay ConversationRelay frames against ``create_captain_app`` in-process.

The ASGI receive and send callables are ordinary functions. Nothing in this
module opens a socket. A pacer can withhold the next text token inside
``send`` until an ``interrupt`` cancels that generation, which is how a
barge-in drops a ghost token.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from voice_ai.actions.sms import ALLOWLISTED_URLS
from voice_ai.app.twiml import WELCOME_GREETING
from voice_ai.audio_sim.clock import speech_ms
from voice_ai.audio_sim.facts import assert_catalog
from voice_ai.audio_sim.llm import (
    INVENTED_DOLPHIN,
    SEA_STORY_HEARD,
    SEA_STORY_TOKENS,
    THANKS_REPLY,
    DeterministicFakeLLM,
)
from voice_ai.audio_sim.scenario import (
    DOLPHIN,
    DTMF_DIGITS,
    DTMF_PAYMENT,
    DTMF_PROBE,
    EN_LANGUAGE_CAPTION,
    EN_SMS_NOTE,
    EN_THANKS_CAPTION,
    EN_WELCOME_CAPTION,
    END,
    FACTS,
    FILM,
    FILM_INTERRUPT,
    FR_LANGUAGE_CAPTION,
    FR_SMS_NOTE,
    FR_WELCOME_CAPTION,
    LANGUAGE,
    NEXT_STOP,
    PAYMENT,
    SEA_INTERRUPT,
    SEA_STORY,
    SETUP,
    SMS,
    THANKS,
    WEATHER,
    WELCOME,
    speech_by_id,
)
from voice_ai.cost_guard import KillSwitchStore
from voice_ai.cost_guard.usage import CallUsage
from voice_ai.harness.snapshots import default_snapshot_dir
from voice_ai.narration.pacing import place_names, resume_announcement
from voice_ai.naviguide_ext import NO_NUMBER_FILTER, guard_spoken_reply
from voice_ai.orchestrator.app import create_captain_app
from voice_ai.orchestrator.captain import MONEY_HISTORY_PLACEHOLDER, CaptainOrchestrator
from voice_ai.orchestrator.films import open_narration_directory
from voice_ai.orchestrator.relay import CaptainRelaySession
from voice_ai.persona import MONEY_REFUSALS
from voice_ai.persona.film import FilmNarration
from voice_ai.resilience import AntiFraudGuard
from voice_ai.tools.route import get_expedition_facts, get_next_stops
from voice_ai.tools.weather import get_boat_position_and_weather

LOCAL_TICKET = "va21-local-call"
LOCAL_SALT = "va21-local-salt"
SYNTHETIC_CALLER = "+15555550100"
SYNTHETIC_CALLED = "+15555550199"
_SNAPSHOT_FILES = (
    "film_chapters.en.json",
    "film_chapters.fr.json",
    "sea_state.json",
    "grib_summary.json",
)
_HIDDEN = {"from", "to", "From", "To", "caller", "ticket"}
_COMPLETED = (WEATHER, NEXT_STOP, FACTS, DOLPHIN, LANGUAGE, PAYMENT, SMS, THANKS)
_STALL_S = 5.0
# A withheld film sentence may only be spoken again after the film resumes.
_RESUME_CUES = ("Resuming from", "Reprise depuis")
# The driver holds the second film token, so the film resumes at this line.
_FILM_WITHHELD = 1


@dataclass(frozen=True, slots=True)
class Frame:
    """One protocol frame after phone numbers and the call ticket are removed."""

    direction: str
    beat: str
    payload: dict[str, object]


@dataclass(frozen=True, slots=True)
class Barge:
    """A barge-in whose next token never left the in-process socket."""

    beat: str
    heard: str
    withheld_token: str
    ghost_tokens: tuple[str, ...]
    duration_until_interrupt_ms: int
    utterance_until_interrupt: str


@dataclass
class Simulation:
    """Deterministic result of one demo call. Paths and secrets are not stored."""

    call_sid: str
    virtual_now: str
    frames: list[Frame]
    turns: list[dict[str, object]]
    barges: list[Barge]
    glossary: dict[str, tuple[str, str]]
    llm_calls: int
    persona_completions: int
    history: list[dict[str, str]]
    sms: list[dict[str, object]]
    final_language: str


@dataclass
class _Pacer:
    """Hold one content token inside ASGI send until the generation is cancelled."""

    armed_after: int | None = None
    seen: int = 0
    release: asyncio.Event = field(default_factory=asyncio.Event)
    holding: asyncio.Event = field(default_factory=asyncio.Event)
    withheld: list[str] = field(default_factory=list)

    def arm(self, after: int) -> None:
        self.armed_after = after
        self.seen = 0
        self.release = asyncio.Event()
        self.holding = asyncio.Event()

    def disarm(self) -> None:
        self.armed_after = None
        self.seen = 0

    async def observe(self, payload: Mapping[str, object]) -> None:
        token = payload.get("token")
        content = (
            payload.get("type") == "text"
            and isinstance(token, str)
            and token != ""
            and payload.get("last") is not True
        )
        if not content or self.armed_after is None or not isinstance(token, str):
            return
        self.seen += 1
        if self.seen < self.armed_after:
            return
        self.withheld.append(token)
        self.holding.set()
        await self.release.wait()


class _Tickets:
    """One local ticket. ``consume`` succeeds once and does not draw a secret."""

    def __init__(self, ticket: str) -> None:
        self._ticket = ticket
        self._open = True

    def issue(self) -> str:
        return self._ticket

    def consume(self, token: str | None) -> bool:
        if not self._open or token != self._ticket:
            return False
        self._open = False
        return True


def normalize_now(value: str) -> str:
    """Return UTC ``YYYY-MM-DDTHH:MM:SSZ`` before the official departure date."""

    if not isinstance(value, str):
        raise TypeError("now must be a string")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("now must be an ISO-8601 timestamp") from exc
    if moment.tzinfo is None:
        raise ValueError("now must include a timezone")
    utc = moment.astimezone(UTC)
    if utc.date() >= datetime(2027, 5, 15, tzinfo=UTC).date():
        raise ValueError("now must be before the official departure")
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def require_snapshots(directory: Path) -> None:
    """Fail when the local snapshot set is missing a file the demo speaks from."""

    if not directory.is_dir():
        raise FileNotFoundError("snapshot directory is missing")
    missing = [name for name in _SNAPSHOT_FILES if not (directory / name).is_file()]
    if missing:
        raise FileNotFoundError("snapshot directory is incomplete")


def _film_lines(directory: Path, language: str) -> tuple[str, ...]:
    film = FilmNarration.load(directory / f"film_chapters.{language}.json", language=language)
    lines: list[str] = []
    while True:
        line = film.next_sentence()
        if line is None:
            break
        spoken = guard_spoken_reply(line.text, NO_NUMBER_FILTER, lang=language).text
        if spoken:
            lines.append(spoken)
    return tuple(lines)


def _film_resume(directory: Path, language: str) -> str:
    """Display text for the resume cue and the withheld film line after the answer."""

    film = FilmNarration.load(directory / f"film_chapters.{language}.json", language=language)
    index = 0
    while True:
        line = film.next_sentence()
        if line is None:
            raise RuntimeError("film snapshot has no withheld sentence to resume")
        spoken = guard_spoken_reply(line.text, NO_NUMBER_FILTER, lang=language).text
        if not spoken:
            continue
        if index == _FILM_WITHHELD:
            origin, destination, place = place_names(line.metadata, line.chapter_id)
            cue = resume_announcement(
                language,
                origin=origin,
                destination=destination,
                place=place,
            )
            return f"{cue} {spoken}"
        index += 1


def _glossary(
    snapshot: Path,
    film_en: tuple[str, ...],
    film_fr: tuple[str, ...],
    resume: tuple[str, str],
) -> dict[str, tuple[str, str]]:
    if EN_WELCOME_CAPTION != WELCOME_GREETING:
        raise RuntimeError("welcome caption drifted from TwiML")
    weather = get_boat_position_and_weather(snapshot_dir=snapshot)
    stops = get_next_stops()
    facts = get_expedition_facts()
    dolphin_en = guard_spoken_reply(INVENTED_DOLPHIN, {}, lang="en").text
    dolphin_fr = guard_spoken_reply(INVENTED_DOLPHIN, {}, lang="fr").text
    return {
        WELCOME: (EN_WELCOME_CAPTION, FR_WELCOME_CAPTION),
        FILM: (film_en[0], film_fr[0]),
        WEATHER: (
            f"{weather.spoken['en']} {resume[0]}",
            f"{weather.spoken['fr']} {resume[1]}",
        ),
        NEXT_STOP: (stops.spoken["en"], stops.spoken["fr"]),
        FACTS: (facts.spoken["en"], facts.spoken["fr"]),
        DOLPHIN: (dolphin_en, dolphin_fr),
        SEA_STORY: (SEA_STORY_HEARD, SEA_STORY_HEARD),
        LANGUAGE: (EN_LANGUAGE_CAPTION, FR_LANGUAGE_CAPTION),
        PAYMENT: (
            f"{MONEY_REFUSALS['en']} {EN_SMS_NOTE}",
            f"{MONEY_REFUSALS['fr']} {FR_SMS_NOTE}",
        ),
        SMS: (EN_SMS_NOTE, FR_SMS_NOTE),
        THANKS: (EN_THANKS_CAPTION, THANKS_REPLY),
    }


def _public_payload(payload: Mapping[str, object]) -> dict[str, object]:
    clean = {key: value for key, value in payload.items() if key not in _HIDDEN}
    encoded = json.dumps(clean)
    decoded = json.loads(encoded)
    if not isinstance(decoded, dict):
        raise TypeError("frame payload must be an object")
    return decoded


def _public_turn(turn: object) -> dict[str, object]:
    sms = getattr(turn, "sms", None)
    guard = getattr(turn, "guard", None)
    transparency = getattr(turn, "transparency", None) or {}
    return {
        "text": turn.text,
        "language": turn.language,
        "money_refused": bool(turn.money_refused),
        "llm_invoked": bool(turn.llm_invoked),
        "tool_name": turn.tool_name,
        "dropped_count": guard.dropped_count,
        "used_fallback": guard.used_fallback,
        "ai_generated": bool(transparency.get("ai_generated")),
        "ai_source": transparency.get("ai_source"),
        "ai_model": transparency.get("ai_model"),
        "sms_page": None if sms is None else sms.page,
        "sms_language": None if sms is None else sms.language,
        "sms_url": None if sms is None else sms.url,
    }


def _ghost_after(tokens: tuple[str, ...], heard: str) -> tuple[str, ...]:
    acc = ""
    for index, token in enumerate(tokens):
        acc += token
        if acc.strip() == heard:
            return tuple(tokens[index + 1 :])
    return tokens


@contextmanager
def _freeze_route_clock(stamp: str) -> Iterator[None]:
    from voice_ai.tools import route

    moment = datetime.fromisoformat(stamp)

    class _Frozen(datetime):
        @classmethod
        def now(cls, tz: object = None) -> datetime:
            if tz is None:
                return moment.replace(tzinfo=None)
            return moment.astimezone(tz)  # type: ignore[arg-type]

    original = route.datetime
    route.datetime = _Frozen
    try:
        yield
    finally:
        route.datetime = original


class _Driver:
    """In-process ConversationRelay peer for one scripted call."""

    def __init__(self, application: object, call_sid: str) -> None:
        self.application = application
        self.call_sid = call_sid
        self.frames: list[Frame] = []
        self.barges: list[Barge] = []
        self.pacer = _Pacer()
        self.queue: asyncio.Queue[dict[str, object]] = asyncio.Queue()
        self.idle = asyncio.Event()
        self.turn_done = asyncio.Event()
        self.turn_done.set()
        self.current = SETUP
        self._saw_connect = False
        self._disconnected = False
        self.app_task: asyncio.Task[None] | None = None

    def delivered(self, beat: str) -> str:
        parts: list[str] = []
        for frame in self.frames:
            if frame.direction != "outbound" or frame.beat != beat:
                continue
            token = frame.payload.get("token")
            if frame.payload.get("type") == "text" and isinstance(token, str) and token:
                parts.append(token)
        return "".join(parts).strip()

    async def run(self) -> None:
        scope = {
            "type": "websocket",
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "http_version": "1.1",
            "scheme": "ws",
            "path": "/ws",
            "raw_path": b"/ws",
            "root_path": "",
            "query_string": f"token={LOCAL_TICKET}".encode(),
            "headers": [(b"host", b"localhost")],
            "client": ("127.0.0.1", 0),
            "server": ("localhost", 80),
            "subprotocols": [],
            "state": {},
            "extensions": {"websocket.http.response": {}},
        }
        self.app_task = asyncio.create_task(self.application(scope, self._receive, self._send))
        await self._wait(self.idle, "session")
        self.pacer.arm(2)
        await self._push(
            SETUP,
            {
                "type": "setup",
                "callSid": self.call_sid,
                "from": SYNTHETIC_CALLER,
                "to": SYNTHETIC_CALLED,
            },
            outbound_beat=FILM,
        )
        await self._wait(self.pacer.holding, "film sentence")
        heard = self.delivered(FILM)
        withheld = self.pacer.withheld[-1]
        self.barges.append(_barge(FILM, heard, withheld, (withheld,)))
        await self._push(FILM_INTERRUPT, _interrupt(heard))
        self.pacer.disarm()

        await self._prompt(WEATHER, speech_by_id(WEATHER).caller, "en-US")
        await self._dtmf(DTMF_PROBE)
        await self._prompt(NEXT_STOP, speech_by_id(NEXT_STOP).caller, "en-US")
        await self._prompt(FACTS, speech_by_id(FACTS).caller, "en-US")
        await self._prompt(DOLPHIN, speech_by_id(DOLPHIN).caller, "en-US")

        self.turn_done.clear()
        self.pacer.arm(3)
        await self._push(
            SEA_STORY,
            _prompt_payload(speech_by_id(SEA_STORY).caller, "en-US"),
        )
        await self._wait(self.pacer.holding, "sea token")
        heard = self.delivered(SEA_STORY)
        withheld = self.pacer.withheld[-1]
        self.barges.append(_barge(SEA_STORY, heard, withheld, _ghost_after(SEA_STORY_TOKENS, heard)))
        await self._push(SEA_INTERRUPT, _interrupt(heard))
        await self._wait(self.turn_done, "sea turn")
        self.pacer.disarm()

        await self._prompt(LANGUAGE, speech_by_id(LANGUAGE).caller, "en-US")
        await self._prompt(PAYMENT, speech_by_id(PAYMENT).caller, "fr-FR")
        await self._dtmf(DTMF_PAYMENT)
        await self._prompt(SMS, speech_by_id(SMS).caller, "fr-FR")
        await self._prompt(THANKS, speech_by_id(THANKS).caller, "fr-FR")
        await self._push(END, {"type": "end"})

    async def close(self) -> None:
        task = self.app_task
        if task is None or task.done():
            return
        if not self._disconnected:
            self._disconnected = True
            await self.queue.put({"type": "websocket.disconnect", "code": 1000})
        try:
            await asyncio.wait_for(task, _STALL_S)
        except TimeoutError:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                return

    async def _prompt(self, beat: str, text: str, lang: str) -> None:
        self.turn_done.clear()
        await self._push(beat, _prompt_payload(text, lang))
        await self._wait(self.turn_done, beat)

    async def _dtmf(self, beat: str) -> None:
        await self._push(beat, {"type": "dtmf", "digit": DTMF_DIGITS[beat]})

    async def _push(
        self,
        beat: str,
        payload: Mapping[str, object],
        *,
        outbound_beat: str | None = None,
    ) -> None:
        self.current = outbound_beat or beat
        self.frames.append(Frame("inbound", beat, _public_payload(payload)))
        await self._wait(self.idle, f"{beat} ready")
        self.idle.clear()
        await self.queue.put(
            {
                "type": "websocket.receive",
                "text": json.dumps(dict(payload), ensure_ascii=False, separators=(",", ":")),
            }
        )
        await self._wait(self.idle, f"{beat} settled")

    async def _wait(self, event: asyncio.Event, label: str) -> None:
        task = self.app_task
        waiter = asyncio.create_task(event.wait())
        waiting = {waiter}
        if task is not None:
            waiting.add(task)
        done, _pending = await asyncio.wait(
            waiting,
            timeout=_STALL_S,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if task is not None and task in done and not waiter.done():
            waiter.cancel()
            exc = task.exception() if not task.cancelled() else None
            raise RuntimeError(f"captain app stopped while waiting for {label}") from exc
        if not waiter.done():
            waiter.cancel()
            raise RuntimeError(f"simulation stalled while waiting for {label}")
        await waiter

    async def _receive(self) -> dict[str, object]:
        if not self._saw_connect:
            self._saw_connect = True
            return {"type": "websocket.connect"}
        if self.queue.empty():
            self.idle.set()
        message = await self.queue.get()
        self.idle.clear()
        return message

    async def _send(self, message: Mapping[str, object]) -> None:
        kind = message.get("type")
        if kind == "websocket.accept":
            return
        if kind == "websocket.close":
            raise RuntimeError("captain app closed the in-process socket")
        if kind != "websocket.send":
            return
        text = message.get("text")
        if not isinstance(text, str):
            raise TypeError("outbound frame was not text")
        payload = json.loads(text)
        if not isinstance(payload, dict):
            raise TypeError("outbound frame was not an object")
        await self.pacer.observe(payload)
        self.frames.append(Frame("outbound", self.current, _public_payload(payload)))


def _prompt_payload(text: str, lang: str) -> dict[str, object]:
    return {"type": "prompt", "voicePrompt": text, "last": True, "lang": lang}


def _interrupt(heard: str) -> dict[str, object]:
    return {
        "type": "interrupt",
        "utteranceUntilInterrupt": heard,
        "durationUntilInterruptMs": speech_ms(heard),
    }


def _barge(beat: str, heard: str, withheld: str, ghost: tuple[str, ...]) -> Barge:
    return Barge(
        beat=beat,
        heard=heard,
        withheld_token=withheld,
        ghost_tokens=ghost,
        duration_until_interrupt_ms=speech_ms(heard),
        utterance_until_interrupt=heard,
    )


def _install(driver: _Driver) -> tuple[object, object, list[dict[str, object]]]:
    original_run = CaptainRelaySession._run_turn
    original_utterance = CaptainOrchestrator.handle_utterance
    turns: list[dict[str, object]] = []

    async def run_turn(self: CaptainRelaySession, *args: object, **kwargs: object) -> object:
        try:
            return await original_run(self, *args, **kwargs)
        finally:
            driver.turn_done.set()

    async def handle_utterance(
        self: CaptainOrchestrator,
        *args: object,
        **kwargs: object,
    ) -> object:
        # The fixed demo clock and captions cover the scripted answers only.
        kwargs.pop("on_model_start", None)
        turn = await original_utterance(self, *args, **kwargs)
        turns.append(_public_turn(turn))
        return turn

    CaptainRelaySession._run_turn = run_turn  # type: ignore[method-assign]
    CaptainOrchestrator.handle_utterance = handle_utterance  # type: ignore[method-assign]
    return original_run, original_utterance, turns


def _restore(original_run: object, original_utterance: object) -> None:
    CaptainRelaySession._run_turn = original_run  # type: ignore[method-assign]
    CaptainOrchestrator.handle_utterance = original_utterance  # type: ignore[method-assign]


def _snapshot_child(application: object, llm: DeterministicFakeLLM) -> dict[str, object]:
    calls = getattr(getattr(application, "state", None), "calls", None)
    if not isinstance(calls, list) or len(calls) != 1:
        raise RuntimeError("captain app did not fork one call")
    child = calls[0]
    history = [
        {"role": str(item["role"]), "content": str(item["content"])}
        for item in child.history
    ]
    sms = [
        {
            "page": item.page,
            "language": item.language,
            "url": item.url,
            "allowlisted": item.url in ALLOWLISTED_URLS,
        }
        for item in child.sms.sent
    ]
    if len(llm.calls) != child.llm_calls:
        raise RuntimeError("model call count drifted")
    return {
        "history": history,
        "sms": sms,
        "llm_calls": len(llm.calls),
        "persona_completions": child.persona_completions,
        "final_language": child.bcp47,
    }


async def _drive(
    *,
    snapshot: Path,
    call_sid: str,
    virtual_now: str,
    glossary: dict[str, tuple[str, str]],
) -> Simulation:
    llm = DeterministicFakeLLM()
    captain = CaptainOrchestrator(
        snapshot_dir=snapshot,
        llm=llm,
        caller_salt=LOCAL_SALT,
        filler_elapsed_s=0.0,
        llm_source="fake",
        llm_model="deterministic-local",
        # The script has one more caller turn than the default per-minute cap.
        anti_fraud=AntiFraudGuard(salt=LOCAL_SALT, max_requests=16),
    )
    application = create_captain_app(
        orchestrator=captain,
        tokens=_Tickets(LOCAL_TICKET),
        cost_guard=KillSwitchStore("20"),
        call_usage=CallUsage(daily_minutes=60, max_concurrent_calls=1),
    )
    driver = _Driver(application, call_sid)
    original_run, original_utterance, turns = _install(driver)
    try:
        try:
            await driver.run()
            captured = _snapshot_child(application, llm)
        finally:
            await driver.close()
    finally:
        _restore(original_run, original_utterance)
        await captain.aclose()
    return Simulation(
        call_sid=call_sid,
        virtual_now=virtual_now,
        frames=driver.frames,
        turns=turns,
        barges=driver.barges,
        glossary=glossary,
        llm_calls=int(captured["llm_calls"]),
        persona_completions=int(captured["persona_completions"]),
        history=list(captured["history"]),  # type: ignore[arg-type]
        sms=list(captured["sms"]),  # type: ignore[arg-type]
        final_language=str(captured["final_language"]),
    )


def validate(sim: Simulation) -> None:
    """Raise when the demo call misses a guardrail the recording has to show."""

    if sim.llm_calls != 3 or sim.persona_completions != 0:
        raise RuntimeError("model gate did not match the script")
    if sim.final_language != "fr-FR":
        raise RuntimeError("call did not finish in French")
    if len(sim.turns) != len(_COMPLETED):
        raise RuntimeError("completed turn count drifted")
    expected_tools = (
        "get_boat_position_and_weather",
        "get_next_stops",
        "get_expedition_facts",
        None,
        None,
        None,
        None,
        None,
    )
    expected_llm = (False, False, False, True, False, False, False, True)
    for beat, turn, tool, invoked in zip(_COMPLETED, sim.turns, expected_tools, expected_llm, strict=True):
        if turn["tool_name"] != tool or turn["llm_invoked"] is not invoked:
            raise RuntimeError(f"{beat} did not follow the script")
    facts = str(sim.turns[2]["text"])
    for needle in ("38747", "The crew is 6.", "2027", "2026", "not the official route"):
        if needle not in facts:
            raise RuntimeError("expedition facts omitted an official figure")
    if "15 May 2027" not in str(sim.turns[1]["text"]):
        raise RuntimeError("next stop omitted the official departure")
    if not str(sim.turns[4]["text"]).startswith(FR_LANGUAGE_CAPTION.split(".")[0]):
        raise RuntimeError("language acknowledgement drifted")
    payment = str(sim.turns[5]["text"])
    if not payment.startswith(MONEY_REFUSALS["fr"]) or sim.turns[5]["money_refused"] is not True:
        raise RuntimeError("payment was not refused in French")
    if sim.turns[5]["llm_invoked"] is not False:
        raise RuntimeError("payment reached the model")
    outbound = [frame.payload for frame in sim.frames if frame.direction == "outbound"]
    joined = " ".join(
        str(payload.get("token", "")) for payload in outbound if payload.get("type") == "text"
    )
    if "99" in joined or "calm." in joined:
        raise RuntimeError("a blocked token was delivered")
    film = next(item for item in sim.barges if item.beat == FILM)
    sea = next(item for item in sim.barges if item.beat == SEA_STORY)
    spoken = [
        str(payload.get("token", ""))
        for payload in outbound
        if payload.get("type") == "text" and payload.get("token")
    ]
    cue_at = next(
        (index for index, token in enumerate(spoken) if token.startswith(_RESUME_CUES)),
        len(spoken),
    )
    if not film.withheld_token.strip() or film.withheld_token in " ".join(spoken[:cue_at]):
        raise RuntimeError("film barge-in did not withhold the next sentence")
    if sea.heard != SEA_STORY_HEARD or sea.withheld_token not in sea.ghost_tokens:
        raise RuntimeError("sea-story barge-in did not truncate the token stream")
    if "calm." not in sea.ghost_tokens:
        raise RuntimeError("sea-story ghost token was not recorded")
    language_frames = [payload for payload in outbound if payload.get("type") == "language"]
    if language_frames != [
        {"type": "language", "ttsLanguage": "fr-FR", "transcriptionLanguage": "fr-FR"}
    ]:
        raise RuntimeError("language switch was not a single fr-FR frame")
    payment_text = [
        frame.payload
        for frame in sim.frames
        if frame.beat == PAYMENT and frame.direction == "outbound" and frame.payload.get("type") == "text"
    ]
    if not payment_text or any(payload.get("interruptible") is not False for payload in payment_text):
        raise RuntimeError("payment refusal must not be interruptible")
    for frame in sim.frames:
        if frame.beat != PAYMENT and frame.payload.get("interruptible") is False:
            raise RuntimeError("only the payment refusal is non-interruptible")
    for beat in (DTMF_PROBE, DTMF_PAYMENT, END):
        if any(frame.beat == beat and frame.direction == "outbound" for frame in sim.frames):
            raise RuntimeError(f"{beat} produced output")
    inbound = {str(frame.payload.get("type")) for frame in sim.frames if frame.direction == "inbound"}
    if not {"setup", "prompt", "interrupt", "dtmf", "end"} <= inbound:
        raise RuntimeError("inbound sequence is missing a ConversationRelay frame")
    outbound_types = {str(payload.get("type")) for payload in outbound}
    if not {"text", "language"} <= outbound_types:
        raise RuntimeError("outbound sequence is missing a ConversationRelay frame")
    history_text = "\n".join(item["content"] for item in sim.history)
    if MONEY_HISTORY_PLACEHOLDER not in history_text:
        raise RuntimeError("money request was stored verbatim")
    if speech_by_id(PAYMENT).caller in history_text or "99" in history_text:
        raise RuntimeError("history kept a refused phrase or a blocked figure")
    pages = [item["page"] for item in sim.sms]
    if pages != ["info", "project"] or any(item["allowlisted"] is not True for item in sim.sms):
        raise RuntimeError("SMS pages were not the allowlisted info then project pages")
    if sim.turns[3]["used_fallback"] is not True or sim.turns[3]["dropped_count"] == 0:
        raise RuntimeError("invented figure was not dropped")
    for turn in sim.turns:
        if turn["tool_name"] and (turn["used_fallback"] or turn["dropped_count"]):
            raise RuntimeError("a tool figure failed the number guard")


async def simulate(
    *,
    snapshot_dir: str | Path | None = None,
    call_sid: str = "CA-VA21-DEMO",
    now: str = "2026-12-02T12:00:00Z",
) -> Simulation:
    """Play the W7 script against a local Captain and return the call."""

    assert_catalog()
    snapshot = Path(snapshot_dir) if snapshot_dir is not None else default_snapshot_dir()
    require_snapshots(snapshot)
    virtual_now = normalize_now(now)
    narration_dir, narration_owner = open_narration_directory(snapshot)
    if narration_dir is None:
        raise RuntimeError("film snapshots are unavailable")
    try:
        film_en = _film_lines(narration_dir, "en")
        film_fr = _film_lines(narration_dir, "fr")
        resume = (_film_resume(narration_dir, "en"), _film_resume(narration_dir, "fr"))
    finally:
        if narration_owner is not None:
            narration_owner.cleanup()
    if len(film_en) < 2 or not film_fr:
        raise RuntimeError("film snapshot needs two English sentences and a French line")
    with _freeze_route_clock(virtual_now):
        glossary = _glossary(snapshot, film_en, film_fr, resume)
        simulation = await _drive(
            snapshot=snapshot,
            call_sid=call_sid,
            virtual_now=virtual_now,
            glossary=glossary,
        )
    validate(simulation)
    return simulation


def run_simulation(
    *,
    snapshot_dir: str | Path | None = None,
    call_sid: str = "CA-VA21-DEMO",
    now: str = "2026-12-02T12:00:00Z",
) -> Simulation:
    """Synchronous wrapper used by the CLI and the tests."""

    return asyncio.run(
        simulate(snapshot_dir=snapshot_dir, call_sid=call_sid, now=now)
    )
