"""WebSocket and SSE encodings for the narration event bus.

A WebSocket frame is one JSON object. An SSE frame is::

    event: chapter_started
    data: {"type":"chapter_started","chapter_id":"leg-0","sentence_index":0,"lang":"en"}

Sinks are in-process callables. This module does not bind a port, open a
socket, or speak HTTP. A browser adapter can pass the encoded strings to its
own transport.

``bind_chapters`` prepares the full narration or a condensed 2, 3, 5, or 10
minute window. Outbound frames then carry the ``charIdx`` and ``t`` of that
script, so the map stays on the same forward clock after the text is shortened.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from typing import Any

from voice_ai.narration.anchors import condense_chapters
from voice_ai.narration.bus import EventBus
from voice_ai.narration.events import NarrationEvent, encode_sse, encode_websocket, sync_event

Send = Callable[[str], Awaitable[None] | None]


async def _maybe_await(result: Awaitable[None] | None) -> None:
    if result is None:
        return
    await result


class MapSyncProtocol:
    """Fan one bus out to WebSocket and SSE sinks as JSON text."""

    def __init__(self, bus: EventBus, *, window: str | int | None = None) -> None:
        if not isinstance(bus, EventBus):
            raise TypeError("bus must be an EventBus")
        self._bus = bus
        self._window = window
        self._chapters: dict[str, dict[str, Any]] = {}
        self._websockets: list[Send] = []
        self._sse: list[Send] = []
        self._ready = asyncio.Event()
        self._queue: asyncio.Queue[NarrationEvent | None] | None = None
        self._stopped = False

    def bind_chapters(
        self,
        chapters: Sequence[Mapping[str, Any]],
        *,
        window: str | int | None = None,
    ) -> list[dict[str, Any]]:
        """Remember a full or condensed script and return the prepared chapters.

        ``window`` selects 2, 3, 5, or 10 minutes, or the full narration.
        Omitted, the window passed to the constructor is used. The caller's
        chapter list is left unchanged.
        """

        selected = self._window if window is None else window
        prepared = condense_chapters(chapters, selected)
        stored: dict[str, dict[str, Any]] = {}
        for chapter in prepared:
            chapter_id = chapter.get("id")
            if isinstance(chapter_id, str) and chapter_id:
                stored[chapter_id] = chapter
        self._chapters = stored
        return prepared

    def add_websocket(self, send: Send) -> None:
        """Register a sink that receives one JSON text frame per event."""
        if not callable(send):
            raise TypeError("websocket sink must be callable")
        self._websockets.append(send)

    def add_sse(self, send: Send) -> None:
        """Register a sink that receives one SSE message per event."""
        if not callable(send):
            raise TypeError("SSE sink must be callable")
        self._sse.append(send)

    async def wait_until_serving(self) -> None:
        """Wait until ``serve`` has subscribed to the bus."""
        await self._ready.wait()

    def stop(self) -> None:
        """Ask ``serve`` to return after the events already queued."""
        self._stopped = True
        if self._queue is not None:
            self._queue.put_nowait(None)

    async def serve(self) -> None:
        """Forward bus events until ``stop`` or until the bus closes."""
        queue = self._bus.subscribe()
        self._queue = queue
        self._ready.set()
        if self._stopped:
            self._bus.unsubscribe(queue)
            self._ready.clear()
            return
        try:
            while True:
                event = await queue.get()
                if event is None:
                    return
                await self._dispatch(event)
        finally:
            self._bus.unsubscribe(queue)
            self._queue = None
            self._ready.clear()

    async def _dispatch(self, event: NarrationEvent) -> None:
        synced = sync_event(event, self._chapters.get(event.chapter_id))
        websocket_frame = encode_websocket(synced)
        sse_frame = encode_sse(synced)
        for send in tuple(self._websockets):
            await _maybe_await(send(websocket_frame))
        for send in tuple(self._sse):
            await _maybe_await(send(sse_frame))


async def iter_websocket(bus: EventBus) -> AsyncIterator[str]:
    """Yield WebSocket text frames until the bus closes."""
    queue = bus.subscribe()
    try:
        while True:
            event = await queue.get()
            if event is None:
                return
            yield encode_websocket(event)
    finally:
        bus.unsubscribe(queue)


async def iter_sse(bus: EventBus) -> AsyncIterator[str]:
    """Yield SSE messages until the bus closes."""
    queue = bus.subscribe()
    try:
        while True:
            event = await queue.get()
            if event is None:
                return
            yield encode_sse(event)
    finally:
        bus.unsubscribe(queue)
