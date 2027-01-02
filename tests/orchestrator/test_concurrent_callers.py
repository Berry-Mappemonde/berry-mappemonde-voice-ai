"""Concurrent Conversation Relay caller isolation.

Verifies that two simultaneous Conversation Relay calls cannot access each
other's conversation state, narration events, or persisted caller memory.

This test exercises the live path through ``create_captain_app()`` and two
real WebSocket connections.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from tests.orchestrator.conftest import AUTH_TOKEN, FRESH, PUBLIC_BASE_URL
from voice_ai.app.llm import FakeLLMProvider
from voice_ai.orchestrator import create_captain_app
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.orchestrator.relay import CaptainRelaySession
from voice_ai.resilience import JsonMemoryStore, hash_caller_id

CALLER_A = "+15551110001"
CALLER_B = "+15551110002"
TEST_SALT = "concurrent-test-salt-12345678"

_URN_A = f"CA-{CALLER_A[-4:]}"
_URN_B = f"CA-{CALLER_B[-4:]}"


def _ws_url(client: TestClient, call_sid: str, from_number: str) -> str:
    form = {
        "CallSid": call_sid,
        "From": from_number,
        "To": "+15550002222",
    }
    signature = compute_relay_signature(form)
    response = client.post(
        "/twiml",
        data=form,
        headers={"X-Twilio-Signature": signature},
    )
    assert response.status_code == 200, response.text
    root_url = response.text.split('url="', 1)[1].split('"', 1)[0]
    return root_url.removeprefix("wss://voice.example.com")


def compute_relay_signature(form: dict[str, str]) -> str:
    from voice_ai.app.signatures import compute_signature

    return compute_signature(AUTH_TOKEN, "https://voice.example.com/twiml", form)


def _read_until_last(websocket, *, tool_reply: bool = False) -> list[dict]:
    messages: list[dict] = []
    for _ in range(16):
        message = websocket.receive_json()
        messages.append(message)
        if message.get("last") is True:
            # The relay also sends a last frame for each queued narration line.
            # Stop on either tool so a swapped reply fails immediately.
            text = _spoken(messages).casefold()
            if not tool_reply or "wind" in text or "ajaccio" in text:
                return messages
    raise AssertionError(f"Missing complete reply in {_spoken(messages)!r}")


class _BeforeDeparture(datetime):
    """A clock that stays before the planned departure."""

    @classmethod
    def now(cls, tz=None):
        return datetime(2027, 5, 1, tzinfo=UTC)


def _spoken(messages: list[dict]) -> str:
    return "".join(
        item.get("token", "") for item in messages if item.get("type") == "text"
    )


def _assert_separate_replies(position: str, stops: str) -> None:
    # Both replies can mention the boat. Only the position snapshot gives
    # the wind, and only the planned stops include Ajaccio.
    assert "wind" in position.casefold(), position
    assert "ajaccio" not in position.casefold(), position
    assert "ajaccio" in stops.casefold(), stops
    assert "wind" not in stops.casefold(), stops


def test_concurrent_callers_isolation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two concurrent calls stay fully isolated on the live voice path."""

    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    monkeypatch.setenv("VOICE_AI_CALLER_SALT", TEST_SALT)
    monkeypatch.setenv("VOICE_AI_MEMORY_DIR", str(tmp_path / "memory"))
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "20")
    monkeypatch.setenv("SNAPSHOT_DIR", str(FRESH))
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", "placeholderENVoice01")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_FR", "placeholderFRVoice01")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ELEVENLABS_VOICE_ID", raising=False)
    # Keep Ajaccio first and exercise the financing sentence on every run.
    monkeypatch.setattr("voice_ai.tools.route.datetime", _BeforeDeparture)

    memory_path = tmp_path / "callers.json"
    store = JsonMemoryStore(memory_path, ttl_seconds=3600)
    orchestrator = CaptainOrchestrator(
        llm=FakeLLMProvider(tokens=["Captain speaking.", "We are near Marigot."]),
        caller_salt=TEST_SALT,
        memory=store,
        snapshot_dir=FRESH,
        load_narration=True,
        filler_elapsed_s=0.0,
    )

    try:
        application = create_captain_app(orchestrator=orchestrator)
        with TestClient(application) as client:
            url_a = _ws_url(client, _URN_A, CALLER_A)
            url_b = _ws_url(client, _URN_B, CALLER_B)

            with (
                client.websocket_connect(url_a) as socket_a,
                client.websocket_connect(url_b) as socket_b,
            ):
                # --- Step 1: open both connections simultaneously ---
                socket_a.send_json(
                    {"type": "setup", "callSid": _URN_A, "from": CALLER_A}
                )
                socket_b.send_json(
                    {"type": "setup", "callSid": _URN_B, "from": CALLER_B}
                )

                # Let both narrations start; read the first frame from each.
                # Blocking receive_json provides deterministic synchronization.
                initial_a = _read_until_last(socket_a)
                initial_b = _read_until_last(socket_b)
                assert _spoken(initial_a)
                assert _spoken(initial_b)

                # --- Step 2: interleave prompts between both connections ---
                socket_a.send_json(
                    {
                        "type": "prompt",
                        "voicePrompt": "Blue Petrel calling. Where is the boat?",
                        "lang": "en-US",
                        "last": True,
                    }
                )
                socket_b.send_json(
                    {
                        "type": "prompt",
                        "voicePrompt": "Ici Corail Rouge. Quelle est la prochaine escale?",
                        "lang": "en-US",
                        "last": True,
                    }
                )

                response_a = _read_until_last(socket_a, tool_reply=True)
                response_b = _read_until_last(socket_b, tool_reply=True)
                _assert_separate_replies(_spoken(response_a), _spoken(response_b))

                # --- Step 3: each caller sees only their own history ---
                calls = client.app.state.calls
                assert len(calls) == 2
                call_a, call_b = calls
                assert call_a is not call_b
                assert call_a is not orchestrator
                assert call_b is not orchestrator

                a_user = [t["content"] for t in call_a.history if t["role"] == "user"]
                b_user = [t["content"] for t in call_b.history if t["role"] == "user"]

                assert "Blue Petrel calling. Where is the boat?" in a_user, a_user
                assert "Ici Corail Rouge. Quelle est la prochaine escale?" in b_user, b_user
                assert not any("escale" in turn for turn in a_user), a_user
                assert not any("boat" in turn for turn in b_user), b_user
                assert all("corail rouge" not in t["content"].casefold() for t in call_a.history)
                assert all("blue petrel" not in t["content"].casefold() for t in call_b.history)

                # --- Step 4: each caller's event bus and recent_events contain only their own ---
                assert call_a.bus is not call_b.bus, "callers share the same event bus"
                a_events = list(call_a.recent_events)
                b_events = list(call_b.recent_events)
                assert a_events, "caller A narration published no events"
                assert b_events, "caller B narration published no events"
                # A forked call never publishes on the parent captain's bus.
                assert not orchestrator.recent_events, "call events leaked to the parent bus"
                # No event object should be shared between callers (separate buses)
                shared_by_identity = {id(e) for e in a_events} & {id(e) for e in b_events}
                assert not shared_by_identity, (
                    f"{len(shared_by_identity)} event objects shared between callers"
                )

                # --- Step 5: persisted memory uses two distinct caller hashes ---
                digest_a = hash_caller_id(CALLER_A, salt=TEST_SALT)
                digest_b = hash_caller_id(CALLER_B, salt=TEST_SALT)
                assert digest_a != digest_b
                assert len(digest_a) == 64
                assert len(digest_b) == 64

                record_a = store.load(digest_a)
                record_b = store.load(digest_b)
                assert record_a is not None, "caller A memory record missing"
                assert record_b is not None, "caller B memory record missing"

                # --- Step 6: neither record contains the other caller's persisted reply ---
                # persist_caller stores the assistant turn. Caller A's grounded
                # reply contains "near Fort-de-France"; caller B's contains
                # "Ajaccio". The departure condition also says "boat", so that
                # word cannot catch a swapped record. Raw numbers are already
                # covered below.
                _assert_separate_replies(record_a.summary, record_b.summary)
                assert "corail rouge" not in record_a.summary.casefold()
                assert "blue petrel" not in record_b.summary.casefold()
                assert "near fort-de-france" in record_a.summary.lower(), record_a.summary
                assert "ajaccio" in record_b.summary.lower(), record_b.summary
                assert "ajaccio" not in record_a.summary.lower(), record_a.summary
                assert "near fort-de-france" not in record_b.summary.lower(), record_b.summary

                # Raw caller ids must never appear on disk.
                on_disk = memory_path.read_text(encoding="utf-8")
                assert CALLER_A not in on_disk
                assert CALLER_B not in on_disk

            # --- Step 7: sockets closed; orchestrators must be removed from state ---
            assert hasattr(client.app.state, "_calls_by_session"), (
                "app.state._calls_by_session does not exist"
            )
            assert _URN_A not in client.app.state._calls_by_session, (
                "caller A orchestrator still in _calls_by_session"
            )
            assert _URN_B not in client.app.state._calls_by_session, (
                "caller B orchestrator still in _calls_by_session"
            )
            assert call_a not in client.app.state.calls, (
                "caller A orchestrator still in app.state.calls"
            )
            assert call_b not in client.app.state.calls, (
                "caller B orchestrator still in app.state.calls"
            )

    finally:
        orchestrator.close()


def test_ended_call_is_unregistered_when_close_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failing ``session.aclose()`` must not leave the call in app state."""

    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    monkeypatch.setenv("VOICE_AI_CALLER_SALT", TEST_SALT)
    monkeypatch.setenv("VOICE_AI_MEMORY_DIR", str(tmp_path / "memory"))
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "20")
    monkeypatch.setenv("SNAPSHOT_DIR", str(FRESH))
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", "placeholderENVoice01")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_FR", "placeholderFRVoice01")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ELEVENLABS_VOICE_ID", raising=False)

    async def failing_aclose(self: CaptainRelaySession) -> None:
        await self.orchestrator.aclose()
        raise RuntimeError("checkpoint store unavailable")

    monkeypatch.setattr(CaptainRelaySession, "aclose", failing_aclose)

    orchestrator = CaptainOrchestrator(
        llm=FakeLLMProvider(tokens=["Captain speaking."]),
        caller_salt=TEST_SALT,
        memory=JsonMemoryStore(tmp_path / "callers.json", ttl_seconds=3600),
        snapshot_dir=FRESH,
        load_narration=True,
        filler_elapsed_s=0.0,
    )
    try:
        application = create_captain_app(orchestrator=orchestrator)
        with TestClient(application) as client:
            url = _ws_url(client, _URN_A, CALLER_A)
            with (
                pytest.raises(RuntimeError, match="checkpoint store unavailable"),
                client.websocket_connect(url) as socket,
            ):
                socket.send_json({"type": "setup", "callSid": _URN_A, "from": CALLER_A})
                _read_until_last(socket)
                assert _URN_A in client.app.state._calls_by_session
                assert len(client.app.state.calls) == 1

            assert client.app.state.calls == []
            assert client.app.state._calls_by_session == {}
    finally:
        orchestrator.close()

