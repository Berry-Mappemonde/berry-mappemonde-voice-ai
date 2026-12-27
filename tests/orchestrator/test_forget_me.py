"""A caller asks to be forgotten, on phone and browser calls. No network."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

import pytest
from starlette.testclient import TestClient

from tests.orchestrator.conftest import AUTH_TOKEN, CALLER_ID, CALLER_SALT
from tests.orchestrator.test_crew_transfer import INBOUND, _post, _request_crew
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
from voice_ai.orchestrator.captain import FORGET_FAILED, FORGET_HELP, FORGOTTEN
from voice_ai.orchestrator.relay import CaptainRelaySession, CrewTransfer
from voice_ai.resilience import hash_caller_id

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

    async def start(self, mode: str | None = "chat", lang: str = "en", **extra) -> Call:
        parameters = {"lang": lang, **({"mode": mode} if mode else {})}
        browser = self.caller.startswith("client:")
        await self.session.on_message(self.socket, json.dumps({
            "type": "setup", "callSid": self.sid, "from": self.caller, "to": MENU_NUMBER,
            "direction": "inbound", "callType": "Client" if browser else "PSTN",
            "customParameters": parameters, **extra,
        }))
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
    assert await call.send(say("Forget me")) == FORGOTTEN["en"]
    assert [ticket.call_id for ticket in orchestrator.handoff.tickets] == ["CA-stranger"]
    assert orchestrator.sessions.active_sessions() == ("CA-stranger",)
    assert live.captain.history and not live.captain.forgotten
    await live.session.aclose()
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
        ("Text me the link please", "en", "You asked me to forget you"),
        ("I want to talk to the crew", "en", "You asked me to forget you"),
        ("Take my credit card", "en", "You asked me to forget you"),
        ("Envoie-moi le lien", "fr", "Vous m'avez demandé de vous oublier"),
        ("Je voudrais parler à l'équipage", "fr", "Vous m'avez demandé de vous oublier"),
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


def _socket(client: TestClient, lang: str = "en"):
    response = _post(client, "/twiml", {**INBOUND, "mode": "chat", "lang": lang})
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
            # The transfer itself still goes through: it only keeps no caller data.
            dialled = _post(client, CREW_TRANSFER_ACTION, form)
            assert ElementTree.fromstring(dialled.text)[0].tag == "Dial"
        result = _post(client, CREW_DIAL_RESULT_ACTION, {**INBOUND, "DialCallStatus": "busy"})
        assert [verb.tag for verb in ElementTree.fromstring(result.text)] == ["Hangup"]
    assert held(orchestrator, memory_path) == EMPTY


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


def test_the_replies_promise_nothing_about_other_companies():
    for lang, words in (("en", "I can't delete those"), ("fr", "Je ne peux pas les effacer")):
        assert words in FORGOTTEN[lang]
        assert "Twilio" not in FORGOTTEN[lang]
    for lang, done in (("en", "Done"), ("fr", "C'est fait")):
        assert FORGOTTEN[lang].startswith(done)
        assert done not in FORGET_FAILED[lang]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("How do I delete my data?", "en"),
        ("What happens if I press 9?", "en"),
        ("Comment supprimer mes données ?", "fr"),
    ],
)
async def test_a_question_about_deletion_is_explained_without_the_model(
    orchestrator, memory_path, fake_llm, text, lang
):
    """The model could claim that it deleted something."""
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(lang=lang)
    spoken = await call.send(say(text, "fr-FR" if lang == "fr" else "en-US"))
    assert spoken == FORGET_HELP[lang]
    assert fake_llm.calls == []
    assert call.captain.forgotten is False
    assert held(orchestrator, memory_path)["disk"] == [caller_hash(CALLER_ID)]
    await call.session.aclose()


# ─── Ordinary speech, the menu, and the film ───


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("Don't forget me on the boat", "en"),
        ("Did you forget me?", "en"),
        ("9", "en"),
        ("Ne m'oubliez pas sur le bateau", "fr"),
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
async def test_nine_during_the_film_deletes_and_the_film_goes_on(orchestrator):
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(mode="story")
    while not call.socket.sent:
        await asyncio.sleep(0)
    assert call.captain.narration.state is not NarrationState.COMPLETED
    first = call.socket.take()
    await call.session.on_message(call.socket, json.dumps(NINE))
    await asyncio.wait_for(call.session._stream_task, 5)
    spoken = call.socket.take()
    assert first == "The expedition left Saint-Maur."
    assert spoken.startswith(FORGOTTEN["en"])
    assert spoken.endswith("The leg toward Marigot is short.")
    await call.session.aclose()


@pytest.mark.asyncio
async def test_nine_before_the_call_is_set_up_is_ignored(orchestrator):
    call = Call(orchestrator, caller=CALLER_ID, sid="CA-now")
    assert await call.send(NINE) == ""
    assert call.captain.forgotten is False
    await call.session.aclose()
