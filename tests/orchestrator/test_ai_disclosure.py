"""Every call says that the Captain is an AI and that the call is transcribed.

The greeting carries that notice. A caller who talks or presses a key over it
hears it before the Captain's next words, in the language then in use, and the
film does not skip the sentences that were queued behind the greeting.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from xml.etree import ElementTree

import pytest
import pytest_asyncio
from starlette.testclient import TestClient

from tests.orchestrator.conftest import AUTH_TOKEN, CALLER_ID, CALLER_SALT, PUBLIC_BASE_URL
from tests.orchestrator.test_r2_relay_interrupt_resume import _line, _Socket, _tokens, _write_films
from voice_ai.app.llm import FakeLLMProvider
from voice_ai.app.signatures import compute_signature
from voice_ai.app.twiml import (
    LANGUAGE_MENU_OPTIONS,
    MENU_OPTIONS_EN,
    MENU_OPTIONS_FR,
    build_captain_twiml,
    build_conversation_relay_twiml,
)
from voice_ai.narration.pacing import ManualClock, ManualSleeper, estimate_spoken_seconds
from voice_ai.orchestrator import CaptainOrchestrator, create_captain_app
from voice_ai.orchestrator.relay import CaptainRelaySession, RelayReconnect

GREETING_EN = (
    "Captain speaking. I am an AI, and this call is transcribed. "
    "Welcome aboard Berry-Mappemonde."
)
GREETING_FR = (
    "Le capitaine à l'appareil. Je suis une IA, et cet appel est transcrit. "
    "Bienvenue à bord de Berry-Mappemonde."
)
NOTICE_EN = "I am an AI, and this call is transcribed."
NOTICE_FR = "Je suis une IA, et cet appel est transcrit."
WEBSOCKET = "wss://voice.example.com/ws?token=notice"
MENU_NUMBER = "+15550003333"
LINES = [_line(marker) for marker in ("Amber", "Birch", "Cedar", "Dawn", "Ember", "Flint")]
LINES_FR = [_line(marker) for marker in ("Ambre", "Bouleau", "Cedre", "Aube", "Braise", "Silex")]


@pytest.fixture(autouse=True)
def menu_number(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PSTN_WELCOME_MENU_NUMBER", MENU_NUMBER)


def _relay(xml: str) -> ElementTree.Element:
    relay = ElementTree.fromstring(xml).find("./Connect/ConversationRelay")
    assert relay is not None
    return relay


# --- what the greeting says ---


@pytest.mark.parametrize(
    ("lang", "greeting", "options", "menu_options", "locale"),
    [
        (None, GREETING_EN, MENU_OPTIONS_EN, LANGUAGE_MENU_OPTIONS, "en-US"),
        ("de", GREETING_EN, MENU_OPTIONS_EN, LANGUAGE_MENU_OPTIONS, "en-US"),
        ("en", GREETING_EN, MENU_OPTIONS_EN, MENU_OPTIONS_EN, "en-US"),
        ("fr", GREETING_FR, MENU_OPTIONS_FR, MENU_OPTIONS_FR, "fr-FR"),
    ],
)
def test_every_greeting_carries_the_notice(lang, greeting, options, menu_options, locale) -> None:
    direct = _relay(build_captain_twiml(websocket_url=WEBSOCKET, lang=lang))
    menu = _relay(
        build_captain_twiml(
            websocket_url=WEBSOCKET, lang=lang, called=MENU_NUMBER, caller=CALLER_ID
        )
    )
    library = _relay(build_conversation_relay_twiml(websocket_url=WEBSOCKET, lang=lang))
    assert direct.attrib["welcomeGreeting"] == greeting
    assert library.attrib["welcomeGreeting"] == greeting
    assert menu.attrib["welcomeGreeting"] == f"{greeting} {menu_options}"
    assert {item.attrib["language"] for item in (direct, menu, library)} == {locale}


def test_a_french_menu_call_reaches_the_captain(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The longest greeting must not turn into the "telephone is closed" message."""

    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "20")
    form = {"CallSid": "CA-FR", "From": CALLER_ID, "To": MENU_NUMBER, "lang": "fr"}
    signature = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + "/twiml", form)
    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert _relay(response.text).attrib["welcomeGreeting"].startswith(GREETING_FR)


# --- what happens when the caller talks over it ---


class _Call:
    """One relay session on a manual clock, with a film of recognizable sentences."""

    def __init__(self, directory: Path, *, reconnect: RelayReconnect | None = None) -> None:
        _write_films(directory, LINES, LINES_FR)
        self.clock = ManualClock()
        self.sleeper = ManualSleeper(self.clock)
        self.session = CaptainRelaySession(
            CaptainOrchestrator(
                llm=FakeLLMProvider(tokens=["Noted."]),
                caller_salt=CALLER_SALT,
                snapshot_dir=directory,
                load_narration=True,
            ),
            clock=self.clock,
            sleeper=self.sleeper,
            words_per_minute=120,
            reconnect=reconnect,
        )
        self.socket = _Socket()

    async def send(self, **message: object) -> None:
        await self.session.on_message(self.socket, json.dumps(message))

    async def setup(self, *, to: str = "+15550002222", **parameters: str) -> None:
        await self.send(
            type="setup", callSid="CA-notice", to=to, customParameters=parameters,
            **{"from": CALLER_ID},
        )
        if self.session._stream_task is not None:
            await self.sleeper.slept.wait()

    async def setup_reconnect(self) -> None:
        await self.send(type="setup", callSid="CA-notice", connectionType="reconnect")

    async def interrupt(self, heard: str) -> None:
        await self.send(type="interrupt", utteranceUntilInterrupt=heard)

    async def ask(self, voice: str = "Who is the cook?", lang: str = "en-US") -> list[str]:
        """Ask a question and return what was said in answer, before any film."""

        before = len(self.socket.sent)
        await self.send(type="prompt", voicePrompt=voice, lang=lang, last=True)
        task = self.session._stream_task
        assert task is not None
        await task
        return _tokens(self.socket.sent[before:])

    def film_cursor(self) -> int:
        cursor = self.session.orchestrator.narration.cursor
        assert cursor is not None
        return cursor.sentence_index


@pytest_asyncio.fixture
async def call(tmp_path: Path):
    active = _Call(tmp_path)
    yield active
    await active.session.aclose()


@pytest.mark.parametrize("heard", ["", "Captain", "Captain speaking. I am an AI, and this call is tran"])
@pytest.mark.asyncio
async def test_a_cut_notice_opens_the_next_answer(call: _Call, heard: str) -> None:
    await call.setup()
    await call.interrupt(heard)
    said = await call.ask()
    assert said[0].startswith(f"{NOTICE_EN} ")
    assert "".join(said).count(NOTICE_EN) == 1


@pytest.mark.asyncio
async def test_a_cut_notice_is_repeated_in_the_callers_language(call: _Call) -> None:
    await call.setup()
    await call.interrupt("Captain speaking.")
    said = await call.ask("Bonjour, qui est le cuisinier ?", lang="fr-FR")
    assert said[0].startswith(f"{NOTICE_FR} ")
    assert NOTICE_EN not in "".join(said)


@pytest.mark.asyncio
async def test_a_notice_that_was_heard_is_not_repeated(call: _Call) -> None:
    await call.setup()
    await call.interrupt("Captain speaking. I am an AI, and this call is transcribed. Welcome")
    assert NOTICE_EN not in "".join(await call.ask())


@pytest.mark.asyncio
async def test_the_notice_comes_back_until_it_is_heard(call: _Call) -> None:
    await call.setup(mode="chat")
    await call.interrupt("Captain")
    assert (await call.ask())[0].startswith(NOTICE_EN)
    await call.interrupt("I am an")
    assert (await call.ask())[0].startswith(NOTICE_EN)
    await call.interrupt(f"{NOTICE_EN} Not")
    assert NOTICE_EN not in "".join(await call.ask())


@pytest.mark.asyncio
async def test_a_greeting_that_was_not_interrupted_is_not_repeated(call: _Call) -> None:
    """The caller waits for the last word, then asks at once."""

    await call.setup(mode="chat")
    call.clock.advance(estimate_spoken_seconds(f"{GREETING_EN} Who is the cook?"))
    assert NOTICE_EN not in "".join(await call.ask())


@pytest.mark.asyncio
async def test_a_question_over_the_greeting_needs_no_interrupt_message(call: _Call) -> None:
    """Twilio does not document an ``interrupt`` for the welcome greeting."""

    await call.setup()
    assert len(call.session._pacer.sent) == 3
    call.session._intro_at = call.clock.now() - 3  # Sending the film moved the clock.
    said = await call.ask()
    assert said[0].startswith(f"{NOTICE_EN} ")
    assert [line for line in said if line in LINES] == LINES  # From the first sentence.


@pytest.mark.parametrize(
    ("seconds", "heard", "repeated"),
    [
        (9.5, "Captain speaking. I am an", True),  # A slow voice: the words prove it.
        (3, "I am an AI, and this", True),  # Only the current sentence is reported.
        (6, "Welcome aboard", False),
        (12, "", False),
    ],
)
@pytest.mark.asyncio
async def test_the_words_heard_decide_before_the_clock_does(
    call: _Call, seconds: float, heard: str, repeated: bool
) -> None:
    await call.setup(mode="chat")
    call.clock.advance(seconds)
    await call.interrupt(heard)
    assert "".join(await call.ask()).startswith(NOTICE_EN) is repeated


@pytest.mark.asyncio
async def test_words_after_a_repeated_notice_prove_it_was_heard(call: _Call) -> None:
    await call.setup(mode="chat")
    await call.interrupt("Captain")
    assert (await call.ask())[0].startswith(NOTICE_EN)
    call.clock.advance(5.5)
    await call.interrupt("Resuming from Saint")
    assert NOTICE_EN not in "".join(await call.ask())


@pytest.mark.asyncio
async def test_a_long_quick_question_after_the_greeting_does_not_bring_it_back(
    call: _Call,
) -> None:
    """Callers talk faster than the Captain: here, 220 words a minute."""

    question = (
        "Good evening Captain, could you tell me where the boat is right now "
        "and what the weather is like out there today please"
    )
    await call.setup(mode="chat")
    greeting = estimate_spoken_seconds(GREETING_EN)
    call.clock.advance(greeting + 1.2 + estimate_spoken_seconds(question, words_per_minute=220))
    assert NOTICE_EN not in "".join(await call.ask(question))


@pytest.mark.asyncio
async def test_a_key_over_the_notice_restarts_the_story_with_it(call: _Call) -> None:
    """The key stops the audio, so the film sentences behind the greeting are lost."""

    await call.setup()
    call.session._intro_at = call.clock.now() - 1  # Sending the film moved the clock.
    before = len(call.socket.sent)
    call.sleeper.slept.clear()
    await call.send(type="dtmf", digit="5")
    await asyncio.wait_for(call.sleeper.slept.wait(), timeout=5)
    said = [token for token in _tokens(call.socket.sent[before:]) if token]
    assert said[:2] == [f"{NOTICE_EN} {LINES[0]}", LINES[1]]


@pytest.mark.asyncio
async def test_nine_over_the_notice_replays_the_whole_film_behind_it(call: _Call) -> None:
    await call.setup()
    assert len(call.session._pacer.sent) == 3
    call.session._intro_at = call.clock.now() - 1
    before = len(call.socket.sent)
    await call.send(type="dtmf", digit="9")
    await asyncio.wait_for(call.session._stream_task, timeout=5)
    said = [token for token in _tokens(call.socket.sent[before:]) if token]
    assert said[0].startswith("Done. I deleted everything")
    assert said[1:] == [f"{NOTICE_EN} {LINES[0]}", *LINES[1:]]


@pytest.mark.asyncio
async def test_the_story_comes_back_when_an_interrupt_follows_the_key(call: _Call) -> None:
    await call.setup()
    call.session._intro_at = call.clock.now() - 1
    await call.send(type="dtmf", digit="5")
    await call.interrupt("Captain speaking.")
    said = await call.ask()
    assert said[0].startswith(f"{NOTICE_EN} ")
    assert [line for line in said if line in LINES] == LINES


@pytest.mark.asyncio
async def test_a_long_remark_that_began_over_the_notice_brings_it_back(call: _Call) -> None:
    """The prompt arrives after the greeting, but the caller started before its notice ended."""

    remark = "Hello Captain, I am calling because my son would love to know who the cook is"
    await call.setup(mode="chat")
    call.clock.advance(1 + estimate_spoken_seconds(remark, words_per_minute=230))
    assert call.session._intro_age() > 4.4
    assert (await call.ask(remark))[0].startswith(NOTICE_EN)


@pytest.mark.asyncio
async def test_unknown_words_during_the_notice_count_as_a_cut(call: _Call) -> None:
    await call.setup()
    call.session._intro_at = call.clock.now() - 3
    await call.interrupt("Captain speaking. I'm an AI")
    assert call.film_cursor() == 0
    assert (await call.ask())[0].startswith(NOTICE_EN)


@pytest.mark.parametrize("heard", ["C", "Cap", "I am", "I am the", "I am an AI"])
@pytest.mark.asyncio
async def test_a_few_letters_long_after_the_greeting_are_not_the_greeting(
    call: _Call, heard: str
) -> None:
    await call.setup()
    call.clock.advance(25)
    await call.interrupt(heard)
    assert call.film_cursor() == len(call.session._pacer.sent) == 3
    assert NOTICE_EN not in "".join(await call.ask())


@pytest.mark.asyncio
async def test_the_notice_never_lands_inside_a_sentence(call: _Call) -> None:
    await call.setup(mode="chat")
    call.session._intro = ""
    generation = call.session._generation
    await call.session._send_text(call.socket, generation, "The galley smells of")
    call.session.disclosure_due = True
    await call.session._send_text(call.socket, generation, " warm bread.")
    await call.session._send_text(call.socket, generation, "", last=True)
    await call.session._send_text(call.socket, generation, "Aye.", last=True)
    assert "".join(_tokens(call.socket.sent)) == f"The galley smells of warm bread.{NOTICE_EN} Aye."


@pytest.mark.parametrize(("cut", "extra"), [(False, 0.0), (True, 3.6)])
@pytest.mark.asyncio
async def test_a_reply_behind_the_notice_starts_later(
    call: _Call, cut: bool, extra: float
) -> None:
    """A crew hand-over and the callback question leave time for both."""

    await call.setup(mode="chat")
    call.session.disclosure_due = cut
    assert call.session._due_notice_seconds() == pytest.approx(extra)


@pytest.mark.parametrize(("seconds", "due"), [(0.3, True), (12, False)])
@pytest.mark.asyncio
async def test_a_drop_during_the_notice_leaves_it_due(
    call: _Call, seconds: float, due: bool
) -> None:
    await call.setup(mode="chat")
    call.clock.advance(seconds)
    assert call.session.notice_unheard() is due


@pytest.mark.parametrize("heard", ["", "Captain speaking.", GREETING_EN])
@pytest.mark.asyncio
async def test_cutting_the_greeting_does_not_skip_the_film(call: _Call, heard: str) -> None:
    await call.setup()
    assert len(call.session._pacer.sent) == 3
    await call.interrupt(heard)
    assert call.film_cursor() == 0


@pytest.mark.asyncio
async def test_film_heard_after_the_greeting_still_counts(call: _Call) -> None:
    await call.setup()
    await call.interrupt(f"{GREETING_EN} {LINES[0]} Birch bravo")
    assert call.film_cursor() == 1
    assert NOTICE_EN not in "".join(await call.ask())


@pytest.mark.asyncio
async def test_an_interruption_later_in_the_film_does_not_bring_the_notice_back(
    call: _Call,
) -> None:
    await call.setup()
    call.clock.advance(60)
    await call.interrupt("Birch bravo charlie")
    assert call.film_cursor() == 1
    assert NOTICE_EN not in "".join(await call.ask())


@pytest.mark.parametrize(("seconds", "repeated"), [(1, True), (12, False)])
@pytest.mark.asyncio
async def test_a_key_pressed_over_the_notice_brings_it_back(
    call: _Call, seconds: float, repeated: bool
) -> None:
    """Twilio documents ``interrupt`` for speech only, so a key is judged by time."""

    await call.setup(to=MENU_NUMBER, lang="en")
    call.clock.advance(seconds)
    await call.send(type="dtmf", digit="1")
    spoken = "".join(_tokens(call.socket.sent))
    assert spoken.startswith(NOTICE_EN) is repeated
    assert spoken.endswith("I'm listening. What would you like to know?")


@pytest.mark.asyncio
async def test_a_key_that_starts_the_story_says_the_notice_first(call: _Call) -> None:
    await call.setup(to=MENU_NUMBER, lang="en")
    await call.send(type="dtmf", digit="2")
    await call.sleeper.slept.wait()
    assert _tokens(call.socket.sent)[0] == f"{NOTICE_EN} {LINES[0]}"
    await call.interrupt(f"{NOTICE_EN} Amber bravo")
    assert call.film_cursor() == 0


@pytest.mark.asyncio
async def test_an_unheard_notice_survives_a_reconnect(tmp_path: Path) -> None:
    resumed = _Call(
        tmp_path,
        reconnect=RelayReconnect(
            "CA-notice", {"mode": "chat"}, 0.0, 0.0, disclosure_due=True
        ),
    )
    try:
        await resumed.setup_reconnect()
        assert (await resumed.ask())[0].startswith(NOTICE_EN)
    finally:
        await resumed.session.aclose()
