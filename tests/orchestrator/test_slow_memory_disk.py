"""A slow or full disk under caller memory does not stop a call. No network.

The first test goes through ``create_captain_app()`` and two WebSockets on one
event loop, with the store the phone service builds by itself.
"""

from __future__ import annotations

import asyncio
import errno
import json
import logging
import shutil
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from tests.orchestrator.conftest import AUTH_TOKEN, CALLER_SALT, FRESH, PUBLIC_BASE_URL
from tests.resilience.conftest import MemoryDisk
from voice_ai.app.llm import FakeLLMProvider
from voice_ai.app.signatures import compute_signature
from voice_ai.orchestrator import CaptainOrchestrator, create_captain_app
from voice_ai.orchestrator.relay import CaptainRelaySession
from voice_ai.resilience import hash_caller_id

CALLER_A = "+15551110001"
CALLER_B = "+15551110002"
_BOAT = {"type": "prompt", "voicePrompt": "Where is the boat?", "lang": "en-US", "last": True}
_POSITION = "near Fort-de-France"
_FILM = " ".join(
    f"The {rank} part of this test film goes on at a normal speaking pace."
    for rank in ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth")
)


@pytest.fixture
def snapshots(tmp_path: Path) -> Path:
    """The fixture snapshots, with a film long enough to be cut off by a question."""

    directory = tmp_path / "snapshots"
    shutil.copytree(FRESH, directory)
    path = directory / "film_chapters.en.json"
    film = json.loads(path.read_text(encoding="utf-8"))
    film["payload"]["chapters"][0]["text"] = _FILM
    path.write_text(json.dumps(film), encoding="utf-8")
    return directory


def _ws_url(client: TestClient, call_sid: str, caller: str) -> str:
    form = {"CallSid": call_sid, "From": caller, "To": "+15550002222"}
    signature = compute_signature(AUTH_TOKEN, "https://voice.example.com/twiml", form)
    response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    return (
        response.text.split('url="', 1)[1].split('"', 1)[0].removeprefix("wss://voice.example.com")
    )


def _next_utterance(websocket) -> str:
    spoken = ""
    while True:
        message = websocket.receive_json()
        spoken += message.get("token", "") if message.get("type") == "text" else ""
        if message.get("last") is True:
            return spoken


def _ask_during_the_film(websocket) -> None:
    """Cut the film off with a question. Return once it goes on after the answer."""

    film = _next_utterance(websocket)
    websocket.send_json({"type": "interrupt", "utteranceUntilInterrupt": film[:12]})
    websocket.send_json(_BOAT)
    while _POSITION not in _next_utterance(websocket):
        pass
    assert _next_utterance(websocket).startswith("Resuming from")


def _setup(call_sid: str, caller: str) -> dict:
    return {
        "type": "setup",
        "callSid": call_sid,
        "from": caller,
        "customParameters": {"mode": "story"},
    }


def test_a_stalled_disk_holds_neither_this_call_nor_another(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    snapshots: Path,
) -> None:
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    monkeypatch.setenv("VOICE_AI_CALLER_SALT", CALLER_SALT)
    monkeypatch.setenv("VOICE_AI_MEMORY_DIR", str(tmp_path))
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "20")
    monkeypatch.setenv("SNAPSHOT_DIR", str(snapshots))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("VOICE_AI_ENABLE_DEMO_UI", raising=False)
    disk = MemoryDisk(monkeypatch)
    disk.stall()

    with TestClient(create_captain_app(llm=FakeLLMProvider())) as client:
        url_a = _ws_url(client, "CA-a", CALLER_A)
        url_b = _ws_url(client, "CA-b", CALLER_B)
        with (
            client.websocket_connect(url_a) as call_a,
            client.websocket_connect(url_b) as call_b,
        ):
            call_a.send_json(_setup("CA-a", CALLER_A))
            call_b.send_json(_setup("CA-b", CALLER_B))
            _ask_during_the_film(call_a)
            assert disk.writing.wait(timeout=5)
            assert disk.stalled, "the film waited for the disk"
            _ask_during_the_film(call_b)
            assert disk.stalled, "another call waited for the disk"

            assert not (tmp_path / "callers.json").exists()
            disk.answer()

    records = json.loads((tmp_path / "callers.json").read_text(encoding="utf-8"))["records"]
    assert records.keys() == {
        hash_caller_id(CALLER_A, salt=CALLER_SALT),
        hash_caller_id(CALLER_B, salt=CALLER_SALT),
    }
    assert all(_POSITION in record["summary"] for record in records.values())


class _Socket:
    def __init__(self) -> None:
        self.spoken = ""

    async def send_json(self, payload: dict) -> None:
        self.spoken += payload.get("token", "") + "\n"

    async def says(self, words: str, *, after: int = 0) -> None:
        async with asyncio.timeout(5):
            while words not in self.spoken[after:]:
                await asyncio.sleep(0.001)


@pytest.mark.asyncio
async def test_a_full_disk_does_not_stop_the_film(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    snapshots: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    disk = MemoryDisk(monkeypatch)
    disk.failure = OSError(errno.ENOSPC, "No space left on device", str(tmp_path / "callers.json"))
    monkeypatch.setenv("VOICE_AI_MEMORY_DIR", str(tmp_path))
    captain = CaptainOrchestrator(
        llm=FakeLLMProvider(), caller_salt=CALLER_SALT, snapshot_dir=snapshots
    )
    session = CaptainRelaySession(captain)
    socket = _Socket()
    try:
        await session.on_message(socket, json.dumps(_setup("CA-a", CALLER_A)))
        await socket.says("part of this test film")
        await session.on_message(
            socket, json.dumps({"type": "interrupt", "utteranceUntilInterrupt": "The first"})
        )
        await session.on_message(socket, json.dumps(_BOAT))
        await socket.says(_POSITION)
        await socket.says("part of this test film", after=socket.spoken.index(_POSITION))
    finally:
        await session.aclose()
        captain.close()

    errors = [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR]
    assert errors == ["conversation memory not saved (OSError)"]
    assert CALLER_A not in caplog.text
    assert str(tmp_path) not in caplog.text
