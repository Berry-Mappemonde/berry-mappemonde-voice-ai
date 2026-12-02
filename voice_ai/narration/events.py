"""Typed events for live film narration and map sync.

Every event carries ``type``, ``chapter_id``, ``sentence_index``, and ``lang``.
``waypoint`` and ``coordinates`` are added only when the chapter snapshot has
them. Frames are plain JSON. Nothing in this module opens a socket or writes
to the network.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

EVENT_TYPES: tuple[str, ...] = (
    "chapter_started",
    "chapter_paused",
    "chapter_resumed",
    "chapter_completed",
    "narration_interrupted",
)
_EVENT_TYPE_SET = frozenset(EVENT_TYPES)
_WAYPOINT_KEYS = ("fromName", "toName", "anchors")
_LATITUDE_KEYS = ("latitude", "lat")
_LONGITUDE_KEYS = ("longitude", "lon", "lng")


def location_fields(
    metadata: Mapping[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Pull optional map fields out of one chapter's stored metadata.

    Place names and anchors become ``waypoint``. Latitude and longitude become
    ``coordinates``. Missing fields stay absent rather than null.
    """
    if not isinstance(metadata, Mapping):
        raise TypeError("metadata must be a mapping")
    waypoint: dict[str, Any] = {}
    explicit = metadata.get("waypoint")
    if isinstance(explicit, dict):
        waypoint.update(deepcopy(explicit))
    elif isinstance(explicit, str) and explicit.strip():
        waypoint["name"] = explicit
    for key in _WAYPOINT_KEYS:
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

    def to_dict(self) -> dict[str, Any]:
        """JSON object for a WebSocket text frame or an SSE ``data`` line."""
        payload: dict[str, Any] = {
            "type": self.type,
            "chapter_id": self.chapter_id,
            "sentence_index": self.sentence_index,
            "lang": self.lang,
        }
        if self.waypoint is not None:
            payload["waypoint"] = _plain(self.waypoint)
        if self.coordinates is not None:
            payload["coordinates"] = _plain(self.coordinates)
        return payload


def event_from_payload(payload: Mapping[str, Any]) -> NarrationEvent:
    """Build an event from a decoded JSON object."""
    if not isinstance(payload, Mapping):
        raise TypeError("event payload must be a JSON object")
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
    )


def _dumps(event: NarrationEvent) -> str:
    body = json.dumps(event.to_dict(), ensure_ascii=False, separators=(",", ":"))
    if "\n" in body or "\r" in body:
        raise ValueError("event JSON must be a single line")
    return body


def encode_websocket(event: NarrationEvent) -> str:
    """Encode one event as a WebSocket text frame."""
    if not isinstance(event, NarrationEvent):
        raise TypeError("event must be a NarrationEvent")
    return _dumps(event)


def decode_websocket(frame: str) -> NarrationEvent:
    """Decode one WebSocket text frame."""
    if not isinstance(frame, str):
        raise TypeError("websocket frame must be a string")
    payload = json.loads(frame)
    return event_from_payload(payload)


def encode_sse(event: NarrationEvent) -> str:
    """Encode one event as a single SSE message, including the trailing blank line."""
    if not isinstance(event, NarrationEvent):
        raise TypeError("event must be a NarrationEvent")
    return f"event: {event.type}\ndata: {_dumps(event)}\n\n"


def decode_sse(frame: str) -> NarrationEvent:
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
