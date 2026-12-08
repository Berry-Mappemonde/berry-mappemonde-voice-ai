"""In-process async bus for narration events.

Subscribers are asyncio queues or synchronous listeners in this process.
Publishing never leaves the process and never opens a socket.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import ClassVar

from voice_ai.narration.events import NarrationEvent

Listener = Callable[[NarrationEvent], None]

# Default queue size for per-session event buses.
_DEFAULT_QUEUE_MAXSIZE = 256


class EventBus:
    """Fan out each event to every subscriber registered at publish time.

    A queue receives events in publish order. ``close`` wakes each queue with
    ``None`` so an async iterator can stop. ``None`` is not an event.

    Queues are bounded to prevent unbounded memory growth when subscribers
    lag behind. A full queue drops the oldest event (FIFO) to make room.
    """

    def __init__(self, *, maxsize: int = _DEFAULT_QUEUE_MAXSIZE) -> None:
        self._maxsize = maxsize
        self._queues: list[asyncio.Queue[NarrationEvent | None]] = []
        self._listeners: list[Listener] = []
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def subscribe(self) -> asyncio.Queue[NarrationEvent | None]:
        """Return a new bounded queue that receives later events."""
        if self._closed:
            raise RuntimeError("event bus is closed")
        queue: asyncio.Queue[NarrationEvent | None] = asyncio.Queue(maxsize=self._maxsize)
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
        """Deliver ``event`` to every current queue and listener.

        If a queue is full, the oldest event is dropped to make room (FIFO).
        This ensures the publisher never blocks and slow subscribers do not
        cause memory growth.
        """
        if self._closed:
            raise RuntimeError("event bus is closed")
        if not isinstance(event, NarrationEvent):
            raise TypeError("event must be a NarrationEvent")
        queues = tuple(self._queues)
        listeners = tuple(self._listeners)
        for queue in queues:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                # Drop oldest event to make room for the new one.
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                queue.put_nowait(event)
        for listener in listeners:
            listener(event)

    def close(self) -> None:
        """Wake every queue once. Further publish and subscribe calls fail."""
        if self._closed:
            return
        self._closed = True
        for queue in tuple(self._queues):
            try:
                queue.put_nowait(None)
            except asyncio.QueueFull:
                # If even the sentinel doesn't fit, drop one and retry.
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                queue.put_nowait(None)


@dataclass
class SessionEventBusManager:
    """Manages per-session EventBus instances with automatic cleanup.

    Each session gets its own isolated EventBus with bounded queues.
    Sessions are cleaned up explicitly via ``close_session`` or when the
    manager is closed.
    """

    _buses: dict[str, EventBus] = field(default_factory=dict)
    _closed: bool = False
    _DEFAULT_MAXSIZE: ClassVar[int] = _DEFAULT_QUEUE_MAXSIZE

    def get_bus(self, session_id: str) -> EventBus:
        """Return the EventBus for ``session_id``, creating it if needed."""
        if self._closed:
            raise RuntimeError("session bus manager is closed")
        if session_id not in self._buses:
            self._buses[session_id] = EventBus(maxsize=self._DEFAULT_MAXSIZE)
        return self._buses[session_id]

    def close_session(self, session_id: str) -> None:
        """Close and remove the bus for ``session_id``."""
        bus = self._buses.pop(session_id, None)
        if bus is not None:
            bus.close()

    def close(self) -> None:
        """Close all session buses and prevent new ones."""
        if self._closed:
            return
        self._closed = True
        for bus in self._buses.values():
            bus.close()
        self._buses.clear()

    def has_session(self, session_id: str) -> bool:
        """Return True if a bus exists for ``session_id``."""
        return session_id in self._buses
