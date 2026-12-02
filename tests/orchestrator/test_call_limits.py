from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlsplit
from xml.etree import ElementTree

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.orchestrator.conftest import AUTH_TOKEN, CALLER_ID, PUBLIC_BASE_URL
from voice_ai.app.relay import CallTokenStore
from voice_ai.app.signatures import compute_signature
from voice_ai.narration.controller import LiveNarration
from voice_ai.orchestrator import CaptainOrchestrator, create_captain_app

_INBOUND = {"CallSid": "CA999", "From": CALLER_ID}
_USAGE_TRIGGER = "/twilio/usage-trigger"
_USAGE = {"TriggerBy": "price", "UsageCategory": "totalprice", "CurrentValue": "10.00"}
_GOODBYE_EN = "We've reached the call time limit. Goodbye."
_GOODBYE_FR = "Nous avons atteint la durée maximale de l'appel. Au revoir."
_DEFAULT_WARNING = "MAX_CALL_SECONDS must be a positive integer, using 300"
_IN_MEMORY_WARNING = "cost guard is in memory and a tripped switch will not survive a restart"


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
    ("guard_state", "manual_switch", "reason"),
    [
        ("idle", "false", None),
        ("latched", "false", "cost guard is latched"),
        ("unreadable", "false", "cost guard state is unreadable"),
        ("idle", "true", "KILL_SWITCH is enabled"),
        ("idle", "1", "KILL_SWITCH is enabled"),
        ("idle", "YeS", "KILL_SWITCH is enabled"),
    ],
)
def test_inbound_call_admission(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
    guard_state: str,
    manual_switch: str,
    reason: str | None,
) -> None:
    monkeypatch.setenv("KILL_SWITCH", manual_switch)
    if guard_state == "unreadable":
        state_path = tmp_path / "state.json"
        state_path.write_text("{", encoding="utf-8")
        monkeypatch.setenv("VOICE_AI_COST_GUARD_STATE_PATH", str(state_path))
    tokens = CallTokenStore()
    issue = Mock(wraps=tokens.issue)
    monkeypatch.setattr(tokens, "issue", issue)
    app = create_captain_app(orchestrator=orchestrator, tokens=tokens)
    with TestClient(app) as client:
        if guard_state == "latched":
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
        assert [verb.tag for verb in twiml] == ["Say", "Say", "Hangup"]
        assert [verb.attrib["language"] for verb in twiml[:2]] == ["en-US", "fr-FR"]
        issue.assert_not_called()
        assert reason in caplog.text
        assert CALLER_ID not in caplog.text


@pytest.mark.parametrize(
    ("cap", "state_path"),
    [
        (None, None),
        (None, "state.json"),
        (" ", None),
        ("-1", None),
        ("not-a-number", None),
        ("10.00", "."),
        ("10.00", "parent-file/state.json"),
        pytest.param("10.00", "x" * 1024, id="path-component-too-long"),
    ],
)
def test_unusable_cost_guard_config_keeps_routes_mounted(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
    cap: str | None,
    state_path: str | None,
) -> None:
    if cap is None:
        monkeypatch.delenv("VOICE_AI_COST_CAP_USD")
    else:
        monkeypatch.setenv("VOICE_AI_COST_CAP_USD", cap)
    if state_path is not None:
        (tmp_path / "parent-file").touch()
        monkeypatch.setenv("VOICE_AI_COST_GUARD_STATE_PATH", str(tmp_path / state_path))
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
    warnings = [
        message
        for name, level, message in caplog.record_tuples
        if name == "voice_ai.orchestrator.app" and level == logging.WARNING
    ]
    assert len(warnings) == 1
    assert warnings[0].startswith("cost guard is off")


def test_in_memory_cost_guard_warns_once(
    orchestrator: CaptainOrchestrator, caplog: pytest.LogCaptureFixture
) -> None:
    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        assert client.get("/health/cost-guard").status_code == 200
        assert client.get("/health/cost-guard").status_code == 200

    assert caplog.record_tuples.count(
        ("voice_ai.orchestrator.app", logging.WARNING, _IN_MEMORY_WARNING)
    ) == 1


@pytest.mark.parametrize("block_with", ["usage-trigger", "manual-switch"])
def test_websocket_refuses_an_issued_token_when_switch_trips(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch, block_with: str
) -> None:
    app = create_captain_app(orchestrator=orchestrator)
    with TestClient(app) as client:
        response = client.post("/twiml", data=_INBOUND, headers=_signed("/twiml", _INBOUND))
        relay = ElementTree.fromstring(response.text).find("./Connect/ConversationRelay")
        assert relay is not None
        url = urlsplit(relay.attrib["url"])

        if block_with == "usage-trigger":
            response = client.post(
                _USAGE_TRIGGER, data=_USAGE, headers=_signed(_USAGE_TRIGGER, _USAGE)
            )
            assert response.status_code == 200
        else:
            monkeypatch.setenv("KILL_SWITCH", "YeS")

        with (
            pytest.raises(WebSocketDisconnect) as closed,
            client.websocket_connect(f"{url.path}?{url.query}"),
        ):
            pytest.fail("blocked call was accepted")
        assert closed.value.code == 1008
        assert app.state.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("configured_limit", "seconds", "scenario", "goodbye"),
    [
        (None, 300, "idle", _GOODBYE_EN),
        ("", 300, "idle", _GOODBYE_EN),
        ("1.5", 300, "idle", _GOODBYE_EN),
        ("0", 300, "idle", _GOODBYE_EN),
        ("-1", 300, "idle", _GOODBYE_EN),
        pytest.param("9" * 310, 300, "idle", _GOODBYE_EN, id="overflow"),
        ("17", 17, "idle", _GOODBYE_EN),
        ("17", 17, "switch-language", _GOODBYE_FR),
        ("17", 17, "disconnect", None),
        ("17", 17, "interrupt-narration", _GOODBYE_EN),
    ],
)
async def test_relay_call_deadline(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    configured_limit: str | None,
    seconds: int,
    scenario: str,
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
    pending = []
    narration_started = asyncio.Event()
    narration_stopped = asyncio.Event()

    def expire() -> None:
        nonlocal clock_time
        timer, fire = timers[0]
        clock_time = timer.when()
        fire()

    if scenario == "switch-language":
        pending.append({"type": "switch_language", "language": "fr-FR"})
    elif scenario == "interrupt-narration":
        pending.extend([{"type": "setup"}, {"type": "interrupt"}])

        async def play_until_cancelled(_narration: LiveNarration) -> None:
            narration_started.set()
            try:
                await loop.create_future()
            except asyncio.CancelledError:
                # The handler is awaiting this task in _cancel_stream.
                expire()
                await loop.create_future()
            finally:
                narration_stopped.set()

        monkeypatch.setattr(LiveNarration, "play", play_until_cancelled)

    async def send(message):
        outbound.append(message)

    async def receive():
        if not outbound:
            return {"type": "websocket.connect"}
        assert len(timers) == 1
        if pending:
            message = pending.pop(0)
            if message["type"] == "interrupt":
                await narration_started.wait()
            return {"type": "websocket.receive", "text": json.dumps(message)}
        if scenario == "disconnect":
            return {"type": "websocket.disconnect", "code": 1000}
        assert scenario != "interrupt-narration", "received after expiry in stream cleanup"
        expire()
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

    warning_count = caplog.record_tuples.count(
        ("voice_ai.orchestrator.app", logging.WARNING, _DEFAULT_WARNING)
    )
    assert warning_count == (1 if configured_limit is not None and seconds == 300 else 0)
    assert outbound[0]["type"] == "websocket.accept"
    if goodbye is None:
        assert len(outbound) == 1
        assert timers[0][0].cancelled()
        return

    expected = []
    if scenario == "interrupt-narration":
        assert narration_stopped.is_set()
    if scenario == "switch-language":
        expected.append(
            {"type": "language", "ttsLanguage": "fr-FR", "transcriptionLanguage": "fr-FR"}
        )
    expected.extend([{"type": "text", "token": goodbye, "last": True}, {"type": "end"}])
    frames = outbound[1:-1]
    assert all(frame["type"] == "websocket.send" for frame in frames)
    assert [json.loads(frame["text"]) for frame in frames] == expected
    assert outbound[-1]["type"] == "websocket.close"
    assert outbound[-1]["code"] == 1000
