"""Chaos fault modes: socket drop, Track 1 failure, and a slow model."""

from __future__ import annotations

from voice_ai.actions import FILLER_LINES
from voice_ai.chaos import run_slow_llm, run_tool_failure, run_websocket_drop
from voice_ai.resilience import CANNED_CAPTAIN_EN, CANNED_SOURCE


def test_websocket_drop_resumes_the_same_sentence() -> None:
    result = run_websocket_drop()
    evidence = result.evidence
    partial = evidence["partial"]
    resumed = evidence["resumed_sentence"]
    prior = evidence["prior_sentence"]
    assert result.passed
    assert result.unhandled_exceptions == 0
    assert result.in_character
    assert evidence["handled_drop"] is True
    assert evidence["dropped_mid_sentence"] is True
    assert evidence["partial_stored"] is False
    assert evidence["prior_repeated"] is False
    assert evidence["resumed_same_sentence"] is True
    assert 0 < evidence["words_sent"] < evidence["words_total"]
    assert isinstance(partial, str) and isinstance(resumed, str) and isinstance(prior, str)
    assert resumed.startswith(partial + " ")
    assert not partial.endswith(".")
    assert resumed.endswith(".")
    assert resumed != prior
    assert result.spoken.startswith("Captain speaking.")
    assert resumed in result.spoken


def test_tool_timeout_and_status_500_speak_the_captain_fallback() -> None:
    result = run_tool_failure()
    cases = result.evidence["cases"]
    by_id = {case["id"]: case for case in cases}
    assert set(by_id) == {"timeout", "status_500"}
    assert result.passed
    assert result.unhandled_exceptions == 0
    assert result.in_character
    assert result.spoken == CANNED_CAPTAIN_EN
    timeout = by_id["timeout"]
    status = by_id["status_500"]
    assert timeout["handled"] == "TimeoutError"
    assert status["handled"] == "ToolStatusError"
    assert status["status"] == 500
    for case in cases:
        assert case["passed"]
        assert case["in_character"]
        assert case["unhandled_exceptions"] == 0
        assert case["tool"] == "get_boat_position_and_weather"
        assert case["spoken"] == CANNED_CAPTAIN_EN
        assert "Captain speaking." in case["spoken"]


def test_slow_llm_speaks_filler_then_fallback() -> None:
    result = run_slow_llm()
    evidence = result.evidence
    filler = FILLER_LINES["en"][0]
    assert result.passed
    assert result.unhandled_exceptions == 0
    assert result.in_character
    assert evidence["threshold_s"] == 2.0
    assert evidence["elapsed_s"] > 2
    assert evidence["filler_at_threshold"] is False
    assert evidence["filler_above_threshold"] is True
    assert evidence["filler"] == filler
    assert evidence["fallback"] == CANNED_CAPTAIN_EN
    assert evidence["ai_source"] == CANNED_SOURCE
    assert result.spoken == f"{filler} {CANNED_CAPTAIN_EN}"
    assert result.spoken.startswith("Captain here.")
    assert "Captain speaking." in result.spoken


def test_faults_stay_in_character_without_unhandled_exceptions() -> None:
    results = (run_websocket_drop(), run_tool_failure(), run_slow_llm())
    assert tuple(item.id for item in results) == (
        "websocket_drop",
        "tool_failure",
        "slow_llm",
    )
    for result in results:
        assert result.passed
        assert result.in_character
        assert result.unhandled_exceptions == 0
        assert "traceback" not in result.spoken.casefold()
        assert "captain" in result.spoken.casefold()
