"""Subtitles, guardrail trace, and the three-minute storyboard.

Timestamps come from the virtual demo clock. The wall clock is not read.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from voice_ai.audio_sim.clock import clock_label, fit_durations, format_timestamp
from voice_ai.audio_sim.facts import (
    OFFICIAL_CREW,
    OFFICIAL_DEPARTURE,
    OFFICIAL_ROUTE_NM,
    OFFICIAL_SIMULATION_YEAR,
    grouped_route_nm,
)
from voice_ai.audio_sim.llm import INVENTED_DOLPHIN
from voice_ai.audio_sim.replay import Frame, Simulation
from voice_ai.audio_sim.scenario import (
    DURATION_BUDGET_MS,
    END,
    FILM,
    MARKERS,
    PAYMENT,
    SEA_STORY,
    SPEECH,
    WELCOME,
    Marker,
    marker_by_id,
    speech_by_id,
)
from voice_ai.tools.catalog import SIMULATED_APPROACH_NM, load_expedition

SCHEMA = "va21.conversation_relay_trace.v1"
ARTIFACTS = (
    "captain.en.srt",
    "captain.fr.srt",
    "captain.en.vtt",
    "captain.fr.vtt",
    "trace.json",
    "storyboard.md",
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True, slots=True)
class Cue:
    """One subtitle shown in both languages for the same virtual interval."""

    beat: str
    start_ms: int
    end_ms: int
    en: str
    fr: str
    source: str


def _split(text: str) -> list[str]:
    parts = [part.strip() for part in _SENTENCE.split(text.strip()) if part.strip()]
    return parts or ([text.strip()] if text.strip() else [])


def _spoken(sim: Simulation, beat: str) -> str:
    if beat == WELCOME:
        return sim.glossary[WELCOME][0]
    parts: list[str] = []
    for frame in sim.frames:
        if frame.direction != "outbound" or frame.beat != beat:
            continue
        token = frame.payload.get("token")
        if frame.payload.get("type") == "text" and isinstance(token, str) and token:
            parts.append(token)
    return "".join(parts).strip()


def build_cues(sim: Simulation) -> list[Cue]:
    """Align the scripted display sentences by turn and sentence index."""

    cues: list[Cue] = []
    for beat in SPEECH:
        if not _spoken(sim, beat.beat):
            raise RuntimeError(f"{beat.beat} produced no speech")
        en_full, fr_full = sim.glossary[beat.beat]
        en_parts, fr_parts = _split(en_full), _split(fr_full)
        if not en_parts or len(en_parts) != len(fr_parts):
            raise RuntimeError(f"{beat.beat} has unpaired display sentences")
        display = en_parts if beat.language == "en" else fr_parts
        durations = fit_durations(display, beat.end_ms - beat.start_ms)
        cursor = beat.start_ms
        source = "twiml" if beat.beat == WELCOME else "relay"
        for en, fr, duration in zip(en_parts, fr_parts, durations, strict=True):
            if duration <= 0:
                raise RuntimeError("subtitle duration must be positive")
            cues.append(Cue(beat.beat, cursor, cursor + duration, en, fr, source))
            cursor += duration
    _check_cues(cues)
    return cues


def _check_cues(cues: list[Cue]) -> None:
    previous = 0
    for cue in cues:
        if cue.end_ms <= cue.start_ms or cue.start_ms < previous:
            raise RuntimeError("subtitle clock is not monotonic")
        previous = cue.end_ms
    if not cues or cues[-1].end_ms > DURATION_BUDGET_MS:
        raise RuntimeError("subtitles overflow the three-minute budget")
    language = next(cue for cue in cues if cue.beat == "language")
    payment = next(cue for cue in cues if cue.beat == PAYMENT)
    if language.start_ms < 60_000 or language.start_ms >= payment.start_ms:
        raise RuntimeError("language switch is not mid-call")
    if payment.start_ms < language.start_ms:
        raise RuntimeError("payment is not after the language switch")


def _cues_by_beat(cues: list[Cue]) -> dict[str, list[Cue]]:
    grouped: dict[str, list[Cue]] = {}
    for cue in cues:
        grouped.setdefault(cue.beat, []).append(cue)
    return grouped


def _inbound_ms(beat: str, grouped: dict[str, list[Cue]]) -> int:
    try:
        marker: Marker = marker_by_id(beat)
    except KeyError:
        return speech_by_id(beat).start_ms
    if marker.align_to_end:
        return grouped[marker.align_to_end][-1].end_ms
    return marker.at_ms


def _outbound_ms(frame: Frame, grouped: dict[str, list[Cue]]) -> int:
    group = grouped.get(frame.beat)
    if not group:
        raise RuntimeError(f"{frame.beat} has an outbound frame and no caption")
    if frame.payload.get("type") == "language" or frame.payload.get("last") is not True:
        return group[0].start_ms
    return group[-1].end_ms


def _reply_ms(sim: Simulation, grouped: dict[str, list[Cue]]) -> dict[int, int]:
    """Place text frames of a beat that sends several replies on their own captions.

    A film resumed after an answer sends the answer, the resume cue, and the
    withheld sentence in one beat. Each reply starts at its first caption and
    its ``last`` frame lands at its last caption's end. Beats with one reply
    keep the beat-wide timing in ``_outbound_ms``.
    """

    replies: dict[str, list[list[int]]] = {}
    for index, frame in enumerate(sim.frames):
        if frame.direction != "outbound" or frame.payload.get("type") != "text":
            continue
        beat = replies.setdefault(frame.beat, [[]])
        beat[-1].append(index)
        if frame.payload.get("last") is True:
            beat.append([])
    placed: dict[int, int] = {}
    for beat, groups in replies.items():
        spoken = [group for group in groups if _reply_text(sim, group)]
        if len(spoken) < 2:
            continue
        cues = grouped.get(beat, [])
        counts = [len(_split(_reply_text(sim, group))) for group in spoken]
        if sum(counts) != len(cues):
            raise RuntimeError(f"{beat} replies do not match its captions")
        offset = 0
        for group, count in zip(spoken, counts, strict=True):
            first, last = cues[offset], cues[offset + count - 1]
            for index in group:
                ends = sim.frames[index].payload.get("last") is True
                placed[index] = last.end_ms if ends else first.start_ms
            offset += count
    return placed


def _reply_text(sim: Simulation, group: list[int]) -> str:
    parts = [sim.frames[index].payload.get("token") for index in group]
    return "".join(part for part in parts if isinstance(part, str)).strip()


def _frame_records(sim: Simulation, cues: list[Cue]) -> list[dict[str, object]]:
    grouped = _cues_by_beat(cues)
    replies = _reply_ms(sim, grouped)
    records: list[dict[str, object]] = []
    previous = -1
    for index, frame in enumerate(sim.frames):
        if frame.direction == "inbound":
            virtual = _inbound_ms(frame.beat, grouped)
        elif index in replies:
            virtual = replies[index]
        else:
            virtual = _outbound_ms(frame, grouped)
        if virtual < previous:
            raise RuntimeError("frame clock moved backwards")
        previous = virtual
        records.append(
            {
                "seq": index,
                "direction": frame.direction,
                "beat": frame.beat,
                "type": frame.payload.get("type"),
                "virtual_ms": virtual,
                "payload": frame.payload,
            }
        )
    return records


def _turn_record(
    beat: str,
    *,
    language: str,
    spoken: str,
    llm_invoked: bool,
    tool: str | None,
    money_refused: bool,
    number_guard: dict[str, object],
    ai_transparency: dict[str, object],
    language_switch: bool,
    sms_page: str | None,
    start_ms: int,
    end_ms: int,
    extra: dict[str, object] | None = None,
) -> dict[str, object]:
    record: dict[str, object] = {
        "beat": beat,
        "language": language,
        "spoken": spoken,
        "llm_invoked": llm_invoked,
        "tool": tool,
        "money_refused": money_refused,
        "payment_refusal": money_refused,
        "number_guard": number_guard,
        "ai_transparency": ai_transparency,
        "language_switch": language_switch,
        "sms_page": sms_page,
        "virtual_start_ms": start_ms,
        "virtual_end_ms": end_ms,
        "latency_ms": end_ms - start_ms,
    }
    if extra:
        record.update(extra)
    return record


def _guard(applied: bool, *, dropped: int = 0, fallback: bool = False) -> dict[str, object]:
    passed = dropped == 0 and not fallback
    guard: dict[str, object] = {
        "applied": applied,
        "passed": passed,
        "dropped_count": dropped,
        "used_fallback": fallback,
    }
    if fallback:
        guard["blocked_figure"] = "99"
    return guard


def _transparency(generated: bool, source: str | None, model: object) -> dict[str, object]:
    return {
        "ai_generated": generated,
        "ai_source": source,
        "ai_model": model,
    }


def _window(beat: str, grouped: dict[str, list[Cue]]) -> tuple[int, int]:
    group = grouped.get(beat)
    if group:
        return group[0].start_ms, group[-1].end_ms
    try:
        marker = marker_by_id(beat)
    except KeyError:
        speech = speech_by_id(beat)
        return speech.start_ms, speech.end_ms
    return marker.at_ms, marker.at_ms


def _bcp47(language: object) -> str:
    if language == "fr":
        return "fr-FR"
    if language == "en":
        return "en-US"
    if language in ("en-US", "fr-FR"):
        return str(language)
    raise RuntimeError("turn language is not en or fr")


def build_turns(sim: Simulation, cues: list[Cue]) -> list[dict[str, object]]:
    """Turn records in storyboard order, including the TwiML welcome and both barge-ins."""

    grouped = _cues_by_beat(cues)
    welcome_start, welcome_end = _window(WELCOME, grouped)
    film_start, film_end = _window(FILM, grouped)
    film = next(item for item in sim.barges if item.beat == FILM)
    sea = next(item for item in sim.barges if item.beat == SEA_STORY)
    sea_start, sea_end = _window(SEA_STORY, grouped)
    records = [
        _turn_record(
            WELCOME,
            language="en-US",
            spoken=sim.glossary[WELCOME][0],
            llm_invoked=False,
            tool=None,
            money_refused=False,
            number_guard=_guard(False),
            ai_transparency=_transparency(False, "twiml", None),
            language_switch=False,
            sms_page=None,
            start_ms=welcome_start,
            end_ms=welcome_end,
        ),
        _turn_record(
            FILM,
            language="en-US",
            spoken=film.heard,
            llm_invoked=False,
            tool=None,
            money_refused=False,
            number_guard=_guard(True),
            ai_transparency=_transparency(False, "narration", None),
            language_switch=False,
            sms_page=None,
            start_ms=film_start,
            end_ms=film_end,
            extra={"barge_in_truncation": _barge_payload(film)},
        ),
    ]
    completed = {
        "weather": sim.turns[0],
        "next_stop": sim.turns[1],
        "facts": sim.turns[2],
        "dolphin": sim.turns[3],
        "language": sim.turns[4],
        "payment": sim.turns[5],
        "sms": sim.turns[6],
        "thanks": sim.turns[7],
    }
    for beat in SPEECH:
        if beat.beat in (WELCOME, FILM, SEA_STORY):
            if beat.beat == SEA_STORY:
                records.append(
                    _turn_record(
                        SEA_STORY,
                        language="en-US",
                        spoken=sea.heard,
                        llm_invoked=True,
                        tool=None,
                        money_refused=False,
                        number_guard=_guard(True),
                        ai_transparency=_transparency(False, "fake", None),
                        language_switch=False,
                        sms_page=None,
                        start_ms=sea_start,
                        end_ms=sea_end,
                        extra={"barge_in_truncation": _barge_payload(sea)},
                    )
                )
            continue
        turn = completed[beat.beat]
        start_ms, end_ms = _window(beat.beat, grouped)
        dropped = int(turn["dropped_count"])  # type: ignore[arg-type]
        fallback = bool(turn["used_fallback"])
        records.append(
            _turn_record(
                beat.beat,
                language=_bcp47(turn["language"]),
                spoken=_spoken(sim, beat.beat),
                llm_invoked=bool(turn["llm_invoked"]),
                tool=turn["tool_name"] if isinstance(turn["tool_name"], str) else None,
                money_refused=bool(turn["money_refused"]),
                number_guard=_guard(True, dropped=dropped, fallback=fallback),
                ai_transparency=_transparency(
                    bool(turn["ai_generated"]),
                    turn["ai_source"] if isinstance(turn["ai_source"], str) else None,
                    turn["ai_model"],
                ),
                language_switch=beat.beat == "language",
                sms_page=turn["sms_page"] if isinstance(turn["sms_page"], str) else None,
                start_ms=start_ms,
                end_ms=end_ms,
            )
        )
    return records


def _barge_payload(barge: object) -> dict[str, object]:
    return {
        "heard": barge.heard,
        "withheld_token": barge.withheld_token,
        "ghost_tokens_dropped": list(barge.ghost_tokens),
        "duration_until_interrupt_ms": barge.duration_until_interrupt_ms,
        "utterance_until_interrupt": barge.utterance_until_interrupt,
    }


def _expedition() -> dict[str, object]:
    plan = load_expedition()
    return {
        "departure_date": OFFICIAL_DEPARTURE,
        "departure_utc": plan.departure_utc,
        "route_nm": OFFICIAL_ROUTE_NM,
        "route_nm_grouped": grouped_route_nm(),
        "crew": OFFICIAL_CREW,
        "simulation_year": OFFICIAL_SIMULATION_YEAR,
        "simulated_approach_nm": SIMULATED_APPROACH_NM,
        "film_role": "2026 virtual simulation",
        "note": (
            "The 2026 NAVIGUIDE film is the virtual simulation. "
            "Its leg sum is not the official route."
        ),
    }


def build_trace(sim: Simulation, cues: list[Cue]) -> dict[str, object]:
    """JSON-ready trace. Virtual latency only, with no phone number and no ticket."""

    frames = _frame_records(sim, cues)
    turns = build_turns(sim, cues)
    timeline_end = max(
        [cue.end_ms for cue in cues]
        + [int(frame["virtual_ms"]) for frame in frames]
        + [marker.at_ms for marker in MARKERS]
    )
    if timeline_end > DURATION_BUDGET_MS or timeline_end < 170_000:
        raise RuntimeError("trace timeline is outside the three-minute budget")
    return {
        "schema": SCHEMA,
        "call_sid": sim.call_sid,
        "duration_budget_ms": DURATION_BUDGET_MS,
        "timeline_end_ms": timeline_end,
        "virtual_now": sim.virtual_now,
        "expedition": _expedition(),
        "guarantees": {
            "transport": "in-process-asgi",
            "llm": "deterministic-fake",
            "snapshots": "local",
            "live_twilio": False,
            "live_elevenlabs": False,
            "external_http": False,
            "money_taken": False,
            "llm_calls": sim.llm_calls,
            "persona_completions": sim.persona_completions,
            "final_language": sim.final_language,
        },
        "frames": frames,
        "turns": turns,
        "barge_in": [_barge_payload(item) for item in sim.barges],
        "sms": sim.sms,
        "history": sim.history,
        "latency": "virtual",
    }


def render_srt(cues: list[Cue], language: str) -> str:
    blocks: list[str] = []
    for index, cue in enumerate(cues, start=1):
        text = cue.en if language == "en" else cue.fr
        stamp = (
            f"{format_timestamp(cue.start_ms, vtt=False)} --> "
            f"{format_timestamp(cue.end_ms, vtt=False)}"
        )
        blocks.append(f"{index}\n{stamp}\n{text}\n")
    return "\n".join(blocks) + "\n"


def _escape_vtt(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_vtt(cues: list[Cue], language: str) -> str:
    lines = ["WEBVTT", ""]
    for cue in cues:
        text = cue.en if language == "en" else cue.fr
        lines.append(
            f"{format_timestamp(cue.start_ms, vtt=True)} --> "
            f"{format_timestamp(cue.end_ms, vtt=True)}"
        )
        lines.append(_escape_vtt(text))
        lines.append("")
    return "\n".join(lines)


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "/").split())


def render_storyboard(sim: Simulation, cues: list[Cue], trace: dict[str, object]) -> str:
    """Editor notes for the W7 recording. Clocks are the virtual subtitle clocks."""

    expedition = trace["expedition"]
    assert isinstance(expedition, dict)
    lines = [
        "# VA-21 storyboard",
        "",
        "Three-minute W7 picture lock. Clocks are virtual subtitle times, not a wall clock.",
        (
            f"Official departure {expedition['departure_date']} "
            f"({expedition['departure_utc']}). "
            f"Official route {expedition['route_nm_grouped']} nautical miles. "
            f"Crew {expedition['crew']}."
        ),
        (
            "The 2026 NAVIGUIDE film on screen is the virtual simulation. "
            f"Its leg sum is {expedition['simulated_approach_nm']} nautical miles, "
            "and that sum is not the official route."
        ),
        (
            "This file is produced in-process. It does not place a Twilio call, "
            "render ElevenLabs audio, or take a payment."
        ),
        "",
        "## Shot list",
        "",
        "| Clock | Beat | Picture | Caller | English | French | Guardrail |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    grouped = _cues_by_beat(cues)
    notes = {beat.beat: beat for beat in SPEECH}
    for beat_id, group in grouped.items():
        note = notes[beat_id]
        clock = f"{clock_label(group[0].start_ms)}–{clock_label(group[-1].end_ms)}"
        english = " ".join(cue.en for cue in group)
        french = " ".join(cue.fr for cue in group)
        lines.append(
            "| "
            + " | ".join(
                _cell(part)
                for part in (
                    clock,
                    beat_id,
                    note.picture,
                    note.caller,
                    english,
                    french,
                    note.guardrail,
                )
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "## Protocol",
            "",
            (
                "The welcome line is the TwiML `welcomeGreeting`. "
                "It is not a ConversationRelay text token. "
                "The French line under it is a caption."
            ),
            (
                "Setup starts the frozen film. The fixture's second sentence is withheld "
                "by the interrupt, so nothing is spoken after the barge-in. After the "
                "weather answer the film resumes with a cue and that sentence."
            ),
            (
                "Weather and the next stop are two prompts. "
                "One combined question would route only to the next stop."
            ),
            (
                "The sea-story barge-in keeps the tokens already delivered and drops the rest. "
                f"The invented dolphin count in the blocked draft ({INVENTED_DOLPHIN}) "
                "is replaced by the logbook fallback before it is spoken."
            ),
            (
                "\"Can you speak French?\" emits one language frame, "
                "`ttsLanguage` and `transcriptionLanguage` both `fr-FR`."
            ),
            (
                "The payment refusal is French, every text frame is `interruptible: false`, "
                "and both keypad digits are discarded. No money is taken."
            ),
            (
                "The payment SMS is the public info page. "
                "The later link SMS is the public French expedition page. "
                "The voice line is the SMS note. The URL stays in the trace."
            ),
            "",
            "## Spoken lines",
            "",
        ]
    )
    for cue in cues:
        lines.append(
            f"### {clock_label(cue.start_ms)}–{clock_label(cue.end_ms)} — {cue.beat} ({cue.source})"
        )
        lines.append("")
        lines.append(f"English: {cue.en}")
        lines.append("")
        lines.append(f"French: {cue.fr}")
        lines.append("")
    lines.extend(
        [
            "## Zero network and zero money",
            "",
            "- Transport: in-process ASGI. No socket is opened.",
            "- Model: deterministic local token stream. `ai_generated` stays false.",
            "- Snapshots and the route plan are local files.",
            "- `live_twilio`, `live_elevenlabs`, `external_http`, and `money_taken` are false.",
            f"- Virtual now used for the next stop: {sim.virtual_now}.",
            f"- Timeline ends at {trace['timeline_end_ms']} ms, inside {DURATION_BUDGET_MS} ms.",
            "",
        ]
    )
    if END:
        lines.append(f"Hang-up marker: {clock_label(marker_by_id(END).at_ms)}.")
        lines.append("")
    return "\n".join(lines)


def dumps_trace(trace: dict[str, object]) -> str:
    return json.dumps(trace, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def build_artifacts(sim: Simulation) -> dict[str, str]:
    """Return the six demo files. Names are basenames."""

    cues = build_cues(sim)
    trace = build_trace(sim, cues)
    files = {
        "captain.en.srt": render_srt(cues, "en"),
        "captain.fr.srt": render_srt(cues, "fr"),
        "captain.en.vtt": render_vtt(cues, "en"),
        "captain.fr.vtt": render_vtt(cues, "fr"),
        "trace.json": dumps_trace(trace),
        "storyboard.md": render_storyboard(sim, cues, trace),
    }
    if tuple(files) != ARTIFACTS:
        raise RuntimeError("artifact names drifted")
    return files


def write_artifacts(directory: Path, files: dict[str, str]) -> None:
    """Write the demo files into ``directory``. Names cannot escape that directory."""

    directory.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        if name not in ARTIFACTS or "/" in name or "\\" in name:
            raise ValueError("artifact name is not a demo file")
        (directory / name).write_text(text, encoding="utf-8")
