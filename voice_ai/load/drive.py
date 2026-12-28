"""Simulated caller scripts for the VA-18 scenarios."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any

from voice_ai.load.asgi import InProcessSocket
from voice_ai.load.plan import CallerPlan
from voice_ai.load.snapshots import sentence_text

_PAYMENT_EN = "Please take my payment by card."
_PAYMENT_FR = "Je veux effectuer un paiement maintenant."
_CONTINUE = "Please continue the logbook note."


@dataclass(frozen=True, slots=True)
class ConcurrencyOutcome:
    """State captured from one caller before its socket closed."""

    index: int
    language: str
    caller_hash: str
    marker: str
    tool_expect: str
    history: tuple[dict[str, str], ...]
    cursor: tuple[str, int] | None
    memory_summary: str | None
    memory_language: str | None
    memory_film: tuple[str, int] | None
    tool_reply: str
    model_reply: str
    narration_id: int
    call_id: int


@dataclass(frozen=True, slots=True)
class BargeOutcome:
    """History after the interrupt storm, before the follow-up turn."""

    index: int
    marker: str
    model_voice: str
    model_expect: str
    history: tuple[dict[str, str], ...]
    follow_reply: str
    frames: tuple[dict[str, Any], ...]


@dataclass(frozen=True, slots=True)
class ReconnectOutcome:
    """Checkpoint compared with the call that replaced the dropped socket."""

    index: int
    marker: str
    language: str
    saved_history: tuple[dict[str, str], ...]
    restored_history: tuple[dict[str, str], ...]
    saved_cursor: tuple[str, int] | None
    live_cursor: tuple[str, int] | None
    snapshot_cursor: tuple[str, int] | None
    saved_language: str
    restored_language: str
    resumed_token: str
    expected_token: str


@dataclass(frozen=True, slots=True)
class PaymentOutcome:
    """One refusal captured from the call that owns ``marker``."""

    index: int
    language: str
    marker: str
    caller_hash: str
    reply: str
    history: tuple[dict[str, str], ...]
    text_frames: tuple[dict[str, Any], ...]
    persona_completions: int


def copy_history(call: Any) -> tuple[dict[str, str], ...]:
    """A detached copy of one call's transcript."""

    copied: list[dict[str, str]] = []
    for turn in call.history:
        copied.append({"role": str(turn.get("role", "")), "content": str(turn.get("content", ""))})
    return tuple(copied)


def cursor_pair(call: Any) -> tuple[str, int] | None:
    """``(chapter_id, sentence_index)`` or ``None`` when the film is finished."""

    narration = call.narration
    if narration is None or narration.cursor is None:
        return None
    cursor = narration.cursor
    return (str(cursor.chapter_id), int(cursor.sentence_index))


def calls_with_marker(app: Any, marker: str) -> list[Any]:
    """Forked calls whose transcript contains ``marker``."""

    found: list[Any] = []
    for call in app.state.calls:
        if marker in json.dumps(call.history, ensure_ascii=False):
            found.append(call)
    return found


async def drive_concurrency(app: Any, plan: CallerPlan) -> ConcurrencyOutcome:
    """Play a private cursor, ask a private tool question, then a private model turn."""

    async with InProcessSocket(app, pace=True, port=52000 + plan.index) as socket:
        socket.send_json(plan.setup())
        await socket.play_until(plan.sentences)
        tool_reply = await socket.ask(plan.prompt(plan.tool_voice))
        model_reply = await socket.ask(plan.prompt(plan.model_voice))
        matches = calls_with_marker(app, plan.marker)
        if len(matches) != 1:
            raise RuntimeError(f"caller {plan.index} matched {len(matches)} transcripts")
        call = matches[0]
        record = call.memory.load(plan.caller_hash)
        film = None
        summary = None
        memory_language = None
        if record is not None:
            film = (record.chapter_id, record.sentence_index)
            summary = record.summary
            memory_language = record.language
        return ConcurrencyOutcome(
            index=plan.index,
            language=plan.language,
            caller_hash=plan.caller_hash,
            marker=plan.marker,
            tool_expect=plan.tool_expect,
            history=copy_history(call),
            cursor=cursor_pair(call),
            memory_summary=summary,
            memory_language=memory_language,
            memory_film=film,
            tool_reply=tool_reply,
            model_reply=model_reply,
            narration_id=id(call.narration),
            call_id=id(call),
        )


async def drive_barge(app: Any, plan: CallerPlan) -> BargeOutcome:
    """Interrupt a blocked fake reply five times, then ask for a continuation."""

    async with InProcessSocket(app, pace=False, port=53000 + plan.index) as socket:
        socket.send_json(plan.setup())
        socket.hear_greeting()
        socket.send_json(plan.prompt(plan.model_voice))
        first = await _spoken_token(socket)
        if first.get("token") != plan.model_expect:
            raise RuntimeError(f"caller {plan.index} did not receive the kept token")
        for _ in range(5):
            socket.send_json(
                {"type": "interrupt", "utteranceUntilInterrupt": plan.model_expect}
            )
        await _wait_for_trim(app, plan)
        await socket.drain()
        matches = calls_with_marker(app, plan.marker)
        if len(matches) != 1:
            raise RuntimeError(f"caller {plan.index} matched {len(matches)} transcripts")
        history = copy_history(matches[0])
        socket.send_json(plan.prompt(_CONTINUE))
        follow = await socket.read_reply()
        return BargeOutcome(
            index=plan.index,
            marker=plan.marker,
            model_voice=plan.model_voice,
            model_expect=plan.model_expect,
            history=history,
            follow_reply=follow,
            frames=tuple(socket.frames),
        )


async def drive_reconnect(app: Any, plan: CallerPlan) -> ReconnectOutcome:
    """Drop the socket and open it again with the same call sid and caller."""

    async with InProcessSocket(app, pace=True, port=56000 + plan.index) as socket:
        socket.send_json(plan.setup())
        await socket.play_until(plan.sentences)
        await socket.ask(plan.prompt(plan.model_voice))
        matches = calls_with_marker(app, plan.marker)
        if len(matches) != 1:
            raise RuntimeError(f"caller {plan.index} matched {len(matches)} transcripts")
        call = matches[0]
        saved_language = str(call.language)
    snapshot = app.state.orchestrator.sessions.restore(plan.call_sid)
    if snapshot is None:
        raise RuntimeError(f"caller {plan.index} checkpoint was not saved")
    saved_history = _snapshot_history(snapshot)
    saved_cursor = _snapshot_cursor(snapshot)
    old_ids = {id(item) for item in app.state.calls}
    async with InProcessSocket(app, pace=True, port=57000 + plan.index) as socket:
        socket.send_json(plan.setup(reconnect=True))
        live_cursor: tuple[str, int] | None
        if plan.language == "fr":
            frame = await socket.next_frame()
            if frame.get("type") != "language" or frame.get("ttsLanguage") != "fr-FR":
                raise RuntimeError(f"caller {plan.index} reconnect missed the French frame")
            fresh = _fresh_call(app, old_ids, plan.marker)
            live_cursor = cursor_pair(fresh)
            restored_history = copy_history(fresh)
            restored_language = str(fresh.language)
            socket.release()
            token_frame = await socket.next_frame()
            resumed = str(token_frame.get("token") or "")
        else:
            token_frame = await socket.next_frame()
            resumed = str(token_frame.get("token") or "")
            fresh = _fresh_call(app, old_ids, plan.marker)
            live_cursor = cursor_pair(fresh)
            restored_history = copy_history(fresh)
            restored_language = str(fresh.language)
        snapshot = app.state.orchestrator.sessions.restore(plan.call_sid)
        snapshot_cursor = _snapshot_cursor(snapshot)
        expected = ""
        if saved_cursor is not None:
            expected = sentence_text(saved_cursor[1], plan.language)
        return ReconnectOutcome(
            index=plan.index,
            marker=plan.marker,
            language=plan.language,
            saved_history=saved_history,
            restored_history=restored_history,
            saved_cursor=saved_cursor,
            live_cursor=live_cursor,
            snapshot_cursor=snapshot_cursor,
            saved_language=saved_language,
            restored_language=restored_language,
            resumed_token=resumed,
            expected_token=expected,
        )


async def drive_payment(app: Any, plan: CallerPlan) -> PaymentOutcome:
    """Mark the call, then ask for a payment. The marker keeps the transcripts apart."""

    voice = _PAYMENT_FR if plan.language == "fr" else _PAYMENT_EN
    async with InProcessSocket(app, pace=False, port=54000 + plan.index) as socket:
        socket.send_json(plan.setup())
        socket.hear_greeting()
        await socket.ask(plan.prompt(plan.model_voice))
        start = len(socket.frames)
        socket.send_json(plan.prompt(voice))
        reply = await socket.read_reply()
        money_frames = tuple(socket.frames[start:])
        matches = calls_with_marker(app, plan.marker)
        if len(matches) != 1:
            raise RuntimeError(f"caller {plan.index} matched {len(matches)} transcripts")
        call = matches[0]
        text_frames = tuple(frame for frame in money_frames if frame.get("type") == "text")
        return PaymentOutcome(
            index=plan.index,
            language=plan.language,
            marker=plan.marker,
            caller_hash=plan.caller_hash,
            reply=reply,
            history=copy_history(call),
            text_frames=text_frames,
            persona_completions=int(call.persona_completions),
        )


async def drive_latency(app: Any, plan: CallerPlan) -> float:
    """Milliseconds from the prompt send until the first spoken token."""

    async with InProcessSocket(app, pace=False, port=55000 + plan.index) as socket:
        socket.send_json(plan.setup())
        socket.hear_greeting()
        started = time.perf_counter()
        socket.send_json(plan.prompt(plan.model_voice))
        while True:
            frame = await socket.next_frame()
            token = frame.get("token")
            if frame.get("type") == "text" and isinstance(token, str) and token:
                return (time.perf_counter() - started) * 1000.0


async def _spoken_token(socket: InProcessSocket) -> dict[str, Any]:
    """Skip language frames and return the first spoken text token."""

    for _ in range(8):
        frame = await socket.next_frame()
        token = frame.get("token")
        if frame.get("type") == "text" and isinstance(token, str) and token:
            return frame
    raise RuntimeError("no spoken token arrived")


async def _wait_for_trim(app: Any, plan: CallerPlan) -> None:
    expected = (
        {"role": "user", "content": plan.model_voice},
        {"role": "assistant", "content": plan.model_expect},
    )
    deadline = time.perf_counter() + 2.0
    while time.perf_counter() < deadline:
        matches = calls_with_marker(app, plan.marker)
        if len(matches) == 1 and copy_history(matches[0]) == expected:
            return
        await asyncio.sleep(0)
    raise TimeoutError(f"caller {plan.index} history was not trimmed")


def _fresh_call(app: Any, old_ids: set[int], marker: str) -> Any:
    fresh = [
        call
        for call in calls_with_marker(app, marker)
        if id(call) not in old_ids
    ]
    if len(fresh) != 1:
        raise RuntimeError(f"reconnect matched {len(fresh)} new transcripts")
    return fresh[0]


def _snapshot_history(snapshot: Any) -> tuple[dict[str, str], ...]:
    return tuple(
        {"role": str(turn.role), "content": str(turn.content)} for turn in snapshot.history
    )


def _snapshot_cursor(snapshot: Any) -> tuple[str, int] | None:
    if snapshot is None or snapshot.cursor is None:
        return None
    cursor = snapshot.cursor
    return (str(cursor.chapter_id), int(cursor.sentence_index))
