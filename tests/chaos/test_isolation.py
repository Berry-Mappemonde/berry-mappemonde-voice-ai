"""Caller A recalls three calls. Caller B and Caller C stay isolated."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from voice_ai.chaos.identity import CALLER_IDS, CHAOS_SALT, PROBE_CALLER_ID, raw_caller_ids
from voice_ai.chaos.isolation import CALL_ORDER, MEMORY_NAME, REPLAY_NAME, run_isolation
from voice_ai.resilience import hash_caller_id


def _steps(result, label: str) -> list[dict]:
    return [step for step in result.steps if step["label"] == label]


def test_caller_a_recalls_three_calls_in_order(tmp_path: Path) -> None:
    result = run_isolation(tmp_path)
    caller_a = _steps(result, "A")
    assert result.caller_a_recall
    assert result.caller_a_calls == 3
    assert len(caller_a) == 3
    assert [step["call"] for step in caller_a] == [1, 2, 3]
    assert caller_a[0]["recalled"] is False
    assert caller_a[0]["prior_summary"] is None
    assert caller_a[1]["recalled"] is True
    assert caller_a[1]["prior_summary"] == caller_a[0]["summary"]
    assert caller_a[2]["recalled"] is True
    assert caller_a[2]["prior_summary"] == caller_a[1]["summary"]
    final = caller_a[2]["summary"]
    assert "first contact" in final
    assert "second contact" in final
    assert "third contact" in final
    assert caller_a[0]["summary"] in caller_a[1]["summary"]
    assert caller_a[1]["summary"] in final
    assert [step["language"] for step in caller_a] == ["en-US", "en-US", "en-US"]
    assert [step["film"] for step in caller_a] == [
        ["departure", 0],
        ["departure", 1],
        ["departure", 2],
    ]
    assert result.deterministic
    assert result.problems == ()


def test_interleaved_callers_do_not_leak(tmp_path: Path) -> None:
    result = run_isolation(tmp_path)
    assert result.call_order == CALL_ORDER
    assert result.cross_caller_isolated
    assert result.cross_caller_leaks == 0
    caller_b = _steps(result, "B")
    caller_c = _steps(result, "C")
    assert [step["call"] for step in caller_b] == [1, 2]
    assert [step["call"] for step in caller_c] == [1, 2]
    assert caller_b[1]["prior_summary"] == caller_b[0]["summary"]
    assert caller_c[1]["prior_summary"] == caller_c[0]["summary"]
    assert [step["language"] for step in caller_b] == ["fr-FR", "fr-FR"]
    assert [step["language"] for step in caller_c] == ["en-US", "en-US"]
    topics = {"A": "departure", "B": "azores", "C": "cape"}
    for step in result.steps:
        for label, topic in topics.items():
            if label == step["label"]:
                assert topic in step["summary"]
                continue
            assert topic not in step["summary"].casefold()
            if step["prior_summary"] is not None:
                assert topic not in step["prior_summary"].casefold()
    order = [step["label"] for step in result.steps]
    assert order == ["A", "B", "A", "C", "B", "A", "C"]
    assert order.index("B") < order.index("A", 1)


def test_storage_has_no_raw_phone_or_pii(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    result = run_isolation(tmp_path)
    assert result.zero_pii
    assert result.pii_stored is False
    assert result.raw_phone_numbers_stored == 0
    assert result.record_count == 3
    assert result.findings == ()
    raw_ids = raw_caller_ids()
    logs = caplog.text
    for path in (tmp_path / MEMORY_NAME, tmp_path / REPLAY_NAME):
        blob = path.read_text(encoding="utf-8")
        assert "+" not in blob
        assert "@" not in blob
        for raw in raw_ids:
            assert raw not in blob
            assert raw not in logs
            digits = "".join(character for character in raw if character.isdigit())
            assert digits not in blob
            assert digits not in logs
    payload = json.loads((tmp_path / MEMORY_NAME).read_text(encoding="utf-8"))
    records = payload["records"]
    assert len(records) == 3
    for phone in CALLER_IDS.values():
        digest = hash_caller_id(phone, salt=CHAOS_SALT)
        assert digest in records
        assert phone not in digest
        assert PROBE_CALLER_ID not in records[digest]["summary"]
    finals = {
        label: _steps(result, label)[-1]["summary"] for label in ("A", "B", "C")
    }
    stored = {record["summary"] for record in records.values()}
    assert set(finals.values()) == stored


def test_replay_is_deterministic(tmp_path: Path) -> None:
    first = run_isolation(tmp_path / "one")
    second = run_isolation(tmp_path / "two")
    assert first.deterministic
    assert second.deterministic
    assert first.steps == second.steps
    assert first.call_order == second.call_order
    one = json.loads((tmp_path / "one" / MEMORY_NAME).read_text(encoding="utf-8"))
    two = json.loads((tmp_path / "two" / MEMORY_NAME).read_text(encoding="utf-8"))
    assert one == two
