"""The Devpost draft says what is kept from a call. Each statement is checked here."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path
from time import monotonic

import httpx
import pytest
from uvicorn.config import LOGGING_CONFIG

from voice_ai.actions.callback_notes import CallbackNotes
from voice_ai.app.llm import FakeLLMProvider
from voice_ai.app.twiml import build_captain_twiml, build_crew_dial_twiml
from voice_ai.demo_ui.app import packaged_snapshot_dir
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.orchestrator.relay import CrewTransfer
from voice_ai.resilience import JsonMemoryStore
from voice_ai.webrtc import router as webrtc_router

ROOT = Path(__file__).resolve().parents[1]
DRAFT = ROOT / "docs" / "DEVPOST-SUBMISSION-DRAFT.md"
GUARDRAILS = ROOT / "docs" / "SAFETY-AND-GUARDRAILS.md"
ARCHITECTURE = ROOT / "docs" / "ARCHITECTURE.md"
NUMBER = "+33612345678"
INTRODUCTION = (
    "My name is Marie, my email is marie@example.com and my number is 06 12 34 56 78. "
    "Do you like the sea?"
)


def _section() -> str:
    text = DRAFT.read_text(encoding="utf-8")
    return text.split("### What is kept from a call", 1)[1].split("\n## ", 1)[0]


def _deployed_log_level() -> int:
    """The level of our loggers under scripts/start.sh: uvicorn configures only its own."""

    assert "--log" not in (ROOT / "scripts" / "start.sh").read_text(encoding="utf-8")
    assert "root" not in LOGGING_CONFIG
    assert all(name.startswith("uvicorn") for name in LOGGING_CONFIG["loggers"])
    return logging.WARNING


class _Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def model() -> FakeLLMProvider:
    return FakeLLMProvider(["Nice to meet you, Marie. ", "The sea is calm. " * 40])


@pytest.fixture
def captain(tmp_path: Path, clock: _Clock, model: FakeLLMProvider) -> CaptainOrchestrator:
    # Built like the served app: the 24 hours and the two minutes are its defaults.
    built = CaptainOrchestrator(
        snapshot_dir=packaged_snapshot_dir(), llm=model, caller_salt="privacy-text-salt"
    )
    built.memory = JsonMemoryStore(
        tmp_path / "callers.json", ttl_seconds=built._memory_ttl_seconds, now=clock
    )
    built.sessions._now = clock
    return built


def _say(
    call: CaptainOrchestrator, text: str, *, caller: str = NUMBER, crew_line: bool = False
) -> None:
    asyncio.run(
        call.handle_utterance(
            text,
            caller_id=caller,
            call_id="CA1",
            sms_to=NUMBER,
            crew_transfer_available=crew_line,
        )
    )


def _disk(captain: CaptainOrchestrator) -> str:
    path = captain.memory.path
    return path.read_text(encoding="utf-8") if path.exists() else ""


def test_the_draft_no_longer_claims_that_nothing_is_kept() -> None:
    text = DRAFT.read_text(encoding="utf-8")
    assert "No personal data kept" not in text
    assert "never stored" not in text


def test_the_text_that_is_kept_or_sent_to_the_model_loses_contact_data_but_not_names(
    captain, model
) -> None:
    call = captain.fork_call()
    _say(call, INTRODUCTION)
    for text in (json.dumps(model.calls, default=str), json.dumps(call.history), _disk(captain)):
        assert "marie@example.com" not in text
        assert "12 34 56" not in text
        assert "Marie" in text
    assert "It does not remove names" in _section()


def test_some_contact_data_is_missed_and_the_draft_says_so(captain) -> None:
    call = captain.fork_call()
    missed = "It is marie at example dot com, or 06, 12, 34, 56, 78."
    _say(call, missed)
    assert call.history[0]["content"] == missed
    assert "It can miss some" in _section()


def test_the_conversation_can_be_resumed_for_two_minutes(captain, clock) -> None:
    call = captain.fork_call()
    call.history = [{"role": "user", "content": f"line {n}"} for n in range(60)]
    call.checkpoint("CA1")
    assert len(captain.sessions._sessions["CA1"].history) == 40
    clock.now += 120
    assert captain.sessions.restore("CA1") is not None
    clock.now += 1
    # Nothing deletes it by itself: the next call that ends does.
    assert "CA1" in captain.sessions._sessions
    captain.fork_call().checkpoint("CA2")
    assert "CA1" not in captain.sessions._sessions
    assert "Up to 40 messages" in _section()
    assert "After two minutes" in _section()


def test_the_record_on_disk(captain, clock, monkeypatch) -> None:
    def refuse(*_args: object) -> None:
        raise AssertionError("the Captain read the record back")

    monkeypatch.setattr(captain.memory, "load", refuse)
    _say(captain.fork_call(), INTRODUCTION)
    ((key, record),) = json.loads(_disk(captain))["records"].items()
    assert re.fullmatch(r"[0-9a-f]{64}", key)
    assert set(record) == {"language", "chapter_id", "sentence_index", "summary", "updated_at"}
    assert record["summary"].startswith("Nice to meet you, Marie.")
    assert len(record["summary"]) <= 280
    assert "612345678" not in _disk(captain)

    clock.now += 24 * 3600
    assert key in _disk(captain)
    _say(captain.fork_call(), "Do you like the sea?", caller="+33698765432")
    assert key not in _disk(captain)
    assert "Once it is 24 hours old" in _section()
    assert "up to 280 characters" in _section()


def test_no_salt_means_no_record(tmp_path, monkeypatch, model) -> None:
    monkeypatch.delenv("VOICE_AI_CALLER_SALT", raising=False)
    monkeypatch.setenv("VOICE_AI_MEMORY_DIR", str(tmp_path))
    captain = CaptainOrchestrator(snapshot_dir=packaged_snapshot_dir(), llm=model)
    _say(captain.fork_call(), INTRODUCTION)
    assert _disk(captain) == ""
    assert "Without the salt setting, no record is saved" in _section()


def test_the_test_sender_keeps_the_number_in_memory(captain, caplog) -> None:
    caplog.set_level(_deployed_log_level())
    call = captain.fork_call()
    _say(call, "My name is Marie. Can you text me the link to the website?")
    assert [delivery.to for delivery in captain.sms.sent] == [NUMBER]
    assert "612345678" not in _disk(captain)
    assert "Marie" not in caplog.text
    assert "612345678" not in caplog.text
    (bucket,) = captain.anti_fraud._buckets
    assert re.fullmatch(r"[0-9a-f]{64}", bucket)
    assert "a test sender keeps the numbers in memory" in _section()


@pytest.mark.parametrize("crew_line", [False, True])
def test_the_crew_gets_the_number_by_email_only_after_a_yes(captain, crew_line) -> None:
    sent: list[dict] = []

    def brevo(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(201)

    captain.notes = CallbackNotes(
        api_key="test", to="crew@example.org", sender="captain@example.org",
        transport=httpx.MockTransport(brevo),
    )
    call = captain.fork_call()
    call.identify(NUMBER)
    _say(call, "My name is Marie, ask the crew to call me back.", crew_line=crew_line)
    assert sent == []
    now = monotonic()
    asyncio.run(
        call.handle_utterance(
            "Yes", caller_id=NUMBER, call_id="CA1", sms_to=NUMBER,
            answer_window=(now - 1, now + 30),
        )
    )
    (note,) = sent
    assert NUMBER in note["textContent"]
    assert "Marie" not in json.dumps(note)
    assert captain.handoff.tickets == []
    assert NUMBER not in repr(vars(captain.notes))
    assert "only after a clear yes" in _section()
    assert "Nobody receives the ticket" not in _section()


def test_the_caller_can_have_it_deleted(captain) -> None:
    call = captain.fork_call()
    call.identify(NUMBER)
    _say(call, INTRODUCTION)
    _say(call, "Can you text me the link to the website?")
    call.checkpoint("CA1")
    assert _disk(captain) and captain.sms.sent
    assert asyncio.run(call.forget_caller(caller_id=NUMBER, call_id="CA1")) is True
    assert json.loads(_disk(captain))["records"] == {}
    assert captain.sms.sent == call.history == []
    assert captain.sessions.active_sessions() == ()
    assert "no way yet for a caller to delete" not in _section()
    assert "or press 9 on a phone" in _section()


def test_a_hidden_number_gets_no_record(captain) -> None:
    _say(captain.fork_call(), INTRODUCTION, caller="anonymous")
    assert _disk(captain) == ""
    assert "None is saved either when the caller hides their number" in _section()


def test_a_browser_call_leaves_no_record_and_no_ticket(captain) -> None:
    call = captain.fork_call()
    _say(call, INTRODUCTION, caller="client:browser")
    _say(call, "I want to speak to a human in the crew.", caller="client:browser")
    assert _disk(captain) == ""
    assert captain.handoff.tickets == []
    assert webrtc_router._WINDOW_SECONDS == 60
    assert "limit requests for one minute" in _section()


def test_a_crew_transfer_holds_the_number_for_one_more_minute() -> None:
    transfer = CrewTransfer(
        deadline_at=100.0,
        caller=NUMBER,
        called_number="+33100000000",
        language="en-US",
        call_usage=None,
    )
    assert transfer.expires_at == 160.0
    assert "one minute past the call's time limit" in _section()


def test_the_twiml_never_asks_twilio_to_record(monkeypatch) -> None:
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", "ExampleEnglishVoice1")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_FR", "ExampleFrenchVoice12")
    xml = build_captain_twiml(websocket_url="wss://captain.example/ws?token=t")
    assert "ConversationRelay" in xml
    assert "record" not in xml.casefold()
    assert "does not ask Twilio to record" in _section()


def test_the_transfer_statements_match_the_transfer_code(monkeypatch) -> None:
    monkeypatch.delenv("CREW_DIAL_NUMBER", raising=False)
    assert build_crew_dial_twiml(caller_id=NUMBER, remaining_seconds=600) is None
    monkeypatch.setenv("CREW_DIAL_NUMBER", "+33100000000")
    xml = build_crew_dial_twiml(caller_id=NUMBER, remaining_seconds=600)
    assert xml is not None and "<Dial" in xml and "+33100000000" in xml

    draft = DRAFT.read_text(encoding="utf-8")
    assert "or call-transfer step" not in draft
    assert "tell Twilio to transfer the call to that number" in draft
    architecture = ARCHITECTURE.read_text(encoding="utf-8")
    assert "The TwiML has no `<Dial>`." not in architecture
    assert "There is no `<Dial>`." not in architecture


def test_the_guardrails_do_not_call_the_memory_free_of_personal_data(captain) -> None:
    _say(captain.fork_call(), INTRODUCTION)
    assert "Marie" in _disk(captain)
    text = " ".join(GUARDRAILS.read_text(encoding="utf-8").split())
    assert "PII-free" not in text
    assert "with no PII" not in text
    assert "It is not free of personal data" in text


def test_the_keypad_statements_allow_for_the_welcome_menu() -> None:
    draft = DRAFT.read_text(encoding="utf-8")
    architecture = ARCHITECTURE.read_text(encoding="utf-8")
    assert "keypad tones are logged and ignored" not in draft
    assert "Keypad tones are discarded" not in draft
    assert "keypad tones never reach the model or a payment service" in draft
    assert "DTMF is logged and discarded" not in architecture


def test_the_deletion_rule_for_callback_emails_names_clement() -> None:
    for name in ("VA-27-COMPLIANCE-PRIVACY.md", "DEPLOYMENT.md"):
        text = " ".join((ROOT / "docs" / name).read_text(encoding="utf-8").split())
        assert "within 30 days at most" in text
        assert "sooner if the caller asks" in text
        assert "Clément reads the callback emails in `contact@berrymappemonde.org`" in text
        assert "not been chosen" not in text
