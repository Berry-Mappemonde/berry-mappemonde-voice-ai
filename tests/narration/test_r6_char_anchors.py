"""charIdx to t anchors stay monotonic for full and condensed narration."""

from __future__ import annotations

import asyncio
import itertools
import json
from pathlib import Path

from voice_ai.narration.anchors import (
    char_budget,
    char_idx_at_instant,
    condense_chapters,
    ms,
    narration_window_seconds,
    place_chapter_events,
    reindex_edited_chapters,
    remap_anchors_after_edit,
    resolve_t_for_char_idx,
    snapshot_texts,
    strict_increasing_anchors,
    with_written_text,
)
from voice_ai.narration.bus import EventBus
from voice_ai.narration.events import NarrationEvent, decode_websocket, location_fields
from voice_ai.narration.protocol import MapSyncProtocol

FIXTURES = Path(__file__).resolve().parent / "fixtures"
_T0 = "2027-05-15T08:00:00Z"
_T1 = "2027-05-15T08:00:10Z"
_T2 = "2027-06-01T22:13:28Z"


def _anchors() -> list[dict[str, object]]:
    return [
        {"charIdx": 0, "t": _T0, "place": "La Rochelle", "kind": "depart"},
        {"charIdx": 10, "t": _T1, "place": "Ajaccio", "kind": "arrive"},
    ]


def test_windows_use_fifteen_characters_per_second() -> None:
    assert narration_window_seconds("full") == 0
    assert narration_window_seconds(None) == 0
    assert [narration_window_seconds(label) for label in ("2", "3", "5", "10")] == [
        120,
        180,
        300,
        600,
    ]
    assert char_budget("2 min") == 1800
    assert char_budget(3) == 2700
    assert char_budget(300) == 4500
    assert char_budget("10m") == 9000
    assert char_budget("full") == 0


def test_anchors_are_strictly_ordered_and_never_run_backward() -> None:
    ordered = strict_increasing_anchors(
        [
            {"charIdx": 4, "t": _T2, "kind": "arrive"},
            {"charIdx": 4, "t": _T0, "kind": "depart"},
            {"charIdx": 8, "t": _T1, "kind": "note"},
        ]
    )
    indexes = [int(anchor["charIdx"]) for anchor in ordered]
    instants = [ms(anchor["t"]) for anchor in ordered]
    assert indexes == sorted(set(indexes))
    assert all(left < right for left, right in itertools.pairwise(indexes))
    assert instants == sorted(instant for instant in instants if instant is not None)
    assert instants[1] >= instants[0]


def test_resolve_t_is_monotonic_and_keeps_knot_labels() -> None:
    anchors = _anchors()
    assert resolve_t_for_char_idx(anchors, 0, t_a=_T0, t_b=_T2) == _T0
    assert resolve_t_for_char_idx(anchors, 10, t_a=_T0, t_b=_T2) == _T1
    middle = resolve_t_for_char_idx(anchors, 5, t_a=_T0, t_b=_T2)
    assert middle == "2027-05-15T08:00:05Z"
    previous = ms(_T0)
    assert previous is not None
    for index in range(11):
        instant = ms(resolve_t_for_char_idx(anchors, index))
        assert instant is not None
        assert instant >= previous
        previous = instant


def test_remap_follows_a_kept_sentence_and_drops_a_lost_one() -> None:
    old = "AAAA. BBBB. CCCC."
    new = "AAAA. CCCC."
    moved = remap_anchors_after_edit(
        [
            {"charIdx": 1, "t": _T0, "place": "AAAA"},
            {"charIdx": 6, "t": _T1, "place": "BBBB"},
            {"charIdx": 12, "t": _T2, "place": "CCCC"},
        ],
        old,
        new,
    )
    assert [(anchor["charIdx"], anchor["place"]) for anchor in moved] == [
        (1, "AAAA"),
        (6, "CCCC"),
    ]
    lost = remap_anchors_after_edit(
        [{"charIdx": 0, "t": _T0, "place": "BBBB"}],
        old,
        "AAAA. CCCC.",
    )
    assert lost == []


def test_reindex_and_written_text_place_bubbles_inside_the_text() -> None:
    chapter = {
        "id": "leg-0",
        "tA": _T0,
        "tB": _T2,
        "text": "AAAA. BBBB. CCCC.",
        "anchors": [
            {"charIdx": 0, "t": _T0, "place": "AAAA"},
            {"charIdx": 12, "t": _T2, "place": "CCCC"},
        ],
        "events": [
            {
                "id": "cape",
                "kind": "project",
                "title": "Cape Verde",
                "fact": "The survey named Cape Verde Marine is on this leg.",
                "card": {"text": "The survey named Cape Verde Marine is on this leg."},
            },
            {
                "id": "later",
                "kind": "stop",
                "title": "Nowhere",
                "fact": "",
                "t": _T2,
            },
        ],
    }
    before = snapshot_texts([chapter])
    chapter["text"] = "AAAA. The survey named Cape Verde Marine is on this leg. CCCC."
    reindex_edited_chapters(before)
    text = chapter["text"]
    assert [anchor["place"] for anchor in chapter["anchors"]] == ["AAAA", "CCCC"]
    spoken = next(event for event in chapter["events"] if event["id"] == "cape")
    assert text.startswith("The survey", spoken["charIdx"])
    assert all(0 <= int(event["charIdx"]) < len(text) for event in chapter["events"])

    written = with_written_text(
        {"id": "leg-1", "tA": _T0, "tB": _T2, "events": chapter["events"]},
        text,
        chapter["anchors"],
    )
    assert written["text"] == text
    assert written is not chapter
    assert [int(anchor["charIdx"]) for anchor in written["anchors"]] == sorted(
        int(anchor["charIdx"]) for anchor in written["anchors"]
    )


def test_char_idx_at_instant_stays_inside_a_short_chapter() -> None:
    chapter = {
        "text": "Short chapter.",
        "tA": _T0,
        "tB": _T2,
        "anchors": [{"charIdx": 0, "t": _T0}, {"charIdx": 200, "t": _T2}],
    }
    place_chapter_events(chapter)
    assert chapter["events"] == []
    instant = ms(_T2)
    assert char_idx_at_instant(chapter, instant) == 200
    quiet = {
        "text": "Short chapter.",
        "tA": _T0,
        "tB": _T2,
        "anchors": [],
        "events": [{"id": "bubble", "fact": "", "t": _T2}],
    }
    place_chapter_events(quiet)
    assert quiet["events"][0]["charIdx"] == len(quiet["text"]) - 1


def test_condensed_windows_keep_a_forward_clock() -> None:
    sentence = "Sentence stays on the official clock of the expedition."
    parts = [f"{index:03d} {sentence}" for index in range(240)]
    text = " ".join(parts)
    original = {
        "id": "leg-0",
        "tA": _T0,
        "tB": _T2,
        "text": text,
        "anchors": [
            {"charIdx": 0, "t": _T0, "place": "000"},
            {"charIdx": text.find("002 "), "t": _T1, "place": "002"},
        ],
    }
    untouched = original["text"]
    for window in ("2", "3", "5", "10", "full"):
        prepared = condense_chapters([original], window)
        chapter = prepared[0]
        budget = char_budget(window)
        if budget:
            assert len(chapter["text"]) <= budget or chapter["text"] == parts[0]
        else:
            assert chapter["text"] == untouched
        indexes = [int(anchor["charIdx"]) for anchor in chapter["anchors"]]
        instants = [ms(anchor["t"]) for anchor in chapter["anchors"]]
        assert indexes == sorted(indexes)
        assert all(left < right for left, right in itertools.pairwise(indexes))
        assert instants == sorted(instants)
        previous = None
        for index in range(0, len(chapter["text"]) + 1, 17):
            instant = ms(resolve_t_for_char_idx(chapter["anchors"], index, t_a=_T0, t_b=_T2))
            assert instant is not None
            if previous is not None:
                assert instant >= previous
            previous = instant
    assert original["text"] == untouched


def test_events_emit_char_idx_and_round_trip() -> None:
    metadata = {
        "fromName": "La Rochelle",
        "toName": "Ajaccio",
        "tA": _T0,
        "tB": _T2,
        "sentenceCharIdx": [0, 24],
        "anchors": _anchors(),
        "latitude": 46.159,
        "longitude": -1.152,
    }
    waypoint, coordinates = location_fields(metadata)
    assert waypoint is not None
    assert waypoint["sentenceCharIdx"] == [0, 24]
    assert waypoint["tA"] == _T0
    event = NarrationEvent(
        type="chapter_started",
        chapter_id="leg-0",
        sentence_index=0,
        lang="en",
        waypoint=waypoint,
        coordinates=coordinates,
    )
    assert event.char_idx == 0
    assert event.t == _T0
    payload = event.to_dict()
    assert payload["charIdx"] == 0
    assert payload["t"] == _T0
    assert decode_websocket(json.dumps(payload)) == event
    bare = NarrationEvent(
        type="chapter_paused",
        chapter_id="leg-0",
        sentence_index=1,
        lang="en",
    )
    assert "charIdx" not in bare.to_dict()
    assert "t" not in bare.to_dict()


def test_legacy_fixture_events_do_not_invent_a_char_index() -> None:
    from voice_ai.narration import LiveNarration

    narration = LiveNarration.load(FIXTURES, language="en")
    seen: list[NarrationEvent] = []
    narration.bus.add_listener(seen.append)

    async def play() -> None:
        await narration.play()

    asyncio.run(play())
    assert seen
    assert "charIdx" not in seen[0].to_dict()
    assert seen[0].waypoint is not None
    assert seen[0].waypoint["tA"] == "2026-05-15T08:00:00Z"
    assert "t" not in seen[0].to_dict()


def test_protocol_frames_follow_each_narration_window() -> None:
    sentence = "Sentence stays on the official clock of the expedition."
    parts = [f"{index:03d} {sentence}" for index in range(240)]
    chapters = [
        {
            "id": "leg-0",
            "tA": _T0,
            "tB": _T2,
            "text": " ".join(parts),
            "anchors": [
                {"charIdx": 0, "t": _T0, "place": "000"},
                {"charIdx": parts[0].__len__() + 1, "t": _T1, "place": "001"},
            ],
        }
    ]

    async def frames_for(window: str) -> tuple[list[dict[str, object]], int]:
        bus = EventBus()
        protocol = MapSyncProtocol(bus, window=window)
        prepared = protocol.bind_chapters(chapters)
        sink: list[str] = []
        protocol.add_websocket(sink.append)
        serving = asyncio.create_task(protocol.serve())
        await protocol.wait_until_serving()
        bus.publish(
            NarrationEvent(
                type="chapter_started",
                chapter_id="leg-0",
                sentence_index=0,
                lang="en",
            )
        )
        await asyncio.sleep(0)
        protocol.stop()
        await serving
        assert len(sink) == 1
        return [json.loads(frame) for frame in sink], len(prepared[0]["text"])

    async def collect() -> None:
        previous = None
        for window in ("2", "3", "5", "10", "full"):
            payloads, length = await frames_for(window)
            payload = payloads[0]
            assert payload["charIdx"] == 0
            assert payload["t"] == _T0
            assert int(payload["charIdx"]) <= length
            instant = ms(payload["t"])
            assert instant is not None
            if previous is not None:
                assert instant >= previous
            previous = instant

    asyncio.run(collect())
