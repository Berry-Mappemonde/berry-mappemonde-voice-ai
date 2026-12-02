"""Live film narration and the map-sync event protocol.

The controller wraps ``voice_ai.persona.FilmNarration``. It reads local
``film_chapters.en.json`` and ``film_chapters.fr.json`` only. Map and browser
clients share an in-process bus of JSON events, encoded as WebSocket text
frames or SSE messages. No language model is called, and no network connection
is opened.
"""

from voice_ai.narration.bus import EventBus
from voice_ai.narration.controller import DetourTurn, LiveNarration, NarrationState
from voice_ai.narration.events import (
    EVENT_TYPES,
    NarrationEvent,
    decode_sse,
    decode_websocket,
    encode_sse,
    encode_websocket,
)
from voice_ai.narration.protocol import MapSyncProtocol, iter_sse, iter_websocket

__all__ = [
    "EVENT_TYPES",
    "DetourTurn",
    "EventBus",
    "LiveNarration",
    "MapSyncProtocol",
    "NarrationEvent",
    "NarrationState",
    "decode_sse",
    "decode_websocket",
    "encode_sse",
    "encode_websocket",
    "iter_sse",
    "iter_websocket",
]
