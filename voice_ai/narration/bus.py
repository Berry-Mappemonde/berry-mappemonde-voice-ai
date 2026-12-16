"""In-process async bus for narration events.

Subscribers are asyncio queues or synchronous listeners in this process.
Publishing never leaves the process and never opens a socket.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from voice_ai.narration.events import NarrationEvent

Listener = Callable[[NarrationEvent], None]


class EventBus:
    """Fan out each event to every subscriber registered at publish time.

    A queue receives events in publish order. ``close`` wakes each queue with
    ``None`` so an async iterator can stop. ``None`` is not an event.
    """

    def __init__(self) -> None:
        self._queues: list[asyncio.Queue[NarrationEvent | None]] = []
        self._listeners: list[Listener] = []
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def subscribe(self) -> asyncio.Queue[NarrationEvent | None]:
        """Return a new queue that receives later events."""
        if self._closed:
            raise RuntimeError("event bus is closed")
        queue: asyncio.Queue[NarrationEvent | None] = asyncio.Queue()
        self._queues.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[NarrationEvent | None]) -> None:
        """Drop a queue. Unknown queues are ignored."""
        try:
            self._queues.remove(queue)
        except ValueError:
            return

    def add_listener(self, listener: Listener) -> None:
        """Register a synchronous listener. It runs on the publishing task."""
        if self._closed:
            raise RuntimeError("event bus is closed")
        if not callable(listener):
            raise TypeError("listener must be callable")
        self._listeners.append(listener)

    def remove_listener(self, listener: Listener) -> None:
        """Drop a listener. Unknown listeners are ignored."""
        try:
            self._listeners.remove(listener)
        except ValueError:
            return

    def publish(self, event: NarrationEvent) -> None:
        """Deliver ``event`` to every current queue and listener."""
        if self._closed:
            raise RuntimeError("event bus is closed")
        if not isinstance(event, NarrationEvent):
            raise TypeError("event must be a NarrationEvent")
        queues = tuple(self._queues)
        listeners = tuple(self._listeners)
        for queue in queues:
            queue.put_nowait(event)
        for listener in listeners:
            listener(event)

    def close(self) -> None:
        """Wake every queue once. Further publish and subscribe calls fail."""
        if self._closed:
            return
        self._closed = True
        for queue in tuple(self._queues):
            queue.put_nowait(None)


class TeeEventBus:
    """Event bus that publishes to multiple downstream buses.

    Used to tee narration events to both a session bus and a global bus.
    """

    def __init__(self, *buses: EventBus) -> None:
        if not buses:
            raise ValueError("at least one bus is required")
        self._buses = buses

    @property
    def closed(self) -> bool:
        return all(bus.closed for bus in self._buses)

    def subscribe(self) -> asyncio.Queue[NarrationEvent | None]:
        # Subscribe to the first bus (typically the session bus)
        return self._buses[0].subscribe()

    def unsubscribe(self, queue: asyncio.Queue[NarrationEvent | None]) -> None:
        for bus in self._buses:
            try:
                bus.unsubscribe(queue)
            except ValueError:
                pass

    def add_listener(self, listener: Listener) -> None:
        for bus in self._buses:
            bus.add_listener(listener)

    def remove_listener(self, listener: Listener) -> None:
        for bus in self._buses:
            try:
                bus.remove_listener(listener)
            except ValueError:
                pass

    def publish(self, event: NarrationEvent) -> None:
        for bus in self._buses:
            bus.publish(event)

    def close(self) -> None:
        for bus in self._buses:
            bus.close()
