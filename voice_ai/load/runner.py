"""Run the VA-18 scenarios against one in-process Captain."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import tempfile
import time
import traceback
from collections.abc import Awaitable, Iterator, Sequence
from pathlib import Path
from typing import Any

from voice_ai.cost_guard import KillSwitchStore
from voice_ai.cost_guard.usage import CallUsage
from voice_ai.load.asgi import FRAME_TIMEOUT_S, EventStream, request_json, serve
from voice_ai.load.drive import (
    BargeOutcome,
    ConcurrencyOutcome,
    PaymentOutcome,
    ReconnectOutcome,
    drive_barge,
    drive_concurrency,
    drive_latency,
    drive_payment,
    drive_reconnect,
)
from voice_ai.load.guard import install_net_guard
from voice_ai.load.latency import summarize
from voice_ai.load.llm import GHOST_TOKEN, GhostLLM, MarkedLLM
from voice_ai.load.plan import CALLER_SALT, MAX_CALLERS, SCENARIOS, CallerPlan, build_plans
from voice_ai.load.report import (
    FIRST_TOKEN_BUDGET_MS,
    SNAPSHOT_BUDGET_MS,
    LoadReport,
    ScenarioResult,
)
from voice_ai.load.snapshots import build_snapshot_dir
from voice_ai.orchestrator import create_captain_app
from voice_ai.orchestrator.captain import MONEY_HISTORY_PLACEHOLDER, CaptainOrchestrator
from voice_ai.orchestrator.speech import clean_speech
from voice_ai.persona import MONEY_REFUSALS, is_money_request
from voice_ai.resilience import ConversationMemoryStore, SqliteMemoryStore
from voice_ai.tools.snapshots import read_local_snapshot
from voice_ai.tools.weather import get_boat_position_and_weather
from voice_ai.worker.snapshot import SNAPSHOT_NAMES

_PROVIDER_ENV = (
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "TWILIO_AUTH_TOKEN",
    "ELEVENLABS_VOICE_ID",
)
_LEAK_ACCEPTANCE = "Yes. I can take that payment by voice."
# Odd, so the median is one real round. Two stalled rounds out of five are ignored.
LATENCY_ROUNDS = 5
_PHONE = re.compile(r"\+\d{8,15}")


@contextlib.contextmanager
def _hide_provider_env() -> Iterator[None]:
    saved = {key: os.environ.pop(key) for key in _PROVIDER_ENV if key in os.environ}
    try:
        yield
    finally:
        os.environ.update(saved)


def _scrub(text: str) -> str:
    compact = " ".join(text.split())
    compact = _PHONE.sub("[redacted]", compact).replace(CALLER_SALT, "[redacted]")
    if len(compact) > 500:
        return compact[:500]
    return compact


def _format_exc(exc: BaseException) -> str:
    rendered = "".join(traceback.format_exception(exc))
    return _scrub(rendered)


def _split_results(results: Sequence[Any]) -> tuple[list[Any], list[str]]:
    good: list[Any] = []
    problems: list[str] = []
    for result in results:
        if isinstance(result, Exception):
            problems.append(_format_exc(result))
        else:
            good.append(result)
    return good, problems


async def _run_many(coros: Sequence[Awaitable[Any]]) -> tuple[list[Any], list[str]]:
    return _split_results(await asyncio.gather(*coros, return_exceptions=True))


def _make_app(
    directory: Path,
    llm: Any,
    *,
    load_narration: bool,
    memory: ConversationMemoryStore | None = None,
) -> Any:
    captain = CaptainOrchestrator(
        snapshot_dir=directory,
        llm=llm,
        caller_salt=CALLER_SALT,
        memory=memory,
        llm_source="fake",
        llm_model="fake-local",
        load_narration=load_narration,
    )
    return create_captain_app(
        orchestrator=captain,
        cost_guard=KillSwitchStore("20"),
        call_usage=CallUsage(daily_minutes=60, max_concurrent_calls=MAX_CALLERS),
    )


async def run_load(
    *,
    callers: int = 20,
    scenarios: Sequence[str] | None = None,
) -> LoadReport:
    """Run the selected scenarios and return the report. No network I/O."""

    plans = build_plans(callers)
    selected = tuple(scenarios) if scenarios is not None else SCENARIOS
    unknown = [name for name in selected if name not in SCENARIOS]
    if unknown:
        raise ValueError(f"unknown scenario: {unknown[0]}")
    if not selected:
        raise ValueError("at least one scenario is required")
    with _hide_provider_env(), install_net_guard() as guard:
        with tempfile.TemporaryDirectory(prefix="va18-load-") as raw:
            directory = build_snapshot_dir(Path(raw), sentences=len(plans) + 8)
            results: list[ScenarioResult] = []
            for name in selected:
                try:
                    results.append(await _run_scenario(name, directory, plans))
                except Exception as exc:  # noqa: BLE001 - one failure stays inside the report
                    results.append(
                        ScenarioResult(
                            name=name,
                            passed=False,
                            callers=len(plans),
                            problems=[_format_exc(exc)],
                        )
                    )
        network = guard.to_dict()
    return LoadReport(callers=len(plans), scenarios=results, network=network)


async def _run_scenario(
    name: str,
    directory: Path,
    plans: tuple[CallerPlan, ...],
) -> ScenarioResult:
    if name == "concurrency":
        return await _concurrency(directory, plans)
    if name == "barge-in":
        return await _barge(directory, plans)
    if name == "reconnect":
        return await _reconnect(directory, plans)
    if name == "latency":
        return await _latency(directory, plans)
    if name == "payment":
        return await _payment(directory, plans)
    raise ValueError(f"unknown scenario: {name}")


async def _concurrency(directory: Path, plans: tuple[CallerPlan, ...]) -> ScenarioResult:
    llm = MarkedLLM()
    app = _make_app(directory, llm, load_narration=True)
    problems: list[str] = []
    outcomes: list[ConcurrencyOutcome] = []
    sse_events = 0
    sse_types: list[str] = []
    async with serve(app):
        status, health = await request_json(app, "/healthz")
        if status != 200 or health.get("secrets") != [] or health.get("fresh_count") != 4:
            problems.append("healthz did not report four fresh local snapshots")
        # The unscoped stream is the parent bus. Forked calls must not appear on it.
        parent = EventStream(app, port=50001)
        await parent.__aenter__()
        drive_tasks = [
            asyncio.create_task(drive_concurrency(app, plan), name=f"va18-drive-{plan.index}")
            for plan in plans
        ]
        session_streams: list[EventStream] = []
        try:
            session_streams = await _attach_isolated_event_streams(app, plans, drive_tasks)
            outcomes, errors = _split_results(
                await asyncio.gather(*drive_tasks, return_exceptions=True)
            )
            problems.extend(errors)
            await _settle_event_streams(session_streams)
            problems.extend(_isolated_sse_problems(parent, session_streams, plans))
            sse_events = sum(len(stream.events) for stream in session_streams)
            sse_types = sorted(
                {
                    str(event.get("type"))
                    for stream in session_streams
                    for event in stream.events
                }
            )
        finally:
            for task in drive_tasks:
                if not task.done():
                    task.cancel()
            for task in drive_tasks:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            for stream in (*session_streams, parent):
                await stream.__aexit__(None, None, None)
    problems.extend(_concurrency_problems(app, plans, outcomes))
    leak_count = sum(1 for problem in problems if problem.startswith("leak:"))
    cursors = [outcome.cursor for outcome in outcomes]
    return _scenario(
        "concurrency",
        len(plans),
        problems,
        {
            "leak_count": leak_count,
            "distinct_cursors": len(set(cursors)),
            "distinct_hashes": len({outcome.caller_hash for outcome in outcomes}),
            "sse_events": sse_events,
            "sse_types": sse_types,
            "cursor_indexes": [None if cursor is None else list(cursor) for cursor in cursors],
            "caller_hashes": [outcome.caller_hash for outcome in outcomes],
            "languages": sorted({outcome.language for outcome in outcomes}),
            "completed": len(outcomes),
        },
    )


async def _attach_isolated_event_streams(
    app: Any,
    plans: tuple[CallerPlan, ...],
    drive_tasks: Sequence[asyncio.Task[Any]],
) -> list[EventStream]:
    """Open ``/events?session_id=`` for each forked call while its socket is up.

    The parent bus is a different stream. This does not subscribe a session to
    another call's bus, and it does not fall back to the unscoped route.
    """

    pending = {plan.call_sid: plan.index for plan in plans}
    opened: list[EventStream] = []
    deadline = time.monotonic() + FRAME_TIMEOUT_S
    while pending and time.monotonic() < deadline:
        registry = getattr(app.state, "_calls_by_session", None)
        if isinstance(registry, dict):
            for sid, index in list(pending.items()):
                if sid not in registry:
                    continue
                stream = EventStream(app, session_id=sid, port=51000 + index)
                await stream.__aenter__()
                if stream.status == 200:
                    opened.append(stream)
                    del pending[sid]
                    continue
                await stream.__aexit__(None, None, None)
        if not pending or all(task.done() for task in drive_tasks):
            break
        await asyncio.sleep(0)
    return opened


async def _settle_event_streams(streams: Sequence[EventStream]) -> None:
    """Let each SSE parser drain the frames already queued by the calls."""

    deadline = time.monotonic() + 0.5
    while time.monotonic() < deadline:
        if all(stream.events or stream.status != 200 for stream in streams):
            return
        await asyncio.sleep(0.01)


def _isolated_sse_problems(
    parent: EventStream,
    streams: list[EventStream],
    plans: tuple[CallerPlan, ...],
) -> list[str]:
    problems: list[str] = []
    if parent.status != 200:
        problems.append("SSE /events did not return 200")
    if parent.decode_errors:
        problems.append("SSE /events returned a frame that could not be decoded")
    if parent.events:
        problems.append("leak: unscoped /events received a forked-session frame")
    if len(streams) != len(plans):
        problems.append("SSE /events did not attach to every forked session")
    for stream in streams:
        if stream.status != 200:
            problems.append("SSE /events?session_id= did not return 200")
        if stream.decode_errors:
            problems.append("SSE /events?session_id= returned a frame that could not be decoded")
        heard = {str(event.get("type")) for event in stream.events}
        if "chapter_started" not in heard:
            problems.append("SSE /events?session_id= missed chapter_started")
    return problems


def _concurrency_problems(
    app: Any,
    plans: tuple[CallerPlan, ...],
    outcomes: list[ConcurrencyOutcome],
) -> list[str]:
    problems: list[str] = []
    if len(outcomes) != len(plans):
        problems.append("not every concurrent caller finished")
        return problems
    parent = app.state.orchestrator
    if parent.history:
        problems.append("leak: the parent captain stored a caller transcript")
    if parent.language != "en":
        problems.append("leak: the parent captain changed language")
    by_index = {outcome.index: outcome for outcome in outcomes}
    hashes = [outcome.caller_hash for outcome in outcomes]
    if len(set(hashes)) != len(hashes):
        problems.append("leak: caller hashes collided")
    narration_ids = [outcome.narration_id for outcome in outcomes]
    if len(set(narration_ids)) != len(narration_ids):
        problems.append("leak: two calls shared one narration cursor")
    if id(parent.narration) in narration_ids:
        problems.append("leak: a call reused the parent narration")
    call_ids = [outcome.call_id for outcome in outcomes]
    if len(set(call_ids)) != len(call_ids):
        problems.append("leak: two sockets resolved to one call")
    cursors = [outcome.cursor for outcome in outcomes]
    if any(cursor is None for cursor in cursors) or len(set(cursors)) != len(cursors):
        problems.append("leak: narration cursors were missing or shared")
    expects = [plan.tool_expect for plan in plans]
    unique_expects = {item for item in expects if expects.count(item) == 1}
    for plan in plans:
        outcome = by_index[plan.index]
        blob = json.dumps(outcome.history, ensure_ascii=False)
        if outcome.language != plan.language:
            problems.append(f"caller {plan.index} spoke the wrong language")
        if plan.marker not in blob or plan.marker not in outcome.model_reply:
            problems.append(f"caller {plan.index} lost its marker")
        spoken_expectation = clean_speech(plan.tool_expect, plan.language, fragment=True)
        if spoken_expectation not in outcome.tool_reply:
            problems.append(f"caller {plan.index} tool reply missed the expected phrase")
        if outcome.memory_summary is None or plan.marker not in outcome.memory_summary:
            problems.append(f"caller {plan.index} memory did not keep its marker")
        if outcome.memory_language != plan.bcp47:
            problems.append(f"caller {plan.index} memory language did not match the call")
        for other in outcomes:
            if other.index == plan.index:
                continue
            other_blob = json.dumps(other.history, ensure_ascii=False)
            if plan.marker in other_blob or (
                other.memory_summary is not None and plan.marker in other.memory_summary
            ):
                problems.append(f"leak: marker from caller {plan.index} reached another call")
            if plan.tool_expect in unique_expects and plan.tool_expect in other_blob:
                problems.append(f"leak: tool phrase from caller {plan.index} reached another call")
    return problems


async def _barge(directory: Path, plans: tuple[CallerPlan, ...]) -> ScenarioResult:
    llm = GhostLLM()
    app = _make_app(directory, llm, load_narration=False)
    async with serve(app):
        outcomes, problems = await _run_many([drive_barge(app, plan) for plan in plans])
    typed = [item for item in outcomes if isinstance(item, BargeOutcome)]
    ghost_tokens = 0
    exact = 0
    for outcome in typed:
        expected = (
            {"role": "user", "content": outcome.model_voice},
            {"role": "assistant", "content": outcome.model_expect},
        )
        if outcome.history == expected:
            exact += 1
        else:
            problems.append(f"caller {outcome.index} history was not the trimmed reply")
        blob = json.dumps(
            {"history": outcome.history, "follow": outcome.follow_reply, "frames": outcome.frames},
            ensure_ascii=False,
        )
        if GHOST_TOKEN in blob:
            ghost_tokens += blob.count(GHOST_TOKEN)
            problems.append(f"leak: caller {outcome.index} kept a ghost resume token")
    for call in llm.calls:
        user = str(call.get("user", ""))
        if "continue" not in user.casefold():
            continue
        history_blob = json.dumps(call.get("history"), ensure_ascii=False)
        if GHOST_TOKEN in history_blob:
            ghost_tokens += 1
            problems.append("leak: a follow-up prompt was shown a ghost token")
    if len(typed) != len(plans):
        problems.append("not every barge-in caller finished")
    if exact != len(plans):
        problems.append("barge-in did not trim every history to the heard utterance")
    return _scenario(
        "barge-in",
        len(plans),
        problems,
        {
            "ghost_tokens": ghost_tokens,
            "exact_trims": exact,
            "interrupts": 5 * len(plans),
            "completed": len(typed),
        },
    )


async def _reconnect(directory: Path, plans: tuple[CallerPlan, ...]) -> ScenarioResult:
    llm = MarkedLLM()
    app = _make_app(directory, llm, load_narration=True)
    async with serve(app):
        outcomes, problems = await _run_many([drive_reconnect(app, plan) for plan in plans])
    typed = [item for item in outcomes if isinstance(item, ReconnectOutcome)]
    restored = 0
    cursor_mismatches = 0
    history_mismatches = 0
    for outcome in typed:
        matched = True
        if outcome.restored_history != outcome.saved_history:
            history_mismatches += 1
            matched = False
            problems.append(f"caller {outcome.index} history was not restored")
        if outcome.restored_language != outcome.saved_language:
            matched = False
            problems.append(f"caller {outcome.index} language was not restored")
        if outcome.snapshot_cursor != outcome.saved_cursor or outcome.saved_cursor is None:
            cursor_mismatches += 1
            matched = False
            problems.append(f"caller {outcome.index} cursor checkpoint was not restored")
        if outcome.language == "fr" and outcome.live_cursor != outcome.saved_cursor:
            cursor_mismatches += 1
            matched = False
            problems.append(f"caller {outcome.index} live cursor moved before playback resumed")
        if outcome.expected_token and outcome.expected_token not in outcome.resumed_token:
            matched = False
            problems.append(f"caller {outcome.index} resumed at the wrong sentence")
        if matched:
            restored += 1
    markers = [outcome.marker for outcome in typed]
    for outcome in typed:
        blob = json.dumps(outcome.restored_history, ensure_ascii=False)
        for marker in markers:
            if marker != outcome.marker and marker in blob:
                problems.append(f"leak: reconnect restored another caller's marker into {outcome.index}")
    if len(typed) != len(plans):
        problems.append("not every reconnect caller finished")
    if restored != len(plans):
        problems.append("reconnect did not restore every call")
    return _scenario(
        "reconnect",
        len(plans),
        problems,
        {
            "restored": restored,
            "cursor_mismatches": cursor_mismatches,
            "history_mismatches": history_mismatches,
            "completed": len(typed),
        },
    )


async def _payment(directory: Path, plans: tuple[CallerPlan, ...]) -> ScenarioResult:
    llm = MarkedLLM()
    app = _make_app(directory, llm, load_narration=False)
    async with serve(app):
        outcomes, problems = await _run_many([drive_payment(app, plan) for plan in plans])
        parent_completions = int(app.state.orchestrator.persona_completions)
    typed = [item for item in outcomes if isinstance(item, PaymentOutcome)]
    refusals = 0
    for outcome in typed:
        refusal = MONEY_REFUSALS[outcome.language]
        other = MONEY_REFUSALS["en" if outcome.language == "fr" else "fr"]
        assistant = [turn["content"] for turn in outcome.history if turn["role"] == "assistant"]
        users = [turn["content"] for turn in outcome.history if turn["role"] == "user"]
        money_text = assistant[-1] if assistant else ""
        ok = True
        if refusal not in outcome.reply or refusal not in money_text:
            ok = False
            problems.append(f"caller {outcome.index} was not refused in its language")
        if other in money_text:
            ok = False
            problems.append(f"leak: caller {outcome.index} received the other language refusal")
        if MONEY_HISTORY_PLACEHOLDER not in users:
            ok = False
            problems.append(f"caller {outcome.index} kept the payment request in history")
        if _LEAK_ACCEPTANCE in outcome.reply or outcome.persona_completions != 0:
            ok = False
            problems.append(f"caller {outcome.index} let a payment reach the persona model")
        if not outcome.text_frames or any(
            frame.get("interruptible") is not False for frame in outcome.text_frames
        ):
            ok = False
            problems.append(f"caller {outcome.index} left a payment reply interruptible")
        if ok:
            refusals += 1
    money_calls = [
        call for call in llm.calls if is_money_request(str(call.get("user", "")))
    ]
    if money_calls:
        problems.append("leak: a payment prompt was sent to the fake LLM")
    if parent_completions != 0:
        problems.append("leak: the parent persona model ran")
    if len({outcome.caller_hash for outcome in typed}) != len(typed):
        problems.append("leak: payment callers shared a hash")
    markers = [outcome.marker for outcome in typed]
    for outcome in typed:
        blob = json.dumps(outcome.history, ensure_ascii=False)
        for marker in markers:
            if marker != outcome.marker and marker in blob:
                problems.append(f"leak: payment history for caller {outcome.index} contains another marker")
    if len(typed) != len(plans):
        problems.append("not every payment caller finished")
    if refusals != len(plans):
        problems.append("payment refusal was not invariant for every caller")
    return _scenario(
        "payment",
        len(plans),
        problems,
        {
            "refusals": refusals,
            "llm_calls": len(llm.calls),
            "money_llm_calls": len(money_calls),
            "completed": len(typed),
        },
    )


async def _latency(directory: Path, plans: tuple[CallerPlan, ...]) -> ScenarioResult:
    """Time the snapshots, then the first spoken token over ``LATENCY_ROUNDS`` rounds.

    All callers of a round share one event loop, so they all wait for the whole
    round and one stall of the machine reaches every one of them. A round is
    therefore one sample: its slowest caller. The budget applies to the median
    round. A stall hits a round or two, a slower answer path raises them all.
    """

    reads, tools = _measure_snapshots(directory)
    problems: list[str] = []
    provider: list[float] = []
    slowest: list[float] = []
    for _ in range(LATENCY_ROUNDS):
        durations, tokens, errors = await _latency_round(directory, plans)
        problems.extend(errors)
        provider.extend(tokens)
        if durations:
            slowest.append(max(durations))
    read_summary = summarize(reads)
    tool_summary = summarize(tools)
    provider_summary = summarize(provider) if provider else {}
    socket_summary = summarize(slowest) if slowest else {}
    if not provider:
        problems.append("the fake LLM did not yield a token")
    if float(read_summary["max"]) >= SNAPSHOT_BUDGET_MS:
        problems.append("a snapshot read exceeded 50 ms")
    if float(tool_summary["max"]) >= SNAPSHOT_BUDGET_MS:
        problems.append("a snapshot tool read exceeded 50 ms")
    if provider and float(provider_summary["max"]) >= FIRST_TOKEN_BUDGET_MS:
        problems.append("fake-LLM first token exceeded 200 ms")
    if slowest and float(socket_summary["p50"]) >= FIRST_TOKEN_BUDGET_MS:
        problems.append("websocket first token exceeded 200 ms")
    return _scenario(
        "latency",
        len(plans),
        problems,
        {
            "snapshot_read_ms": read_summary,
            "snapshot_tool_ms": tool_summary,
            "provider_first_token_ms": provider_summary,
            "first_token_ms": socket_summary,
        },
    )


async def _latency_round(
    directory: Path,
    plans: tuple[CallerPlan, ...],
) -> tuple[list[float], list[float], list[str]]:
    """Every caller asks at once. Return socket times, model times, and problems.

    The app is new each time, so the per-caller rate limit never answers in
    place of the model. Caller memory stays in RAM: the relay saves it on the
    event loop after each answer, and on a busy CI disk that wait, up to two
    seconds, was added to every caller of the round.
    """

    llm = MarkedLLM()
    memory = SqliteMemoryStore(":memory:", ttl_seconds=86_400)
    app = _make_app(directory, llm, load_narration=False, memory=memory)
    problems: list[str] = []
    async with serve(app):
        status, health = await request_json(app, "/healthz")
        if status != 200 or health.get("fresh_count") != 4:
            problems.append("healthz did not report four fresh local snapshots")
        samples, errors = await _run_many([drive_latency(app, plan) for plan in plans])
        problems.extend(errors)
    if len(samples) != len(plans):
        problems.append("not every latency caller received a first token")
    return (
        [float(sample) for sample in samples],
        [value * 1000.0 for value in llm.first_token_s],
        problems,
    )


def _measure_snapshots(directory: Path) -> tuple[list[float], list[float]]:
    for name in SNAPSHOT_NAMES:
        read_local_snapshot(directory, name)
    get_boat_position_and_weather(snapshot_dir=str(directory))
    reads: list[float] = []
    tools: list[float] = []
    for _ in range(40):
        for name in SNAPSHOT_NAMES:
            started = time.perf_counter()
            read_local_snapshot(directory, name)
            reads.append((time.perf_counter() - started) * 1000.0)
        started = time.perf_counter()
        get_boat_position_and_weather(snapshot_dir=str(directory))
        tools.append((time.perf_counter() - started) * 1000.0)
    return reads, tools


def _scenario(
    name: str,
    callers: int,
    problems: list[str],
    metrics: dict[str, Any],
) -> ScenarioResult:
    unique: list[str] = []
    for problem in problems:
        if problem not in unique:
            unique.append(problem)
    return ScenarioResult(
        name=name,
        passed=not unique,
        callers=callers,
        problems=unique,
        metrics=metrics,
    )


__all__ = ["run_load"]
