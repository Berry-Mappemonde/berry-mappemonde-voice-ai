"""A call that ends closes its own /events stream, and only its own."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from tests.orchestrator.conftest import AUTH_TOKEN, PUBLIC_BASE_URL
from voice_ai.narration.bus import EventBus
from voice_ai.narration.events import NarrationEvent
from voice_ai.orchestrator import CaptainOrchestrator, create_captain_app
from voice_ai.orchestrator.relay import CaptainRelaySession

EVENT = NarrationEvent(
    type="chapter_started", chapter_id="leg-1", sentence_index=0, lang="en", char_idx=0
)


def test_ending_a_call_wakes_its_subscribers_with_end_of_stream(orchestrator):
    call = orchestrator.fork_call()
    queue = call.bus.subscribe()
    call.close()
    assert call.bus.closed
    assert queue.get_nowait() is None
    # The parent captain and its bus carry on.
    assert not orchestrator.bus.closed
    orchestrator.bus.subscribe()


def test_a_bus_handed_in_from_outside_stays_open(fake_llm):
    shared = EventBus()
    captain = CaptainOrchestrator(llm=fake_llm, bus=shared)
    captain.close()
    assert not shared.closed


def test_owns_bus_can_be_set_explicitly(fake_llm):
    shared = EventBus()
    captain = CaptainOrchestrator(llm=fake_llm, bus=shared, owns_bus=True)
    captain.close()
    assert shared.closed


@pytest.mark.asyncio
async def test_relay_session_close_ends_the_call_stream(orchestrator):
    call = orchestrator.fork_call()
    queue = call.bus.subscribe()
    session = CaptainRelaySession(call)
    await session.aclose()
    assert queue.get_nowait() is None


@pytest.fixture
def client(monkeypatch, orchestrator):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    application = create_captain_app(orchestrator=orchestrator)
    with TestClient(application) as test_client:
        yield test_client


def _ended_call(client, orchestrator) -> CaptainOrchestrator:
    call = orchestrator.fork_call()
    call.bus.publish(EVENT)
    call.close()
    client.app.state._calls_by_session["CA-ended"] = call
    return call


def test_sse_for_a_call_that_just_ended_sends_its_events_then_ends(client, orchestrator):
    call = _ended_call(client, orchestrator)
    response = client.get("/events", params={"session_id": "CA-ended"})
    assert response.status_code == 200
    assert response.text.count("data:") == len(call.recent_events)


def test_websocket_for_a_call_that_just_ended_sends_its_events_then_closes(client, orchestrator):
    call = _ended_call(client, orchestrator)
    with client.websocket_connect("/events?session_id=CA-ended") as socket:
        received = [socket.receive_text() for _ in call.recent_events]
        assert len(received) == len(call.recent_events)
        message = socket.receive()
        assert message["type"] == "websocket.close"
        assert message["code"] == 1000


def test_a_live_websocket_viewer_is_closed_when_the_call_ends(client, orchestrator):
    call = orchestrator.fork_call()
    client.app.state._calls_by_session["CA-live"] = call
    with client.websocket_connect("/events?session_id=CA-live") as socket:
        client.portal.call(call.bus.publish, EVENT)
        assert "chapter_started" in socket.receive_text()
        client.portal.call(call.close)
        message = socket.receive()
        assert message["type"] == "websocket.close"
        assert message["code"] == 1000


def test_a_viewer_leaving_does_not_end_the_call_stream(client, orchestrator):
    call = orchestrator.fork_call()
    client.app.state._calls_by_session["CA-stay"] = call
    with client.websocket_connect("/events?session_id=CA-stay"):
        pass
    assert not call.bus.closed
    call.close()


def test_the_app_captain_keeps_its_bus_after_shutdown(monkeypatch, orchestrator):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    with TestClient(create_captain_app(orchestrator=orchestrator)):
        pass
    assert not orchestrator.bus.closed


def test_a_websocket_for_an_unknown_call_is_closed(client):
    with client.websocket_connect("/events?session_id=CA-unknown") as socket:
        message = socket.receive()
        assert message["type"] == "websocket.close"
        assert message["code"] == 1008
