"""Deterministic Markdown and JSON renderers for the Devpost manifest.

Key order in JSON is sorted. Markdown section order is fixed.
Neither renderer opens a socket.
"""

from __future__ import annotations

import json
from typing import Any

from voice_ai.submission.content import (
    CRITERIA_HEADERS,
    DEVPOST_ANSWER,
    EXISTED_BEFORE,
    FACT_HEADERS,
    FEATURE_FREEZE,
    FIELD_HEADERS,
    JUDGE_LINES,
    JUDGING_START,
    LICENSE_ID,
    PHONE_PLACEHOLDER,
    PROJECT,
    REPOSITORY,
    REQUIRED_SECTIONS,
    TAGLINE,
    TRACK,
    TRANSPARENCY_HEADERS,
    VERSION,
    VIDEO_HEADERS,
    WINDOW_END,
    WINDOW_START,
    architecture_body,
    criteria,
    criteria_intro,
    fact_rows,
    field_rows,
    judge_body,
    license_body,
    story_body,
    transparency_intro,
    transparency_rows,
    video_beats,
    video_intro,
)
from voice_ai.submission.facts import (
    CREW_PHRASE,
    FILM_SENTENCE,
    OFFICIAL_CREW,
    OFFICIAL_DEPARTURE_EN,
    OFFICIAL_DEPARTURE_ISO,
    OFFICIAL_ROUTE_NM,
    OFFICIAL_SIMULATED_APPROACH_NM,
    OFFICIAL_SIMULATION_YEAR,
    ROUTE_PROSE,
    SEPARATION_SENTENCE,
    SIMULATED_PROSE,
)


def render_markdown() -> str:
    """Full Devpost paste, ending with one newline."""

    blocks = {
        "Devpost fields": _table(FIELD_HEADERS, field_rows()),
        "Tagline": TAGLINE,
        "Story": story_body(),
        "Architecture summary": architecture_body(),
        "Video beats": video_intro() + "\n\n" + _table(VIDEO_HEADERS, _video_rows()),
        "Judge test calls": judge_body(),
        "Existed vs Created for Hackathon": (
            transparency_intro() + "\n\n" + _table(TRANSPARENCY_HEADERS, _transparency_rows())
        ),
        "Judging criteria": criteria_intro() + "\n\n" + _table(CRITERIA_HEADERS, _criteria_rows()),
        "Expedition facts": _table(FACT_HEADERS, fact_rows()),
        "License": license_body(),
    }
    if tuple(blocks) != REQUIRED_SECTIONS:
        raise RuntimeError("markdown section order drifted from REQUIRED_SECTIONS")
    lines = [f"# {PROJECT}", ""]
    for title in REQUIRED_SECTIONS:
        lines.append(f"## {title}")
        lines.append("")
        lines.append(blocks[title])
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def build_manifest() -> dict[str, Any]:
    """Structured manifest. Lists keep their canonical order."""

    return {
        "architecture_summary": architecture_body(),
        "built_with": [
            "Twilio Conversation Relay",
            "Deepgram",
            "ElevenLabs",
            "Microsoft Azure",
            "Nebius",
        ],
        "facts": {
            "crew": OFFICIAL_CREW,
            "crew_phrase": CREW_PHRASE,
            "departure_en": OFFICIAL_DEPARTURE_EN,
            "departure_iso": OFFICIAL_DEPARTURE_ISO,
            "film": FILM_SENTENCE,
            "route_nm": OFFICIAL_ROUTE_NM,
            "route_prose": ROUTE_PROSE,
            "separated_from_official_route": True,
            "separation_sentence": SEPARATION_SENTENCE,
            "simulated_approach_nm": OFFICIAL_SIMULATED_APPROACH_NM,
            "simulated_approach_prose": SIMULATED_PROSE,
            "simulation_year": OFFICIAL_SIMULATION_YEAR,
        },
        "judge_calls": {
            "feature_freeze": FEATURE_FREEZE,
            "judging_start": JUDGING_START,
            "lines": list(JUDGE_LINES),
            "phone_placeholder": PHONE_PLACEHOLDER,
            "window_end": WINDOW_END,
            "window_start": WINDOW_START,
        },
        "judging_criteria": [
            {
                "evidence": item.evidence,
                "name": item.name,
                "weight_percent": item.weight_percent,
            }
            for item in criteria()
        ],
        "license": LICENSE_ID,
        "network_calls": 0,
        "project": PROJECT,
        "repository": REPOSITORY,
        "story": story_body(),
        "tagline": TAGLINE,
        "track": TRACK,
        "transparency": {
            "devpost_answer": DEVPOST_ANSWER,
            "existed_before": EXISTED_BEFORE,
            "rows": [
                {
                    "component": row.component,
                    "created_for_hackathon": row.created,
                    "existed_before": row.existed,
                    "status": row.status,
                }
                for row in transparency_rows()
            ],
        },
        "version": VERSION,
        "video_beats": [
            {"caller": beat.caller, "checklist": beat.checklist, "clock": beat.clock}
            for beat in video_beats()
        ],
    }


def render_json(payload: dict[str, Any] | None = None) -> str:
    """Stable JSON document with a trailing newline."""

    document = build_manifest() if payload is None else payload
    return json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _video_rows() -> tuple[tuple[str, str, str], ...]:
    return tuple((beat.clock, beat.caller, beat.checklist) for beat in video_beats())


def _transparency_rows() -> tuple[tuple[str, str, str, str], ...]:
    return tuple(
        (row.component, row.status, row.existed, row.created) for row in transparency_rows()
    )


def _criteria_rows() -> tuple[tuple[str, str, str], ...]:
    return tuple(
        (item.name, f"{item.weight_percent}%", item.evidence) for item in criteria()
    )


def _table(headers: tuple[str, ...], rows: tuple[tuple[str, ...], ...]) -> str:
    head = "| " + " | ".join(headers) + " |"
    separator = "| " + " | ".join("---" for _ in headers) + " |"
    body = ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join((head, separator, *body))
