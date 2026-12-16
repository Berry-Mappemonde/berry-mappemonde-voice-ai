"""Live film narration and the map-sync event protocol.

The controller wraps ``voice_ai.persona.FilmNarration``. It reads local
``film_chapters.en.json`` and ``film_chapters.fr.json`` only. Map and browser
clients share an in-process bus of JSON events, encoded as WebSocket text
frames or SSE messages. Spoken sentences can be paced into a 10–15 second
lookahead and rewound from ``utteranceUntilInterrupt``. No language model is
called, and no network connection is opened.
"""

from voice_ai.narration.bus import EventBus, TeeEventBus
from voice_ai.narration.controller import DetourTurn, LiveNarration, NarrationState
from voice_ai.narration.events import (
    EVENT_TYPES,
    NarrationEvent,
    decode_sse,
    decode_websocket,
    encode_sse,
    encode_websocket,
)
from voice_ai.narration.pacing import (
    DEFAULT_MAX_LOOKAHEAD_SECONDS,
    DEFAULT_MIN_LOOKAHEAD_SECONDS,
    InterruptMatch,
    LookaheadWindow,
    ManualClock,
    ManualSleeper,
    NarrationChunk,
    PacedNarrationStreamer,
    match_utterance,
    resume_announcement,
)
from voice_ai.narration.protocol import MapSyncProtocol, iter_sse, iter_websocket

__all__ = [
    "DEFAULT_MAX_LOOKAHEAD_SECONDS",
    "DEFAULT_MIN_LOOKAHEAD_SECONDS",
    "EVENT_TYPES",
    "DetourTurn",
    "EventBus",
    "InterruptMatch",
    "LiveNarration",
    "LookaheadWindow",
    "ManualClock",
    "ManualSleeper",
    "MapSyncProtocol",
    "NarrationChunk",
    "NarrationEvent",
    "NarrationState",
    "PacedNarrationStreamer",
    "TeeEventBus",
    "decode_sse",
    "decode_websocket",
    "encode_sse",
    "encode_websocket",
    "iter_sse",
    "iter_websocket",
    "match_utterance",
    "resume_announcement",
]
