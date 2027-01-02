"""In-process fan-out, including WebSocket and SSE JSON frames."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from voice_ai.narration import (
    EVENT_TYPES,
    CallEvent,
    EventBus,
    LiveNarration,
    MapSyncProtocol,
    NarrationEvent,
    decode_sse,
    decode_websocket,
    encode_sse,
    encode_websocket,
    iter_sse,
    iter_websocket,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class MemorySink:
    """In-process stand-in for a WebSocket or SSE send."""

    def __init__(self) -> None:
        self.frames: list[str] = []

    async def send(self, frame: str) -> None:
        self.frames.append(frame)


def _sample(event_type: str, *, lang: str = "en") -> NarrationEvent:
    waypoint = {"fromName": "Fort-de-France", "toName": "Pointe-à-Pitre"}
    coordinates = {"latitude": 14.6, "longitude": -61.05}
    if event_type == "chapter_resumed":
        waypoint_value = None
        coordinates_value = None
    else:
        waypoint_value = waypoint
        coordinates_value = coordinates
    return NarrationEvent(
        type=event_type,
        chapter_id="leg-2",
        sentence_index=1,
        lang=lang,
        waypoint=waypoint_value,
        coordinates=coordinates_value,
    )


@pytest.mark.parametrize("event_type", EVENT_TYPES)
def test_websocket_and_sse_round_trip(event_type: str):
    event = _sample(event_type, lang="fr" if event_type == "narration_interrupted" else "en")
    websocket_frame = encode_websocket(event)
    sse_frame = encode_sse(event)
    assert decode_websocket(websocket_frame) == event
    assert decode_sse(sse_frame) == event
    assert sse_frame.startswith(f"event: {event.type}\ndata: ")
    assert sse_frame.endswith("\n\n")
    assert "Pointe-à-Pitre" in websocket_frame or event.waypoint is None
    if event.waypoint is not None:
        assert "\\u00e0" not in websocket_frame
        assert "Pointe-à-Pitre" in sse_frame


@pytest.mark.parametrize("language", ["en", "fr"])
def test_a_call_event_uses_the_same_frames_without_a_place_in_the_film(language: str):
    event = CallEvent("membership_offered", language)
    assert event.to_dict() == {"type": "membership_offered", "lang": language}
    assert decode_websocket(encode_websocket(event)) == event
    assert decode_sse(encode_sse(event)) == event


@pytest.mark.parametrize("fields", [("chapter_started", "en"), ("membership_offered", "de")])
def test_a_call_event_rejects_film_types_and_other_languages(fields: tuple[str, str]):
    with pytest.raises(ValueError, match="unknown call event type|unsupported language"):
        CallEvent(*fields)


def test_the_bus_delivers_only_known_event_kinds():
    bus = EventBus()
    queue = bus.subscribe()
    event = CallEvent("membership_offered", "fr")
    bus.publish(event)
    assert queue.get_nowait() == event
    with pytest.raises(TypeError, match="NarrationEvent or a CallEvent"):
        bus.publish({"type": "membership_offered", "lang": "fr"})


def test_sse_rejects_a_mismatched_event_name():
    event = _sample("chapter_paused")
    frame = encode_sse(event).replace("event: chapter_paused", "event: chapter_started", 1)
    with pytest.raises(ValueError, match="does not match"):
        decode_sse(frame)


def test_closed_bus_rejects_new_events():
    bus = EventBus()
    queue = bus.subscribe()
    bus.close()
    assert queue.get_nowait() is None
    with pytest.raises(RuntimeError, match="closed"):
        bus.publish(_sample("chapter_started"))
    with pytest.raises(RuntimeError, match="closed"):
        bus.subscribe()


@pytest.mark.asyncio
async def test_iterators_deliver_the_same_frames_to_each_subscriber():
    bus = EventBus()
    first = _sample("narration_interrupted", lang="fr")
    second = _sample("chapter_resumed")
    websocket_frames: list[str] = []
    sse_frames: list[str] = []

    async def collect_websocket() -> None:
        async for frame in iter_websocket(bus):
            websocket_frames.append(frame)

    async def collect_sse() -> None:
        async for frame in iter_sse(bus):
            sse_frames.append(frame)

    websocket_task = asyncio.create_task(collect_websocket())
    sse_task = asyncio.create_task(collect_sse())
    await asyncio.sleep(0)
    bus.publish(first)
    bus.publish(second)
    bus.close()
    await websocket_task
    await sse_task

    assert [decode_websocket(frame).type for frame in websocket_frames] == [
        "narration_interrupted",
        "chapter_resumed",
    ]
    assert [decode_sse(frame).type for frame in sse_frames] == [
        "narration_interrupted",
        "chapter_resumed",
    ]
    assert decode_websocket(websocket_frames[0]) == first
    assert "waypoint" not in decode_sse(sse_frames[1]).to_dict()
    assert "Pointe-à-Pitre" in websocket_frames[0]


@pytest.mark.asyncio
async def test_playback_reaches_every_map_subscriber():
    bus = EventBus()
    narration = LiveNarration.load(FIXTURES, language="en", bus=bus)
    left = bus.subscribe()
    right = bus.subscribe()
    heard: list[NarrationEvent] = []
    bus.add_listener(heard.append)

    websocket_a = MemorySink()
    websocket_b = MemorySink()
    sse_sink = MemorySink()
    protocol = MapSyncProtocol(bus)
    protocol.add_websocket(websocket_a.send)
    protocol.add_websocket(websocket_b.send)
    protocol.add_sse(sse_sink.send)
    serving = asyncio.create_task(protocol.serve())
    await protocol.wait_until_serving()

    extra_socket = MemorySink()
    extra = MapSyncProtocol(bus)
    extra.add_websocket(extra_socket.send)
    extra_serving = asyncio.create_task(extra.serve())
    await extra.wait_until_serving()

    spoken = await narration.play()
    assert len(spoken) == 6
    protocol.stop()
    extra.stop()
    await serving
    await extra_serving

    from_left: list[NarrationEvent] = []
    while not left.empty():
        item = left.get_nowait()
        assert item is not None
        from_left.append(item)
    from_right: list[NarrationEvent] = []
    while not right.empty():
        item = right.get_nowait()
        assert item is not None
        from_right.append(item)

    assert from_left == from_right == heard
    assert [event.type for event in heard] == [
        "chapter_started",
        "chapter_completed",
        "chapter_started",
        "chapter_completed",
        "chapter_started",
        "chapter_completed",
    ]
    assert websocket_a.frames == websocket_b.frames == extra_socket.frames
    assert len(sse_sink.frames) == len(heard) == len(websocket_a.frames)
    frames = zip(heard, websocket_a.frames, sse_sink.frames, strict=True)
    for event, websocket_frame, sse_frame in frames:
        assert json.loads(websocket_frame)["type"] == event.type
        assert decode_websocket(websocket_frame) == event
        assert decode_sse(sse_frame) == event
        assert sse_frame.startswith(f"event: {event.type}\n")
        payload = event.to_dict()
        assert payload["chapter_id"] == event.chapter_id
        assert payload["sentence_index"] == event.sentence_index
        assert payload["lang"] == "en"
