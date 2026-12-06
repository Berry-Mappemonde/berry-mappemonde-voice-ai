"""Dynamic per-call hangup from a requested narration length.

The window is story seconds plus the Q&A margin, clamped to the baseline
floor and the hard ceiling. A full voyage stops at the ceiling. An unnamed
length stays on the floor. The daily minute cap can only shorten a call,
and ``KILL_SWITCH`` stays a separate gate.
"""

from __future__ import annotations

import ast
import logging
from pathlib import Path

import pytest

from voice_ai.app.llm import DEFAULT_GEMINI_MODEL
from voice_ai.cost_guard import (
    CallBudget,
    effective_max_call_seconds,
    resolve_call_budget,
)
from voice_ai.cost_guard.call_budget import resolve_call_budget as resolve_direct
from voice_ai.cost_guard.config import (
    ABSOLUTE_CALL_CEILING_SECONDS,
    CALL_CEILING_SECONDS_ENV,
    CALL_QA_MARGIN_SECONDS_ENV,
    DAILY_CALL_MINUTES_CAP_ENV,
    DEFAULT_CALL_CEILING_SECONDS,
    DEFAULT_CALL_FLOOR_SECONDS,
    DEFAULT_QA_MARGIN_SECONDS,
    FRENCH_FILM_WORDS,
    FULL_NARRATION_SECONDS,
    MAX_CALL_SECONDS_ENV,
    NARRATION_WORDS_PER_MINUTE,
)
from voice_ai.orchestrator.app import _DEFAULT_MAX_CALL_SECONDS, _call_block_reason
from voice_ai.orchestrator.routing import SHORT_VERSION_MINUTES, requested_duration

ROOT = Path(__file__).resolve().parents[2]
BUDGET = ROOT / "voice_ai" / "cost_guard" / "call_budget.py"
_BUDGET_ENV = (
    MAX_CALL_SECONDS_ENV,
    CALL_CEILING_SECONDS_ENV,
    CALL_QA_MARGIN_SECONDS_ENV,
    DAILY_CALL_MINUTES_CAP_ENV,
    "KILL_SWITCH",
)


@pytest.fixture(autouse=True)
def _quiet_budget_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _BUDGET_ENV:
        monkeypatch.delenv(name, raising=False)


def test_ceiling_is_the_french_film_plus_the_qa_margin() -> None:
    seconds = (FRENCH_FILM_WORDS * 60 + NARRATION_WORDS_PER_MINUTE - 1) // NARRATION_WORDS_PER_MINUTE
    assert FRENCH_FILM_WORDS == 1793
    assert NARRATION_WORDS_PER_MINUTE == 145
    assert seconds == FULL_NARRATION_SECONDS == 742
    assert DEFAULT_QA_MARGIN_SECONDS == 180
    assert DEFAULT_CALL_FLOOR_SECONDS == 900
    assert FULL_NARRATION_SECONDS <= DEFAULT_CALL_FLOOR_SECONDS < ABSOLUTE_CALL_CEILING_SECONDS
    assert DEFAULT_CALL_FLOOR_SECONDS == _DEFAULT_MAX_CALL_SECONDS
    assert (
        ABSOLUTE_CALL_CEILING_SECONDS
        == DEFAULT_CALL_CEILING_SECONDS
        == seconds + DEFAULT_QA_MARGIN_SECONDS
        == 922
    )


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [
        (1, 900),
        (2, 900),
        (3, 900),
        (5, 900),
        (10, 900),
        (15, 922),
    ],
)
def test_minute_requests_add_the_margin_and_clamp(minutes: int, expected: int) -> None:
    budget = resolve_call_budget(target_minutes=minutes)
    raw = minutes * 60 + DEFAULT_QA_MARGIN_SECONDS
    assert budget.mode == "minutes"
    assert budget.requested_story_seconds == minutes * 60
    assert budget.qa_margin_seconds == DEFAULT_QA_MARGIN_SECONDS
    assert budget.floor_seconds == DEFAULT_CALL_FLOOR_SECONDS
    assert budget.ceiling_seconds == ABSOLUTE_CALL_CEILING_SECONDS
    assert budget.max_call_seconds == min(
        ABSOLUTE_CALL_CEILING_SECONDS,
        max(DEFAULT_CALL_FLOOR_SECONDS, raw),
    )
    assert budget.max_call_seconds == expected
    assert effective_max_call_seconds(target_minutes=minutes) == expected
    assert DEFAULT_CALL_FLOOR_SECONDS <= budget.max_call_seconds <= budget.ceiling_seconds


def test_story_seconds_match_target_minutes() -> None:
    budget = resolve_call_budget(requested_story_seconds=5 * 60)
    assert budget.mode == "minutes"
    assert budget.requested_story_seconds == 300
    assert budget.max_call_seconds == 900


def test_unspecified_stays_on_the_baseline_floor() -> None:
    budget = resolve_call_budget()
    assert budget.mode == "unspecified"
    assert budget.requested_story_seconds is None
    assert budget.qa_margin_seconds == DEFAULT_QA_MARGIN_SECONDS
    assert budget.max_call_seconds == DEFAULT_CALL_FLOOR_SECONDS
    widened = resolve_call_budget(qa_margin_seconds=400)
    assert widened.mode == "unspecified"
    assert widened.max_call_seconds == DEFAULT_CALL_FLOOR_SECONDS


def test_full_story_uses_the_ceiling_and_cannot_pass_it() -> None:
    budget = resolve_call_budget(mode="full", target_minutes=10, requested_story_seconds=10_000)
    assert budget.mode == "full"
    assert budget.requested_story_seconds is None
    assert budget.max_call_seconds == ABSOLUTE_CALL_CEILING_SECONDS
    assert budget.ceiling_seconds == ABSOLUTE_CALL_CEILING_SECONDS
    lowered = resolve_call_budget(mode="full", ceiling_seconds=910)
    assert lowered.max_call_seconds == 910
    assert lowered.ceiling_seconds == 910


def test_explicit_ceiling_above_the_hard_cap_is_lowered() -> None:
    budget = resolve_call_budget(mode="full", ceiling_seconds=5_000)
    assert budget.ceiling_seconds == ABSOLUTE_CALL_CEILING_SECONDS
    assert budget.max_call_seconds == ABSOLUTE_CALL_CEILING_SECONDS


def test_routing_duration_feeds_the_call_budget() -> None:
    ten = requested_duration("Raconte le voyage en 10 minutes.")
    ten_budget = resolve_call_budget(ten)
    assert ten.mode == "minutes"
    assert ten.target_minutes == 10
    assert ten_budget.max_call_seconds == min(
        ABSOLUTE_CALL_CEILING_SECONDS,
        max(DEFAULT_CALL_FLOOR_SECONDS, 10 * 60 + DEFAULT_QA_MARGIN_SECONDS),
    )

    full = requested_duration("Je veux la version intégrale.")
    assert resolve_call_budget(full).max_call_seconds == ABSOLUTE_CALL_CEILING_SECONDS

    short = requested_duration("short version")
    assert short.target_minutes == SHORT_VERSION_MINUTES == 2
    short_budget = resolve_call_budget(short)
    assert short_budget.requested_story_seconds == 120
    assert short_budget.max_call_seconds == DEFAULT_CALL_FLOOR_SECONDS

    assert resolve_direct(requested_duration("in 3 minutes")).max_call_seconds == min(
        ABSOLUTE_CALL_CEILING_SECONDS,
        max(DEFAULT_CALL_FLOOR_SECONDS, 3 * 60 + DEFAULT_QA_MARGIN_SECONDS),
    )
    assert isinstance(ten_budget, CallBudget)


def test_max_call_seconds_env_is_the_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(MAX_CALL_SECONDS_ENV, "420")
    unspecified = resolve_call_budget()
    assert unspecified.floor_seconds == 420
    assert unspecified.max_call_seconds == 420
    short = resolve_call_budget(target_minutes=2)
    assert short.max_call_seconds == 420

    monkeypatch.setenv(MAX_CALL_SECONDS_ENV, "10000")
    capped = resolve_call_budget()
    assert capped.floor_seconds == ABSOLUTE_CALL_CEILING_SECONDS
    assert capped.max_call_seconds == ABSOLUTE_CALL_CEILING_SECONDS


@pytest.mark.parametrize("raw", ["", "1.5", "0", "-1", "nope", "9" * 310])
def test_unusable_max_call_seconds_keeps_the_baseline(
    monkeypatch: pytest.MonkeyPatch,
    raw: str,
) -> None:
    monkeypatch.setenv(MAX_CALL_SECONDS_ENV, raw)
    budget = resolve_call_budget()
    assert budget.floor_seconds == DEFAULT_CALL_FLOOR_SECONDS
    assert budget.max_call_seconds == DEFAULT_CALL_FLOOR_SECONDS


def test_ceiling_env_can_lower_but_not_raise(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv(CALL_CEILING_SECONDS_ENV, "910")
    lowered = resolve_call_budget(mode="full")
    fifteen = resolve_call_budget(target_minutes=15)
    ten = resolve_call_budget(target_minutes=10)
    assert lowered.max_call_seconds == 910
    assert fifteen.max_call_seconds == 910
    assert ten.max_call_seconds == DEFAULT_CALL_FLOOR_SECONDS
    assert ten.max_call_seconds <= ABSOLUTE_CALL_CEILING_SECONDS

    monkeypatch.setenv(CALL_CEILING_SECONDS_ENV, "99999")
    with caplog.at_level(logging.WARNING):
        raised = resolve_call_budget(mode="full")
    assert raised.max_call_seconds == ABSOLUTE_CALL_CEILING_SECONDS
    assert raised.ceiling_seconds == ABSOLUTE_CALL_CEILING_SECONDS
    assert "99999" not in caplog.text


def test_ceiling_env_below_the_floor_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CALL_CEILING_SECONDS_ENV, "50")
    budget = resolve_call_budget(mode="full")
    assert budget.floor_seconds == DEFAULT_CALL_FLOOR_SECONDS
    assert budget.ceiling_seconds == ABSOLUTE_CALL_CEILING_SECONDS
    assert budget.max_call_seconds == ABSOLUTE_CALL_CEILING_SECONDS


def test_margin_env_changes_only_named_lengths(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CALL_QA_MARGIN_SECONDS_ENV, "0")
    monkeypatch.setenv(MAX_CALL_SECONDS_ENV, "60")
    assert resolve_call_budget().max_call_seconds == 60
    assert resolve_call_budget(target_minutes=2).max_call_seconds == 120
    assert resolve_call_budget(target_minutes=10).max_call_seconds == 600


def test_daily_cap_can_only_shorten(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(DAILY_CALL_MINUTES_CAP_ENV, "4")
    full = resolve_call_budget(mode="full")
    ten = resolve_call_budget(target_minutes=10)
    unnamed = resolve_call_budget()
    assert full.daily_cap_seconds == 240
    assert full.max_call_seconds == 240
    assert ten.max_call_seconds == 240
    assert unnamed.max_call_seconds == 240
    assert full.max_call_seconds <= ABSOLUTE_CALL_CEILING_SECONDS

    monkeypatch.setenv(DAILY_CALL_MINUTES_CAP_ENV, "nope")
    assert resolve_call_budget(mode="full").max_call_seconds == ABSOLUTE_CALL_CEILING_SECONDS
    assert resolve_call_budget(mode="full").daily_cap_seconds is None


def test_explicit_daily_cap_overrides_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(DAILY_CALL_MINUTES_CAP_ENV, "4")
    budget = resolve_call_budget(mode="full", daily_cap_minutes=8)
    assert budget.daily_cap_seconds == 480
    assert budget.max_call_seconds == 480


def test_kill_switch_stays_a_separate_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KILL_SWITCH", "true")
    assert _call_block_reason(None) == "KILL_SWITCH is enabled"
    assert resolve_call_budget().max_call_seconds == 900
    budget = resolve_call_budget(mode="full")
    assert budget.max_call_seconds == ABSOLUTE_CALL_CEILING_SECONDS
    monkeypatch.setenv("KILL_SWITCH", "false")
    assert _call_block_reason(None) == "cost guard is unconfigured"
    assert resolve_call_budget(mode="full").max_call_seconds == ABSOLUTE_CALL_CEILING_SECONDS


def test_gemini_model_default_is_untouched() -> None:
    source = (ROOT / "voice_ai" / "app" / "llm.py").read_text(encoding="utf-8")
    assert DEFAULT_GEMINI_MODEL == "gemini-3.5-flash-lite"
    assert 'DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"' in source


@pytest.mark.parametrize(
    "kwargs",
    [
        {"target_minutes": 0},
        {"target_minutes": -2},
        {"target_minutes": True},
        {"requested_story_seconds": -1},
        {"requested_story_seconds": True},
        {"mode": "later"},
        {"qa_margin_seconds": -1},
        {"floor_seconds": 0},
        {"floor_seconds": False},
        {"ceiling_seconds": True},
        {"daily_cap_minutes": 0},
        {"floor_seconds": 400, "ceiling_seconds": 200},
        {"mode": "minutes", "requested_story_seconds": 0},
    ],
)
def test_bad_bounds_are_rejected(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        resolve_call_budget(**kwargs)  # type: ignore[arg-type]


def test_call_budget_module_stays_offline() -> None:
    tree = ast.parse(BUDGET.read_text(encoding="utf-8"))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.append(node.module)
    assert "voice_ai.orchestrator" not in modules
    assert all(not name.split(".", 1)[0] in {"httpx", "requests", "socket", "urllib"} for name in modules)
    text = BUDGET.read_text(encoding="utf-8").lower()
    assert "http://" not in text
    assert "https://" not in text
    assert "naviguide.fr" not in text
    assert "blueintelligence.online" not in text
