from __future__ import annotations

import asyncio
import errno
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlsplit
from xml.etree import ElementTree

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.cost_guard.conftest import StateDisk, eventually, watches
from tests.orchestrator.conftest import AUTH_TOKEN, CALLER_ID, PUBLIC_BASE_URL
from voice_ai.app.llm import FakeLLMProvider
from voice_ai.app.relay import CallTokenStore
from voice_ai.app.signatures import compute_signature
from voice_ai.cost_guard.usage import apply_usage_trigger
from voice_ai.narration.controller import LiveNarration
from voice_ai.orchestrator import CaptainOrchestrator, create_captain_app
from voice_ai.orchestrator.app import _max_call_seconds

_INBOUND = {"CallSid": "CA999", "From": CALLER_ID}
_USAGE_TRIGGER = "/twilio/usage-trigger"
_USAGE = {"TriggerBy": "price", "UsageCategory": "totalprice", "CurrentValue": "10.00"}
_GOODBYE_EN = "We've reached the call time limit. Goodbye."
_GOODBYE_FR = "Nous avons atteint la durée maximale de l'appel. Au revoir."
_DEFAULT_WARNING = "MAX_CALL_SECONDS must be a positive integer, using 900"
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
    monkeypatch.delenv("DAILY_CALL_MINUTES_CAP", raising=False)
    monkeypatch.delenv("MAX_CONCURRENT_CALLS", raising=False)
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
    assert [verb.tag for verb in ElementTree.fromstring(reply.text)] == ["Say", "Say", "Hangup"]
    warnings = [
        message
        for name, level, message in caplog.record_tuples
        if name == "voice_ai.orchestrator.app" and level == logging.WARNING
    ]
    assert warnings[0].startswith("cost guard configuration is unusable")
    assert "inbound call refused: cost guard is unconfigured" in warnings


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
        # No forked call was added
        assert len(app.state.calls) == 0


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("VOICE_AI_COST_CAP_USD", "0"),
        ("DAILY_CALL_MINUTES_CAP", ""),
        ("DAILY_CALL_MINUTES_CAP", "nan"),
        ("MAX_CONCURRENT_CALLS", "0"),
        ("MAX_CONCURRENT_CALLS", "1.5"),
    ],
)
def test_invalid_limits_block_both_admission_paths(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    tokens = CallTokenStore()
    app = create_captain_app(orchestrator=orchestrator, tokens=tokens)
    with TestClient(app) as client:
        response = client.post("/twiml", data=_INBOUND, headers=_signed("/twiml", _INBOUND))
        assert ElementTree.fromstring(response.text).find("Hangup") is not None
        with (
            pytest.raises(WebSocketDisconnect) as closed,
            client.websocket_connect(f"/ws?token={tokens.issue()}"),
        ):
            pytest.fail("relay with invalid limits was accepted")
        assert closed.value.code == 1008


def test_concurrency_cap_is_rechecked_on_the_socket_and_releases_on_disconnect(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MAX_CONCURRENT_CALLS", "1")
    tokens = CallTokenStore()
    app = create_captain_app(orchestrator=orchestrator, tokens=tokens)
    with TestClient(app) as client:
        preissued = tokens.issue()
        with client.websocket_connect(f"/ws?token={tokens.issue()}"):
            response = client.post("/twiml", data=_INBOUND, headers=_signed("/twiml", _INBOUND))
            assert ElementTree.fromstring(response.text).find("Hangup") is not None
            with (
                pytest.raises(WebSocketDisconnect) as closed,
                client.websocket_connect(f"/ws?token={preissued}"),
            ):
                pytest.fail("relay admitted more than one call")
            assert closed.value.code == 1008
        with client.websocket_connect(f"/ws?token={tokens.issue()}"):
            # 1 forked call (first call cleaned up, no main captain in list)
            assert len(app.state.calls) == 1


def test_web_session_minutes_accumulate_and_end_the_active_call(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DAILY_CALL_MINUTES_CAP", "1")
    tick = 1_000.0
    monkeypatch.setattr("voice_ai.cost_guard.usage.monotonic", lambda: tick)
    tokens = CallTokenStore()
    app = create_captain_app(snapshot_dir=tmp_path, llm=FakeLLMProvider(), tokens=tokens)
    with TestClient(app) as client:
        with client.websocket_connect(f"/ws?token={tokens.issue()}") as socket:
            socket.send_json({"type": "setup", "callSid": "CA-first", "from": "client:web_first"})
            tick += 40
        with client.websocket_connect(f"/ws?token={tokens.issue()}") as socket:
            socket.send_json({"type": "setup", "callSid": "CA-second", "from": "client:web_second"})
            tick += 21
            assert socket.receive_json() == {"type": "end"}
            assert socket.receive()["type"] == "websocket.close"
        response = client.post("/twiml", data=_INBOUND, headers=_signed("/twiml", _INBOUND))
        assert ElementTree.fromstring(response.text).find("Hangup") is not None
        with (
            pytest.raises(WebSocketDisconnect) as closed,
            client.websocket_connect(f"/ws?token={tokens.issue()}"),
        ):
            pytest.fail("relay admitted a call after the minute cap")
        assert closed.value.code == 1008


@pytest.mark.parametrize("stop_with", ["kill-switch", "usd-cap"])
def test_cost_guard_terminates_an_idle_active_socket(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch, stop_with: str
) -> None:
    assert _max_call_seconds() == 900
    tokens = CallTokenStore()
    app = create_captain_app(orchestrator=orchestrator, tokens=tokens)
    with TestClient(app) as client, client.websocket_connect(f"/ws?token={tokens.issue()}") as socket:
        if stop_with == "kill-switch":
            monkeypatch.setenv("KILL_SWITCH", "true")
        else:
            response = client.post(
                _USAGE_TRIGGER, data=_USAGE, headers=_signed(_USAGE_TRIGGER, _USAGE)
            )
            assert response.status_code == 200
        assert socket.receive_json() == {"type": "end"}
        assert socket.receive()["type"] == "websocket.close"


@pytest.fixture
def state_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    path = tmp_path / "state.json"
    monkeypatch.setenv("VOICE_AI_COST_GUARD_STATE_PATH", str(path))
    # A call that a regression leaves open ends here instead of hanging the test.
    monkeypatch.setenv("MAX_CALL_SECONDS", "30")
    return path


def _ask_where_the_boat_is(call) -> None:
    call.send_json(
        {"type": "prompt", "voicePrompt": "Where is the boat?", "lang": "en-US", "last": True}
    )
    spoken = ""
    while "near Fort-de-France" not in spoken:
        spoken += call.receive_json().get("token", "")


def _wait_for_the_end(call) -> None:
    while call.receive_json() != {"type": "end"}:
        pass
    assert call.receive()["type"] == "websocket.close"


def _is_admitted(client: TestClient) -> bool:
    reply = client.post("/twiml", data=_INBOUND, headers=_signed("/twiml", _INBOUND))
    return ElementTree.fromstring(reply.text).find("./Connect/ConversationRelay") is not None


def test_a_stalled_state_disk_holds_no_call(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch, state_path: Path
) -> None:
    disk = StateDisk(monkeypatch)
    tokens = CallTokenStore()
    app = create_captain_app(orchestrator=orchestrator, tokens=tokens)
    with TestClient(app) as client, client.websocket_connect(f"/ws?token={tokens.issue()}") as call:
        call.send_json({"type": "setup", "callSid": "CA-first", "from": CALLER_ID})
        disk.stall()
        _ask_where_the_boat_is(call)
        assert disk.stalled, "the call waited for the disk"

        assert _is_admitted(client)
        with client.websocket_connect(f"/ws?token={tokens.issue()}") as other:
            other.send_json({"type": "setup", "callSid": "CA-second", "from": CALLER_ID})
            _ask_where_the_boat_is(other)
        assert disk.stalled, "a new call waited for the disk"
        disk.answer()
    assert eventually(lambda: watches() == 0)


def test_a_disk_silent_for_too_long_blocks_calls_until_it_answers(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    state_path: Path,
) -> None:
    tick = 1_000.0
    monkeypatch.setattr("voice_ai.cost_guard.store.monotonic", lambda: tick)
    disk = StateDisk(monkeypatch)
    tokens = CallTokenStore()
    app = create_captain_app(orchestrator=orchestrator, tokens=tokens)
    with TestClient(app) as client, client.websocket_connect(f"/ws?token={tokens.issue()}") as call:
        call.send_json({"type": "setup", "callSid": "CA-first", "from": CALLER_ID})
        disk.stall()
        tick += 9.9
        _ask_where_the_boat_is(call)
        assert disk.stalled, "the call waited for the disk"

        tick += 0.2
        _wait_for_the_end(call)
        assert "active relay ended: cost guard state is unreadable" in caplog.text
        assert not _is_admitted(client)
        assert client.get("/health/cost-guard").status_code == 503

        disk.answer()
        assert eventually(lambda: _is_admitted(client))
        assert eventually(lambda: "the disk took 10.1 s" in caplog.text)


def test_a_trip_during_a_disk_stall_ends_the_call_once_written(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch, state_path: Path
) -> None:
    received = threading.Event()

    def apply(*args):
        received.set()
        return apply_usage_trigger(*args)

    monkeypatch.setattr("voice_ai.cost_guard.router.apply_usage_trigger", apply)
    disk = StateDisk(monkeypatch)
    tokens = CallTokenStore()
    app = create_captain_app(orchestrator=orchestrator, tokens=tokens)
    with (
        ThreadPoolExecutor() as twilio,
        TestClient(app) as client,
        client.websocket_connect(f"/ws?token={tokens.issue()}") as call,
    ):
        call.send_json({"type": "setup", "callSid": "CA-first", "from": CALLER_ID})
        disk.stall()
        trigger = twilio.submit(
            client.post, _USAGE_TRIGGER, data=_USAGE, headers=_signed(_USAGE_TRIGGER, _USAGE)
        )
        assert received.wait(timeout=5)
        _ask_where_the_boat_is(call)
        assert disk.stalled, "the call waited for the trip to be written"

        disk.answer()
        assert trigger.result(timeout=5).status_code == 200
        assert json.loads(state_path.read_text(encoding="utf-8"))["active"] is True
        assert not _is_admitted(client)
        _wait_for_the_end(call)


def test_a_trip_on_a_full_disk_ends_calls_and_is_written_once_there_is_room(
    orchestrator: CaptainOrchestrator, monkeypatch: pytest.MonkeyPatch, state_path: Path
) -> None:
    disk = StateDisk(monkeypatch)
    tokens = CallTokenStore()
    app = create_captain_app(orchestrator=orchestrator, tokens=tokens)
    with TestClient(app) as client, client.websocket_connect(f"/ws?token={tokens.issue()}") as call:
        call.send_json({"type": "setup", "callSid": "CA-first", "from": CALLER_ID})
        disk.refusal = errno.ENOSPC
        trigger = client.post(
            _USAGE_TRIGGER, data=_USAGE, headers=_signed(_USAGE_TRIGGER, _USAGE)
        )
        assert trigger.status_code == 200
        assert not _is_admitted(client)
        _wait_for_the_end(call)
        assert client.get("/health/cost-guard").json()["active"] is True
        assert not state_path.exists()

        disk.refusal = None
        assert eventually(state_path.exists)
        assert json.loads(state_path.read_text(encoding="utf-8"))["active"] is True
        assert not _is_admitted(client)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("configured_limit", "seconds", "scenario", "goodbye"),
    [
        (None, 900, "idle", _GOODBYE_EN),
        ("", 900, "idle", _GOODBYE_EN),
        ("1.5", 900, "idle", _GOODBYE_EN),
        ("0", 900, "idle", _GOODBYE_EN),
        ("-1", 900, "idle", _GOODBYE_EN),
        pytest.param("9" * 310, 900, "idle", _GOODBYE_EN, id="overflow"),
        ("17", 17, "idle", _GOODBYE_EN),
        ("17", 17, "switch-language", _GOODBYE_FR),
        ("17", 17, "disconnect", None),
        ("17", 17, "interrupt-narration", _GOODBYE_EN),
        ("17", 780, "ten-minute-story", _GOODBYE_EN),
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
            expected = 17 if scenario == "ten-minute-story" and not timers else seconds
            assert when == clock_time + expected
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
        timer, fire = timers[-1]
        clock_time = timer.when()
        fire()

    if scenario == "switch-language":
        pending.append({"type": "switch_language", "language": "fr-FR"})
    elif scenario == "ten-minute-story":
        pending.append({"type": "setup", "customParameters": {"mode": "story", "duration": "10"}})

        async def skip_playback(_narration: LiveNarration) -> None:
            pass

        monkeypatch.setattr(LiveNarration, "play", skip_playback)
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
        assert len(timers) == (2 if scenario == "ten-minute-story" and not pending else 1)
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
    assert warning_count == (1 if configured_limit is not None and seconds == 900 else 0)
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
