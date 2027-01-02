"""A caller asks to be forgotten, on phone and browser calls. No network."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

import pytest
from starlette.testclient import TestClient

from tests.orchestrator.conftest import AUTH_TOKEN, CALLER_ID, CALLER_SALT
from tests.orchestrator.test_crew_transfer import FR_REQUEST, INBOUND, _post, _request_crew
from tests.orchestrator.test_crew_transfer import crew_env as crew_env  # noqa: PLC0414
from voice_ai.app.signatures import compute_signature
from voice_ai.app.twiml import (
    CREW_DIAL_RESULT_ACTION,
    CREW_TRANSFER_ACTION,
    MENU_OPTIONS_EN,
    MENU_OPTIONS_FR,
)
from voice_ai.cost_guard.usage import CallUsage
from voice_ai.narration import NarrationState
from voice_ai.orchestrator import CaptainOrchestrator, create_captain_app
from voice_ai.orchestrator import app as captain_app
from voice_ai.orchestrator.captain import (
    FORGET_FAILED,
    FORGET_HELP,
    FORGOTTEN,
    FORGOTTEN_HIDDEN_NUMBER,
    identifies_one_caller,
)
from voice_ai.orchestrator.relay import (
    AI_DISCLOSURE_EN,
    AI_DISCLOSURE_FR,
    CaptainRelaySession,
    CrewTransfer,
    RelayReconnect,
)
from voice_ai.resilience import hash_caller_id

NOTICE = {"en": AI_DISCLOSURE_EN, "fr": AI_DISCLOSURE_FR}
BROWSER_ID = "client:web_0123456789abcdef"
OTHER_CALLER = "+15551212010"
MENU_NUMBER = "+15550003333"
NINE = {"type": "dtmf", "digit": "9"}
# What a phone sends when the caller hides the number. Many people share it.
WITHHELD = "+266696687"


def say(text: str, lang: str = "en-US") -> dict[str, object]:
    return {"type": "prompt", "voicePrompt": text, "lang": lang, "last": True}


class Socket:
    """Records what is sent, and what the app still held at that moment."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.on_send = lambda: None

    async def send_json(self, payload: dict) -> None:
        self.on_send()
        self.sent.append(payload)
        await asyncio.sleep(0)  # a real socket gives other tasks a turn

    def take(self) -> str:
        spoken = "".join(m.get("token", "") for m in self.sent if m["type"] == "text")
        self.sent.clear()
        return spoken


class Call:
    """One live call on the shared orchestrator."""

    def __init__(self, captain: CaptainOrchestrator, *, caller: str, sid: str, **options) -> None:
        self.session = CaptainRelaySession(captain.fork_call(), **options)
        self.captain = self.session.orchestrator
        self.caller, self.sid = caller, sid
        self.socket = Socket()

    async def start(
        self, mode: str | None = "chat", lang: str = "en", *, greeted: bool = True, **extra
    ) -> Call:
        """Open the call. ``greeted``: the caller heard the greeting to its end."""
        parameters = {"lang": lang, **({"mode": mode} if mode else {})}
        browser = self.caller.startswith("client:")
        await self.session.on_message(self.socket, json.dumps({
            "type": "setup", "callSid": self.sid, "from": self.caller, "to": MENU_NUMBER,
            "direction": "inbound", "callType": "Client" if browser else "PSTN",
            "customParameters": parameters, **extra,
        }))
        if greeted:
            self.session._intro = ""
        return self

    async def send(self, message: dict | str) -> str:
        """Send one message, let the Captain finish, and return what he said.

        A plain string is spoken in the language of the call.
        """
        if isinstance(message, str):
            message = say(message, self.captain.bcp47)
        await self.session.on_message(self.socket, json.dumps(message))
        task = self.session._stream_task
        if task is not None:
            await task
        return self.socket.take()


def held(captain: CaptainOrchestrator, memory_path: Path) -> dict[str, object]:
    """Everything the shared stores keep."""
    records = json.loads(memory_path.read_text())["records"] if memory_path.exists() else {}
    return {
        "disk": sorted(records),
        "tickets": [ticket.call_id for ticket in captain.handoff.tickets],
        "texts": [text.call_id for text in captain.sms.sent],
        "text counts": sorted(captain.sms._counts),
        "snapshots": list(captain.sessions.active_sessions()),
        "limits": sorted(captain.anti_fraud._buckets),
    }


EMPTY = {
    "disk": [], "tickets": [], "texts": [], "text counts": [], "snapshots": [], "limits": [],
}


def caller_hash(caller: str) -> str:
    return hash_caller_id(caller, salt=CALLER_SALT)


@pytest.fixture(autouse=True)
def menu_number(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PSTN_WELCOME_MENU_NUMBER", MENU_NUMBER)


async def _talk(call: Call) -> None:
    """Fill every store this kind of call can fill."""
    await call.send("Where is the boat?")
    await call.send("Text me the link please")
    await call.send("Please ask the crew to call me back")
    if not call.caller.startswith("client:"):
        # Calls open no ticket any more. The store still has to forget what it holds.
        call.captain.handoff.open_ticket(
            call_id=call.sid, language="en", reason="human_requested",
            callback_number=call.caller,
        )


# ─── Deletion ───


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("request_message", "lang"),
    [
        (say("Please forget me"), "en"),
        (say("Delete all my data"), "en"),
        (say("Oubliez-moi, s'il vous plaît", "fr-FR"), "fr"),
        (say("Effacez tout ce que vous savez sur moi", "fr-FR"), "fr"),
        (NINE, "en"),
        (NINE, "fr"),
    ],
)
@pytest.mark.parametrize("caller", [CALLER_ID, BROWSER_ID])
async def test_everything_about_the_caller_is_deleted_before_he_confirms(
    orchestrator, memory_path, caller, request_message, lang
):
    earlier = await Call(orchestrator, caller=caller, sid="CA-earlier").start()
    await _talk(earlier)
    await earlier.session.aclose()

    call = await Call(orchestrator, caller=caller, sid="CA-now").start(lang=lang)
    await _talk(call)
    before = held(orchestrator, memory_path)
    phone = caller == CALLER_ID
    assert before["snapshots"] == ["CA-earlier"]
    assert before["disk"] == ([caller_hash(caller)] if phone else [])
    assert before["tickets"] == (["CA-earlier", "CA-now"] if phone else [])
    assert before["texts"] == (["CA-earlier", "CA-now"] if phone else [])
    assert call.captain.history and call.captain.narration.detours

    seen: list[dict] = []
    call.socket.on_send = lambda: seen.append(held(orchestrator, memory_path))
    assert call.captain.language == lang
    spoken = await call.send(request_message)

    assert spoken == FORGOTTEN[lang]
    now = seen[0]
    # The limiter keeps counting this call under a one-off key, not the number.
    assert caller_hash(caller) not in now.pop("limits")
    # The count of an earlier call names only that call: nothing links it to the caller.
    assert now.pop("text counts") == (["CA-earlier"] if phone else [])
    assert now == {key: [] for key in now}
    assert call.captain.history == []
    assert call.captain.narration.detours == ()
    await call.session.aclose()


@pytest.mark.asyncio
async def test_other_callers_keep_everything(orchestrator, memory_path):
    other = await Call(orchestrator, caller=OTHER_CALLER, sid="CA-other").start()
    await _talk(other)
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start()
    await _talk(call)
    history = list(other.captain.history)
    await call.send(NINE)
    await call.session.aclose()
    assert held(orchestrator, memory_path) == {
        "disk": [caller_hash(OTHER_CALLER)],
        "tickets": ["CA-other"], "texts": ["CA-other"], "text counts": ["CA-other"],
        "snapshots": [], "limits": [caller_hash(OTHER_CALLER)],
    }
    assert other.captain.history == history
    assert other.captain.forgotten is False
    await other.session.aclose()


@pytest.mark.asyncio
async def test_a_hidden_number_never_deletes_another_persons_data(orchestrator):
    stranger = await Call(orchestrator, caller=WITHHELD, sid="CA-stranger").start()
    await _talk(stranger)
    await stranger.session.aclose()
    registry: dict[str, CaptainOrchestrator] = {}
    live = await Call(
        orchestrator, caller=WITHHELD, sid="CA-live", calls_registry=registry
    ).start()
    await live.send(say("Where is the boat?"))
    call = await Call(
        orchestrator, caller=WITHHELD, sid="CA-now", calls_registry=registry
    ).start()
    await _talk(call)
    before = len(orchestrator.anti_fraud._buckets[caller_hash(WITHHELD)].hits)
    # He does not claim to have found everything: earlier calls cannot be matched.
    assert await call.send(say("Forget me")) == FORGOTTEN_HIDDEN_NUMBER["en"]
    # Everybody who hides the number shares one limit. Asking does not reset it.
    assert len(orchestrator.anti_fraud._buckets[caller_hash(WITHHELD)].hits) == before
    await call.send(say("Where is the boat?"))
    assert len(orchestrator.anti_fraud._buckets[caller_hash(WITHHELD)].hits) == before + 1
    orchestrator.anti_fraud._buckets.clear()
    # The number is hidden, so he must not talk about "this number".
    assert "number" not in await call.send(say("Text me the link please"))
    assert [ticket.call_id for ticket in orchestrator.handoff.tickets] == ["CA-stranger"]
    assert orchestrator.sessions.active_sessions() == ("CA-stranger",)
    assert live.captain.history and not live.captain.forgotten
    await live.session.aclose()
    await call.session.aclose()


@pytest.mark.asyncio
async def test_a_hidden_number_gets_no_saved_record(orchestrator, memory_path):
    """The record would be shared by everybody who hides the number."""
    call = await Call(orchestrator, caller=WITHHELD, sid="CA-now").start(lang="fr")
    await call.send("Où est le bateau ?")
    await call.session.aclose()
    assert held(orchestrator, memory_path)["disk"] == []
    assert orchestrator.sessions.restore("CA-now").caller_hash is None
    again = await Call(orchestrator, caller=WITHHELD, sid="CA-again").start(lang="fr")
    assert await again.send(NINE) == FORGOTTEN_HIDDEN_NUMBER["fr"]
    await again.session.aclose()


@pytest.mark.parametrize(
    ("caller", "one_person"),
    [
        (CALLER_ID, True), (BROWSER_ID, True),
        # The digits spell ANONYMOUS, RESTRICTED, BLOCKED, UNKNOWN, and UNAVAILABLE.
        ("+266696687", False), ("+7378742833", False), ("+2562533", False),
        ("+8656696", False), ("+86282452253", False),
        ("Anonymous", False), ("anonymous-caller", False), ("restricted", False),
        ("blocked", False), ("Private", False), ("unknown", False), ("unavailable", False),
        ("sip:anonymous@anonymous.invalid", False),
    ],
)
def test_which_caller_ids_stand_for_one_person(caller, one_person):
    assert identifies_one_caller(caller) is one_person


def _transfer(caller: str) -> CrewTransfer:
    return CrewTransfer(
        deadline_at=1000.0, caller=caller, called_number=MENU_NUMBER, language="en",
        call_usage=CallUsage(daily_minutes=60, max_concurrent_calls=2),
    )


@pytest.mark.asyncio
async def test_open_calls_and_transfers_of_other_callers_are_left_alone(orchestrator):
    registry: dict[str, CaptainOrchestrator] = {}
    transfers = {"CA-mine": _transfer(CALLER_ID), "CA-theirs": _transfer(OTHER_CALLER)}
    other = await Call(
        orchestrator, caller=OTHER_CALLER, sid="CA-other", calls_registry=registry
    ).start()
    await other.send("Where is the boat?")
    call = await Call(
        orchestrator, caller=CALLER_ID, sid="CA-now", calls_registry=registry,
        crew_transfers=transfers,
    ).start()
    await call.send(NINE)
    assert other.captain.history and not other.captain.forgotten
    mine, theirs = transfers["CA-mine"], transfers["CA-theirs"]
    assert (mine.caller, theirs.caller) == (None, OTHER_CALLER)
    await other.session.aclose()
    await call.session.aclose()


@pytest.mark.asyncio
async def test_asking_does_not_reset_the_limit_on_questions(orchestrator, fake_llm):
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start()
    for _ in range(orchestrator.anti_fraud.max_requests):
        await call.send("Where is the boat?")
    await call.send(NINE)
    assert "I need a moment" in await call.send("Tell me about the birds")
    assert fake_llm.calls == []
    await call.session.aclose()


@pytest.mark.asyncio
async def test_waiting_for_a_text_does_not_hold_up_other_calls(orchestrator, monkeypatch):
    threads: list[threading.Thread] = []
    monkeypatch.setattr(
        orchestrator.sms, "forget", lambda **_: threads.append(threading.current_thread())
    )
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start()
    await call.send(NINE)
    assert threads and threads[0] is not threading.current_thread()
    await call.session.aclose()


# ─── Nothing is saved again ───


@pytest.mark.asyncio
@pytest.mark.parametrize("caller", [CALLER_ID, BROWSER_ID])
async def test_nothing_is_saved_for_the_rest_of_the_call(
    orchestrator, memory_path, fake_llm, caller
):
    transfers: dict[str, CrewTransfer] = {}
    call = await Call(
        orchestrator, caller=caller, sid="CA-now", crew_transfers=transfers,
        call_usage=CallUsage(daily_minutes=60, max_concurrent_calls=2),
    ).start()
    call.session.deadline_at = asyncio.get_running_loop().time() + 600
    await call.send(say("Forget me"))
    for question in (
        "What do you eat on board?",
        "Where is the boat?",
        "Text me the link please",
        "Please put me through. I want to talk to the crew.",
        "Please ask the crew to call me back",
        "Take my credit card and ask the crew to call me",
        "Tell me about the birds",
    ):
        assert await call.send(say(question))
        assert call.captain.history == []
        assert call.captain.narration.detours == ()
    assert fake_llm.calls[-1]["history"] == []
    # The caller talks over an answer: what was heard is not kept either.
    call.session._reply_unsettled = True
    await call.session.on_message(
        call.socket, json.dumps({"type": "interrupt", "utteranceUntilInterrupt": "It is"})
    )
    assert call.captain.history == []
    await call.session.aclose()
    assert transfers == {}
    assert held(orchestrator, memory_path) == EMPTY


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "lang", "words"),
    [
        ("Text me the link please", "en", "We were asked to forget this call"),
        ("I want to talk to the crew", "en", "We were asked to forget this call"),
        ("Take my credit card", "en", "We were asked to forget this call"),
        ("Envoie-moi le lien", "fr", "On nous a demandé d'oublier cet appel"),
        ("Je voudrais parler à l'équipage", "fr", "On nous a demandé d'oublier cet appel"),
    ],
)
async def test_he_says_why_he_cannot_text_or_call_the_crew(orchestrator, text, lang, words):
    tag = "fr-FR" if lang == "fr" else "en-US"
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(lang=lang)
    await call.send(NINE)
    spoken = await call.send(say(text, tag))
    assert words in spoken
    assert "callback note" not in spoken and "note de rappel" not in spoken
    assert "sending" not in spoken and "J'envoie" not in spoken
    await call.session.aclose()


@pytest.mark.asyncio
async def test_a_reply_that_was_being_written_is_not_saved(orchestrator, memory_path):
    started = asyncio.Event()

    class SlowLLM:
        async def stream(self, **_kwargs):
            yield "The sea is calm today "
            started.set()
            await asyncio.Future()

    captain = CaptainOrchestrator(
        llm=SlowLLM(), caller_salt=CALLER_SALT, memory=orchestrator.memory,
        snapshot_dir=orchestrator.snapshot_dir,
    )
    call = await Call(captain, caller=CALLER_ID, sid="CA-now").start()
    await call.session.on_message(call.socket, json.dumps(say("Tell me about the sea")))
    await asyncio.wait_for(started.wait(), 2)
    call.socket.sent.clear()
    assert await call.send(NINE) == FORGOTTEN["en"]
    assert call.captain.history == []
    await call.session.aclose()
    assert held(captain, memory_path) == EMPTY
    captain.close()


@pytest.mark.asyncio
async def test_another_open_call_from_the_same_number_stops_saving_too(
    orchestrator, memory_path
):
    registry: dict[str, CaptainOrchestrator] = {}
    first = await Call(
        orchestrator, caller=CALLER_ID, sid="CA-first", calls_registry=registry
    ).start()
    await _talk(first)
    call = await Call(
        orchestrator, caller=CALLER_ID, sid="CA-now", calls_registry=registry
    ).start()
    await call.send(NINE)
    assert first.captain.history == []
    await first.send(say("Where is the boat?"))
    await first.session.aclose()
    await call.session.aclose()
    left = held(orchestrator, memory_path)
    assert left.pop("text counts") == ["CA-first"]
    assert left == {key: [] for key in left}


@pytest.mark.asyncio
async def test_a_crew_transfer_being_announced_is_dropped(orchestrator, monkeypatch):
    """Another call from the same number asks while this one announces the transfer."""
    monkeypatch.setattr("voice_ai.orchestrator.relay._CREW_ANNOUNCEMENT_SECONDS", 0.05)
    transfers: dict[str, CrewTransfer] = {}
    registry: dict[str, CaptainOrchestrator] = {}
    first = await Call(
        orchestrator, caller=CALLER_ID, sid="CA-first", calls_registry=registry,
        crew_transfers=transfers, call_usage=CallUsage(daily_minutes=60, max_concurrent_calls=2),
    ).start()
    first.session.deadline_at = asyncio.get_running_loop().time() + 600
    await first.session.on_message(first.socket, json.dumps(say("I want to talk to the crew")))
    while not any(message.get("last") for message in first.socket.sent):
        await asyncio.sleep(0)
    assert "I'll put you through" in first.socket.take()
    call = await Call(
        orchestrator, caller=CALLER_ID, sid="CA-now", calls_registry=registry
    ).start()
    await call.send(NINE)
    await asyncio.wait_for(first.session._stream_task, 2)
    assert transfers == {}
    assert first.session.transfer_sent is False
    await first.session.aclose()
    await call.session.aclose()


def _socket(client: TestClient, lang: str = "en", sid: str = INBOUND["CallSid"]):
    response = _post(
        client, "/twiml", {**INBOUND, "CallSid": sid, "mode": "chat", "lang": lang}
    )
    url = ElementTree.fromstring(response.text).find("Connect/ConversationRelay").get("url")
    parsed = urlsplit(url)
    return lambda: client.websocket_connect(
        f"{parsed.path}?{parsed.query}",
        headers={"X-Twilio-Signature": compute_signature(AUTH_TOKEN, url)},
    )


def _receive(socket) -> str:
    spoken = ""
    while True:
        frame = socket.receive_json()
        spoken += frame.get("token", "")
        if frame.get("last"):
            return spoken


@pytest.mark.parametrize("caller", [CALLER_ID, BROWSER_ID])
def test_a_dropped_line_does_not_start_saving_again(
    orchestrator, memory_path, crew_env, caller
):
    """The same call comes back on a new socket after the caller was forgotten."""
    setup = {
        "type": "setup", "callSid": INBOUND["CallSid"], "from": caller, "to": INBOUND["To"],
        "customParameters": {"mode": "chat", "lang": "en"},
    }
    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        connect = _socket(client)
        with connect() as socket:
            socket.send_json(setup)
            socket.send_json(say("Where is the boat?"))
            _receive(socket)
            socket.send_json(NINE)
            assert _receive(socket) == FORGOTTEN["en"]
            socket.close(code=1006)
        for _again in range(2):
            with connect() as socket:
                socket.send_json({**setup, "connectionType": "reconnect"})
                socket.send_json(say("Where is the boat?"))
                _receive(socket)
                socket.send_json(say("Please ask the crew to call me back"))
                _receive(socket)
                assert client.app.state._calls_by_session["CA123"].history == []
                socket.close(code=1006)
        assert held(orchestrator, memory_path) == EMPTY


def _setup(sid: str, caller: str) -> dict[str, object]:
    return {
        "type": "setup", "callSid": sid, "from": caller, "to": INBOUND["To"],
        "customParameters": {"mode": "chat", "lang": "en"},
    }


@pytest.mark.parametrize("asks_elsewhere", [False, True])
def test_the_mark_for_a_dropped_call_does_not_name_the_caller(
    orchestrator, crew_env, monkeypatch, asks_elsewhere
):
    """The mark stays until the next call connects, so it must not hold the hash."""
    marks: list[RelayReconnect] = []
    build = RelayReconnect.__init__

    def remember(self, *args, **kwargs):
        build(self, *args, **kwargs)
        marks.append(self)

    monkeypatch.setattr(RelayReconnect, "__init__", remember)
    usage = CallUsage(daily_minutes=60, max_concurrent_calls=3)
    with TestClient(create_captain_app(orchestrator=orchestrator, call_usage=usage)) as client:
        connect = _socket(client, sid="CA-dropped")
        with connect() as socket:
            socket.send_json(_setup("CA-dropped", CALLER_ID))
            socket.send_json(say("Where is the boat?") if asks_elsewhere else NINE)
            _receive(socket)
            socket.close(code=1006)
        if asks_elsewhere:
            with _socket(client, sid="CA-now")() as socket:
                socket.send_json(_setup("CA-now", CALLER_ID))
                socket.send_json(NINE)
                _receive(socket)
        assert [(mark.forgotten, mark.caller_key) for mark in marks] == [(True, None)]
        with connect() as socket:
            socket.send_json({**_setup("CA-dropped", CALLER_ID), "connectionType": "reconnect"})
            socket.send_json(say("Where is the boat?"))
            _receive(socket)
            # Questions are still counted, but not under the caller's number.
            assert len(orchestrator.anti_fraud._buckets) == 1
            assert caller_hash(CALLER_ID) not in orchestrator.anti_fraud._buckets


@pytest.mark.parametrize("resumed", [False, True])
@pytest.mark.parametrize(
    ("caller", "asks_as", "forgotten"),
    [
        (CALLER_ID, CALLER_ID, True),
        (OTHER_CALLER, CALLER_ID, False),
        (WITHHELD, WITHHELD, False),
    ],
)
def test_a_second_call_waiting_to_reconnect_saves_nothing(
    orchestrator, memory_path, crew_env, caller, asks_as, forgotten, resumed
):
    """One call lost its line. Meanwhile the same person asks in another call.

    ``resumed``: the new socket is already open, but has not said who is calling.
    """
    usage = CallUsage(daily_minutes=60, max_concurrent_calls=3)
    with TestClient(create_captain_app(orchestrator=orchestrator, call_usage=usage)) as client:
        waiting = _socket(client, sid="CA-waiting")
        with waiting() as socket:
            socket.send_json(_setup("CA-waiting", caller))
            socket.send_json(say("Where is the boat?"))
            _receive(socket)
            socket.close(code=1006)

        def ask() -> None:
            with _socket(client, sid="CA-now")() as other:
                other.send_json(_setup("CA-now", asks_as))
                other.send_json(NINE)
                assert "deleted" in _receive(other)

        if not resumed:
            ask()
        with waiting() as socket:
            if resumed:
                ask()
            socket.send_json({**_setup("CA-waiting", caller), "connectionType": "reconnect"})
            socket.send_json(say("Where is the boat?"))
            _receive(socket)
            history = client.app.state._calls_by_session["CA-waiting"].history
            assert bool(history) is not forgotten
        left = held(orchestrator, memory_path)
        assert left["snapshots"] == ([] if forgotten else ["CA-waiting"])
        assert left["disk"] == ([caller_hash(caller)] if caller == OTHER_CALLER else [])


@pytest.mark.parametrize("dial_started", [False, True])
def test_a_crew_transfer_from_an_earlier_call_leaves_no_note(
    orchestrator, memory_path, crew_env, dial_started
):
    """The earlier transfer fails after the caller rang again and asked to be forgotten."""
    usage = CallUsage(daily_minutes=60, max_concurrent_calls=2)
    with TestClient(create_captain_app(orchestrator=orchestrator, call_usage=usage)) as client:
        _, form = _request_crew(client)
        if dial_started:
            dialled = _post(client, CREW_TRANSFER_ACTION, form)
            assert ElementTree.fromstring(dialled.text)[0].tag == "Dial"
        with _socket(client)() as socket:
            socket.send_json({
                "type": "setup", "callSid": "CA-now", "from": CALLER_ID, "to": INBOUND["To"],
                "customParameters": {"mode": "chat", "lang": "en"},
            })
            socket.send_json(say("Forget me"))
            assert _receive(socket) == FORGOTTEN["en"]
        if not dial_started:
            # Not dialled yet, so the crew is not called for someone we forgot.
            dialled = _post(client, CREW_TRANSFER_ACTION, form)
            assert [verb.tag for verb in ElementTree.fromstring(dialled.text)] == ["Hangup"]
        result = _post(client, CREW_DIAL_RESULT_ACTION, {**INBOUND, "DialCallStatus": "busy"})
        said = [verb.tag for verb in ElementTree.fromstring(result.text)]
        assert said == (["Say", "Say", "Hangup"] if dial_started else ["Hangup"])
    assert held(orchestrator, memory_path) == EMPTY


@pytest.mark.asyncio
@pytest.mark.parametrize("caller", [CALLER_ID, WITHHELD])
@pytest.mark.parametrize("works", [True, False])
@pytest.mark.parametrize(
    ("late", "lang"), [(NINE, "en"), (say("Forget me"), "en"), (say("Oubliez-moi", "fr-FR"), "fr")]
)
async def test_a_late_request_clears_a_transfer_that_has_just_started(
    orchestrator, memory_path, monkeypatch, caller, works, late, lang
):
    """The relay has ended, so Twilio speaks the result before it hangs up."""
    monkeypatch.setattr("voice_ai.orchestrator.relay._CREW_ANNOUNCEMENT_SECONDS", 0.0)
    transfers: dict[str, CrewTransfer] = {}
    call = await Call(
        orchestrator, caller=caller, sid="CA-now", crew_transfers=transfers,
        call_usage=CallUsage(daily_minutes=60, max_concurrent_calls=2),
    ).start(lang=lang)
    call.session.deadline_at = asyncio.get_running_loop().time() + 600
    await call.send("I want to talk to the crew" if lang == "en" else "Passez-moi l'équipage")
    assert call.session.transfer_sent is True
    if not works:
        def broken(*_args, **_kwargs):
            raise OSError("disk is full")
        monkeypatch.setattr(orchestrator.memory, "forget", broken)
    await call.session.on_message(call.socket, json.dumps(say("Where is the boat?")))
    assert transfers["CA-now"].caller == caller
    await call.session.on_message(call.socket, json.dumps(late))
    transfer = transfers["CA-now"]
    assert transfer.caller is None
    done = FORGOTTEN if caller == CALLER_ID else FORGOTTEN_HIDDEN_NUMBER
    assert transfer.goodbye == (done if works else FORGET_FAILED)[lang]
    if works and caller == CALLER_ID:
        now = held(orchestrator, memory_path)
        assert caller_hash(caller) not in now.pop("limits")
        assert now == {key: [] for key in now}
    await call.session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("spoken", "lang"),
    [
        ("Don't call me back", "en"),
        ("I don't want to talk to the crew", "en"),
        ("Don't text me the link", "en"),
        ("I want to donate, but don't text me", "en"),
        ("Rappelez-moi pas", "fr"),
        ("Je ne veux pas parler à l'équipage", "fr"),
        ("Ne m'envoie pas le lien", "fr"),
        ("Je veux faire un don, ne m'envoyez pas de SMS", "fr"),
    ],
)
async def test_a_refused_call_transfer_or_text_does_not_happen(
    orchestrator, monkeypatch, spoken, lang
):
    monkeypatch.setattr("voice_ai.orchestrator.relay._CREW_ANNOUNCEMENT_SECONDS", 0.0)
    transfers: dict[str, CrewTransfer] = {}
    call = await Call(
        orchestrator, caller=CALLER_ID, sid="CA-now", crew_transfers=transfers,
        call_usage=CallUsage(daily_minutes=60, max_concurrent_calls=2),
    ).start(lang=lang)
    call.session.deadline_at = asyncio.get_running_loop().time() + 600
    assert await call.send(spoken)
    assert transfers == {}
    assert orchestrator.handoff.tickets == []
    assert orchestrator.sms.sent == []
    await call.session.aclose()


@pytest.mark.parametrize("works", [True, False])
@pytest.mark.parametrize("late", [NINE, say("Forget me")])
def test_a_cleared_transfer_says_the_result_and_does_not_call_the_crew(
    orchestrator, crew_env, monkeypatch, late, works
):
    if not works:
        monkeypatch.setattr(orchestrator.memory, "forget", lambda *_a: 1 / 0)
    usage = CallUsage(daily_minutes=60, max_concurrent_calls=1)
    app = create_captain_app(orchestrator=orchestrator, call_usage=usage)
    with TestClient(app) as client:
        _, form = _request_crew(client, late=late)
        xml = ElementTree.fromstring(_post(client, CREW_TRANSFER_ACTION, form).text)
        again = ElementTree.fromstring(_post(client, CREW_TRANSFER_ACTION, form).text)
        assert usage.admission_block_reason() is None, "the line is free for the next call"
    assert [verb.tag for verb in xml] == ["Say", "Hangup"]
    assert xml[0].text == (FORGOTTEN if works else FORGET_FAILED)["en"]
    assert xml[0].get("language") == "en-US"
    assert [verb.tag for verb in again] == ["Hangup"]
    assert orchestrator.handoff.tickets == []


# ─── He only confirms what happened ───


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
@pytest.mark.parametrize("store", ["memory", "sessions", "handoff", "sms", "anti_fraud"])
async def test_a_failed_deletion_is_admitted_and_can_be_retried(
    orchestrator, memory_path, monkeypatch, caplog, store, lang
):
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(lang=lang)
    await _talk(call)

    def broken(*_args, **_kwargs):
        raise OSError(f"disk is full while deleting {CALLER_ID}")

    with monkeypatch.context() as patch, caplog.at_level("INFO"):
        patch.setattr(getattr(orchestrator, store), "forget", broken)
        assert await call.send(NINE) == FORGET_FAILED[lang]
    assert CALLER_ID not in caplog.text and caller_hash(CALLER_ID) not in caplog.text
    # One broken store does not protect the others, and nothing new is saved.
    left = held(orchestrator, memory_path)
    kept = {"memory": "disk", "handoff": "tickets", "sms": "texts", "anti_fraud": "limits",
            "sessions": "snapshots"}[store]
    assert all(left[key] == [] for key in ("disk", "tickets", "texts") if key != kept)
    await call.send("Where is the boat?")
    assert call.captain.history == []

    assert await call.send(NINE) == FORGOTTEN[lang]
    await call.session.aclose()
    assert held(orchestrator, memory_path) == EMPTY


@pytest.mark.asyncio
async def test_a_copy_that_could_not_be_deleted_is_not_loaded_again(orchestrator, monkeypatch):
    """The deletion fails, then the line drops and the same call comes back."""
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start()
    await call.send("Where is the boat?")
    call.captain.checkpoint("CA-now")

    def broken(*_args, **_kwargs):
        raise OSError("no")

    monkeypatch.setattr(orchestrator.sessions, "forget", broken)
    assert await call.send(NINE) == FORGET_FAILED["en"]
    resumed = orchestrator.fork_call()
    resumed.forget_conversation()
    assert await resumed.restore_session("CA-now") is False
    assert resumed.history == []
    resumed.close()
    await call.session.aclose()


def test_the_replies_promise_nothing_about_other_companies():
    for reply in (FORGOTTEN, FORGOTTEN_HIDDEN_NUMBER):
        assert "phone and AI services, may keep their own records. I can't delete those." in (
            reply["en"]
        )
        assert "peuvent garder leurs propres données. Je ne peux pas les effacer." in reply["fr"]
    assert "I can't find any earlier calls" in FORGOTTEN_HIDDEN_NUMBER["en"]
    assert "je ne peux pas retrouver d'éventuels appels précédents" in (
        FORGOTTEN_HIDDEN_NUMBER["fr"]
    )
    for lang, done in (("en", "Done"), ("fr", "C'est fait")):
        assert FORGOTTEN[lang].startswith(done)
        assert done not in FORGET_FAILED[lang]


@pytest.mark.asyncio
@pytest.mark.parametrize("caller", [CALLER_ID, WITHHELD, BROWSER_ID])
@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("How do I delete my data?", "en"),
        ("What happens if I press 9?", "en"),
        ("Stop the story and forget me", "en"),
        ("I don't want to talk to the crew. Forget me.", "en"),
        ("Forget me. I want to talk to the crew.", "en"),
        ("Text me the link and forget my number", "en"),
        ("Delete my data and my card number", "en"),
        ("Delete me and don't call me back.", "en"),
        ("Call me back, then lose my number", "en"),
        ("Text me the link and scrub my number", "en"),
        ("I want to donate, and wipe me from there", "en"),
        ("Passez-moi l'équipage et jetez mon numéro", "fr"),
        ("Comment supprimer mes données ?", "fr"),
        ("Oubliez-moi, pas besoin de me rappeler.", "fr"),
        ("Oublie mon numéro et envoie-moi le lien", "fr"),
    ],
)
async def test_what_may_be_a_forget_request_is_explained_and_does_nothing_else(
    orchestrator, memory_path, fake_llm, monkeypatch, caller, text, lang
):
    """No transfer, no ticket, no text, no model, and nothing is saved."""
    monkeypatch.setattr("voice_ai.orchestrator.relay._CREW_ANNOUNCEMENT_SECONDS", 0.05)
    transfers: dict[str, CrewTransfer] = {}
    call = await Call(
        orchestrator, caller=caller, sid="CA-now", crew_transfers=transfers,
        call_usage=CallUsage(daily_minutes=60, max_concurrent_calls=2),
    ).start(lang=lang)
    call.session.deadline_at = asyncio.get_running_loop().time() + 600
    assert await call.send(text) == FORGET_HELP[lang]
    assert call.captain.forgotten is False
    assert call.captain.history == []
    assert held(orchestrator, memory_path) == EMPTY
    assert transfers == {}
    assert call.session.transfer_sent is False
    assert fake_llm.calls == []
    await call.session.aclose()


@pytest.mark.asyncio
async def test_the_explanation_can_be_interrupted_and_leaves_the_history_alone(orchestrator):
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start()
    await call.send("Where is the boat?")
    before = [dict(turn) for turn in call.captain.history]
    await call.session.on_message(call.socket, json.dumps(say("Forget my number")))
    await call.session._stream_task
    assert all("interruptible" not in sent for sent in call.socket.sent)
    await call.send({"type": "interrupt", "utteranceUntilInterrupt": "If you want our app"})
    assert call.captain.history == before
    await call.session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("I deleted your message, can you send the link again?", "en"),
        ("J'ai effacé ton message, envoie-moi le lien", "fr"),
    ],
)
async def test_the_link_is_sent_again_after_the_caller_deleted_the_text(orchestrator, text, lang):
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(lang=lang)
    await call.send(text)
    assert len(orchestrator.sms.sent) == 1
    await call.session.aclose()


# ─── Ordinary speech, the menu, and the film ───


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("Don't forget me on the boat", "en"),
        ("Stop calling me", "en"),
        ("9", "en"),
        ("Ne m'oubliez pas sur le bateau", "fr"),
        ("Ne m'appelez plus", "fr"),
    ],
)
async def test_ordinary_sentences_delete_nothing(orchestrator, memory_path, text, lang):
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(lang=lang)
    await _talk(call)
    before = held(orchestrator, memory_path)
    await call.send(say(text, "fr-FR" if lang == "fr" else "en-US"))
    after = held(orchestrator, memory_path)
    assert after == before
    assert call.captain.forgotten is False
    assert call.captain.history[-2]["content"] == text
    await call.session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("request_message", [NINE, say("Forget me")])
@pytest.mark.parametrize(("choice", "mode"), [("1", "chat"), ("2", "story")])
async def test_the_phone_menu_still_works_after_nine(
    orchestrator, request_message, choice, mode
):
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(mode=None)
    assert call.session._welcome_menu is True
    assert await call.send(request_message) == f"{FORGOTTEN['en']} {MENU_OPTIONS_EN}"
    assert call.session._welcome_menu is True
    await call.session.on_message(
        call.socket, json.dumps({"type": "dtmf", "digit": choice})
    )
    assert call.session._welcome_menu is False
    assert call.session.preferences["mode"] == mode
    await call.session.aclose()


@pytest.mark.asyncio
async def test_a_noise_does_not_cut_the_confirmation_short(orchestrator):
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(mode=None)
    await call.session.on_message(call.socket, json.dumps(NINE))
    confirmation, menu = [m for m in call.socket.sent if m.get("token", "").strip()]
    assert confirmation["token"] == FORGOTTEN["en"]
    assert confirmation["interruptible"] is False
    assert menu.get("interruptible") is not False
    await call.session.aclose()


@pytest.mark.asyncio
async def test_a_possible_forget_request_does_not_start_the_story(orchestrator):
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(mode=None)
    spoken = await call.send("Forget me, then tell me the story")
    assert spoken == f"{FORGET_HELP['en']} {MENU_OPTIONS_EN}"
    assert call.session.preferences.get("mode") is None
    await call.session.on_message(call.socket, json.dumps({"type": "dtmf", "digit": "2"}))
    assert call.session.preferences["mode"] == "story"
    await call.session.aclose()


@pytest.mark.asyncio
async def test_the_french_menu_is_repeated_in_french(orchestrator):
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(mode=None, lang="fr")
    assert await call.send(NINE) == f"{FORGOTTEN['fr']} {MENU_OPTIONS_FR}"
    await call.session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("digit", ["0", "1", "2", "3", "8", "99", "*", "#"])
async def test_no_other_digit_deletes(orchestrator, memory_path, digit):
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start()
    await _talk(call)
    before = held(orchestrator, memory_path)
    assert await call.send({"type": "dtmf", "digit": digit}) == ""
    assert held(orchestrator, memory_path) == before
    await call.session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("works", [True, False])
async def test_nine_during_the_film_deletes_and_the_film_goes_on(
    orchestrator, monkeypatch, works
):
    def broken(*_args, **_kwargs):
        raise OSError("disk is full")

    if not works:
        monkeypatch.setattr(orchestrator.memory, "forget", broken)
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(mode="story")
    while not call.socket.sent:
        await asyncio.sleep(0)
    assert call.captain.narration.state is not NarrationState.COMPLETED
    first = call.socket.take()
    await call.session.on_message(call.socket, json.dumps(NINE))
    await asyncio.wait_for(call.session._stream_task, 5)
    spoken = call.socket.take()
    assert first == "The expedition left Saint-Maur."
    assert spoken.startswith((FORGOTTEN if works else FORGET_FAILED)["en"])
    assert spoken.endswith("The leg toward Marigot is short.")
    await call.session.aclose()


@pytest.mark.asyncio
async def test_the_film_goes_on_after_the_explanation(orchestrator):
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(mode="story")
    while not call.socket.sent:
        await asyncio.sleep(0)
    call.socket.take()
    await call.session.on_message(call.socket, json.dumps(say("Forget my number")))
    await asyncio.wait_for(call.session._stream_task, 5)
    spoken = call.socket.take()
    assert spoken.startswith(FORGET_HELP["en"])
    assert spoken.endswith("The leg toward Marigot is short.")
    await call.session.aclose()


@pytest.mark.asyncio
async def test_nine_before_the_call_is_set_up_is_ignored(orchestrator):
    call = Call(orchestrator, caller=CALLER_ID, sid="CA-now")
    assert await call.send(NINE) == ""
    assert call.captain.forgotten is False
    await call.session.aclose()


# ─── The AI notice ───


@pytest.mark.asyncio
@pytest.mark.parametrize("works", [True, False])
@pytest.mark.parametrize(
    ("request_message", "lang"),
    [(NINE, "en"), (NINE, "fr"), (say("Forget me"), "en"), (say("Oubliez-moi", "fr-FR"), "fr")],
)
@pytest.mark.parametrize("mode", ["chat", None])
async def test_a_request_over_the_ai_notice_deletes_and_the_notice_waits(
    orchestrator, memory_path, monkeypatch, request_message, lang, works, mode
):
    """The answer comes first and alone. The notice opens the reply after it."""
    earlier = await Call(orchestrator, caller=CALLER_ID, sid="CA-earlier").start()
    await _talk(earlier)
    await earlier.session.aclose()
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(
        mode=mode, lang=lang, greeted=False
    )
    assert call.session.notice_unheard()
    if not works:
        monkeypatch.setattr(orchestrator.memory, "forget", lambda *_a: 1 / 0)

    spoken = await call.send(request_message)
    menu = {"en": MENU_OPTIONS_EN, "fr": MENU_OPTIONS_FR}[lang]
    answer = (FORGOTTEN if works else FORGET_FAILED)[lang]
    assert spoken == (f"{answer} {menu}" if mode is None else answer)
    assert call.captain.forgotten is True
    left = held(orchestrator, memory_path)
    assert left["disk"] == ([] if works else [caller_hash(CALLER_ID)])
    assert left["tickets"] == left["texts"] == left["snapshots"] == []

    question = "Where is the boat?" if lang == "en" else "Où est le bateau ?"
    assert (await call.send(question)).startswith(f"{NOTICE[lang]} ")
    call.session._intro = ""  # heard this time
    assert NOTICE[lang] not in await call.send(question)
    await call.session.aclose()


@pytest.mark.asyncio
async def test_the_help_for_an_unclear_request_carries_the_notice(orchestrator):
    """Nothing was deleted, so this is an ordinary reply."""
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(greeted=False)
    assert await call.send("Can you forget me?") == f"{NOTICE['en']} {FORGET_HELP['en']}"
    await call.session.aclose()


@pytest.mark.asyncio
async def test_nine_over_the_notice_restarts_the_film_after_the_answer(orchestrator):
    """The film queued behind the greeting was never heard."""
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(
        mode="story", greeted=False
    )
    while not call.socket.sent:
        await asyncio.sleep(0)
    first = call.socket.take()
    await call.session.on_message(call.socket, json.dumps(NINE))
    await asyncio.wait_for(call.session._stream_task, 5)
    assert call.socket.take().startswith(f"{FORGOTTEN['en']}{NOTICE['en']} {first}")
    await call.session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("greeted", [True, False])
@pytest.mark.parametrize("request_message", [NINE, say("Forget me")])
async def test_an_interrupt_right_after_the_request_does_not_drop_the_answer(
    orchestrator, request_message, greeted
):
    """Twilio may report the audio that the key stopped after it reports the key."""
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(
        mode="story", greeted=greeted
    )
    while not call.socket.sent:
        await asyncio.sleep(0)
    call.socket.take()
    await call.session.on_message(call.socket, json.dumps(request_message))
    await call.session.on_message(
        call.socket, json.dumps({"type": "interrupt", "utteranceUntilInterrupt": ""})
    )
    assert call.socket.sent[-1]["last"] is True, "the voice must not wait for more text"
    assert call.socket.take() == FORGOTTEN["en"]
    # The film was interrupted, not ended: it goes on after the next answer.
    assert "The leg toward Marigot is short." in await call.send("Where is the boat?")
    await call.session.aclose()


@pytest.mark.asyncio
async def test_an_interrupt_right_after_nine_does_not_drop_the_menu(orchestrator):
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(mode=None)
    await call.session.on_message(call.socket, json.dumps(NINE))
    await call.session.on_message(call.socket, json.dumps({"type": "interrupt"}))
    assert [m["last"] for m in call.socket.sent] == [False, True]
    assert call.socket.take() == f"{FORGOTTEN['en']} {MENU_OPTIONS_EN}"
    await call.session.aclose()


def test_a_line_dropped_during_the_greeting_keeps_the_notice_due(orchestrator, crew_env):
    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        connect = _socket(client)
        with connect() as socket:
            socket.send_json(_setup("CA123", CALLER_ID))
            socket.close(code=1006)
        with connect() as socket:
            socket.send_json({**_setup("CA123", CALLER_ID), "connectionType": "reconnect"})
            socket.send_json(say("Where is the boat?"))
            assert _receive(socket).startswith(NOTICE["en"])


@pytest.mark.parametrize("cut", ["nine", "words"])
def test_a_reconnect_keeps_the_unheard_notice_and_the_forgotten_mark(
    orchestrator, memory_path, crew_env, cut
):
    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        connect = _socket(client)
        with connect() as socket:
            socket.send_json(_setup("CA123", CALLER_ID))
            if cut == "words":
                socket.send_json({"type": "interrupt", "utteranceUntilInterrupt": "Captain"})
            socket.send_json(NINE if cut == "nine" else say("Forget me"))
            assert _receive(socket) == FORGOTTEN["en"]
            socket.close(code=1006)
        for heard in (False, True):
            with connect() as socket:
                socket.send_json(
                    {**_setup("CA123", CALLER_ID), "connectionType": "reconnect"}
                )
                socket.send_json(say("Where is the boat?"))
                assert _receive(socket).startswith(NOTICE["en"]) is not heard
                assert client.app.state._calls_by_session["CA123"].forgotten is True
                assert client.app.state._calls_by_session["CA123"].history == []
                socket.send_json(
                    {"type": "interrupt", "utteranceUntilInterrupt": f"{NOTICE['en']} The boat"}
                )
                socket.close(code=1006)
        assert held(orchestrator, memory_path) == EMPTY


# ─── A late request, while Twilio already asks what to do next ───


@pytest.mark.parametrize("works", [True, False])
@pytest.mark.parametrize(
    ("late", "lang"), [(NINE, "en"), (say("Forget me"), "en"), (say("Oubliez-moi", "fr-FR"), "fr")]
)
def test_the_transfer_webhook_waits_for_the_deletion(
    orchestrator, crew_env, monkeypatch, late, lang, works
):
    """Twilio can ask for the next step before the deletion has ended."""
    started, release = threading.Event(), threading.Event()
    forget = orchestrator.sms.forget

    def slow(**kwargs):
        started.set()
        assert release.wait(10)
        if not works:
            raise TimeoutError("a text to this caller is still being sent")
        forget(**kwargs)

    monkeypatch.setattr(orchestrator.sms, "forget", slow)
    usage = CallUsage(daily_minutes=60, max_concurrent_calls=1)
    app = create_captain_app(orchestrator=orchestrator, call_usage=usage)
    with TestClient(app) as client, ThreadPoolExecutor(1) as pool:
        # The call stays open until the webhook has been answered.
        def ask_twilio(form):
            assert started.wait(5)
            answer = pool.submit(_post, client, CREW_TRANSFER_ACTION, form)
            with pytest.raises(FutureTimeout):
                answer.result(0.3)
            release.set()
            return answer.result(5)

        answers = []
        _request_crew(client, late=late, before_close=lambda form, _socket: answers.append(ask_twilio(form)),
                      **({"request": FR_REQUEST, "language": "fr-FR"} if lang == "fr" else {}))
        assert usage.admission_block_reason() is None, "the line is free for the next call"
    xml = ElementTree.fromstring(answers[0].text)
    assert [verb.tag for verb in xml] == ["Say", "Hangup"]
    assert xml[0].text == (FORGOTTEN if works else FORGET_FAILED)[lang]
    assert orchestrator.handoff.tickets == []


def test_the_webhook_answers_before_twilio_gives_up():
    # Longer than the 3 + 3 seconds that a deletion may take, shorter than Twilio's 15.
    assert 6 < captain_app._FORGET_REPLY_WAIT_S <= 10


@pytest.mark.parametrize("works", [True, False])
def test_a_request_while_the_crew_phone_rings_is_answered_when_nobody_picks_up(
    orchestrator, crew_env, monkeypatch, works
):
    """Twilio asked for the next step before the app had read the caller's words."""
    if not works:
        monkeypatch.setattr(orchestrator.memory, "forget", lambda *_a: 1 / 0)
    started = threading.Event()
    real = orchestrator.sms.forget

    def forget(**kwargs):
        started.set()
        time.sleep(0.2)  # still deleting when Twilio reports the result
        real(**kwargs)

    monkeypatch.setattr(orchestrator.sms, "forget", forget)

    results = []

    def ring(form, socket):
        xml = ElementTree.fromstring(_post(client, CREW_TRANSFER_ACTION, form).text)
        assert xml[0].tag == "Dial"
        socket.send_json(NINE)
        assert started.wait(5)
        form = {**INBOUND, "DialCallStatus": "no-answer"}
        results.append(_post(client, CREW_DIAL_RESULT_ACTION, form))

    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        _request_crew(client, before_close=ring)
    xml = ElementTree.fromstring(results[0].text)
    assert [verb.tag for verb in xml] == ["Say", "Hangup"]
    assert xml[0].text == (FORGOTTEN if works else FORGET_FAILED)["en"]
    assert orchestrator.handoff.tickets == []


def test_a_deletion_that_takes_too_long_is_not_confirmed(orchestrator, crew_env, monkeypatch):
    """Twilio gives up after 15 seconds, so the caller must hear something before that."""
    monkeypatch.setattr("voice_ai.orchestrator.app._FORGET_REPLY_WAIT_S", 0.05)
    started, release = threading.Event(), threading.Event()

    def slow(**_kwargs):
        started.set()
        assert release.wait(10)

    monkeypatch.setattr(orchestrator.sms, "forget", slow)
    answers = []

    def ask_twilio(form, _socket):
        assert started.wait(5)
        answers.append(_post(client, CREW_TRANSFER_ACTION, form))
        release.set()

    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        _request_crew(client, late=NINE, before_close=ask_twilio)
    xml = ElementTree.fromstring(answers[0].text)
    assert [verb.tag for verb in xml] == ["Say", "Hangup"]
    assert xml[0].text == FORGET_FAILED["en"]


@pytest.mark.asyncio
async def test_a_deletion_cut_by_the_end_of_the_call_is_admitted(orchestrator, monkeypatch):
    """The call limit can cancel the wait. The webhook must not wait for nothing."""
    monkeypatch.setattr("voice_ai.orchestrator.relay._CREW_ANNOUNCEMENT_SECONDS", 0.0)
    transfers: dict[str, CrewTransfer] = {}
    call = await Call(
        orchestrator, caller=CALLER_ID, sid="CA-now", crew_transfers=transfers,
        call_usage=CallUsage(daily_minutes=60, max_concurrent_calls=2),
    ).start()
    call.session.deadline_at = asyncio.get_running_loop().time() + 600
    await call.send("I want to talk to the crew")
    release = threading.Event()
    monkeypatch.setattr(orchestrator.sms, "forget", lambda **_kwargs: release.wait(10))
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(call.session.on_message(call.socket, json.dumps(NINE)), 0.05)
    release.set()
    transfer = transfers["CA-now"]
    await asyncio.wait_for(transfer.deletion_ended.wait(), 1)
    assert transfer.goodbye == FORGET_FAILED["en"]
    await call.session.aclose()
