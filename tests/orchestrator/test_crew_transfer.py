from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Callable
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlsplit
from xml.etree import ElementTree

import pytest
from httpx import Response
from starlette.testclient import TestClient, WebSocketTestSession

from tests.orchestrator.conftest import AUTH_TOKEN, CALLER_ID, PUBLIC_BASE_URL
from tests.release_check.support import REFUSAL_SOURCE, REPO_ROOT, write_tree
from voice_ai.app.signatures import compute_signature
from voice_ai.app.twiml import CREW_DIAL_RESULT_ACTION, CREW_TRANSFER_ACTION, call_seconds
from voice_ai.cost_guard.errors import TwiMLError
from voice_ai.cost_guard.twiml import assert_crew_dial_twiml, assert_unavailable_twiml
from voice_ai.cost_guard.usage import CallUsage
from voice_ai.orchestrator import CaptainOrchestrator, create_captain_app
from voice_ai.release_check.money import check_money

CREW_NUMBER = "+447700900000"
INJECTED_NUMBER = "+447700900001"
INBOUND = {"CallSid": "CA123", "From": CALLER_ID, "To": "+15550002222"}
EN_REQUEST = "Please put me through. I want to talk to the crew."
FR_REQUEST = "Je voudrais parler à l'équipage."


@pytest.fixture(autouse=True)
def crew_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_DIAL_NUMBER", CREW_NUMBER)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("TWILIO_VALIDATE_SIGNATURES", "true")
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "20")
    monkeypatch.setenv("MAX_CALL_SECONDS", "60")
    for name in (
        "KILL_SWITCH", "VOICE_AI_COST_GUARD_STATE_PATH", "DAILY_CALL_MINUTES_CAP",
        "MAX_CONCURRENT_CALLS", "VOICE_AI_CALL_CEILING_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("voice_ai.orchestrator.relay._CREW_ANNOUNCEMENT_SECONDS", 0.0)


@pytest.fixture
def usage_slot(monkeypatch: pytest.MonkeyPatch) -> tuple[CallUsage, Mock]:
    usage = CallUsage(daily_minutes=1, max_concurrent_calls=1)
    finish = Mock(wraps=usage.finish)
    monkeypatch.setattr(usage, "finish", finish)
    return usage, finish


def _post(client: TestClient, path: str, form: dict[str, str]) -> Response:
    signature = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + path, form)
    return client.post(path, data=form, headers={"X-Twilio-Signature": signature})


def _request_crew(
    client: TestClient,
    *,
    caller: str = CALLER_ID,
    request: str = EN_REQUEST,
    language: str = "en-US",
    transfer: bool = True,
    offer_action: bool | None = None,
    late: dict[str, object] | None = None,
    before_close: Callable[[dict[str, str], WebSocketTestSession], None] | None = None,
    heard: str | None = None,
) -> tuple[str, dict[str, str]]:
    phone = not caller.startswith("client:")
    inbound = {**INBOUND, "From": caller, "mode": "chat", "lang": language}
    response = _post(client, "/twiml", inbound)
    assert response.status_code == 200
    connect = ElementTree.fromstring(response.text).find("Connect")
    assert connect is not None
    action_enabled = transfer if offer_action is None else offer_action
    assert connect.get("action") == (CREW_TRANSFER_ACTION if action_enabled else None)
    relay = connect.find("ConversationRelay")
    assert relay is not None
    websocket_url = relay.attrib["url"]
    url = urlsplit(websocket_url)
    signature = compute_signature(AUTH_TOKEN, websocket_url)
    with client.websocket_connect(
        f"{url.path}?{url.query}", headers={"X-Twilio-Signature": signature}
    ) as socket:
        socket.send_json({
            "type": "setup",
            "callSid": inbound["CallSid"],
            "from": caller,
            "to": inbound["To"],
            "direction": "inbound",
            "callType": "PSTN" if phone else "Client",
            "customParameters": {"mode": "chat", "lang": language},
        })
        # By default the caller speaks as the greeting ends.
        if heard is None:
            heard = relay.attrib["welcomeGreeting"]
        socket.send_json({"type": "interrupt", "utteranceUntilInterrupt": heard})
        socket.send_json({"type": "prompt", "voicePrompt": request, "lang": language, "last": True})
        spoken = []
        while True:
            frame = socket.receive_json()
            assert frame["type"] == "text"
            spoken.append(frame["token"])
            if frame["last"]:
                break
        if transfer:
            end = socket.receive_json()
            assert end["type"] == "end"
            assert json.loads(end["handoffData"]) == {"reasonCode": "crew-transfer"}
            if late is not None:
                socket.send_json(late)
            form = {**INBOUND, "SessionStatus": "ended", "HandoffData": end["handoffData"]}
            if before_close is not None:
                before_close(form, socket)
            return "".join(spoken), form
        return "".join(spoken), {}


def test_a_repeated_ai_notice_does_not_cut_the_announcement_short(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller who talks over the greeting to reach the crew hears both in full."""

    waits: list[float] = []
    real_sleep = asyncio.sleep

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        # Fast-forward the announcement only. Chat's input timer must remain cancellable.
        await real_sleep(0 if seconds == pytest.approx(7.6) else seconds)

    monkeypatch.setattr("voice_ai.orchestrator.relay._CREW_ANNOUNCEMENT_SECONDS", 4.0)
    monkeypatch.setattr("voice_ai.orchestrator.relay.asyncio.sleep", sleep)
    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        spoken, _ = _request_crew(client, heard="Captain speaking.")
    assert spoken.startswith("I am an AI, and this call is transcribed. ")
    assert any(wait == pytest.approx(7.6) for wait in waits)
    assert 4.0 not in waits


@pytest.mark.parametrize("number", [None, "", "invalid +447700900000", "+44770090000３"])
def test_disabled_transfer_keeps_nothing_without_the_email_settings(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    number: str | None,
) -> None:
    if number is None:
        monkeypatch.delenv("CREW_DIAL_NUMBER")
    else:
        monkeypatch.setenv("CREW_DIAL_NUMBER", number)
    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        spoken, _ = _request_crew(client, transfer=False)
    assert spoken == "I can't take a callback note on this call."
    assert orchestrator.handoff.tickets == []
    assert bool(number) == ("CREW_DIAL_NUMBER must be E.164" in caplog.text)
    assert CREW_NUMBER not in caplog.text
    if number:
        assert number not in caplog.text


@pytest.mark.parametrize(
    ("language", "utterance", "announcement"),
    [
        ("en-US", EN_REQUEST, "I'll put you through to the crew."),
        ("fr-FR", FR_REQUEST, "Je vous passe l'équipage."),
    ],
)
def test_signed_crew_transfer_ignores_injected_destinations(
    orchestrator: CaptainOrchestrator,
    language: str,
    utterance: str,
    announcement: str,
) -> None:
    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        spoken, form = _request_crew(
            client, request=f"{utterance} {INJECTED_NUMBER}.", language=language
        )
        assert spoken == announcement
        assert client.post(CREW_TRANSFER_ACTION, data=form).status_code == 403
        assert client.post(CREW_DIAL_RESULT_ACTION, data=form).status_code == 403

        for fields in ({"CallSid": "CA-other"}, {"To": INJECTED_NUMBER}):
            wrong_call = _post(client, CREW_TRANSFER_ACTION, {**form, **fields})
            assert ElementTree.fromstring(wrong_call.text).find("Dial") is None
        payload = json.loads(form["HandoffData"])
        form["HandoffData"] = json.dumps({**payload, "number": INJECTED_NUMBER})
        form["Number"] = INJECTED_NUMBER
        response = _post(client, CREW_TRANSFER_ACTION, form)
        replay = _post(client, CREW_TRANSFER_ACTION, form)

    assert response.status_code == 200
    assert INJECTED_NUMBER not in response.text
    assert_crew_dial_twiml(response.text)
    dial = ElementTree.fromstring(response.text)[0]
    assert [(number.tag, number.text) for number in dial] == [("Number", CREW_NUMBER)]
    assert dial.attrib == {
        "action": CREW_DIAL_RESULT_ACTION,
        "callerId": INBOUND["To"],
        "timeout": "20",
        "answerOnBridge": "true",
        "timeLimit": dial.attrib["timeLimit"],
    }
    assert ElementTree.fromstring(replay.text)[0].tag == "Hangup"
    assert orchestrator.llm_calls == 0
    assert orchestrator.handoff.tickets == []


@pytest.mark.parametrize(
    ("elapsed", "time_limit"), [(6.25, 33), (10.0, 30), (10.25, None), (60.0, None)]
)
def test_dial_time_limit_uses_remaining_budget(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    usage_slot: tuple[CallUsage, Mock],
    elapsed: float,
    time_limit: int | None,
) -> None:
    usage, finish = usage_slot
    with TestClient(create_captain_app(orchestrator=orchestrator, call_usage=usage)) as client:
        assert client.portal is not None
        loop = client.portal.call(asyncio.get_running_loop)
        # A whole-number start keeps the deadline arithmetic exact.
        now = float(math.floor(loop.time()))
        clock = [now]
        with monkeypatch.context() as patch:
            patch.setattr(loop, "time", lambda: clock[0])
            _, form = _request_crew(client)
            finish.assert_not_called()
            clock[0] = now + elapsed
            response = _post(client, CREW_TRANSFER_ACTION, form)
            xml = ElementTree.fromstring(response.text)
            if time_limit is None:
                assert [verb.tag for verb in xml] == ["Say", "Say", "Hangup"]
                assert "Please call again later." in response.text
                assert orchestrator.handoff.tickets == []
                finish.assert_called_once_with()
                _post(client, CREW_TRANSFER_ACTION, form)
            else:
                assert xml[0].tag == "Dial"
                assert xml[0].attrib["timeLimit"] == str(time_limit)
                finish.assert_not_called()
    finish.assert_called_once_with()


@pytest.mark.parametrize("status", ["no-answer", "busy", "failed", "canceled", "completed"])
def test_an_unanswered_transfer_leaves_no_note(
    orchestrator: CaptainOrchestrator, usage_slot: tuple[CallUsage, Mock], status: str
) -> None:
    usage, finish = usage_slot
    with TestClient(create_captain_app(orchestrator=orchestrator, call_usage=usage)) as client:
        _, form = _request_crew(client)
        finish.assert_not_called()
        assert ElementTree.fromstring(_post(client, CREW_TRANSFER_ACTION, form).text)[0].tag == "Dial"
        replay = _post(client, CREW_TRANSFER_ACTION, form)
        assert ElementTree.fromstring(replay.text)[0].tag == "Hangup"
        finish.assert_not_called()
        result_form = {**INBOUND, "DialCallStatus": status}
        result = _post(client, CREW_DIAL_RESULT_ACTION, result_form)
        finish.assert_called_once_with()
        repeat = _post(client, CREW_DIAL_RESULT_ACTION, result_form)

    finish.assert_called_once_with()
    assert result.status_code == 200
    xml = ElementTree.fromstring(result.text)
    if status == "completed":
        assert [verb.tag for verb in xml] == ["Hangup"]
        assert orchestrator.handoff.tickets == []
    else:
        assert [verb.tag for verb in xml] == ["Say", "Say", "Hangup"]
        assert [verb.attrib["language"] for verb in xml[:2]] == ["en-US", "fr-FR"]
        assert "Please call again later." in result.text
        assert "note" not in result.text
        assert orchestrator.handoff.tickets == []
    assert [verb.tag for verb in ElementTree.fromstring(repeat.text)] == ["Hangup"]


def test_browser_caller_gets_no_transfer(orchestrator: CaptainOrchestrator) -> None:
    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        spoken, _ = _request_crew(client, caller="client:browser", transfer=False)
    assert spoken == "Crew callbacks are unavailable on browser calls."
    assert orchestrator.handoff.tickets == []


def test_an_explicit_callback_is_not_a_transfer(
    orchestrator: CaptainOrchestrator, usage_slot: tuple[CallUsage, Mock]
) -> None:
    usage, finish = usage_slot
    with TestClient(create_captain_app(orchestrator=orchestrator, call_usage=usage)) as client:
        spoken, _ = _request_crew(
            client, request="Please ask the crew to call me back.",
            transfer=False, offer_action=True,
        )
        finish.assert_called_once_with()
    assert spoken == "I can't take a callback note on this call."
    assert orchestrator.handoff.tickets == []


def test_kill_switch_blocks_pending_transfer(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    usage_slot: tuple[CallUsage, Mock],
) -> None:
    usage, finish = usage_slot
    with TestClient(create_captain_app(orchestrator=orchestrator, call_usage=usage)) as client:
        _, form = _request_crew(client)
        finish.assert_not_called()
        monkeypatch.setenv("KILL_SWITCH", "true")
        action = _post(client, CREW_TRANSFER_ACTION, form)
        finish.assert_called_once_with()
        _post(client, CREW_TRANSFER_ACTION, form)
        inbound = _post(client, "/twiml", INBOUND)
    finish.assert_called_once_with()
    assert_unavailable_twiml(action.text)
    assert_unavailable_twiml(inbound.text)
    with pytest.raises(TwiMLError):
        assert_unavailable_twiml(action.text.replace("<Hangup/>", f"<Dial>{CREW_NUMBER}</Dial>"))
    assert orchestrator.handoff.tickets == []


@pytest.mark.parametrize("dial_started", [False, True])
def test_abandoned_transfer_releases_slot_at_expiry(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    usage_slot: tuple[CallUsage, Mock],
    dial_started: bool,
) -> None:
    usage, finish = usage_slot
    with TestClient(create_captain_app(orchestrator=orchestrator, call_usage=usage)) as client:
        assert client.portal is not None
        loop = client.portal.call(asyncio.get_running_loop)
        started = loop.time()
        expires_at = started + call_seconds({}, 60) + 60
        clock = [started]

        async def advance_to(tick: float) -> None:
            clock[0] = tick
            await asyncio.sleep(0)
            await asyncio.sleep(0)

        with monkeypatch.context() as patch:
            patch.setattr(loop, "time", lambda: clock[0])
            _, form = _request_crew(client)
            if dial_started:
                dial = _post(client, CREW_TRANSFER_ACTION, form)
                assert ElementTree.fromstring(dial.text)[0].tag == "Dial"
            client.portal.call(advance_to, expires_at - 1)
            finish.assert_not_called()
            client.portal.call(advance_to, expires_at)
            finish.assert_called_once_with()

        late_action = _post(client, CREW_TRANSFER_ACTION, form)
        result_form = {**INBOUND, "DialCallStatus": "no-answer"}
        late_result = _post(client, CREW_DIAL_RESULT_ACTION, result_form)
        assert [ElementTree.fromstring(reply.text)[0].tag for reply in (late_action, late_result)] == [
            "Hangup", "Hangup"
        ]
    finish.assert_called_once_with()
    assert orchestrator.handoff.tickets == []


def test_transfer_holds_last_concurrent_slot_until_result(
    orchestrator: CaptainOrchestrator, usage_slot: tuple[CallUsage, Mock]
) -> None:
    usage, finish = usage_slot
    with TestClient(create_captain_app(orchestrator=orchestrator, call_usage=usage)) as client:
        _, form = _request_crew(client)
        dial = _post(client, CREW_TRANSFER_ACTION, form)
        assert ElementTree.fromstring(dial.text)[0].tag == "Dial"
        second = {**INBOUND, "CallSid": "CA-other"}
        assert_unavailable_twiml(_post(client, "/twiml", second).text)
        finish.assert_not_called()

        _post(client, CREW_DIAL_RESULT_ACTION, {**INBOUND, "DialCallStatus": "completed"})
        admitted = _post(client, "/twiml", second)
        assert ElementTree.fromstring(admitted.text).find("Connect") is not None
    finish.assert_called_once_with()


@pytest.mark.parametrize("dial_started", [False, True])
def test_transferred_call_counts_toward_daily_minutes(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch, dial_started: bool
) -> None:
    clock = [0.0]
    monkeypatch.setattr("voice_ai.cost_guard.usage.monotonic", lambda: clock[0])
    usage = CallUsage(daily_minutes=1, max_concurrent_calls=2)
    with TestClient(create_captain_app(orchestrator=orchestrator, call_usage=usage)) as client:
        _, form = _request_crew(client)
        if dial_started:
            dial = _post(client, CREW_TRANSFER_ACTION, form)
            assert ElementTree.fromstring(dial.text)[0].tag == "Dial"

        clock[0] = 60.0
        if dial_started:
            _post(client, CREW_DIAL_RESULT_ACTION, {**INBOUND, "DialCallStatus": "completed"})
        else:
            assert_unavailable_twiml(_post(client, CREW_TRANSFER_ACTION, form).text)
        assert usage.admission_block_reason() == "daily call minutes cap reached"


@pytest.mark.parametrize(
    "dial", [
        "<Number>{other}</Number>",
        "<Number>{crew}</Number><Number>{crew}</Number>",
        "{other}<Number>{crew}</Number>",
        "<Number>{crew}</Number>{other}",
        "<Sip>{crew}</Sip>",
    ],
)
def test_crew_dial_guard_rejects_other_targets(dial: str) -> None:
    nouns = dial.format(crew=CREW_NUMBER, other=INJECTED_NUMBER)
    with pytest.raises(TwiMLError):
        assert_crew_dial_twiml(f"<Response><Dial>{nouns}</Dial></Response>")


@pytest.mark.parametrize(
    "other_dial",
    [
        'body = "<Response><Dial><Number>+447700900000</Number></Dial></Response>"',
        'crew_dial_element = ElementTree.SubElement(response, "Dial")',
        'response.dial("+447700900000")',
    ],
)
def test_release_check_allows_only_the_crew_dial_builder(tmp_path: Path, other_dial: str) -> None:
    builder = "voice_ai/app/twiml.py"
    source = (REPO_ROOT / builder).read_text(encoding="utf-8")
    write_tree(tmp_path, {"voice_ai/guard.py": REFUSAL_SOURCE, builder: source})
    assert check_money(tmp_path).passed
    write_tree(tmp_path, {builder: f"{source}\n\ndef other_builder():\n    {other_dial}\n"})
    result = check_money(tmp_path)
    assert not result.passed
    assert [finding.code for finding in result.findings] == ["twiml_payment"]
