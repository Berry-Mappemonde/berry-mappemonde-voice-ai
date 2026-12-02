from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from unittest.mock import Mock
from xml.etree import ElementTree

import pytest
from starlette.testclient import TestClient

from tests.orchestrator.conftest import AUTH_TOKEN, CALLER_ID, PUBLIC_BASE_URL
from voice_ai.app.relay import CallTokenStore
from voice_ai.app.signatures import compute_signature
from voice_ai.orchestrator import CaptainOrchestrator, create_captain_app

_INBOUND = {"CallSid": "CA999", "From": CALLER_ID}
_USAGE_TRIGGER = "/twilio/usage-trigger"
_USAGE = {"TriggerBy": "price", "UsageCategory": "totalprice", "CurrentValue": "10.00"}


def _signed(path: str, form: dict[str, str]) -> dict[str, str]:
    url = PUBLIC_BASE_URL.rstrip("/") + path
    return {"X-Twilio-Signature": compute_signature(AUTH_TOKEN, url, form)}


@pytest.fixture(autouse=True)
def call_limit_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "10.00")
    monkeypatch.delenv("VOICE_AI_COST_GUARD_STATE_PATH", raising=False)
    monkeypatch.delenv("MAX_CALL_SECONDS", raising=False)
    monkeypatch.delenv("KILL_SWITCH", raising=False)


@pytest.mark.parametrize(
    ("latched", "manual_switch", "reason"),
    [
        (False, "false", None),
        (True, "false", "cost guard is latched"),
        (False, "true", "KILL_SWITCH is enabled"),
    ],
)
def test_inbound_call_admission(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    latched: bool,
    manual_switch: str,
    reason: str | None,
) -> None:
    monkeypatch.setenv("KILL_SWITCH", manual_switch)
    tokens = CallTokenStore()
    issue = Mock(wraps=tokens.issue)
    monkeypatch.setattr(tokens, "issue", issue)
    app = create_captain_app(orchestrator=orchestrator, tokens=tokens)
    with TestClient(app) as client:
        if latched:
            assert client.post(_USAGE_TRIGGER, data=_USAGE).status_code == 403
            assert client.get("/health/cost-guard").json()["active"] is False
            trigger = client.post(
                _USAGE_TRIGGER, data=_USAGE, headers=_signed(_USAGE_TRIGGER, _USAGE)
            )
            assert trigger.status_code == 200
            assert client.get("/health/cost-guard").json()["active"] is True

        assert client.post("/twiml", data=_INBOUND).status_code == 403
        with caplog.at_level(logging.WARNING, logger="voice_ai.orchestrator.app"):
            reply = client.post("/twiml", data=_INBOUND, headers=_signed("/twiml", _INBOUND))

    assert reply.status_code == 200
    assert reply.headers["content-type"].startswith("text/xml")
    twiml = ElementTree.fromstring(reply.text)
    if reason is None:
        assert twiml.find("./Connect/ConversationRelay") is not None
        issue.assert_called_once_with()
    else:
        assert [verb.tag for verb in twiml] == ["Say", "Hangup"]
        assert twiml[0].text == "The Captain is off watch right now. Please call back later."
        issue.assert_not_called()
        assert reason in caplog.text
        assert CALLER_ID not in caplog.text


@pytest.mark.parametrize("state_path_configured", [False, True])
def test_missing_cap_keeps_routes_mounted(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
    state_path_configured: bool,
) -> None:
    monkeypatch.delenv("VOICE_AI_COST_CAP_USD")
    if state_path_configured:
        monkeypatch.setenv("VOICE_AI_COST_GUARD_STATE_PATH", str(tmp_path / "guard.json"))
    app = create_captain_app(orchestrator=orchestrator)
    with TestClient(app) as client:
        assert client.get("/health/cost-guard").status_code == 503
        assert client.post(_USAGE_TRIGGER, data=_USAGE).status_code == 403
        assert client.post(
            _USAGE_TRIGGER, data=_USAGE, headers=_signed(_USAGE_TRIGGER, _USAGE)
        ).status_code == 503
        reply = client.post("/twiml", data=_INBOUND, headers=_signed("/twiml", _INBOUND))

    assert reply.status_code == 200
    assert ElementTree.fromstring(reply.text).find("./Connect/ConversationRelay") is not None
    assert caplog.record_tuples.count(
        (
            "voice_ai.orchestrator.app",
            logging.WARNING,
            "cost guard is off because VOICE_AI_COST_CAP_USD is unset",
        )
    ) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("configured_limit", "seconds", "switch_to", "goodbye"),
    [
        (None, 300, None, "We've reached the call time limit. Goodbye."),
        ("17", 17, None, "We've reached the call time limit. Goodbye."),
        ("17", 17, "fr-FR", "Nous avons atteint la durée maximale de l'appel. Au revoir."),
        ("17", 17, None, None),
    ],
)
async def test_relay_call_deadline(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    configured_limit: str | None,
    seconds: int,
    switch_to: str | None,
    goodbye: str | None,
) -> None:
    if configured_limit is not None:
        monkeypatch.setenv("MAX_CALL_SECONDS", configured_limit)
    tokens = CallTokenStore()
    app = create_captain_app(orchestrator=orchestrator, tokens=tokens)
    loop = asyncio.get_running_loop()
    clock_time = 1_000.0
    monkeypatch.setattr(loop, "time", lambda: clock_time)
    timers = []
    call_at = loop.call_at

    def schedule(when, callback, *args, context=None):
        if isinstance(getattr(callback, "__self__", None), asyncio.Timeout):
            assert when == clock_time + seconds
            timer = asyncio.TimerHandle(when, callback, args, loop, context)
            timers.append((timer, callback))
            return timer
        return call_at(when, callback, *args, context=context)

    monkeypatch.setattr(loop, "call_at", schedule)
    outbound = []
    pending_language = switch_to

    async def send(message):
        outbound.append(message)

    async def receive():
        nonlocal clock_time, pending_language
        if not outbound:
            return {"type": "websocket.connect"}
        assert len(timers) == 1
        if pending_language is not None:
            directive = {"type": "switch_language", "language": pending_language}
            pending_language = None
            return {"type": "websocket.receive", "text": json.dumps(directive)}
        if goodbye is None:
            return {"type": "websocket.disconnect", "code": 1000}
        timer, fire = timers[0]
        clock_time = timer.when()
        fire()
        await loop.create_future()

    await app(
        {
            "type": "websocket",
            "path": "/ws",
            "headers": [],
            "query_string": f"token={tokens.issue()}".encode(),
        },
        receive,
        send,
    )

    assert outbound[0]["type"] == "websocket.accept"
    if goodbye is None:
        assert len(outbound) == 1
        assert timers[0][0].cancelled()
        return

    expected = []
    if switch_to is not None:
        expected.append(
            {"type": "language", "ttsLanguage": switch_to, "transcriptionLanguage": switch_to}
        )
    expected.extend([{"type": "text", "token": goodbye, "last": True}, {"type": "end"}])
    frames = outbound[1:-1]
    assert all(frame["type"] == "websocket.send" for frame in frames)
    assert [json.loads(frame["text"]) for frame in frames] == expected
    assert outbound[-1]["type"] == "websocket.close"
    assert outbound[-1]["code"] == 1000
