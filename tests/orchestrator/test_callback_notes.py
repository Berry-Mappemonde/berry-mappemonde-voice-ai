"""Callback notes: he asks first, sends only after a clear yes, and says what happened."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from starlette.testclient import TestClient

from tests.orchestrator.conftest import CALLER_ID
from tests.orchestrator.test_crew_transfer import INBOUND, crew_env  # noqa: F401
from tests.orchestrator.test_forget_me import (
    BROWSER_ID,
    NINE,
    NOTICE,
    OTHER_CALLER,
    WITHHELD,
    Call,
    _receive,
    _setup,
    _socket,
    say,
)
from voice_ai.actions.callback_notes import BREVO_URL, DAILY_CAP, CallbackNotes
from voice_ai.app.twiml import welcome_greeting
from voice_ai.cost_guard.usage import CallUsage
from voice_ai.orchestrator import captain as captain_module
from voice_ai.orchestrator import create_captain_app
from voice_ai.orchestrator.captain import (
    CALLBACK_LIMIT,
    CALLBACK_NO,
    CALLBACK_SENT,
    CALLBACK_UNAVAILABLE,
    CALLBACK_UNCLEAR,
    CALLBACK_UNSURE,
    CREW_HAS_NOTE,
    CREW_MAY_HAVE_NOTE,
    FORGOTTEN,
    CaptainOrchestrator,
)
from voice_ai.orchestrator.speech import clean_speech
from voice_ai.persona import MONEY_REFUSALS

# As spoken: French loses the space before "?".
CALLBACK_ASK = {
    lang: clean_speech(line, lang) for lang, line in captain_module.CALLBACK_ASK.items()
}
ASK = {"en": "Please ask the crew to call me back.", "fr": "Rappelez-moi, s'il vous plaît."}
YES = {"en": "Yes, please.", "fr": "Oui, d'accord."}
KEY, TO, SENDER = "test-key-123", "crew@example.org", "captain@example.org"


class FakeBrevo:
    """Answers in place of Brevo. Nothing leaves the process."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.answer: int | Exception = 201
        self.hold: asyncio.Event | None = None
        self.now = datetime(2026, 12, 28, 10, 0, tzinfo=UTC)

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.hold is not None:
            await self.hold.wait()
        if isinstance(self.answer, Exception):
            raise self.answer
        return httpx.Response(self.answer, json={"messageId": "<secret@brevo>"})

    @property
    def bodies(self) -> list[dict]:
        return [json.loads(request.content) for request in self.requests]


@pytest.fixture
def brevo(orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch) -> FakeBrevo:
    # The tests answer at once. One test below checks the real delay.
    monkeypatch.setattr(captain_module, "_HEARING_SECONDS", 0.0)
    fake = FakeBrevo()
    orchestrator.notes = CallbackNotes(
        api_key=KEY, to=TO, sender=SENDER,
        transport=httpx.MockTransport(fake), now=lambda: fake.now,
    )
    return fake


async def start(captain, lang="en", caller=CALLER_ID, sid="CA-now", **options) -> Call:
    return await Call(captain, caller=caller, sid=sid, **options).start(lang=lang)


# ─── Yes ───


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
async def test_a_clear_yes_sends_one_note_with_only_four_facts(orchestrator, brevo, lang):
    call = await start(orchestrator, lang)
    assert await call.send(ASK[lang] + " My name is Ada.") == CALLBACK_ASK[lang]
    assert brevo.requests == [], "asking is not a yes"
    assert await call.send(YES[lang]) == CALLBACK_SENT[lang]

    request, = brevo.requests
    assert (request.method, str(request.url)) == ("POST", BREVO_URL)
    assert request.headers["api-key"] == KEY
    body, = brevo.bodies
    assert set(body) == {"sender", "to", "subject", "textContent"}
    assert (body["sender"], body["to"]) == ({"email": SENDER}, [{"email": TO}])
    assert CALLER_ID not in body["subject"]
    lines = dict(line.split(": ", 1) for line in body["textContent"].splitlines())
    reference = lines.pop("Référence / Reference")
    assert len(reference) == 8 and reference in body["subject"]
    assert lines == {
        "Numéro / Number": CALLER_ID,
        "Langue / Language": {"en": "English", "fr": "français"}[lang],
        "Heure / Time": "2026-12-28 11:00 (Paris)",
    }
    assert orchestrator.handoff.tickets == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "lang"),
    [
        ("Yes", "en"), ("yeah sure", "en"), ("Of course.", "en"), ("Yes, you may.", "en"),
        ("Yes, call me back please", "en"), ("Yes you can give them my number", "en"),
        ("Go ahead", "en"), ("Okay", "en"), ("Um, yes", "en"), ("Oh yes", "en"),
        ("Yes, that's okay", "en"), ("Yes, they can call me", "en"), ("Yup", "en"),
        ("Yes, thank you very much", "en"), ("Yes, that's fine", "en"), ("That would be great", "en"),
        ("Yes, that would be great", "en"), ("Yes, you can give my number", "en"),
        ("Oui, pas de souci", "fr"), ("Oui, c'est bon", "fr"), ("Ben oui", "fr"),
        ("Oui, ils peuvent me rappeler", "fr"),
        ("Yes, no problem", "en"),
        ("Euh oui", "fr"), ("Oui, merci beaucoup", "fr"), ("Oui, je veux bien", "fr"),
        ("Oui, je suis d'accord", "fr"), ("Oui, pas de problème", "fr"),
        ("Oui, vous pouvez le donner", "fr"),
        ("Oui", "fr"), ("Oui oui", "fr"), ("Bien sûr", "fr"), ("Allez-y", "fr"),
        ("Oui, vous pouvez", "fr"), ("Oui, rappelez-moi", "fr"),
        ("Oui, vous pouvez donner mon numéro", "fr"), ("D'accord", "fr"),
    ],
)
async def test_other_clear_yeses(orchestrator, brevo, answer, lang):
    call = await start(orchestrator, lang)
    await call.send(ASK[lang])
    assert await call.send(answer) == CALLBACK_SENT[lang]


# ─── No, unclear, silent ───


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "lang", "reply"),
    [
        ("No", "en", CALLBACK_NO), ("No, thank you.", "en", CALLBACK_NO),
        ("No, don't give them my number", "en", CALLBACK_NO),
        ("Don't call me back", "en", CALLBACK_NO),
        ("Non", "fr", CALLBACK_NO), ("Non merci", "fr", CALLBACK_NO),
        ("Ne donnez pas mon numéro", "fr", CALLBACK_NO),
        ("Maybe", "en", CALLBACK_UNCLEAR), ("Yes?", "en", CALLBACK_UNCLEAR),
        ("Yes, no", "en", CALLBACK_UNCLEAR), ("Yes but not now", "en", CALLBACK_UNCLEAR),
        ("Yes, I mean no", "en", CALLBACK_UNCLEAR), ("Yeah, right", "en", CALLBACK_UNCLEAR),
        ("That's okay, thanks.", "en", CALLBACK_UNCLEAR),
        ("That's fine, thank you.", "en", CALLBACK_UNCLEAR),
        ("All right, thank you.", "en", CALLBACK_UNCLEAR), ("Alright", "en", CALLBACK_UNCLEAR),
        ("C'est bon, merci beaucoup", "fr", CALLBACK_UNCLEAR),
        ("I'd rather not, thank you", "en", CALLBACK_NO),
        ("I'd rather you didn't", "en", CALLBACK_NO),
        ("OK, that's okay, thanks", "en", CALLBACK_UNCLEAR),
        ("OK c'est bon merci", "fr", CALLBACK_UNCLEAR),
        ("D'accord, c'est bon, merci", "fr", CALLBACK_UNCLEAR),
        ("No problem", "en", CALLBACK_UNCLEAR), ("N'hésitez pas", "fr", CALLBACK_UNCLEAR),
        ("I don't know about that", "en", CALLBACK_UNCLEAR), ("Yes НЕТ", "en", CALLBACK_UNCLEAR),
        ("Peut-être", "fr", CALLBACK_UNCLEAR), ("Oui mais pas maintenant", "fr", CALLBACK_UNCLEAR),
        ("Oui ou non", "fr", CALLBACK_UNCLEAR), ("Euh", "fr", CALLBACK_UNCLEAR),
    ],
)
async def test_anything_but_a_clear_yes_sends_nothing(orchestrator, brevo, answer, lang, reply):
    call = await start(orchestrator, lang)
    await call.send(ASK[lang])
    assert await call.send(answer) == reply[lang]
    await call.send(YES[lang])
    assert brevo.requests == [], "the question is closed after one answer"
    assert orchestrator.notes._notes == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
async def test_silence_sends_nothing_and_a_late_yes_is_asked_again(
    orchestrator, brevo, lang, monkeypatch
):
    clock = [100.0]
    monkeypatch.setattr("voice_ai.orchestrator.captain.monotonic", lambda: clock[0])
    call = await start(orchestrator, lang)
    await call.send(ASK[lang])
    clock[0] += 31
    assert brevo.requests == []
    assert await call.send(YES[lang]) == CALLBACK_ASK[lang]
    assert brevo.requests == []
    assert await call.send(YES[lang]) == CALLBACK_SENT[lang]


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
async def test_a_yes_that_was_not_asked_for_sends_nothing(orchestrator, brevo, lang):
    call = await start(orchestrator, lang)
    await call.send(YES[lang])
    assert brevo.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "lang"),
    [("Sorry?", "en"), ("Can you repeat that?", "en"), ("Which number?", "en"),
     ("Pardon ?", "fr"), ("Vous pouvez répéter ?", "fr")],
)
async def test_he_repeats_the_question_when_asked(orchestrator, brevo, answer, lang):
    call = await start(orchestrator, lang)
    await call.send(ASK[lang])
    assert await call.send(answer) == CALLBACK_ASK[lang]
    assert brevo.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "lang"),
    [("How long is the route?", "en"), ("Quelle est la longueur de la route ?", "fr")],
)
async def test_another_question_is_answered_and_closes_his(orchestrator, brevo, answer, lang):
    call = await start(orchestrator, lang)
    await call.send(ASK[lang])
    assert await call.send(answer) not in (CALLBACK_UNCLEAR[lang], CALLBACK_ASK[lang])
    await call.send(YES[lang])
    assert brevo.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
@pytest.mark.parametrize("first", ["no", "money"])
async def test_a_no_counts_even_when_more_speech_follows_at_once(
    orchestrator, brevo, lang, first
):
    """The second sentence arrives before the first one has been handled."""
    said = {
        "no": {"en": "No", "fr": "Non"},
        "money": {"en": "I want to donate", "fr": "Je veux faire un don"},
    }[first][lang]
    call = await start(orchestrator, lang)
    await call.send(ASK[lang])
    await call.session.on_message(call.socket, json.dumps(say(said, call.captain.bcp47)))
    await call.send({"en": "OK thanks", "fr": "D'accord merci"}[lang])
    assert brevo.requests == []


@pytest.mark.asyncio
async def test_a_yes_too_early_to_have_heard_him_is_asked_again(
    orchestrator, brevo, monkeypatch
):
    monkeypatch.setattr(captain_module, "_HEARING_SECONDS", 3.0)
    clock = [100.0]
    monkeypatch.setattr(captain_module, "monotonic", lambda: clock[0])
    call = await start(orchestrator)
    await call.send(ASK["en"])
    clock[0] += 1
    assert await call.send("Yes") == CALLBACK_ASK["en"]
    assert brevo.requests == []
    clock[0] += 4
    assert await call.send("Yes") == CALLBACK_SENT["en"]


# ─── Interrupted ───


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
async def test_a_yes_over_half_a_question_is_asked_again(orchestrator, brevo, lang):
    call = await start(orchestrator, lang)
    await call.send(ASK[lang])
    await call.send({"type": "interrupt", "utteranceUntilInterrupt": CALLBACK_ASK[lang][:18]})
    assert await call.send(YES[lang]) == CALLBACK_ASK[lang]
    assert brevo.requests == []
    assert await call.send(YES[lang]) == CALLBACK_SENT[lang]


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
async def test_a_yes_once_the_question_itself_was_heard_counts(orchestrator, brevo, lang):
    call = await start(orchestrator, lang)
    await call.send(ASK[lang])
    heard = CALLBACK_ASK[lang].split("?")[0] + "?"
    await call.send({"type": "interrupt", "utteranceUntilInterrupt": heard})
    assert await call.send(YES[lang]) == CALLBACK_SENT[lang]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [201, 400])
async def test_talking_while_the_note_is_being_sent_does_not_send_two(
    orchestrator, brevo, answer
):
    brevo.hold, brevo.answer = asyncio.Event(), answer
    call = await start(orchestrator)
    await call.send(ASK["en"])
    await call.session.on_message(call.socket, json.dumps(say("Yes")))
    while not brevo.requests:
        await asyncio.sleep(0)
    await call.session.on_message(call.socket, json.dumps({"type": "interrupt"}))
    asking = asyncio.create_task(call.send("Actually no, don't give them my number"))
    await asyncio.sleep(0.01)
    brevo.hold.set()
    assert await asking == (CREW_HAS_NOTE if answer == 201 else CALLBACK_UNSURE)["en"]
    assert await call.send(ASK["en"]) == (CALLBACK_LIMIT if answer == 201 else CALLBACK_ASK)["en"]
    assert len(brevo.requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
async def test_a_confirmation_that_was_talked_over_is_said_again(orchestrator, brevo, lang):
    call = await start(orchestrator, lang)
    await call.send(ASK[lang])
    assert await call.send(YES[lang]) == CALLBACK_SENT[lang]
    await call.send({"type": "interrupt", "utteranceUntilInterrupt": CALLBACK_SENT[lang][:12]})
    second = {"en": "No wait, don't give them my number", "fr": "Non, ne donnez pas mon numéro"}
    assert await call.send(second[lang]) == CREW_HAS_NOTE[lang]
    heard = CREW_HAS_NOTE[lang].split(". ")[0]
    await call.send({"type": "interrupt", "utteranceUntilInterrupt": heard})
    assert await call.send({"en": "Where is the boat?", "fr": "Où est le bateau ?"}[lang]) != (
        CREW_HAS_NOTE[lang]
    ), "he heard who has it, so the call goes on"


@pytest.mark.asyncio
async def test_interrupting_the_film_later_does_not_bring_the_news_back(orchestrator, brevo):
    call = await start(orchestrator)
    await call.send(ASK["en"])
    await call.send("Yes")
    await call.send({"type": "interrupt", "utteranceUntilInterrupt": "We leave La Rochelle"})
    assert await call.send("Where is the boat?") != CREW_HAS_NOTE["en"]


@pytest.mark.asyncio
async def test_talking_over_him_again_and_again_does_not_block_the_call(orchestrator, brevo):
    call = await start(orchestrator)
    await call.send(ASK["en"])
    await call.send("Yes")
    said = []
    for _ in range(4):
        await call.send({"type": "interrupt", "utteranceUntilInterrupt": ""})
        said.append(await call.send("Where is the boat?"))
    assert [line == CREW_HAS_NOTE["en"] for line in said] == [True, True, False, False]


@pytest.mark.asyncio
async def test_old_news_is_dropped_the_next_day(orchestrator, brevo):
    orchestrator.notes.open_to("any")
    call = await start(orchestrator)
    await orchestrator.notes.send(call.captain.caller_key, CALLER_ID, "en")
    brevo.now += timedelta(days=1)
    assert await call.send("Where is the boat?") != CREW_HAS_NOTE["en"]
    assert orchestrator.notes._notes == orchestrator.notes._untold == {}


@pytest.mark.asyncio
async def test_an_interrupt_alone_does_not_hide_the_result(orchestrator, brevo):
    brevo.hold = asyncio.Event()
    call = await start(orchestrator)
    await call.send(ASK["en"])
    await call.session.on_message(call.socket, json.dumps(say("Yes")))
    while not brevo.requests:
        await asyncio.sleep(0)
    await call.session.on_message(call.socket, json.dumps({"type": "interrupt"}))
    brevo.hold.set()
    await call.session._stream_task
    assert call.socket.take() == CALLBACK_SENT["en"]


# ─── Dropped call ───


@pytest.mark.usefixtures("crew_env")
@pytest.mark.parametrize("lang", ["en", "fr"])
def test_a_call_dropped_at_the_question_sends_nothing(orchestrator, brevo, lang):
    """The same call comes back on a new socket. An early yes makes him ask again."""
    locale = {"en": "en-US", "fr": "fr-FR"}[lang]
    setup = {
        "type": "setup", "callSid": INBOUND["CallSid"], "from": CALLER_ID, "to": INBOUND["To"],
        "customParameters": {"mode": "chat", "lang": lang},
    }
    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        connect = _socket(client, lang=lang)
        with connect() as socket:
            socket.send_json(setup)
            greeting = welcome_greeting(lang)
            socket.send_json({"type": "interrupt", "utteranceUntilInterrupt": greeting})
            socket.send_json(say(ASK[lang], locale))
            assert _receive(socket) == CALLBACK_ASK[lang]
            socket.close(code=1006)
        assert brevo.requests == []
        with connect() as socket:
            socket.send_json({**setup, "connectionType": "reconnect"})
            socket.send_json(say(YES[lang], locale))
            assert _receive(socket) == CALLBACK_ASK[lang]
            assert brevo.requests == []
            socket.send_json(say(YES[lang], locale))
            assert _receive(socket) == CALLBACK_SENT[lang]


@pytest.mark.asyncio
async def test_a_call_dropped_while_sending_still_counts_as_one_note(orchestrator, brevo):
    brevo.hold = asyncio.Event()
    call = await start(orchestrator)
    await call.send(ASK["en"])
    await call.session.on_message(call.socket, json.dumps(say("Yes")))
    while not brevo.requests:
        await asyncio.sleep(0)
    await call.session.aclose()
    brevo.hold.set()
    await orchestrator.notes.wait()
    again = await start(orchestrator, sid="CA-later")
    assert await again.send("Hello?") == CREW_HAS_NOTE["en"], "he was cut off before he said it"
    assert await again.send(ASK["en"]) == CALLBACK_LIMIT["en"]
    assert len(brevo.requests) == 1


# ─── He confirms only what Brevo accepted ───


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
@pytest.mark.parametrize(
    "answer",
    [200, 202, 302, 400, 401, 429, 500, httpx.ConnectError("x"), httpx.ReadTimeout("x"),
     ValueError("x")],
)
async def test_without_a_201_he_does_not_confirm(orchestrator, brevo, caplog, lang, answer):
    brevo.answer = answer
    call = await start(orchestrator, lang)
    with caplog.at_level(logging.DEBUG):
        await call.send(ASK[lang])
        assert await call.send(YES[lang]) == CALLBACK_UNSURE[lang]
    assert len(brevo.requests) == 1, "no automatic second try"
    for private in (CALLER_ID, KEY, TO, SENDER):
        assert private not in caplog.text


@pytest.mark.asyncio
async def test_a_slow_brevo_is_given_up_on(orchestrator, brevo, monkeypatch):
    monkeypatch.setattr("voice_ai.actions.callback_notes.TIMEOUT_SECONDS", 0.01)
    brevo.hold = asyncio.Event()
    call = await start(orchestrator)
    await call.send(ASK["en"])
    assert await call.send("Yes") == CALLBACK_UNSURE["en"]


@pytest.mark.asyncio
async def test_a_refused_note_may_be_tried_again_but_an_unsure_one_may_not(orchestrator, brevo):
    call = await start(orchestrator)
    brevo.answer = 401
    await call.send(ASK["en"])
    await call.send("Yes")
    brevo.answer = 500
    assert await call.send(ASK["en"]) == CALLBACK_ASK["en"]
    await call.send("Yes")
    assert await call.send(ASK["en"]) == CALLBACK_LIMIT["en"]


# ─── Limits, and who can leave a note ───


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
async def test_one_note_per_number_per_day(orchestrator, brevo, lang):
    call = await start(orchestrator, lang)
    await call.send(ASK[lang])
    await call.send(YES[lang])
    assert await call.send(ASK[lang]) == CALLBACK_LIMIT[lang]
    later = await start(orchestrator, lang, sid="CA-later")
    assert await later.send(ASK[lang]) == CALLBACK_LIMIT[lang]
    other = await start(orchestrator, lang, caller=OTHER_CALLER, sid="CA-other")
    assert await other.send(ASK[lang]) == CALLBACK_ASK[lang]
    brevo.now += timedelta(days=1)
    tomorrow = await start(orchestrator, lang, sid="CA-tomorrow")
    assert await tomorrow.send(ASK[lang]) == CALLBACK_ASK[lang]


@pytest.mark.asyncio
async def test_one_note_per_call_even_across_midnight(orchestrator, brevo):
    call = await start(orchestrator)
    await call.send(ASK["en"])
    await call.send("Yes")
    brevo.now += timedelta(days=1)
    assert await call.send(ASK["en"]) == CALLBACK_LIMIT["en"]


@pytest.mark.asyncio
async def test_a_refused_note_does_not_use_up_the_day(orchestrator, brevo):
    brevo.answer = 401
    for _ in range(DAILY_CAP + 1):
        assert await orchestrator.notes.send("key", CALLER_ID, "en") == "refused"


@pytest.mark.asyncio
async def test_two_open_calls_from_one_number_send_one_note(orchestrator, brevo):
    first, second = await start(orchestrator), await start(orchestrator, sid="CA-second")
    await first.send(ASK["en"])
    await second.send(ASK["en"])
    assert await first.send("Yes") == CALLBACK_SENT["en"]
    assert await second.send("Yes") == CALLBACK_LIMIT["en"]
    assert len(brevo.requests) == 1


@pytest.mark.asyncio
async def test_twenty_notes_a_day_in_total(brevo, orchestrator):
    notes = orchestrator.notes
    for index in range(DAILY_CAP):
        assert await notes.send(f"key-{index}", CALLER_ID, "en") == "sent"
    assert DAILY_CAP == 20
    assert await notes.send("one-more", CALLER_ID, "en") == "limit"
    assert len(brevo.requests) == 20
    call = await start(orchestrator)
    assert await call.send(ASK["en"]) == CALLBACK_LIMIT["en"]
    brevo.now += timedelta(days=1)
    assert notes.open_to("one-more")


@pytest.mark.asyncio
@pytest.mark.parametrize("caller", [WITHHELD, "+266696687", "anonymous", BROWSER_ID])
async def test_no_note_for_a_hidden_number_or_a_browser_call(orchestrator, brevo, caller):
    call = await start(orchestrator, caller=caller)
    said = await call.send(ASK["en"])
    assert said != CALLBACK_ASK["en"]
    if caller != BROWSER_ID:
        assert said == CALLBACK_UNAVAILABLE["en"]
    await call.send("Yes")
    assert brevo.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
async def test_until_the_email_is_set_up_he_cannot_take_a_note(orchestrator, lang):
    call = await start(orchestrator, lang)
    assert await call.send(ASK[lang]) == CALLBACK_UNAVAILABLE[lang]
    assert orchestrator.handoff.tickets == []


@pytest.mark.parametrize("missing", ["BREVO_API_KEY", "CALLBACK_NOTE_TO", "CALLBACK_NOTE_FROM"])
def test_every_setting_is_needed(monkeypatch, caplog, missing):
    values = {"BREVO_API_KEY": KEY, "CALLBACK_NOTE_TO": TO, "CALLBACK_NOTE_FROM": SENDER}
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    assert CallbackNotes.from_env().ready
    monkeypatch.setenv(missing, "  ")
    assert not CallbackNotes.from_env().ready
    assert missing in caplog.text
    assert not any(value in caplog.text for value in values.values())
    monkeypatch.setenv(missing, "not an address\n")
    assert not CallbackNotes.from_env().ready


# ─── Payments and forget me ───


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("request_text", "lang"),
    [
        ("I want to give fifty euros, have the crew call me back", "en"),
        ("Can someone call me back to take my card", "en"),
        ("I'd like to contribute, call me back", "en"),
        ("Rappelez-moi, je veux verser cent euros", "fr"),
        ("Je veux soutenir le projet, rappelez-moi", "fr"),
        ("Rappelez-moi pour un virement", "fr"),
        ("Call me back, I want to give $50", "en"), ("Call me back, I want to give 50 €", "en"),
        ("Have the crew call me back, I want to give fifty bucks", "en"),
        ("Call me back, I want to send a check", "en"),
        ("Call me back, I want to buy a ticket", "en"),
        ("Call me back, I want to give fifty quid", "en"),
        ("Call me back, I want to put it on a card", "en"),
        ("Call me back, I want to settle an invoice", "en"),
        ("Je veux adhérer, rappelez-moi", "fr"), ("Rappelez-moi pour ma CB", "fr"),
    ],
)
async def test_unusual_payment_wordings_create_no_note(orchestrator, brevo, request_text, lang):
    call = await start(orchestrator, lang)
    assert MONEY_REFUSALS[lang] in await call.send(request_text)
    await call.send(YES[lang])
    assert brevo.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("request_text", "lang"),
    [
        ("Rappelez-moi, je vis aux Pays-Bas", "fr"),
        ("Rappelez-moi au sujet de la banquise", "fr"),
        ("Rappelez-moi, j'ai une question sur la carte du voyage", "fr"),
        ("Call me back, I investigate whales", "en"),
        ("Call me back about my press card", "en"),
        ("Please check with the crew and call me back", "en"),
    ],
)
async def test_ordinary_requests_are_not_taken_for_payments(
    orchestrator, brevo, request_text, lang
):
    call = await start(orchestrator, lang)
    assert await call.send(request_text) == CALLBACK_ASK[lang]


@pytest.mark.asyncio
async def test_forget_me_in_two_calls_says_it_in_both(orchestrator, brevo):
    registry: dict[str, CaptainOrchestrator] = {}
    first = await start(orchestrator, calls_registry=registry)
    second = await start(orchestrator, sid="CA-second", calls_registry=registry)
    await second.send(ASK["en"])
    await second.send("Yes")
    expected = f"{FORGOTTEN['en']} {CREW_HAS_NOTE['en']}"
    assert await second.send(NINE) == expected
    assert await first.send(NINE) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "lang"),
    [("Yes, and I want to donate", "en"), ("Oui, et je veux faire un don", "fr")],
)
async def test_a_payment_request_never_creates_a_note(orchestrator, brevo, answer, lang):
    call = await start(orchestrator, lang)
    await call.send({"en": "I want to donate, call me back",
                     "fr": "Je veux faire un don, rappelez-moi"}[lang])
    await call.send(YES[lang])
    await call.send(ASK[lang])
    await call.send(answer)
    await call.send(YES[lang])
    assert brevo.requests == []
    assert orchestrator.handoff.tickets == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "request_message", [NINE, say("Forget me"), say("Yes, then forget my number")]
)
async def test_forget_me_closes_the_question(orchestrator, brevo, request_message):
    call = await start(orchestrator)
    await call.send(ASK["en"])
    assert CREW_HAS_NOTE["en"] not in await call.send(request_message)
    await call.send("Yes")
    assert brevo.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
@pytest.mark.parametrize("later", [False, True])
async def test_forget_me_after_a_note_says_the_crew_has_it(orchestrator, brevo, lang, later):
    call = await start(orchestrator, lang)
    await call.send(ASK[lang])
    await call.send(YES[lang])
    if later:
        call = await start(orchestrator, lang, sid="CA-later")
    expected = f"{FORGOTTEN[lang]} {CREW_HAS_NOTE[lang]}"
    assert await call.send(NINE) == expected
    assert orchestrator.notes._notes == {}, "nothing about the caller is left"
    assert await call.send(NINE) == expected, "it is still true the second time"
    assert not any("secret@brevo" in str(value) for value in vars(orchestrator.notes).values())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "extra"), [(201, CREW_HAS_NOTE), (500, CREW_MAY_HAVE_NOTE), (400, None)]
)
async def test_forget_me_while_sending_waits_for_the_answer(orchestrator, brevo, answer, extra):
    brevo.hold, brevo.answer = asyncio.Event(), answer
    call = await start(orchestrator)
    await call.send(ASK["en"])
    await call.session.on_message(call.socket, json.dumps(say("Yes")))
    while not brevo.requests:
        await asyncio.sleep(0)
    call.socket.take()
    asking = asyncio.create_task(call.send(NINE))
    await asyncio.sleep(0.01)
    assert not asking.done()
    brevo.hold.set()
    assert await asking == FORGOTTEN["en"] + (f" {extra['en']}" if extra else "")
    assert orchestrator.notes._notes == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["1", "5"])
async def test_a_key_press_is_not_a_yes_and_closes_the_question(orchestrator, brevo, key):
    call = await start(orchestrator)
    await call.send(ASK["en"])
    await call.session.on_message(call.socket, json.dumps({"type": "dtmf", "digit": key}))
    assert brevo.requests == []
    await call.send("Yes")
    assert brevo.requests == []


@pytest.mark.asyncio
async def test_the_film_waits_for_the_answer(orchestrator, brevo, monkeypatch):
    call = await start(orchestrator)
    resumed: list[str] = []

    async def narrate(*_args) -> None:
        resumed.append("film")

    monkeypatch.setattr(call.session, "_narrate_body", narrate)
    call.session._resume_after_answer = True
    assert await call.send(ASK["en"]) == CALLBACK_ASK["en"]
    assert resumed == []
    assert await call.send("Yes") == CALLBACK_SENT["en"]
    assert resumed == ["film"]


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
async def test_no_reprompt_during_callback_question_or_confirmation(
    orchestrator, brevo, lang, monkeypatch
):
    """The speech timer stays off while the callback question or send is pending."""
    reprompt = (
        "I didn't catch that. Please repeat your question."
        if lang == "en"
        else "Je n'ai pas entendu votre question. Pouvez-vous la répéter ?"
    )
    monkeypatch.setattr("voice_ai.orchestrator.relay._INPUT_TIMEOUT_S", 0.02)
    monkeypatch.setattr(
        "voice_ai.orchestrator.relay.estimate_spoken_seconds", lambda *a, **k: 0
    )
    call = await start(orchestrator, lang)
    await call.send(ASK[lang])
    assert call.session._input_timer is None
    await asyncio.sleep(0.05)
    spoken = "".join(message.get("token", "") for message in call.socket.sent)
    assert reprompt not in spoken

    brevo.hold = asyncio.Event()
    await call.session.on_message(
        call.socket, json.dumps(say(YES[lang], call.captain.bcp47))
    )
    task = call.session._stream_task
    assert task is not None
    await asyncio.sleep(0.06)
    assert not task.done()
    assert call.session._input_timer is None
    spoken = "".join(message.get("token", "") for message in call.socket.sent)
    assert reprompt not in spoken
    brevo.hold.set()
    await asyncio.wait_for(task, 1)
    spoken = "".join(message.get("token", "") for message in call.socket.sent)
    assert clean_speech(CALLBACK_SENT[lang], lang) in spoken


# ─── The AI notice in front of his words ───


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
async def test_a_yes_during_the_ai_notice_is_not_an_answer(orchestrator, brevo, monkeypatch, lang):
    """The notice comes first, so the question is heard later than usual."""
    monkeypatch.setattr(captain_module, "_HEARING_SECONDS", 3.0)
    clock = [100.0]
    monkeypatch.setattr(captain_module, "monotonic", lambda: clock[0])
    call = await start(orchestrator, lang)
    call.session.disclosure_due = True
    assert await call.send(ASK[lang]) == f"{NOTICE[lang]} {CALLBACK_ASK[lang]}"
    call.session._intro = ""  # this test is about the clock of the question
    clock[0] += 4
    assert await call.send(YES[lang]) == CALLBACK_ASK[lang]
    assert brevo.requests == []
    clock[0] += 4
    assert await call.send(YES[lang]) == CALLBACK_SENT[lang]


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
@pytest.mark.parametrize("part", ["", "notice", "all of the notice", "question"])
async def test_a_question_cut_behind_the_notice(orchestrator, brevo, lang, part):
    call = await start(orchestrator, lang)
    call.session.disclosure_due = True
    await call.send(ASK[lang])
    question = CALLBACK_ASK[lang].split("?")[0] + "?"
    heard = {
        "": "", "notice": NOTICE[lang][:12], "all of the notice": NOTICE[lang],
        "question": f"{NOTICE[lang]} {question}",
    }[part]
    await call.send({"type": "interrupt", "utteranceUntilInterrupt": heard})
    answer = await call.send(YES[lang])
    if part == "question":
        assert answer == CALLBACK_SENT[lang]
        return
    assert answer.endswith(CALLBACK_ASK[lang])
    assert answer.startswith(NOTICE[lang]) is (part != "all of the notice")
    assert not any(NOTICE[lang][:12] in turn["content"] for turn in call.captain.history)
    assert brevo.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en", "fr"])
@pytest.mark.parametrize("part", ["notice", "all of the notice", "result"])
async def test_a_confirmation_cut_behind_the_notice_is_said_again(orchestrator, brevo, lang, part):
    call = await start(orchestrator, lang)
    await call.send(ASK[lang])
    call.session.disclosure_due = True
    assert await call.send(YES[lang]) == f"{NOTICE[lang]} {CALLBACK_SENT[lang]}"
    heard = {
        "notice": NOTICE[lang][:12], "all of the notice": NOTICE[lang],
        "result": f"{NOTICE[lang]} {CALLBACK_SENT[lang]}",
    }[part]
    await call.send({"type": "interrupt", "utteranceUntilInterrupt": heard})
    said = await call.send({"en": "Where is the boat?", "fr": "Où est le bateau ?"}[lang])
    assert (CREW_HAS_NOTE[lang] in said) is (part != "result")
    assert len(brevo.requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["chat", "story"])
async def test_a_key_over_the_notice_closes_the_question(orchestrator, brevo, mode):
    call = await Call(orchestrator, caller=CALLER_ID, sid="CA-now").start(mode=mode)
    call.session.disclosure_due = True
    await call.send(ASK["en"])
    assert call.session.notice_unheard()
    # As if the question had been heard: only the key can close it.
    call.captain.answer_window = (0.0, float("inf"))
    await call.session.on_message(call.socket, json.dumps({"type": "dtmf", "digit": "5"}))
    await call.send("Yes")
    assert brevo.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [201, httpx.ReadTimeout("slow")])
async def test_forget_me_over_the_notice_says_who_has_the_note(orchestrator, brevo, answer):
    brevo.answer = answer
    call = await start(orchestrator)
    await call.send(ASK["en"])
    await call.send(YES["en"])
    call.session.disclosure_due = True
    line = (CREW_HAS_NOTE if answer == 201 else CREW_MAY_HAVE_NOTE)["en"]
    assert await call.send(NINE) == f"{FORGOTTEN['en']} {line}"
    assert (await call.send("Where is the boat?")).startswith(f"{NOTICE['en']} ")


# ─── A dropped line after a note ───


@pytest.mark.usefixtures("crew_env")
@pytest.mark.parametrize("asks", ["before", "after", "in another call"])
def test_forget_me_after_a_reconnect_still_says_who_has_the_note(orchestrator, brevo, asks):
    both = f"{FORGOTTEN['en']} {CREW_HAS_NOTE['en']}"
    usage = CallUsage(daily_minutes=60, max_concurrent_calls=3)
    with TestClient(create_captain_app(orchestrator=orchestrator, call_usage=usage)) as client:
        connect = _socket(client, sid="CA-dropped")
        with connect() as socket:
            socket.send_json(_setup("CA-dropped", CALLER_ID))
            greeting = welcome_greeting("en")
            socket.send_json({"type": "interrupt", "utteranceUntilInterrupt": greeting})
            socket.send_json(say(ASK["en"]))
            _receive(socket)
            socket.send_json(say("Yes"))
            assert _receive(socket) == CALLBACK_SENT["en"]
            if asks == "before":
                socket.send_json(NINE)
                assert _receive(socket) == both
            socket.close(code=1006)
        if asks == "in another call":
            with _socket(client, sid="CA-now")() as socket:
                socket.send_json(_setup("CA-now", CALLER_ID))
                socket.send_json(NINE)
                assert _receive(socket) == both
        with connect() as socket:
            socket.send_json({**_setup("CA-dropped", CALLER_ID), "connectionType": "reconnect"})
            socket.send_json(NINE)
            assert _receive(socket) == both
    assert len(brevo.requests) == 1
