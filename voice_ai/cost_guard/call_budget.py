"""Per-call hangup window for a requested narration length.

The effective ``max_call_seconds`` is the requested story length plus a Q&A
margin, clamped to the baseline floor and the hard ceiling. A full-voyage
request uses the ceiling and cannot go past it. An unspecified request stays
on the floor, which is the historical ``MAX_CALL_SECONDS`` baseline.

``KILL_SWITCH`` is a separate gate on the Captain process. This module does
not read it, clear it, or turn a long story into permission to keep calling.
``DAILY_CALL_MINUTES_CAP``, when set, can only shorten the window.

No socket is opened. No caller number, token, or payment is read or stored.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Literal

from voice_ai.cost_guard.config import (
    ABSOLUTE_CALL_CEILING_SECONDS,
    CALL_CEILING_SECONDS_ENV,
    CALL_QA_MARGIN_SECONDS_ENV,
    DAILY_CALL_MINUTES_CAP_ENV,
    DEFAULT_CALL_CEILING_SECONDS,
    DEFAULT_CALL_FLOOR_SECONDS,
    DEFAULT_QA_MARGIN_SECONDS,
    MAX_CALL_SECONDS_ENV,
)

logger = logging.getLogger(__name__)

_DIGITS = re.compile(r"^[0-9]+$")
_MODES = frozenset({"minutes", "full", "unspecified"})
BudgetMode = Literal["minutes", "full", "unspecified"]


@dataclass(frozen=True, slots=True)
class CallBudget:
    """Effective hangup for one call, and the bounds that produced it."""

    max_call_seconds: int
    mode: BudgetMode
    requested_story_seconds: int | None
    qa_margin_seconds: int
    floor_seconds: int
    ceiling_seconds: int
    daily_cap_seconds: int | None = None

    def __post_init__(self) -> None:
        if self.mode not in _MODES:
            raise ValueError("duration mode must be minutes, full, or unspecified")
        if self.max_call_seconds < 1:
            raise ValueError("max_call_seconds must be a positive integer")
        if self.ceiling_seconds > ABSOLUTE_CALL_CEILING_SECONDS:
            raise ValueError("ceiling_seconds exceeds the hard call ceiling")
        if self.max_call_seconds > self.ceiling_seconds:
            raise ValueError("max_call_seconds exceeds the call ceiling")


def resolve_call_budget(
    requested: object | None = None,
    *,
    requested_story_seconds: int | None = None,
    target_minutes: int | None = None,
    mode: str | None = None,
    qa_margin_seconds: int | None = None,
    floor_seconds: int | None = None,
    ceiling_seconds: int | None = None,
    daily_cap_minutes: int | None = None,
) -> CallBudget:
    """Return the clamped per-call hangup for a requested narration length.

    ``requested`` may be any object with ``mode``, ``target_minutes``, and
    ``target_seconds`` (the routing ``RequestedDuration``). Explicit keyword
    arguments override that object. Omitted bounds come from the environment,
    then from :mod:`voice_ai.cost_guard.config`.
    """

    floor, ceiling = _bounds(floor_seconds, ceiling_seconds)
    margin = _margin(qa_margin_seconds)
    chosen, story = _request(
        requested,
        requested_story_seconds=requested_story_seconds,
        target_minutes=target_minutes,
        mode=mode,
    )
    if chosen == "full":
        raw = ceiling
    elif chosen == "unspecified":
        raw = floor
    else:
        raw = story + margin
    window = min(ceiling, max(floor, raw))
    daily = _daily_cap_seconds(daily_cap_minutes)
    if daily is not None:
        window = min(window, daily)
    if window < 1:
        raise ValueError("max_call_seconds must be a positive integer")
    return CallBudget(
        max_call_seconds=window,
        mode=chosen,
        requested_story_seconds=story if chosen == "minutes" else None,
        qa_margin_seconds=margin,
        floor_seconds=floor,
        ceiling_seconds=ceiling,
        daily_cap_seconds=daily,
    )


def effective_max_call_seconds(
    requested: object | None = None,
    *,
    requested_story_seconds: int | None = None,
    target_minutes: int | None = None,
    mode: str | None = None,
    qa_margin_seconds: int | None = None,
    floor_seconds: int | None = None,
    ceiling_seconds: int | None = None,
    daily_cap_minutes: int | None = None,
) -> int:
    """Return only the clamped ``max_call_seconds`` for one call."""

    return resolve_call_budget(
        requested,
        requested_story_seconds=requested_story_seconds,
        target_minutes=target_minutes,
        mode=mode,
        qa_margin_seconds=qa_margin_seconds,
        floor_seconds=floor_seconds,
        ceiling_seconds=ceiling_seconds,
        daily_cap_minutes=daily_cap_minutes,
    ).max_call_seconds


def _bounds(floor_seconds: int | None, ceiling_seconds: int | None) -> tuple[int, int]:
    floor = _pick_floor(floor_seconds)
    ceiling = _pick_ceiling(ceiling_seconds)
    floor = min(floor, ABSOLUTE_CALL_CEILING_SECONDS)
    ceiling = min(ceiling, ABSOLUTE_CALL_CEILING_SECONDS)
    if ceiling < floor:
        if floor_seconds is not None and ceiling_seconds is not None:
            raise ValueError("ceiling_seconds cannot be below floor_seconds")
        logger.warning("call budget ceiling is below the floor; using the hard ceiling")
        ceiling = ABSOLUTE_CALL_CEILING_SECONDS
        floor = min(floor, ceiling)
    return floor, ceiling


def _pick_floor(explicit: int | None) -> int:
    if explicit is not None:
        return _require_positive(explicit, "floor_seconds")
    env = _optional_env_int(MAX_CALL_SECONDS_ENV, minimum=1)
    if env is None:
        return DEFAULT_CALL_FLOOR_SECONDS
    return env


def _pick_ceiling(explicit: int | None) -> int:
    if explicit is not None:
        return _require_positive(explicit, "ceiling_seconds")
    env = _optional_env_int(CALL_CEILING_SECONDS_ENV, minimum=1)
    if env is None:
        return DEFAULT_CALL_CEILING_SECONDS
    if env > ABSOLUTE_CALL_CEILING_SECONDS:
        logger.warning("%s exceeds the hard call ceiling", CALL_CEILING_SECONDS_ENV)
    return env


def _margin(explicit: int | None) -> int:
    if explicit is not None:
        return _require_non_negative(explicit, "qa_margin_seconds")
    env = _optional_env_int(CALL_QA_MARGIN_SECONDS_ENV, minimum=0)
    if env is None:
        return DEFAULT_QA_MARGIN_SECONDS
    return env


def _daily_cap_seconds(explicit: int | None) -> int | None:
    if explicit is not None:
        minutes = _require_positive(explicit, "daily_cap_minutes")
    else:
        minutes = _optional_env_int(DAILY_CALL_MINUTES_CAP_ENV, minimum=1)
    if minutes is None:
        return None
    return minutes * 60


def _request(
    requested: object | None,
    *,
    requested_story_seconds: int | None,
    target_minutes: int | None,
    mode: str | None,
) -> tuple[BudgetMode, int]:
    chosen = _choose_mode(
        requested,
        requested_story_seconds=requested_story_seconds,
        target_minutes=target_minutes,
        mode=mode,
    )
    if chosen == "full":
        return "full", 0
    if chosen == "unspecified":
        return "unspecified", 0
    seconds = _story_seconds(
        requested,
        requested_story_seconds=requested_story_seconds,
        target_minutes=target_minutes,
    )
    if seconds < 1:
        if mode == "minutes":
            raise ValueError("minutes mode requires a positive story length")
        return "unspecified", 0
    return "minutes", seconds


def _choose_mode(
    requested: object | None,
    *,
    requested_story_seconds: int | None,
    target_minutes: int | None,
    mode: str | None,
) -> str:
    if mode is not None:
        if mode not in _MODES:
            raise ValueError("duration mode must be minutes, full, or unspecified")
        return mode
    if target_minutes is not None or requested_story_seconds is not None:
        return "minutes"
    if requested is None:
        return "unspecified"
    view_mode = getattr(requested, "mode", None)
    if view_mode not in _MODES:
        raise ValueError("requested duration must have a mode")
    return view_mode


def _story_seconds(
    requested: object | None,
    *,
    requested_story_seconds: int | None,
    target_minutes: int | None,
) -> int:
    if requested_story_seconds is not None:
        return _require_non_negative(requested_story_seconds, "requested_story_seconds")
    if target_minutes is not None:
        return _require_positive(target_minutes, "target_minutes") * 60
    if requested is None:
        raise ValueError("minutes mode requires target_minutes or requested_story_seconds")
    seconds = getattr(requested, "target_seconds", None)
    if seconds is not None:
        return _require_non_negative(seconds, "target_seconds")
    minutes = getattr(requested, "target_minutes", None)
    if minutes is not None:
        return _require_positive(minutes, "target_minutes") * 60
    raise ValueError("minutes mode requires target_minutes or requested_story_seconds")


def _optional_env_int(name: str, *, minimum: int) -> int | None:
    raw = os.environ.get(name)
    if raw is None:
        return None
    text = raw.strip()
    if text == "":
        return None
    if _DIGITS.fullmatch(text) is None:
        logger.warning("%s must be an integer", name)
        return None
    try:
        value = int(text)
        # Match the Captain process: a magnitude that does not fit in a
        # float is unusable, not a request for the longest call.
        float(value)
    except (ValueError, OverflowError):
        logger.warning("%s must be an integer", name)
        return None
    if value < minimum:
        logger.warning("%s is below the minimum", name)
        return None
    return value


def _require_positive(value: int, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def _require_non_negative(value: int, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label} must be a non-negative integer")
    return value
