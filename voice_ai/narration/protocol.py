"""WebSocket and SSE encodings for the narration event bus.

A WebSocket frame is one JSON object. An SSE frame is::

    event: chapter_started
    data: {"type":"chapter_started","chapter_id":"leg-0","sentence_index":0,"lang":"en"}

Sinks are in-process callables. This module does not bind a port, open a
socket, or speak HTTP. A browser adapter can pass the encoded strings to its
own transport.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

from voice_ai.narration.bus import EventBus
from voice_ai.narration.events import NarrationEvent, encode_sse, encode_websocket

Send = Callable[[str], Awaitable[None] | None]


async def _maybe_await(result: Awaitable[None] | None) -> None:
    if result is None:
        return
    await result


class MapSyncProtocol:
    """Fan one bus out to WebSocket and SSE sinks as JSON text."""

    def __init__(self, bus: EventBus) -> None:
        if not isinstance(bus, EventBus):
            raise TypeError("bus must be an EventBus")
        self._bus = bus
        self._websockets: list[Send] = []
        self._sse: list[Send] = []
        self._ready = asyncio.Event()
        self._queue: asyncio.Queue[NarrationEvent | None] | None = None
        self._stopped = False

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
        websocket_frame = encode_websocket(event)
        sse_frame = encode_sse(event)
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
