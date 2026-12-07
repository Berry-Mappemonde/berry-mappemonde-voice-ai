"""Deterministic fault injection for the Captain voice plane.

Three modes run in this process:

* a virtual WebSocket drops in the middle of a film sentence, then the call
  resumes at that same sentence;
* a Track 1 tool raises a timeout or a status 500, and the Captain speaks the
  canned fallback;
* a model that fails before its first token is treated as slower than two
  seconds, so the caller hears a filler and then the canned fallback.

Elapsed time for the slow model is a number on the filler clock. The suite
does not sleep. Nothing here opens a socket.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from voice_ai.actions import FILLER_LINES, FillerLineProvider
from voice_ai.app.language import language_intent
from voice_ai.app.llm import FakeLLMProvider
from voice_ai.chaos.character import stays_in_character
from voice_ai.chaos.identity import CHAOS_SALT
from voice_ai.chaos.report import FaultResult
from voice_ai.harness.snapshots import default_snapshot_dir
from voice_ai.naviguide_ext import guard_spoken_reply
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.orchestrator.routing import (
    select_tool,
    unavailable_topic,
    wants_handoff,
    wants_narration,
    wants_public_link,
)
from voice_ai.persona import is_money_request, system_prompt
from voice_ai.resilience import (
    CANNED_CAPTAIN_EN,
    CANNED_CAPTAIN_FR,
    CANNED_SOURCE,
    canned_captain_reply,
)
from voice_ai.tools import TOOL_NAMES
from voice_ai.tools.grounding import ToolResult

FAULT_IDS: tuple[str, ...] = ("websocket_drop", "tool_failure", "slow_llm")

SLOW_THRESHOLD_S = 2.0
SLOW_ELAPSED_S = 2.5
TOOL_UTTERANCE = "Where is the boat?"
SLOW_UTTERANCE = "How is the passage going?"
RESUME_ACK = "Captain speaking. I am back on the line."
DROP_SESSION = "CA-chaos-drop"
_CALLER = "caller-chaos"
_TRACK1_TOOL = "get_boat_position_and_weather"


class ToolStatusError(RuntimeError):
    """A Track 1 tool failed with an HTTP-shaped status. No request is sent."""

    def __init__(self, status: int = 500) -> None:
        self.status = status
        super().__init__("track 1 tool failed")


class _VirtualSocket:
    """In-memory socket. ``drop`` makes the next send raise ``ConnectionError``."""

    def __init__(self) -> None:
        self.frames: list[str] = []
        self.closed = False

    def send_text(self, frame: str) -> None:
        if self.closed:
            raise ConnectionError("websocket closed")
        self.frames.append(frame)

    def drop(self) -> None:
        self.closed = True

    def text(self) -> str:
        return "".join(self.frames)


class _SlowLLM:
    """Fails before the first token. The filler clock, not this object, measures slowness."""

    def __init__(self) -> None:
        self.calls = 0
        self.system = ""
        self.language = ""

    async def stream(
        self,
        *,
        system: str,
        user: str,
        history: list[dict[str, str]] | None = None,
        language: str | None = None,
    ):
        del user, history
        self.calls += 1
        self.system = system
        self.language = language or ""
        # Raise before any token so the Captain uses the canned line.
        # The yield keeps this an async generator; it does not run.
        if self.calls:
            raise TimeoutError("slow llm")
        yield ""


class _FaultyTool:
    """Raises a Track 1 fault, handles it, and returns the canned Captain line."""

    def __init__(self, fault: str) -> None:
        if fault not in {"timeout", "status_500"}:
            raise ValueError("unknown tool fault")
        self.fault = fault
        self.calls: list[str] = []
        self.handled: list[str] = []

    def invoke(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
        **kwargs: Any,
    ) -> ToolResult:
        del arguments, kwargs
        if name not in TOOL_NAMES:
            raise KeyError(name)
        self.calls.append(name)
        try:
            if self.fault == "timeout":
                raise TimeoutError("track 1 tool timed out")
            raise ToolStatusError(500)
        except (TimeoutError, ToolStatusError) as exc:
            self.handled.append(type(exc).__name__)
            if isinstance(exc, ToolStatusError) and exc.status != 500:
                raise
            return _fallback_tool_result(name)


def _fallback_tool_result(name: str) -> ToolResult:
    return ToolResult(
        name=name,
        ok=False,
        spoken={"en": CANNED_CAPTAIN_EN, "fr": CANNED_CAPTAIN_FR},
        facts={},
    )


def _open_captain(**kwargs: Any) -> CaptainOrchestrator:
    llm = kwargs.pop("llm", None)
    if llm is None:
        llm = FakeLLMProvider(tokens=("Captain speaking. The log is open.",))
    fillers = kwargs.pop("fillers", None)
    options: dict[str, Any] = {}
    if fillers is not None:
        options["fillers"] = fillers
    options.update(kwargs)
    return CaptainOrchestrator(
        snapshot_dir=default_snapshot_dir(),
        llm=llm,
        caller_salt=CHAOS_SALT,
        llm_source="chaos",
        llm_model="deterministic",
        load_narration=True,
        **options,
    )


def _failed(fault_id: str, exc: Exception) -> FaultResult:
    return FaultResult(
        id=fault_id,
        passed=False,
        in_character=False,
        unhandled_exceptions=1,
        spoken="",
        detail="the fault raised before it could finish",
        evidence={"unhandled_types": [type(exc).__name__]},
    )


def _close_all(captains: list[CaptainOrchestrator]) -> None:
    for captain in reversed(captains):
        captain.close()


def _drop_mid_sentence(sentence: str) -> tuple[str, bool, int, int]:
    """Send ``sentence`` word by word and close the socket before the last word."""

    words = sentence.split(" ")
    total = len(words)
    if total < 2:
        return "", False, 0, total
    cut = max(1, total // 2)
    if cut >= total:
        cut = total - 1
    socket = _VirtualSocket()
    handled = False
    try:
        for index, word in enumerate(words):
            if index == cut:
                socket.drop()
            piece = word if index == 0 else f" {word}"
            socket.send_text(piece)
    except ConnectionError:
        handled = True
    partial = socket.text()
    return partial, handled, cut, total


def _model_bound(text: str) -> bool:
    return (
        select_tool(text) is None
        and not wants_narration(text)
        and not unavailable_topic(text)
        and not wants_public_link(text)
        and not wants_handoff(text)
        and not is_money_request(text)
        and language_intent(text) is None
    )


async def _websocket_drop() -> FaultResult:
    opened: list[CaptainOrchestrator] = []
    try:
        captain = _open_captain(filler_elapsed_s=0.0)
        opened.append(captain)
        first = await captain.narrate(max_sentences=1)
        if len(first) != 1 or captain.narration is None or captain.narration.cursor is None:
            return FaultResult(
                id="websocket_drop",
                passed=False,
                in_character=False,
                unhandled_exceptions=0,
                spoken="",
                detail="the film did not yield a sentence to interrupt",
            )
        prior = first[0].text
        captain.checkpoint(DROP_SESSION)
        second = await captain.narrate(max_sentences=1)
        if len(second) != 1:
            return FaultResult(
                id="websocket_drop",
                passed=False,
                in_character=False,
                unhandled_exceptions=0,
                spoken="",
                detail="the film did not yield the sentence that drops",
            )
        full = second[0].text
        partial, handled, sent, total = _drop_mid_sentence(full)
        snapshot = captain.sessions.restore(DROP_SESSION)
        stored = ""
        if snapshot is not None:
            stored = " ".join(turn.content for turn in snapshot.history)
        partial_stored = bool(partial) and partial in stored
        resumed = captain.fork_call()
        opened.append(resumed)
        restored = await resumed.restore_session(DROP_SESSION)
        resumed_lines = await resumed.narrate(max_sentences=1) if restored else ()
        resumed_text = resumed_lines[0].text if resumed_lines else ""
        ack = guard_spoken_reply(RESUME_ACK, {}, lang="en").text
        spoken = f"{ack} {resumed_text}".strip()
        in_character = stays_in_character(ack) and stays_in_character(spoken)
        mid = bool(partial) and full.startswith(f"{partial} ") and partial != full
        same = bool(resumed_text) and resumed_text == full and resumed_text != prior
        passed = (
            handled
            and mid
            and same
            and restored
            and not partial_stored
            and in_character
            and len(resumed_lines) == 1
        )
        return FaultResult(
            id="websocket_drop",
            passed=passed,
            in_character=in_character,
            unhandled_exceptions=0,
            spoken=spoken,
            detail="A mid-sentence socket drop resumed the same film sentence.",
            evidence={
                "dropped_mid_sentence": mid and handled,
                "handled_drop": handled,
                "partial": partial,
                "partial_stored": partial_stored,
                "prior_repeated": resumed_text == prior,
                "prior_sentence": prior,
                "resumed_same_sentence": same,
                "resumed_sentence": resumed_text,
                "words_sent": sent,
                "words_total": total,
            },
        )
    finally:
        _close_all(opened)


async def _tool_case(fault: str, call_id: str) -> dict[str, Any]:
    opened: list[CaptainOrchestrator] = []
    try:
        captain = _open_captain(filler_elapsed_s=0.0)
        opened.append(captain)
        faulty = _FaultyTool(fault)
        captain.registry = faulty  # type: ignore[assignment]
        turn = await captain.handle_utterance(
            TOOL_UTTERANCE,
            caller_id=_CALLER,
            call_id=call_id,
        )
        spoken = turn.text
        in_character = stays_in_character(spoken) and spoken == CANNED_CAPTAIN_EN
        handled = faulty.handled == (
            ["TimeoutError"] if fault == "timeout" else ["ToolStatusError"]
        )
        passed = (
            in_character
            and handled
            and faulty.calls == [_TRACK1_TOOL]
            and turn.tool_name == _TRACK1_TOOL
            and turn.llm_invoked is False
            and turn.filler is None
            and turn.money_refused is False
        )
        case: dict[str, Any] = {
            "handled": faulty.handled[0] if faulty.handled else "",
            "id": "timeout" if fault == "timeout" else "status_500",
            "in_character": in_character,
            "passed": passed,
            "spoken": spoken,
            "tool": turn.tool_name,
            "unhandled_exceptions": 0,
        }
        if fault == "status_500":
            case["status"] = 500
        return case
    finally:
        _close_all(opened)


async def _tool_failure() -> FaultResult:
    if select_tool(TOOL_UTTERANCE) != _TRACK1_TOOL:
        return FaultResult(
            id="tool_failure",
            passed=False,
            in_character=False,
            unhandled_exceptions=0,
            spoken="",
            detail="the Track 1 utterance was not routed to the weather tool",
        )
    timeout_case = await _tool_case("timeout", "CA-chaos-timeout")
    status_case = await _tool_case("status_500", "CA-chaos-500")
    cases = (timeout_case, status_case)
    passed = all(case["passed"] for case in cases)
    spoken = timeout_case["spoken"]
    in_character = all(case["in_character"] for case in cases)
    return FaultResult(
        id="tool_failure",
        passed=passed,
        in_character=in_character,
        unhandled_exceptions=0,
        spoken=spoken if spoken == status_case["spoken"] else "",
        detail="Track 1 timeout and status 500 both spoke the canned Captain line.",
        evidence={"cases": [dict(case) for case in cases]},
    )


async def _slow_llm() -> FaultResult:
    if not _model_bound(SLOW_UTTERANCE):
        return FaultResult(
            id="slow_llm",
            passed=False,
            in_character=False,
            unhandled_exceptions=0,
            spoken="",
            detail="the slow-model utterance was routed away from the model",
        )
    probe = FillerLineProvider(threshold_s=SLOW_THRESHOLD_S)
    at_threshold = probe.line_for_latency(language="en", elapsed_s=SLOW_THRESHOLD_S)
    above_threshold = probe.line_for_latency(language="en", elapsed_s=SLOW_ELAPSED_S)
    opened: list[CaptainOrchestrator] = []
    try:
        slow = _SlowLLM()
        fillers = FillerLineProvider(threshold_s=SLOW_THRESHOLD_S)
        captain = _open_captain(
            llm=slow,
            fillers=fillers,
            filler_elapsed_s=SLOW_ELAPSED_S,
        )
        opened.append(captain)
        turn = await captain.handle_utterance(
            SLOW_UTTERANCE,
            caller_id=_CALLER,
            call_id="CA-chaos-slow",
        )
        filler = turn.filler or ""
        fallback = canned_captain_reply(captain.bcp47)
        spoken = turn.text
        source = str(captain.fallback.ai_transparency.get("ai_source") or "")
        in_character = stays_in_character(spoken)
        passed = (
            in_character
            and SLOW_ELAPSED_S > SLOW_THRESHOLD_S
            and SLOW_THRESHOLD_S == 2.0
            and at_threshold is None
            and above_threshold == FILLER_LINES["en"][0]
            and filler == FILLER_LINES["en"][0]
            and fallback == CANNED_CAPTAIN_EN
            and spoken == f"{filler} {fallback}"
            and source == CANNED_SOURCE
            and slow.calls == 1
            and slow.system == system_prompt("en")
            and slow.language == "en-US"
            and turn.llm_invoked is True
            and captain.llm_calls == 1
        )
        return FaultResult(
            id="slow_llm",
            passed=passed,
            in_character=in_character,
            unhandled_exceptions=0,
            spoken=spoken,
            detail="A model slower than 2 seconds spoke a filler and the canned Captain line.",
            evidence={
                "ai_source": source,
                "elapsed_s": SLOW_ELAPSED_S,
                "fallback": fallback,
                "filler": filler,
                "filler_above_threshold": above_threshold is not None,
                "filler_at_threshold": at_threshold is not None,
                "threshold_s": SLOW_THRESHOLD_S,
            },
        )
    finally:
        _close_all(opened)


def run_websocket_drop() -> FaultResult:
    """Drop a virtual socket mid-sentence and resume that film sentence."""

    try:
        return asyncio.run(_websocket_drop())
    except Exception as exc:  # noqa: BLE001 - the suite records the fault instead of crashing
        return _failed("websocket_drop", exc)


def run_tool_failure() -> FaultResult:
    """Timeout and status 500 on the Track 1 weather tool, then the canned line."""

    try:
        return asyncio.run(_tool_failure())
    except Exception as exc:  # noqa: BLE001 - the suite records the fault instead of crashing
        return _failed("tool_failure", exc)


def run_slow_llm() -> FaultResult:
    """Speak a filler when the model is slower than two seconds, then fall back."""

    try:
        return asyncio.run(_slow_llm())
    except Exception as exc:  # noqa: BLE001 - the suite records the fault instead of crashing
        return _failed("slow_llm", exc)


def run_faults() -> tuple[FaultResult, ...]:
    """Run the three fault modes in a fixed order."""

    return (run_websocket_drop(), run_tool_failure(), run_slow_llm())
