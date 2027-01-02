"""Typed events for live film narration and map sync.

Every map event carries ``type``, ``chapter_id``, ``sentence_index``, and
``lang``. ``waypoint`` and ``coordinates`` are added only when the chapter
snapshot has them. A call event carries ``type`` and ``lang`` only. Frames are
plain JSON. Nothing in this module opens a socket or writes to the network.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from voice_ai.narration.anchors import resolve_t_for_char_idx, sentence_starts, sentences

EVENT_TYPES: tuple[str, ...] = (
    "chapter_started",
    "chapter_paused",
    "chapter_resumed",
    "chapter_completed",
    "narration_interrupted",
)
_EVENT_TYPE_SET = frozenset(EVENT_TYPES)
# What the Captain did that the caller's own page shows. Not part of the film.
CALL_EVENT_TYPES: tuple[str, ...] = ("membership_offered",)
_WAYPOINT_KEYS = ("fromName", "toName", "anchors")
_SYNC_KEYS = ("tA", "tB", "sentenceCharIdx")
_LATITUDE_KEYS = ("latitude", "lat")
_LONGITUDE_KEYS = ("longitude", "lon", "lng")


def location_fields(
    metadata: Mapping[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Pull optional map fields out of one chapter's stored metadata.

    Place names and anchors become ``waypoint``. Latitude and longitude become
    ``coordinates``. ``tA``, ``tB``, and ``sentenceCharIdx`` travel with the
    waypoint so a sentence can resolve ``charIdx`` to ``t``. Missing fields stay
    absent rather than null.
    """
    if not isinstance(metadata, Mapping):
        raise TypeError("metadata must be a mapping")
    waypoint: dict[str, Any] = {}
    explicit = metadata.get("waypoint")
    if isinstance(explicit, dict):
        waypoint.update(deepcopy(explicit))
    elif isinstance(explicit, str) and explicit.strip():
        waypoint["name"] = explicit
    for key in _WAYPOINT_KEYS + _SYNC_KEYS:
        if key in metadata and key not in waypoint:
            waypoint[key] = deepcopy(metadata[key])
    coordinates = _coordinates(metadata)
    if coordinates is None and isinstance(explicit, dict):
        coordinates = _coordinates(explicit)
    return (waypoint or None, coordinates)


def _coordinates(metadata: Mapping[str, Any]) -> dict[str, Any] | None:
    explicit = metadata.get("coordinates")
    if isinstance(explicit, dict) and explicit:
        return deepcopy(dict(explicit))
    latitude = _first(metadata, _LATITUDE_KEYS)
    longitude = _first(metadata, _LONGITUDE_KEYS)
    if latitude is None and longitude is None:
        return None
    coordinates: dict[str, Any] = {}
    if latitude is not None:
        coordinates["latitude"] = latitude
    if longitude is not None:
        coordinates["longitude"] = longitude
    return coordinates


def _first(metadata: Mapping[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in metadata and metadata[key] is not None:
            return metadata[key]
    return None


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, list | tuple):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    raise TypeError(f"event metadata must be JSON values, not {type(value).__name__}")


def _freeze_mapping(value: Mapping[str, Any] | None, label: str) -> Mapping[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise TypeError(f"{label} must be a mapping")
    frozen = _freeze(dict(value))
    if not isinstance(frozen, Mapping):
        raise TypeError(f"{label} must be a mapping")
    return frozen


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    return value


@dataclass(frozen=True)
class NarrationEvent:
    """One map-sync event. Instances are safe to hand to every subscriber."""

    type: str
    chapter_id: str
    sentence_index: int
    lang: str
    waypoint: Mapping[str, Any] | None = None
    coordinates: Mapping[str, Any] | None = None
    char_idx: int | None = None
    t: str | None = None

    def __post_init__(self) -> None:
        if self.type not in _EVENT_TYPE_SET:
            raise ValueError(f"unknown narration event type: {self.type}")
        if not isinstance(self.chapter_id, str) or not self.chapter_id:
            raise ValueError("chapter_id must be a non-empty string")
        if isinstance(self.sentence_index, bool) or not isinstance(self.sentence_index, int):
            raise TypeError("sentence_index must be an int")
        if self.sentence_index < 0:
            raise ValueError("sentence_index must be >= 0")
        if self.lang not in {"en", "fr"}:
            raise ValueError(f"unsupported language: {self.lang}")
        object.__setattr__(self, "waypoint", _freeze_mapping(self.waypoint, "waypoint"))
        object.__setattr__(
            self,
            "coordinates",
            _freeze_mapping(self.coordinates, "coordinates"),
        )
        char_idx, instant = self.char_idx, self.t
        if char_idx is None and instant is None:
            char_idx, instant = derive_char_sync(self.waypoint, self.sentence_index)
        _validate_sync(char_idx, instant)
        object.__setattr__(self, "char_idx", char_idx)
        object.__setattr__(self, "t", instant)

    def to_dict(self) -> dict[str, Any]:
        """JSON object for a WebSocket text frame or an SSE ``data`` line."""
        payload: dict[str, Any] = {
            "type": self.type,
            "chapter_id": self.chapter_id,
            "sentence_index": self.sentence_index,
            "lang": self.lang,
        }
        if self.char_idx is not None:
            payload["charIdx"] = self.char_idx
        if self.t is not None:
            payload["t"] = self.t
        if self.waypoint is not None:
            payload["waypoint"] = _plain(self.waypoint)
        if self.coordinates is not None:
            payload["coordinates"] = _plain(self.coordinates)
        return payload


@dataclass(frozen=True)
class CallEvent:
    """One event about the call itself. It has no place in the film or on the map."""

    type: str
    lang: str

    def __post_init__(self) -> None:
        if self.type not in CALL_EVENT_TYPES:
            raise ValueError(f"unknown call event type: {self.type}")
        if self.lang not in {"en", "fr"}:
            raise ValueError(f"unsupported language: {self.lang}")

    def to_dict(self) -> dict[str, Any]:
        """JSON object for a WebSocket text frame or an SSE ``data`` line."""
        return {"type": self.type, "lang": self.lang}


Event = NarrationEvent | CallEvent


def event_from_payload(payload: Mapping[str, Any]) -> Event:
    """Build an event from a decoded JSON object."""
    if not isinstance(payload, Mapping):
        raise TypeError("event payload must be a JSON object")
    if payload.get("type") in CALL_EVENT_TYPES:
        return CallEvent(type=payload["type"], lang=payload.get("lang", ""))
    missing = [
        key for key in ("type", "chapter_id", "sentence_index", "lang") if key not in payload
    ]
    if missing:
        raise ValueError(f"event is missing {', '.join(missing)}")
    return NarrationEvent(
        type=payload["type"],
        chapter_id=payload["chapter_id"],
        sentence_index=payload["sentence_index"],
        lang=payload["lang"],
        waypoint=payload.get("waypoint"),
        coordinates=payload.get("coordinates"),
        char_idx=payload.get("charIdx"),
        t=payload["t"] if isinstance(payload.get("t"), str) else None,
    )


def derive_char_sync(
    waypoint: Mapping[str, Any] | None,
    sentence_index: int,
) -> tuple[int | None, str | None]:
    """Resolve one sentence to ``(charIdx, t)`` from waypoint anchors.

    ``charIdx`` is an offset into the chapter's written ``text``, the string
    ``anchors`` index. It is not an offset into the relay's spoken string:
    ``clean_speech`` spells out numbers and dates, so the spoken string is
    longer. Sentence ``i`` here is the sentence the relay speaks as line ``i``.

    Chapters without ``sentenceCharIdx`` stay unset, so older snapshots keep
    the event shape they already published.
    """

    if not isinstance(waypoint, Mapping) or isinstance(sentence_index, bool):
        return None, None
    if not isinstance(sentence_index, int) or sentence_index < 0:
        return None, None
    starts = waypoint.get("sentenceCharIdx")
    if not isinstance(starts, list | tuple) or sentence_index >= len(starts):
        return None, None
    raw = starts[sentence_index]
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        return None, None
    anchors = waypoint.get("anchors")
    if not isinstance(anchors, list | tuple):
        return raw, None
    instant = resolve_t_for_char_idx(
        anchors,
        raw,
        t_a=waypoint.get("tA"),
        t_b=waypoint.get("tB"),
    )
    return raw, instant


def sync_event(event: NarrationEvent, chapter: Mapping[str, Any] | None) -> NarrationEvent:
    """Stamp ``charIdx`` and ``t`` from one prepared chapter. No chapter leaves the event as it is."""

    if not isinstance(event, NarrationEvent):
        raise TypeError("event must be a NarrationEvent")
    if not isinstance(chapter, Mapping):
        return event
    text = chapter.get("text") or ""
    if not isinstance(text, str):
        text = ""
    starts = sentence_starts(text, sentences(text))
    if event.sentence_index >= len(starts):
        return event
    char_idx = starts[event.sentence_index]
    anchors = chapter.get("anchors") if isinstance(chapter.get("anchors"), list | tuple) else []
    instant = resolve_t_for_char_idx(
        anchors,
        char_idx,
        t_a=chapter.get("tA"),
        t_b=chapter.get("tB"),
    )
    if event.char_idx == char_idx and event.t == instant:
        return event
    return NarrationEvent(
        type=event.type,
        chapter_id=event.chapter_id,
        sentence_index=event.sentence_index,
        lang=event.lang,
        waypoint=None if event.waypoint is None else _plain(event.waypoint),
        coordinates=None if event.coordinates is None else _plain(event.coordinates),
        char_idx=char_idx,
        t=instant,
    )


def _validate_sync(char_idx: int | None, instant: str | None) -> None:
    if char_idx is not None:
        if isinstance(char_idx, bool) or not isinstance(char_idx, int):
            raise TypeError("char_idx must be an int")
        if char_idx < 0:
            raise ValueError("char_idx must be >= 0")
    if instant is not None and (not isinstance(instant, str) or not instant):
        raise ValueError("t must be a non-empty string")


def _dumps(event: Event) -> str:
    body = json.dumps(event.to_dict(), ensure_ascii=False, separators=(",", ":"))
    if "\n" in body or "\r" in body:
        raise ValueError("event JSON must be a single line")
    return body


def encode_websocket(event: Event) -> str:
    """Encode one event as a WebSocket text frame."""
    if not isinstance(event, Event):
        raise TypeError("event must be a NarrationEvent or a CallEvent")
    return _dumps(event)


def decode_websocket(frame: str) -> Event:
    """Decode one WebSocket text frame."""
    if not isinstance(frame, str):
        raise TypeError("websocket frame must be a string")
    payload = json.loads(frame)
    return event_from_payload(payload)


def encode_sse(event: Event) -> str:
    """Encode one event as a single SSE message, including the trailing blank line."""
    if not isinstance(event, Event):
        raise TypeError("event must be a NarrationEvent or a CallEvent")
    return f"event: {event.type}\ndata: {_dumps(event)}\n\n"


def decode_sse(frame: str) -> Event:
    """Decode one SSE message. Comment lines are ignored."""
    if not isinstance(frame, str):
        raise TypeError("SSE frame must be a string")
    event_name: str | None = None
    data_lines: list[str] = []
    for raw in frame.splitlines():
        if not raw or raw.startswith(":"):
            continue
        field, separator, value = raw.partition(":")
        if not separator:
            raise ValueError("SSE frame has a line without a field separator")
        value = value.removeprefix(" ")
        if field == "event":
            event_name = value
        elif field == "data":
            data_lines.append(value)
    if not data_lines:
        raise ValueError("SSE frame has no data")
    payload = json.loads("\n".join(data_lines))
    event = event_from_payload(payload)
    if event_name is not None and event_name != event.type:
        raise ValueError("SSE event name does not match the JSON type")
    return event
