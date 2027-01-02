"""Conversation Relay session backed by one ``CaptainOrchestrator`` per call.

``/twiml`` issues a one-time token. ``/ws`` accepts that token and turns
caller prompts into Captain replies. The socket keeps being read while a
reply or the film is generating. A generation counter is checked before
every ``send_json``. An ``interrupt`` cancels that generation, drops any
later token, and trims history to ``utteranceUntilInterrupt``.

Film sentences are not dumped at once. A lookahead window (10–15 seconds of
estimated speech by default) holds them until playback has room. The
interrupt's ``utteranceUntilInterrupt`` rewinds the narration cursor to the
sentence that was actually heard, and any chunk still queued is discarded.
A resume then starts with a short English or French cue.

The configured PSTN number without mode uses a two-step menu. Step 1 asks the
language, English first (1 English, 2 French). It is the same doubt question
when the language is not yet known, and it locks nothing until a key or clear
speech answers it. Step 2, in the chosen language only, selects chat (1) or the
story (2); the story is always spoken in the chosen language.
While that menu is open, a bare ``story``, ``the story``, ``récit``,
or ``le récit`` starts the film the same way digit 2 does, including a polite
"please" / "s'il vous plaît", a leading "tell me" / "raconte-moi", or a plain
request such as "I'd like the story" / "je voudrais le récit". A clear spoken
opening in either language skips step 1 but keeps step 2, unless the caller
asks for chat or the story. A spoken ``français`` or ``english`` switches the
whole call, including during the story. The first spoken turn that does not
start the film closes the menu, with two exceptions: a turn that only switches
language, and a turn that names the story without choosing it. Those leave the
menu open, and the current step is repeated in the current language. Digits
pressed while a turn is still streaming are ignored.

"Forget me" (English or French) and DTMF 9 work at any moment of every call,
menu or not. The app's data about the caller is deleted first, then the
Captain says whether that worked. Nothing is saved for the rest of the call,
a reconnect included. Every other digit is ignored, except over the AI notice
below. No payment is taken.

The welcome greeting says that the Captain is an AI and that the call is
transcribed. A caller who cuts that notice off hears it at the start of the
Captain's next reply, again until it is heard. Only the answer to "forget me"
or 9 comes without it: the notice then waits for the reply after that. Film
sentences queued behind an interrupted greeting were never played, so the film
restarts at the first one.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from starlette.websockets import WebSocket, WebSocketDisconnect

from voice_ai.app.language import (
    canonical_language,
    directive_language,
    is_language_directive,
    language_intent,
    language_message,
    prompt_language,
)
from voice_ai.app.relay import CallTokenStore
from voice_ai.app.signatures import install_secret_redaction
from voice_ai.app.twiml import (
    AI_DISCLOSURE_EN,
    AI_DISCLOSURE_FR,
    LANGUAGE_MENU_OPTIONS,
    MENU_OPTIONS_EN,
    MENU_OPTIONS_FR,
    call_parameters,
    call_seconds,
    signed_relay_url,
    use_pstn_welcome_menu,
    welcome_greeting,
)
from voice_ai.compliance import asks_about_deletion, detect_opt_out, mentions_erasing
from voice_ai.cost_guard.config import FULL_NARRATION_SECONDS
from voice_ai.cost_guard.twiml import is_e164
from voice_ai.cost_guard.usage import CallUsage
from voice_ai.narration import NarrationState
from voice_ai.narration.controller import LiveNarration
from voice_ai.narration.pacing import (
    DEFAULT_WORDS_PER_MINUTE,
    Clock,
    LookaheadWindow,
    NarrationChunk,
    PacedNarrationStreamer,
    Sleeper,
    SystemClock,
    estimate_spoken_seconds,
    match_utterance,
    normalize_spoken,
    place_names,
    resume_announcement,
)
from voice_ai.naviguide_ext import NO_NUMBER_FILTER, guard_spoken_reply
from voice_ai.orchestrator.captain import (
    FORGET_HELP,
    CaptainOrchestrator,
    language_only_request,
    redact_stored_text,
)
from voice_ai.orchestrator.holding import CONTINUATION, introduction, is_holding_speech
from voice_ai.orchestrator.routing import (
    mentions_contact,
    menu_names_story,
    menu_selects_story,
    normalize_utterance,
    opens_in_english,
    opens_in_french,
    story_duration_preference,
    wants_handoff,
    wants_narration,
)
from voice_ai.orchestrator.speech import SpeechBuffer, clean_speech
from voice_ai.persona import is_money_request
from voice_ai.persona.film import SpokenLine
from voice_ai.resilience.fallback import canned_captain_reply
from voice_ai.security.signatures import signature_is_valid, signatures_required
from voice_ai.voice.glossary import normalize_lang

logger = logging.getLogger(__name__)
install_secret_redaction(logger)


def _keeps_menu_open(voice: str) -> bool:
    """True when an utterance is not a menu choice yet, so 1 and 2 must still work."""

    return language_only_request(voice) or menu_names_story(voice)


def _may_be_forget_request(voice: str) -> bool:
    """True when the only safe answer is how to ask to be forgotten."""

    return asks_about_deletion(voice) or (
        mentions_erasing(voice) and (mentions_contact(voice) or is_money_request(voice))
    )


def _spoken_story_request(voice: str) -> bool:
    """True when the normal router will start the film for this utterance."""

    if wants_narration(voice):
        return True
    return (
        story_duration_preference(voice, full_film_seconds=FULL_NARRATION_SECONDS)
        is not None
    )


_CHAT_PHRASES = (
    "chat",
    "discuter",
    "discussion",
    "bavarder",
    "talk to you",
    "talk with you",
    "speak to you",
    "speak with you",
    "ask a question",
    "ask you a question",
    "i have a question",
    "poser une question",
    "une question",
    "i want to talk",
    "je veux parler",
    "parler avec vous",
    "vous parler",
)


def _asks_for_chat(voice: str) -> bool:
    """True when the caller explicitly asks for the chat, not a question or a transfer."""

    if _spoken_story_request(voice) or menu_selects_story(voice) or wants_handoff(voice):
        return False
    folded = f" {normalize_utterance(voice)} "
    return any(f" {normalize_utterance(phrase)} " in folded for phrase in _CHAT_PHRASES)


_OPENING_GREETINGS = frozenset(
    {"bonjour", "bonsoir", "salut", "hello", "hi", "hey", "good", "welcome", "bienvenue"}
)
_OPENING_STARTS = (
    ("je", "m"),
    ("je", "suis"),
    ("c", "est"),
    ("i", "am"),
    ("i", "m"),
    ("my", "name"),
    ("this", "is"),
    ("it", "s"),
)


def _after_greeting(voice: str) -> str:
    """The words after a leading greeting and optional Captain, or an empty string."""

    words = normalize_utterance(voice).replace("-", " ").split()
    if not words:
        return ""
    if words[0] == "good" and len(words) > 1 and words[1] in {"morning", "evening"}:
        words = words[2:]
    elif words[0] in _OPENING_GREETINGS:
        words = words[1:]
    else:
        return ""
    if words and words[0] in {"captain", "capitaine"}:
        words = words[1:]
    return " ".join(words)


def _asks_for_story(voice: str) -> bool:
    return menu_selects_story(voice) or menu_selects_story(_after_greeting(voice))
_OPENING_QUESTIONS = frozenset(
    {
        "what", "where", "who", "why", "how", "when", "which", "tell", "show", "give",
        "explain", "comment", "pourquoi", "combien", "quel", "quelle", "quoi", "qui", "où",
        "ou", "explique", "expliquez", "dis", "dites", "donne", "donnez", "raconte",
        "racontez",
    }
)


def _is_clear_opening(voice: str) -> bool:
    """True for a greeting or introduction only, not a question or a request."""

    if _asks_for_chat(voice) or _spoken_story_request(voice) or _asks_for_story(voice):
        return False
    if wants_handoff(voice) or "?" in voice:
        return False
    words = normalize_utterance(voice).replace("-", " ").split()
    if not words or _OPENING_QUESTIONS.intersection(words):
        return False
    return words[0] in _OPENING_GREETINGS or tuple(words[:2]) in _OPENING_STARTS


_UNAUTHORIZED_CLOSE = 1008
_GUARD_POLL_SECONDS = 0.25
_RECONNECT_CLOSE_CODES = frozenset({1006, 1011, 1012, 1013})
_E164 = re.compile(r"\A\+[1-9]\d{7,14}\Z")
CREW_TRANSFER_REASON = "crew-transfer"
_CREW_ANNOUNCEMENT_SECONDS = 4.0
_DISCLOSURES = {"en-US": AI_DISCLOSURE_EN, "fr-FR": AI_DISCLOSURE_FR}
# Added to the estimated length of an intro: the voice starts late and may be slower.
_INTRO_SLACK_SECONDS = 3.0
# Callers talk faster than the Captain. A slower guess would place the start of a
# long question inside a greeting that they heard to the end.
_CALLER_WORDS_PER_MINUTE = 230.0
_MODEL_DEADLINE_S = 16.0
_INPUT_TIMEOUT_S = 6.0
# Queue just before the estimated end to allow for synthesis and a faster voice.
_QUEUE_AHEAD_S = 2.0
_REPEAT = {
    "en-US": "I didn't catch that. Please repeat your question.",
    "fr-FR": "Je n'ai pas entendu votre question. Pouvez-vous la répéter ?",
}


@dataclass
class RelayReconnect:
    call_sid: str
    preferences: dict[str, str]
    deadline_at: float
    expires_at: float
    started_at: float | None = None
    # The AI notice was not heard: it comes before the next words.
    disclosure_due: bool = False
    # ``CaptainOrchestrator.caller_key`` of the call that lost its line.
    caller_key: str | None = None
    # The caller asked to be forgotten: the resumed call must not save either.
    forgotten: bool = False
    # ``CaptainOrchestrator.crew_has_note``, so that "forget me" can still say it.
    crew_has_note: str | None = None
    chosen_language: str | None = None

    def forget_caller(self) -> None:
        """Keep only the marks. They may stay until the next call connects."""
        self.forgotten = True
        self.caller_key = None


@dataclass(repr=False, slots=True)
class CrewTransfer:
    deadline_at: float
    # ``None`` once the caller asked to be forgotten.
    caller: str | None
    called_number: str
    language: str
    call_usage: CallUsage
    expiry_timer: asyncio.TimerHandle = field(init=False)
    dial_started: bool = False
    # Said instead of calling the crew, once the caller has been forgotten.
    goodbye: str = ""
    # Set while a late "forget me" is deleting. Twilio may ask for the next step first.
    deletion_ended: asyncio.Event | None = None

    @property
    def expires_at(self) -> float:
        # Keep the transfer through ringing and result webhook delivery.
        return self.deadline_at + 60

    def forget_caller(self) -> None:
        """Keep the transfer and its usage slot, without the caller's data."""
        self.caller = None


def finish_crew_transfer(crew_transfers: dict[str, CrewTransfer], call_sid: str) -> None:
    """Release the transfer's usage slot once, on the owning event loop."""
    transfer = crew_transfers.pop(call_sid, None)
    if transfer is not None:
        transfer.expiry_timer.cancel()
        transfer.call_usage.finish()


class CaptainRelaySession:
    """One authorised WebSocket call. History and language live on its orchestrator."""

    def __init__(
        self,
        orchestrator: CaptainOrchestrator,
        *,
        clock: Clock | None = None,
        sleeper: Sleeper | None = None,
        lookahead: LookaheadWindow | None = None,
        words_per_minute: float = DEFAULT_WORDS_PER_MINUTE,
        reconnect: RelayReconnect | None = None,
        reconnects: dict[str, RelayReconnect] | None = None,
        crew_transfers: dict[str, CrewTransfer] | None = None,
        call_block_reason: Callable[[], str | None] | None = None,
        call_usage: CallUsage | None = None,
        calls_registry: dict[str, CaptainOrchestrator] | None = None,
    ) -> None:
        if isinstance(words_per_minute, bool) or not isinstance(words_per_minute, (int, float)):
            raise TypeError("words_per_minute must be a number")
        if words_per_minute <= 0:
            raise ValueError("words_per_minute must be positive")
        self.orchestrator = orchestrator
        self.call_id = "call"
        self.caller_id = "anonymous-caller"
        self.preferences: dict[str, str] | None = None
        self.deadline_at = reconnect.deadline_at if reconnect else None
        self.started_at = reconnect.started_at if reconnect else None
        # Set by the call loop. Receives a call page ``duration`` value.
        self.on_story_duration: Callable[[str], None] | None = None
        self._reconnect = reconnect
        if reconnect is not None:
            # Known before the new socket says who is calling, so another call
            # from the same person can already mark this one as forgotten.
            orchestrator.caller_key = reconnect.caller_key
            orchestrator.crew_has_note = reconnect.crew_has_note
            if reconnect.forgotten:
                orchestrator.forget_conversation()
        self._reconnects = reconnects
        self._crew_transfers = crew_transfers
        self._call_block_reason = call_block_reason
        self._call_usage = call_usage
        self._crew_called_number = ""
        self.transfer_sent = False
        self._stream_task: asyncio.Task[None] | None = None
        self._input_timer: asyncio.Task[None] | None = None
        self._playback_until = 0.0
        self._generation = 0
        self._reply_unsettled = False
        self._narrating = False
        self._resume_after_answer = False
        self._resume_cue = False
        self._welcome_menu = False
        self._menu_step = 0
        self.chosen_language = reconnect.chosen_language if reconnect else None
        self._previous_intro = ""
        self._model_turn = False
        self._clock = clock if clock is not None else SystemClock()
        # The greeting, or a repeated notice, until the caller reacts to it.
        self._intro = ""
        self._intro_at = 0.0
        # The caller cut the AI notice off: say it before the next words.
        self.disclosure_due = reconnect.disclosure_due if reconnect else False
        # Part of a reply was sent, so the notice waits for the next one.
        self._mid_reply = False
        self._words_per_minute = float(words_per_minute)
        self._pacer = PacedNarrationStreamer(clock=clock, sleeper=sleeper, window=lookahead)
        self._send_lock = asyncio.Lock()
        self._calls_registry = calls_registry

    @property
    def history(self) -> list[dict[str, str]]:
        return self.orchestrator.history

    @property
    def language(self) -> str:
        return self.orchestrator.bcp47

    async def aclose(self) -> None:
        await self._cancel_stream()
        try:
            self.orchestrator.checkpoint(self.call_id)
        except ValueError:
            logger.info("session checkpoint skipped")
        await self.orchestrator.aclose()

    async def switch_language(
        self, websocket: WebSocket, language: str, *, explicit: bool = True
    ) -> bool:
        """Switch TTS and transcription. Emit Twilio's language message at most once."""

        code = canonical_language(language)
        if code is None:
            return False
        if explicit:
            self.chosen_language = code
        if code == self.language:
            return False
        self.orchestrator.switch_language(code)
        await self._send_json(websocket, language_message(self.orchestrator.bcp47))
        logger.info("conversation relay language updated")
        return True

    async def on_message(self, websocket: WebSocket, raw: str) -> None:
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("ignored conversation relay message: invalid json")
            return
        if not isinstance(message, dict):
            logger.warning("ignored conversation relay message: not an object")
            return
        kind = message.get("type")
        if self.transfer_sent:
            await self._forget_after_transfer(message)
            return
        if self._reconnect and self.preferences is None:
            if kind != "setup":
                logger.info("ignored conversation relay message before reconnect setup")
                return
            if not _reconnect_requested(message) or message.get("callSid") != self._reconnect.call_sid:
                await websocket.close(code=_UNAUTHORIZED_CLOSE)
                raise WebSocketDisconnect(code=_UNAUTHORIZED_CLOSE)
        if kind == "setup":
            await self._on_setup(websocket, message)
            return
        if kind == "prompt":
            await self._on_prompt(websocket, message)
            return
        if kind == "interrupt":
            logger.info("conversation relay interrupt received")
            listening = self._input_timer is not None or self._model_turn
            await self._on_interrupt(message)
            if listening and not self._narrating:
                self._listen(websocket)
            return
        if is_language_directive(message):
            await self._on_directive(websocket, message)
            return
        if kind == "dtmf":
            logger.info("conversation relay dtmf received")
            digit = message.get("digit")
            if isinstance(digit, str) and digit.strip():
                await self._on_dtmf(websocket, digit.strip())
            return
        if kind == "error":
            logger.warning("conversation relay session reported an error")
            return
        logger.info("ignored conversation relay message type")

    async def _on_setup(self, websocket: WebSocket, message: Mapping[str, object]) -> None:
        if self.preferences is not None:
            logger.info("ignored duplicate conversation relay setup")
            return
        call_sid = message.get("callSid")
        if isinstance(call_sid, str) and call_sid.strip():
            self.call_id = call_sid.strip()
            # Register this call's orchestrator in the app's calls registry for /events routing
            if self._calls_registry is not None:
                # Remove any temporary entry for this orchestrator
                for key, orch in list(self._calls_registry.items()):
                    if orch is self.orchestrator:
                        del self._calls_registry[key]
                self._calls_registry[self.call_id] = self.orchestrator
        self.caller_id = _caller_id(message)
        self.orchestrator.identify(self.caller_id)
        if self.orchestrator.forgotten:
            # Count questions under a one-off key, not under the number just given.
            self.orchestrator.forget_conversation()
        called = message.get("to")
        call_type = message.get("callType")
        phone = call_type == "PSTN" or (call_type is None and is_e164(self.caller_id))
        if (
            self._crew_transfers is not None
            and isinstance(called, str)
            and is_e164(called)
            and phone
            and not self.caller_id.startswith("client:")
            and message.get("direction", "inbound") == "inbound"
        ):
            self._crew_called_number = called
        logger.info("conversation relay setup received")
        parameters = message.get("customParameters")
        if self._reconnect is not None:
            self.preferences = self._reconnect.preferences
        else:
            self.preferences = call_parameters(parameters) if isinstance(parameters, dict) else {}
        initial = canonical_language(self.preferences.get("lang"))
        if initial is not None:
            # The parent TwiML already selected the same TTS and STT language.
            # A known initial language is a lock, unless a reconnect already saved one.
            self.orchestrator.switch_language(initial)
            if self.chosen_language is None:
                self.chosen_language = initial
        if duration := self.preferences.get("duration"):
            self.orchestrator.select_story_duration(duration)
        reconnecting = self._reconnect is not None or _reconnect_requested(message)
        if _reconnect_requested(message):
            await self.orchestrator.restore_session(self.call_id)
            if self.chosen_language and self.chosen_language != self.language:
                self.orchestrator.switch_language(self.chosen_language)
            expected = initial or "en-US"
            if self.language != expected:
                await self._send_json(websocket, language_message(self.orchestrator.bcp47))
        mode = self.preferences.get("mode")
        self._welcome_menu = use_pstn_welcome_menu(
            called=called,
            caller=self.caller_id,
            mode=mode,
            call_type=call_type,
        )
        if self._welcome_menu:
            if reconnecting:
                saved = self.preferences.get("menu_step")
                self._menu_step = int(saved) if saved in {"1", "2"} else (
                    2 if (self.chosen_language or initial) else 1
                )
            else:
                self._menu_step = 2 if initial else 1
            self.preferences["menu_step"] = str(self._menu_step)
        if self._reconnect is None and not _reconnect_requested(message):
            self._start_intro(
                welcome_greeting(self.preferences.get("lang"), menu=self._welcome_menu)
            )
        if self._welcome_menu or mode == "chat":
            self._listen(websocket, self._intro)
            return
        self._resume_after_answer = False
        self._resume_cue = False
        await self._cancel_stream()
        generation = self._generation
        self._stream_task = asyncio.create_task(self._narrate(websocket, generation))

    async def _on_directive(self, websocket: WebSocket, message: Mapping[str, object]) -> None:
        requested = directive_language(message)
        if requested is None:
            logger.warning("ignored conversation relay language directive")
            return
        resume = self._narrating
        listening = self._input_timer is not None and not self._input_timer.done()
        await self._cancel_stream()
        await self.switch_language(websocket, requested)
        if resume:
            generation = self._generation
            self._stream_task = asyncio.create_task(self._narrate(websocket, generation))
        elif listening and not self._narrating:
            self._listen(websocket)

    def _listen(self, websocket: WebSocket, prompt: str = "") -> None:
        """One recovery prompt if STT never delivers a final turn. Never store partials."""
        if self._input_timer is not None:
            self._input_timer.cancel()
        generation = self._generation

        async def remind() -> None:
            remaining = max(0.0, self._playback_until - self._clock.now())
            await asyncio.sleep(remaining + estimate_spoken_seconds(prompt) + _INPUT_TIMEOUT_S)
            logger.warning("conversation relay received no final transcript")
            line = _REPEAT[self.language]
            if self._welcome_menu:
                line += " " + self._menu_prompt()
            try:
                await self._send_text(websocket, generation, line, last=True)
            finally:
                if self._input_timer is asyncio.current_task():
                    self._input_timer = None

        self._input_timer = asyncio.create_task(remind())

    async def _on_prompt(self, websocket: WebSocket, message: Mapping[str, object]) -> None:
        if message.get("last") is False:
            if self._input_timer is not None:
                self._listen(websocket)
            return
        voice = message.get("voicePrompt")
        if not isinstance(voice, str) or not voice.strip():
            return
        # Taken now, not in the turn: a turn that is cut off before it starts must not
        # leave the question open for the next words.
        answer_window = self.orchestrator.take_question()
        resume_film = await self._stop_speaking(over_intro=self._spoke_over_intro(voice))
        requested = language_intent(voice)
        language_handled = False
        if self._welcome_menu and self._menu_step == 1:
            # Step 1: the language question. Nothing is locked until a key or clear speech.
            if (
                requested is not None
                and language_only_request(voice)
                and not _asks_for_story(voice)
                and not _asks_for_chat(voice)
            ):
                await self.switch_language(websocket, requested)
                await self._show_menu_step2(websocket)
                return
            if requested is not None:
                await self.switch_language(websocket, requested)
            elif opens_in_french(voice):
                await self.switch_language(websocket, "fr-FR")
            elif self.chosen_language is not None:
                pass  # already locked by a directive or the call's initial language
            elif opens_in_english(voice):
                await self.switch_language(websocket, "en-US")
            else:
                if detect_opt_out(voice).opted_out:
                    await self._forget_caller(websocket, resume_film)
                    return
                if _may_be_forget_request(voice):
                    self._say_fixed(
                        websocket, FORGET_HELP[self.orchestrator.language], resume_film
                    )
                    return
                await self._ask_language_question(websocket)
                return
            self._set_menu_step(2)
            language_handled = True
        # Spoken choices and clear French take precedence over stale STT tags.
        if not language_handled:
            if requested is not None:
                await self.switch_language(websocket, requested)
                if (
                    self._welcome_menu
                    and language_only_request(voice)
                    and not _asks_for_story(voice)
                    and not _asks_for_chat(voice)
                ):
                    await self._repeat_menu(websocket)
                    return
                if not self._welcome_menu and resume_film and language_only_request(voice):
                    generation = self._generation
                    self._stream_task = asyncio.create_task(self._narrate(websocket, generation))
                    return
            elif opens_in_french(voice):
                await self.switch_language(websocket, "fr-FR")
            elif not self.chosen_language and (tag := prompt_language(message, voice)):
                await self.switch_language(websocket, tag, explicit=False)
            elif self.chosen_language is None and opens_in_english(voice):
                await self.switch_language(websocket, "en-US")
        if detect_opt_out(voice).opted_out:
            await self._forget_caller(websocket, resume_film)
            return
        if _may_be_forget_request(voice):
            # It may be a request to be forgotten, so nothing else happens here: no
            # transfer, no note, no text, no model, and the words are not kept.
            self._say_fixed(websocket, FORGET_HELP[self.orchestrator.language], resume_film)
            return
        if self._welcome_menu and _asks_for_story(voice):
            await self._begin_menu_story(websocket)
            return
        if self._welcome_menu and _is_clear_opening(voice):
            await self._show_menu_step2(websocket)
            return
        if self._welcome_menu and _asks_for_chat(voice):
            await self._enter_menu_chat(websocket)
            return
        if (
            self._welcome_menu
            and not _spoken_story_request(voice)
            and not _keeps_menu_open(voice)
        ):
            # Remember the choice even if the socket drops mid-answer.
            self._select_menu_chat()
        prior = [dict(turn) for turn in self.orchestrator.history]
        self.orchestrator.record_turn("user", self.orchestrator.stored_user_text(voice))
        self._reply_unsettled = True
        generation = self._generation
        self._stream_task = asyncio.create_task(
            self._run_turn(websocket, voice, prior, generation, resume_film, answer_window)
        )

    async def _on_dtmf(self, websocket: WebSocket, digit: str) -> None:
        """9 forgets the caller on every call. 1 and 2 answer the welcome menu.

        On any call, a digit pressed over the AI notice makes it due again.
        """

        # A key is not a yes, and it closes the callback question.
        self.orchestrator.take_question()
        # Twilio documents ``interrupt`` for speech only, so a key is judged by time.
        over_notice = self.notice_unheard()
        if over_notice:
            self.disclosure_due = True
            self._intro = ""
        if self.preferences is not None and detect_opt_out(dtmf=digit).opted_out:
            await self._forget_caller(
                websocket, await self._stop_speaking(over_intro=over_notice)
            )
            return
        if over_notice and self._narrating:
            # The key stopped the audio, and the film queued behind it is lost.
            await self._cancel_stream()
            self._rewind_unheard_film()
            # An interrupt may cancel the new task before it has started.
            self._resume_after_answer = True
            self._stream_task = asyncio.create_task(
                self._narrate(websocket, self._generation)
            )
            return
        if not self._welcome_menu or self.preferences is None:
            return
        if self._stream_task is not None and not self._stream_task.done():
            logger.info("dtmf digit ignored while a turn is in flight")
            return
        if self._menu_step == 1:
            if digit in {"1", "2"}:
                await self.switch_language(websocket, "en-US" if digit == "1" else "fr-FR")
                await self._show_menu_step2(websocket)
                return
            logger.info("dtmf digit ignored")
            return
        if digit == "1":
            await self._enter_menu_chat(websocket)
            return
        if digit == "2":
            await self._begin_menu_story(websocket)
            return
        logger.info("dtmf digit ignored")

    async def _repeat_menu(self, websocket: WebSocket) -> None:
        if self._menu_step == 1:
            token = LANGUAGE_MENU_OPTIONS
        else:
            welcome = "Bienvenue à bord." if self.language == "fr-FR" else "Welcome aboard."
            token = f"{welcome} {self._menu_options()}"
        await self._send_text(websocket, self._generation, token, last=True)
        self._listen(websocket)

    async def _show_menu_step2(self, websocket: WebSocket) -> None:
        self._set_menu_step(2)
        await self._repeat_menu(websocket)

    async def _ask_language_question(self, websocket: WebSocket) -> None:
        """Repeat the bilingual step-1 doubt question without locking a language."""

        self._set_menu_step(1)
        await self._repeat_menu(websocket)

    async def _enter_menu_chat(self, websocket: WebSocket) -> None:
        self._select_menu_chat()
        token = (
            "Je vous écoute. Que puis-je pour vous ?"
            if self.language == "fr-FR"
            else "I'm listening. What would you like to know?"
        )
        await self._send_text(websocket, self._generation, token, last=True)
        self._listen(websocket)

    async def _stop_speaking(self, *, over_intro: bool) -> bool:
        """Stop the current reply. True when the film should go on after the next one.

        ``over_intro``: the caller cut the greeting, so the film behind it was not heard.
        """

        was_narrating = self._narrating
        resume_film = was_narrating or self._resume_after_answer
        self._resume_after_answer = False
        await self._cancel_stream()
        if over_intro and was_narrating:
            self._rewind_unheard_film()
        self._reply_unsettled = False
        self._model_turn = False
        return resume_film

    async def _forget_after_transfer(self, message: Mapping[str, object]) -> None:
        """A late "forget me" or 9. The relay has ended, so Twilio speaks the result."""

        kind, voice, digit = (message.get(key) for key in ("type", "voicePrompt", "digit"))
        if kind == "prompt" and message.get("last") is not False and isinstance(voice, str):
            asked = detect_opt_out(voice).opted_out
        else:
            asked = kind == "dtmf" and isinstance(digit, str) and digit.strip() == "9"
        if not asked:
            return
        transfer = (self._crew_transfers or {}).get(self.call_id)
        if transfer is not None:
            # First, so that the crew is not called while the data is being deleted.
            transfer.forget_caller()
            transfer.language = self.orchestrator.language
            # True until the deletion has worked, even if the call ends during it.
            transfer.goodbye = self.orchestrator.forget_reply(False)
            transfer.deletion_ended = asyncio.Event()
        try:
            reply = await self._delete_caller()
            if transfer is not None:
                transfer.goodbye = reply
        finally:
            if transfer is not None and transfer.deletion_ended is not None:
                transfer.deletion_ended.set()

    async def _forget_caller(self, websocket: WebSocket, resume_film: bool) -> None:
        """Delete first, then answer. The AI notice waits for the next reply.

        The answer is not a task: an interrupt could cancel a task before it starts.
        """

        reply = clean_speech(await self._delete_caller(), self.language)
        generation, menu = self._generation, self._welcome_menu
        await self._send_text(
            websocket, generation, reply, last=not menu, hold_notice=True, interruptible=False
        )
        if menu:
            await self._send_text(websocket, generation, " " + self._menu_prompt(), last=True)
        self._resume_after_answer = resume_film
        if resume_film:
            self._stream_task = asyncio.create_task(self._narrate(websocket, generation))
        else:
            self._listen(websocket)

    async def _delete_caller(self) -> str:
        """Delete what the app holds about the caller. Return what to say about it."""

        caller_key = self.orchestrator.caller_key
        others: list[CaptainOrchestrator | RelayReconnect] = []
        if caller_key is not None:
            # Another call of the same person may be open, ringing the crew, or
            # waiting to reconnect. None of them may write the data back.
            for transfer in (self._crew_transfers or {}).values():
                if transfer.caller == self.caller_id:
                    transfer.forget_caller()
            for call in (self._calls_registry or {}).values():
                if call.caller_key == caller_key:
                    call.forget_conversation()
                    others.append(call)
            for waiting in (self._reconnects or {}).values():
                if waiting.caller_key == caller_key:
                    waiting.forget_caller()
                    others.append(waiting)
        worked = await self.orchestrator.forget_caller(
            caller_id=self.caller_id, call_id=self.call_id
        )
        for other in others:
            # The shared record is gone. Their own "forget me" must still say it.
            other.crew_has_note = other.crew_has_note or self.orchestrator.crew_has_note
        return self.orchestrator.forget_reply(worked)

    def _say_fixed(self, websocket: WebSocket, reply: str, resume_film: bool) -> None:
        """Say one fixed reply, then go back to the menu or the film."""

        self._stream_task = asyncio.create_task(
            self._send_fixed(websocket, self._generation, reply, resume_film)
        )

    async def _send_fixed(
        self,
        websocket: WebSocket,
        generation: int,
        reply: str,
        resume_film: bool,
    ) -> None:
        await self._send_text(websocket, generation, clean_speech(reply, self.language))
        if self._welcome_menu:
            await self._send_text(websocket, generation, " " + self._menu_prompt())
        await self._send_text(websocket, generation, "", last=True)
        if resume_film:
            await self._narrate_body(websocket, generation)
        else:
            self._listen(websocket)

    def _menu_options(self) -> str:
        return MENU_OPTIONS_FR if self.language == "fr-FR" else MENU_OPTIONS_EN

    def _menu_prompt(self) -> str:
        if self._menu_step == 1:
            return LANGUAGE_MENU_OPTIONS
        return self._menu_options()

    def _set_menu_step(self, step: int) -> None:
        self._menu_step = step
        if self.preferences is not None:
            self.preferences["menu_step"] = str(step)

    def _close_menu(self) -> None:
        self._welcome_menu = False
        self._menu_step = 0
        if self.preferences is not None:
            self.preferences.pop("menu_step", None)

    def _select_menu_chat(self) -> None:
        """Keep chat selected across reconnects for both speech and digit 1."""
        self._close_menu()
        if self.preferences is not None:
            self.preferences["mode"] = "chat"

    async def _begin_menu_story(self, websocket: WebSocket) -> None:
        """Start the film the way digit 2 does, and close the menu."""

        self._close_menu()
        if self.preferences is not None:
            self.preferences["mode"] = "story"
        self._resume_after_answer = False
        self._resume_cue = False
        await self._cancel_stream()
        generation = self._generation
        self._stream_task = asyncio.create_task(self._narrate(websocket, generation))

    async def _on_interrupt(self, message: Mapping[str, object]) -> None:
        busy = self._stream_task is not None and not self._stream_task.done()
        if busy and not self._narrating and self.orchestrator.note_untold:
            # Nothing is playing while a note is being sent, and he has to say the result.
            return
        was_narrating = self._narrating
        await self._cancel_stream()
        heard = _spoken_until_interrupt(message)
        try:
            _log_speech_timing(message, heard, self.language, narrating=was_narrating)
        except Exception:
            logger.debug("speech timing was not logged", exc_info=True)
        of_reply = self._without_notice(heard)
        if self._model_turn and is_holding_speech(of_reply, self.orchestrator.language):
            of_reply = ""
        self.orchestrator.reply_cut(of_reply)
        self._trim_interrupted_reply(of_reply)
        after_intro = self._heard_after_intro(heard)
        if was_narrating:
            if after_intro is None:
                self._rewind_unheard_film()
            else:
                self._rewind_narration(after_intro)
            self._resume_after_answer = True
            self._resume_cue = True

    async def _run_turn(
        self,
        websocket: WebSocket,
        voice: str,
        prior: list[dict[str, str]],
        generation: int,
        resume_film: bool,
        answer_window: tuple[float, float] | None,
    ) -> None:
        speech = SpeechBuffer(self.language)
        callback_number = self.caller_id if _E164.fullmatch(self.caller_id) else None
        deadline_at = self.deadline_at
        crew_transfers = self._crew_transfers
        call_usage = self._call_usage
        notice_seconds = self._due_notice_seconds()
        announcement_seconds = _CREW_ANNOUNCEMENT_SECONDS + notice_seconds
        crew_transfer_available = (
            crew_transfers is not None
            and call_usage is not None
            and self.call_id not in crew_transfers
            and bool(self._crew_called_number)
            and self.call_id != "call"
            and deadline_at is not None
            and deadline_at - asyncio.get_running_loop().time() >= announcement_seconds + 1
            and (self._call_block_reason is None or self._call_block_reason() is None)
        )

        ready = asyncio.Event()
        deadline = asyncio.timeout(None)

        async def continue_waiting(delay: float) -> None:
            # ConversationRelay queues non-preemptible messages in order. Estimate
            # only when to queue a second passage, never when to send the answer.
            try:
                await asyncio.wait_for(ready.wait(), delay)
            except TimeoutError:
                if not ready.is_set():
                    await self._send_text(
                        websocket, generation, CONTINUATION[self.orchestrator.language],
                        last=True, interruptible=True, preemptible=False,
                    )

        async def start_model() -> None:
            self._model_turn = True
            line = introduction(self.orchestrator.language, self._previous_intro)
            self._previous_intro = line
            await self._send_text(
                websocket, generation, line, last=True, interruptible=True, preemptible=False
            )
            deadline.reschedule(asyncio.get_running_loop().time() + _MODEL_DEADLINE_S)
            seconds = estimate_spoken_seconds(line, words_per_minute=self._words_per_minute)
            tasks.create_task(continue_waiting(notice_seconds + seconds - _QUEUE_AHEAD_S))

        async def sink(delta: str) -> None:
            self._ensure_current(generation)
            if token := speech.feed(delta):
                ready.set()
                await self._send_text(websocket, generation, token)

        film = self.orchestrator.narration
        try:
            async with deadline, asyncio.TaskGroup() as tasks:
                turn = await self.orchestrator.handle_utterance(
                    voice,
                    caller_id=self.caller_id,
                    call_id=self.call_id,
                    sms_to=callback_number,
                    history_override=prior,
                    token_sink=sink,
                    on_model_start=start_model,
                    commit=False,
                    crew_transfer_available=crew_transfer_available,
                    answer_window=answer_window,
                )
                ready.set()
        except Exception as exc:  # noqa: BLE001 - keep a failed background turn audible
            # A failed background turn used to leave the socket open but silent.
            # Do not include exception messages, which can contain caller text.
            self._ensure_current(generation)
            logger.warning(
                "captain turn failed timeout=%s error=%s", deadline.expired(), type(exc).__name__
            )
            await self._send_fixed(
                websocket, generation, canned_captain_reply(self.language), resume_film
            )
            return
        narration = self.orchestrator.narration
        if turn.story_duration is not None:
            self._story_duration_selected(turn.story_duration, restarted=narration is not film)
        menu_kept = (
            self._welcome_menu
            and _keeps_menu_open(voice)
            and turn.story_duration is None
            and not turn.start_narration
            and not turn.crew_transfer
            and self.orchestrator.answer_window is None
        )
        if self._welcome_menu and self.preferences is not None and not menu_kept:
            if turn.story_duration is not None or turn.start_narration:
                self.preferences["mode"] = "story"
            self._close_menu()
        self._ensure_current(generation)
        extra: dict[str, object] = (
            {"interruptible": False} if turn.money_refused or turn.crew_transfer else {}
        )
        token = speech.finish() if speech.received else clean_speech(turn.text, self.language)
        if turn.llm_invoked and not self._mid_reply and not token.strip():
            # For example, the entire model answer was markup removed by the TTS cleaner.
            logger.warning("model reply contained no speakable text")
            await self._send_fixed(
                websocket, generation, canned_captain_reply(self.language), resume_film
            )
            return
        if token:
            await self._send_text(websocket, generation, token, **extra)
        if menu_kept:
            # Played in another language, or missed: repeat the options. The
            # caller may talk over them, even after a money refusal.
            await self._send_text(websocket, generation, " " + self._menu_prompt())
        await self._send_text(websocket, generation, "", last=True, **extra)
        self.orchestrator.reply_said(after_seconds=notice_seconds)
        stored = redact_stored_text(turn.text)
        if stored.strip() and self._reply_unsettled:
            self.orchestrator.record_turn("assistant", stored)
        self.orchestrator.persist_caller(self.caller_id, stored)
        if generation != self._generation:
            return
        if turn.crew_transfer:
            assert deadline_at is not None and crew_transfers is not None and call_usage is not None
            # ConversationRelay does not report when the announcement finishes playing.
            await asyncio.sleep(announcement_seconds)
            self._ensure_current(generation)
            if self._call_block_reason is not None and self._call_block_reason() is not None:
                return
            if self.call_id in crew_transfers or self.orchestrator.forgotten:
                return
            transfer = CrewTransfer(
                deadline_at=deadline_at,
                caller=self.caller_id,
                called_number=self._crew_called_number,
                language=turn.language,
                call_usage=call_usage,
            )
            transfer.expiry_timer = asyncio.get_running_loop().call_at(
                transfer.expires_at, finish_crew_transfer, crew_transfers, self.call_id
            )
            # The action webhook can arrive before the relay disconnects.
            crew_transfers[self.call_id] = transfer
            self.transfer_sent = True
            await self._send_json(websocket, {
                "type": "end",
                "handoffData": json.dumps({"reasonCode": CREW_TRANSFER_REASON}),
            })
            return
        if self.orchestrator.answer_window is not None:
            # The film waits for the answer.
            self._resume_after_answer = resume_film
            return
        if self.orchestrator.narration is not None and (resume_film or turn.start_narration):
            self._reply_unsettled = False
            await self._narrate_body(websocket, generation)
        else:
            self._listen(websocket)

    async def _narrate(self, websocket: WebSocket, generation: int) -> None:
        self._narrating = True
        try:
            await self._narrate_body(websocket, generation)
        finally:
            self._narrating = False

    async def _narrate_body(self, websocket: WebSocket, generation: int) -> None:
        narration = self.orchestrator.narration
        if narration is None or narration.state is NarrationState.COMPLETED:
            self._resume_cue = False
            return
        self._narrating = True
        self._pacer.reset()
        previous = narration.after_sentence
        if self._resume_cue and narration.state in (NarrationState.PAUSED, NarrationState.DETOUR):
            await self._send_resume_cue(websocket, generation, narration)
            if generation == self._generation:
                self._resume_cue = False

        async def _hook(_live: object, line: SpokenLine) -> None:
            self._ensure_current(generation)
            guarded = guard_spoken_reply(
                line.text,
                NO_NUMBER_FILTER,
                lang=self.orchestrator.language,
            ).text
            spoken = clean_speech(guarded, self.language) if guarded else ""
            if not spoken:
                await self._send_text(websocket, generation, "", last=True)
                return
            chunk = _chunk_for_line(
                line,
                text=spoken,
                sequence_index=len(self._pacer.sent),
                words_per_minute=self._words_per_minute,
            )
            committed = False
            try:
                if not await self._pacer.begin_send(chunk):
                    self._pacer.drop(chunk)
                    raise asyncio.CancelledError
                await self._send_text(websocket, generation, spoken)
                self._pacer.commit(chunk)
                committed = True
                await self._send_text(websocket, generation, "", last=True)
            except asyncio.CancelledError:
                if not committed:
                    self._pacer.drop(chunk)
                raise

        narration.after_sentence = _hook
        try:
            if narration.state in (NarrationState.PAUSED, NarrationState.DETOUR):
                await narration.resume()
            elif narration.state is not NarrationState.PLAYING:
                await narration.play()
        finally:
            narration.after_sentence = previous
            self._narrating = False

    def _story_duration_selected(self, duration: str, *, restarted: bool) -> None:
        """Record a spoken story length as if the call page had sent it.

        The Captain has already loaded that edition. Keeping the value in the
        preferences lets a reconnect load the same edition, and the call loop
        moves the hangup to match. A newly loaded edition starts at its first
        sentence, so there is nothing to announce a resume from.
        """

        if restarted:
            self._resume_cue = False
        if self.preferences is not None:
            self.preferences["duration"] = duration
        if self.on_story_duration is not None:
            self.on_story_duration(duration)

    def _ensure_current(self, generation: int) -> None:
        if generation != self._generation:
            raise asyncio.CancelledError

    def _trim_interrupted_reply(self, spoken: str) -> None:
        if not self._reply_unsettled:
            return
        history = self.orchestrator.history
        if history and history[-1].get("role") == "assistant":
            history.pop()
        if spoken:
            self.orchestrator.record_turn("assistant", redact_stored_text(spoken))
        self._reply_unsettled = False

    def _start_intro(self, text: str) -> None:
        self._intro = text
        self._intro_at = self._clock.now()

    def _intro_age(self) -> float:
        return self._clock.now() - self._intro_at

    def notice_unheard(self) -> bool:
        """True while the AI notice in the current intro may still be playing."""

        return bool(self._intro) and self._intro_age() < (
            _notice_seconds(self._intro) + _INTRO_SLACK_SECONDS
        )

    def _due_notice_seconds(self) -> float:
        """Time to play the AI notice when it comes before the next reply, else 0."""

        if not self.disclosure_due:
            return 0.0
        return estimate_spoken_seconds(_DISCLOSURES[self.language])

    def _without_notice(self, heard: str) -> str:
        """What was heard of the reply itself, when a repeated AI notice came first."""

        if self._intro not in _DISCLOSURES.values():
            return heard
        notice, words = normalize_spoken(self._intro), heard.split()
        if notice.startswith(normalize_spoken(heard)):
            return ""
        for count in range(1, len(words)):
            if normalize_spoken(" ".join(words[:count])) == notice:
                return " ".join(words[count:])
        return heard

    def _spoke_over_intro(self, voice: str) -> bool:
        """True when ``voice`` began over an intro that no ``interrupt`` ended.

        Twilio does not document an ``interrupt`` for the welcome greeting. A
        prompt arrives after the caller stops talking, so the length of what
        they said is taken off. No slack is added: a caller who waits for the
        greeting to end must not hear the notice again.
        """

        intro, self._intro = self._intro, ""
        if not intro:
            return False
        began = self._intro_age() - estimate_spoken_seconds(
            voice, words_per_minute=_CALLER_WORDS_PER_MINUTE
        )
        if began < _notice_seconds(intro):
            self.disclosure_due = True
        return began < estimate_spoken_seconds(intro)

    def _heard_after_intro(self, utterance: str) -> str | None:
        """Return what was heard after the greeting or a repeated notice.

        ``None`` means the caller spoke before anything else was played. When the
        notice itself was cut off, it becomes due again. The words Twilio reports
        decide. The clock is used when it reports none, when they match nothing,
        and to ignore a word or two that merely resemble an old intro.
        """

        intro, spoken_intro = normalize_spoken(self._intro), self._intro
        unheard = self.notice_unheard()
        self._intro = ""
        heard = normalize_spoken(utterance)
        if not intro:
            return utterance
        if heard.startswith(intro):
            return heard[len(intro) :].strip() or None
        playing = self._intro_age() < estimate_spoken_seconds(intro) + _INTRO_SLACK_SECONDS
        if not heard:
            if not playing:
                return utterance
            self.disclosure_due = self.disclosure_due or unheard
            return None
        # Twilio may report the greeting so far, or only its current sentence.
        start = f" {intro}".find(f" {heard}")
        in_film = match_utterance(heard, self._pacer.sent) is not None
        if start < 0:
            if in_film or self._intro_age() >= _notice_seconds(spoken_intro):
                return utterance
            self.disclosure_due = True
            return None
        if not playing and (in_film or start > 0 or heard.count(" ") < 2):
            return utterance
        before, notice = _notice_in(spoken_intro)
        if start + len(heard) < len(normalize_spoken(before + notice)):
            self.disclosure_due = True
        return None

    def _rewind_unheard_film(self) -> None:
        """Return to the first film sentence sent since the film last started."""

        narration = self.orchestrator.narration
        if narration is None or narration.state is NarrationState.PLAYING or not self._pacer.sent:
            return
        first = self._pacer.sent[0]
        narration.rewind(first.chapter_id, first.sentence_index)

    def _rewind_narration(self, utterance: str) -> None:
        """Move the film cursor to the sentence ``utterance`` actually reached.

        An empty or unmatched utterance keeps the cursor ``stop`` already
        parked, including a sentence that was taken from the iterator and
        never written. A partial prefix replays the cut-off sentence. A full
        match continues at the next sentence. A chunk cancelled before
        ``commit`` (held back) was never delivered, so the caller never heard
        it: it is dropped from the interrupted stream and replayed on resume.
        """

        narration = self.orchestrator.narration
        if narration is None or narration.state is NarrationState.PLAYING:
            return
        match = match_utterance(utterance, self._pacer.sent)
        if match is None:
            return
        if match.partial:
            narration.rewind(match.chunk.chapter_id, match.chunk.sentence_index)
            return
        following = narration.following_cursor(
            match.chunk.chapter_id,
            match.chunk.sentence_index,
        )
        if following is None:
            narration.complete_after_interrupt()
            return
        narration.rewind(following.chapter_id, following.sentence_index)

    def _restore_unsent(self, narration: LiveNarration | None) -> None:
        """Put an unsent sentence back so a cancel does not skip it."""

        if narration is None or narration.state is NarrationState.PLAYING:
            return
        held = self._pacer.held_back
        if not held:
            return
        target = held[0]
        cursor = narration.cursor
        if cursor == (target.chapter_id, target.sentence_index):
            return
        narration.rewind(target.chapter_id, target.sentence_index)

    async def _send_resume_cue(
        self,
        websocket: WebSocket,
        generation: int,
        narration: LiveNarration,
    ) -> None:
        metadata = narration.cursor_metadata()
        cursor = narration.cursor
        if metadata is None or cursor is None:
            return
        origin, destination, place = place_names(metadata, cursor.chapter_id)
        cue = resume_announcement(
            self.orchestrator.language,
            origin=origin,
            destination=destination,
            place=place,
        )
        guarded = guard_spoken_reply(
            cue,
            NO_NUMBER_FILTER,
            lang=self.orchestrator.language,
        ).text
        spoken = clean_speech(guarded, self.language) if guarded else ""
        if not spoken:
            return
        await self._send_text(websocket, generation, spoken)
        await self._send_text(websocket, generation, "", last=True)

    async def _cancel_stream(self) -> None:
        """Invalidate this turn, cancel the stream task, and wait until it stops."""

        self._generation += 1
        self._playback_until = 0.0
        if self._input_timer is not None:
            self._input_timer.cancel()
            self._input_timer = None
        self._mid_reply = False
        task = self._stream_task
        self._stream_task = None
        self._pacer.stop()
        narration = self.orchestrator.narration
        if narration is not None and narration.state is NarrationState.PLAYING:
            narration.pause()
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._restore_unsent(narration)

    async def _send_text(
        self,
        websocket: WebSocket,
        generation: int,
        token: str,
        *,
        last: bool = False,
        hold_notice: bool = False,
        **options: object,
    ) -> None:
        """Send one token. ``hold_notice``: a due AI notice waits for the next reply."""

        async with self._send_lock:
            self._ensure_current(generation)
            notice = ""
            due = self.disclosure_due and not hold_notice
            if due and token.strip() and not self._mid_reply:
                notice = _DISCLOSURES[self.language]
                token = f"{notice} {token.lstrip()}"
            await websocket.send_json({"type": "text", "token": token, "last": last, **options})
            # A fast reply may still be queued behind the holding speech and AI notice.
            if token and not self._narrating:
                self._playback_until = max(self._clock.now(), self._playback_until) + (
                    estimate_spoken_seconds(token, words_per_minute=self._words_per_minute)
                )
            self._mid_reply = not last and (self._mid_reply or bool(token.strip()))
            if notice:
                self.disclosure_due = False
                self._start_intro(notice)

    async def _send_json(self, websocket: WebSocket, payload: Mapping[str, object]) -> None:
        async with self._send_lock:
            await websocket.send_json(dict(payload))


def _caller_id(message: Mapping[str, object]) -> str:
    for key in ("from", "From", "caller"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "anonymous-caller"


def _reconnect_requested(message: Mapping[str, object]) -> bool:
    kind = message.get("connectionType", message.get("connection_type"))
    if isinstance(kind, str) and kind.strip().casefold() == "reconnect":
        return True
    return message.get("reconnect") is True


def _notice_in(intro: str) -> tuple[str, str]:
    """Split off what ``intro`` says before the AI notice, and the notice itself."""

    for notice in _DISCLOSURES.values():
        before, found, _after = intro.partition(notice)
        if found:
            return before, notice
    return "", ""


def _notice_seconds(intro: str) -> float:
    """Estimated time from the start of ``intro`` to the end of its AI notice."""

    return estimate_spoken_seconds("".join(_notice_in(intro)))


def _spoken_until_interrupt(message: Mapping[str, object]) -> str:
    utterance = message.get("utteranceUntilInterrupt")
    if not isinstance(utterance, str):
        return ""
    return utterance.strip()


def _log_speech_timing(
    message: Mapping[str, object], heard: str, language: str, *, narrating: bool
) -> None:
    """Log how fast the real voice spoke, as counts only, never the words.

    ``python -m voice_ai.speech_timing`` reads these lines back and compares
    them with the rates the story editions and the pacer assume.
    """

    duration = message.get("durationUntilInterruptMs")
    if isinstance(duration, bool) or not isinstance(duration, (int, float, str)):
        return
    try:
        milliseconds = float(duration)
    except (ValueError, OverflowError):
        return
    words = len(normalize_spoken(heard).split())
    if not words or not math.isfinite(milliseconds) or milliseconds <= 0:
        return
    try:
        lang = normalize_lang(language)
    except (TypeError, ValueError):
        return
    logger.info(
        "speech timing lang=%s narrating=%d chars=%d words=%d ms=%d",
        lang,
        int(narrating),
        len(heard),
        words,
        round(milliseconds),
    )


def _chunk_for_line(
    line: SpokenLine,
    *,
    text: str,
    sequence_index: int,
    words_per_minute: float,
) -> NarrationChunk:
    metadata = line.metadata if isinstance(line.metadata, Mapping) else {}
    origin, destination, place = place_names(metadata, line.chapter_id)
    return NarrationChunk(
        chapter_id=line.chapter_id,
        sentence_index=line.sentence_index,
        text=text,
        duration_seconds=estimate_spoken_seconds(text, words_per_minute=words_per_minute),
        sequence_index=sequence_index,
        origin=origin,
        destination=destination,
        place=place,
    )


def _valid_relay_signature(websocket: WebSocket) -> bool:
    try:
        url = signed_relay_url(websocket)
    except ValueError:
        return False
    if not url.startswith("wss://"):
        return False
    token = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
    signature = websocket.headers.get("x-twilio-signature")
    # Twilio documents a trailing slash variant for Voice WSS signatures.
    endpoint, separator, query = url.partition("?")
    with_slash = f"{endpoint.rstrip('/')}/{separator}{query}"
    return signature_is_valid(token, url, None, signature) or signature_is_valid(
        token, with_slash, None, signature
    )


async def handle_captain_relay(
    websocket: WebSocket,
    *,
    orchestrator: CaptainOrchestrator,
    tokens: CallTokenStore,
    max_call_seconds: float,
    call_block_reason: Callable[[], str | None],
    call_usage: CallUsage | None,
    reconnects: dict[str, RelayReconnect],
    crew_transfers: dict[str, CrewTransfer] | None = None,
    app_state: object | None = None,
) -> None:
    """Run a fresh, time-limited call for an authorised relay socket."""

    enforce_signatures = signatures_required()
    if enforce_signatures and not _valid_relay_signature(websocket):
        logger.warning("inbound relay refused: missing or invalid Twilio signature")
        await websocket.close(code=_UNAUTHORIZED_CLOSE)
        return
    now = asyncio.get_running_loop().time()
    for expired in [key for key, entry in reconnects.items() if entry.expires_at <= now]:
        del reconnects[expired]
    token = websocket.query_params.get("token", "")
    reconnect = reconnects.get(token) if enforce_signatures else None
    if reconnect is None and not tokens.consume(token):
        await websocket.close(code=_UNAUTHORIZED_CLOSE)
        return
    reason = call_block_reason()
    if call_usage is None:
        reason = reason or "call usage is unconfigured"
    elif reason is None:
        reason = call_usage.start()
    if reason is not None:
        logger.warning("inbound relay refused: %s", reason)
        await websocket.close(code=_UNAUTHORIZED_CLOSE)
        return
    assert call_usage is not None
    if reconnect is not None:
        del reconnects[token]
    session = None
    try:
        call = orchestrator.fork_call()
        if app_state is None:
            app_state = getattr(websocket.scope.get("app"), "state", None)
        calls_list = getattr(app_state, "calls", None)
        calls_dict = getattr(app_state, "_calls_by_session", None)
        if not isinstance(calls_list, list):
            calls_list = None
        if not isinstance(calls_dict, dict):
            calls_dict = None
        if calls_list is not None:
            calls_list.append(call)
        if calls_dict is not None:
            # A temporary key until _on_setup re-keys the call by its callSid.
            calls_dict[f"pending-{id(call)}"] = call
        interrupted = False
        try:
            session = CaptainRelaySession(
                call,
                reconnect=reconnect,
                reconnects=reconnects,
                crew_transfers=crew_transfers,
                call_block_reason=call_block_reason,
                call_usage=call_usage,
                calls_registry=calls_dict,
            )
            await websocket.accept()
            await _run_call(websocket, session, max_call_seconds, call_block_reason, call_usage)
        except WebSocketDisconnect as exc:
            interrupted = enforce_signatures and exc.code in _RECONNECT_CLOSE_CODES
            logger.info("conversation relay socket closed")
        finally:
            try:
                if session is not None:
                    await session.aclose()
                else:
                    await call.aclose()
            finally:
                # An ended call leaves both registries even if closing it failed.
                _unregister_call(call, calls_list, calls_dict)
        if (
            interrupted and not session.transfer_sent
            and session.preferences is not None and session.call_id != "call"
            and session.deadline_at is not None
        ):
            expires_at = min(
                session.deadline_at,
                asyncio.get_running_loop().time() + call.sessions.window_seconds,
            )
            waiting = RelayReconnect(
                session.call_id,
                session.preferences,
                session.deadline_at,
                expires_at,
                session.started_at,
                disclosure_due=session.disclosure_due or session.notice_unheard(),
                caller_key=call.caller_key,
                crew_has_note=call.crew_has_note,
                chosen_language=session.chosen_language,
            )
            if call.forgotten:
                waiting.forget_caller()
            reconnects[token] = waiting
    finally:
        if session is None or not session.transfer_sent:
            call_usage.finish()


def _unregister_call(
    call: CaptainOrchestrator,
    calls_list: list[CaptainOrchestrator] | None,
    calls_dict: dict[str, CaptainOrchestrator] | None,
) -> None:
    """Drop ``call`` from ``app.state.calls`` and ``app.state._calls_by_session``."""

    if calls_list is not None:
        calls_list[:] = [entry for entry in calls_list if entry is not call]
    if calls_dict is not None:
        for key in [key for key, entry in calls_dict.items() if entry is call]:
            del calls_dict[key]


async def _run_call(
    websocket: WebSocket,
    session: CaptainRelaySession,
    max_call_seconds: float,
    call_block_reason: Callable[[], str | None],
    call_usage: CallUsage,
) -> None:
    # A reconnect keeps the first socket's start, so a later extension is
    # still measured from the real beginning of the call.
    if session.started_at is None:
        session.started_at = asyncio.get_running_loop().time()
    started = session.started_at
    reconnecting = session.deadline_at is not None
    if session.deadline_at is None:
        session.deadline_at = started + call_seconds({}, max_call_seconds)
    deadline = asyncio.timeout_at(session.deadline_at)
    guard_reason = None

    def extend_for_story(duration: str) -> None:
        """Give a spoken story length its hangup. The deadline only moves later."""

        if guard_reason is not None or deadline.expired() or session.deadline_at is None:
            return
        selected = started + call_seconds({"duration": duration}, max_call_seconds)
        if selected > session.deadline_at:
            session.deadline_at = selected
            deadline.reschedule(selected)

    session.on_story_duration = extend_for_story

    async def watch_limits() -> None:
        nonlocal guard_reason
        while not deadline.expired():
            guard_reason = call_block_reason() or call_usage.minute_block_reason()
            if guard_reason is not None:
                deadline.reschedule(asyncio.get_running_loop().time())
                return
            await asyncio.sleep(_GUARD_POLL_SECONDS)

    watchdog = None
    try:
        try:
            async with deadline:
                watchdog = asyncio.create_task(watch_limits())
                # Stream cleanup can consume the timeout's cancellation.
                while not deadline.expired():
                    raw = await websocket.receive_text()
                    waiting_for_setup = session.preferences is None
                    await session.on_message(websocket, raw)
                    if (
                        waiting_for_setup and session.preferences is not None
                        and "duration" in session.preferences and guard_reason is None
                        and not reconnecting
                    ):
                        selected = started + call_seconds(session.preferences, max_call_seconds)
                        if selected != session.deadline_at:
                            session.deadline_at = selected
                            deadline.reschedule(selected)
        except TimeoutError:
            if not deadline.expired():
                raise
    finally:
        session.on_story_duration = None
        if watchdog is not None:
            watchdog.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watchdog

    if not deadline.expired() or session.transfer_sent:
        return
    await session._cancel_stream()
    if guard_reason is not None:
        logger.warning("active relay ended: %s", guard_reason)
    else:
        logger.info("conversation relay reached its call time limit")
        goodbye = (
            "Nous avons atteint la durée maximale de l'appel. Au revoir."
            if session.language == "fr-FR"
            else "We've reached the call time limit. Goodbye."
        )
        await session._send_json(
            websocket,
            {"type": "text", "token": clean_speech(goodbye, session.language), "last": True},
        )
    await session._send_json(websocket, {"type": "end"})
    await websocket.close()
