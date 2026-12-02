"""ForgettableStore deletion, TTL, and hashed audit events with no raw PII."""

from __future__ import annotations

import json
import logging

import pytest

from voice_ai.compliance.consent import (
    ConsentPolicyManager,
    ForgettableStore,
    InMemoryForgettableStore,
    handle_opt_out,
    require_caller_hash,
)
from voice_ai.resilience.caller_hash import hash_caller_id

PHONE = "+1 555 555 0199"
OTHER_PHONE = "+33 6 12 34 56 78"
NAME = "Jane Doe"


class ManualClock:
    """Deterministic clock. Tests move ``now`` forward."""

    def __init__(self, now: float = 1_700_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class BoomStore:
    """Store whose failure text includes a phone number. The hook must not log it."""

    def forget(self, caller_hash: str) -> bool:
        raise RuntimeError(f"store failed for {PHONE} {caller_hash}")


class EchoStore:
    """Store that returns the raw phone instead of a bool. The hook must drop it."""

    def forget(self, caller_hash: str) -> str:
        del caller_hash
        return PHONE


def test_in_memory_store_implements_the_protocol():
    store = InMemoryForgettableStore(ttl_seconds=30)
    assert isinstance(store, ForgettableStore)


def test_forget_deletes_only_the_hashed_caller(phone: str, salt: str):
    store = InMemoryForgettableStore(ttl_seconds=60)
    first = hash_caller_id(phone, salt=salt)
    second = hash_caller_id(OTHER_PHONE, salt=salt)
    assert first != second
    assert phone not in first
    store.remember(first, language="en", chapter_id="departure", sentence_index=1, summary="wind")
    store.remember(second, language="fr", summary="vent")
    event = ConsentPolicyManager().handle_opt_out(first, store)
    assert event.ok is True
    assert event.outcome == "deleted"
    assert event.removed is True
    assert event.caller_hash == first
    assert store.contains(first) is False
    assert store.recall(second) == {"language": "fr", "summary": "vent"}
    again = handle_opt_out(first, store)
    assert again.ok is True
    assert again.outcome == "absent"
    assert again.removed is False
    assert store.contains(second) is True


def test_missing_caller_is_an_absent_success():
    store = InMemoryForgettableStore(ttl_seconds=60)
    digest = "ab" * 32
    event = handle_opt_out(digest, store)
    assert event.to_dict() == {
        "caller_hash": digest,
        "ok": True,
        "outcome": "absent",
        "removed": False,
    }


def test_ttl_drops_the_row_and_forget_is_idempotent():
    clock = ManualClock()
    store = InMemoryForgettableStore(ttl_seconds=30, now=clock)
    digest = "ab" * 32
    store.remember(digest, language="en", summary="wind")
    clock.now += 29
    assert store.recall(digest) == {"language": "en", "summary": "wind"}
    clock.now += 1
    assert store.recall(digest) is None
    assert store.contains(digest) is False
    assert store.forget(digest) is False


def test_raw_phone_is_rejected_and_never_echoed(phone: str):
    store = InMemoryForgettableStore(ttl_seconds=60)
    with pytest.raises(ValueError) as caught:
        store.forget(phone)
    assert phone not in str(caught.value)
    with pytest.raises(ValueError) as remembered:
        store.remember(phone, summary="wind")
    assert phone not in str(remembered.value)
    event = handle_opt_out(phone, store)
    assert event.ok is False
    assert event.outcome == "rejected"
    assert event.caller_hash is None
    body = event.to_dict()
    assert "caller_hash" not in body
    assert phone not in json.dumps(body)
    with pytest.raises(ValueError) as upper:
        require_caller_hash("AB" * 32)
    assert phone not in str(upper.value)
    with pytest.raises(ValueError):
        store.forget("AB" * 32)


def test_unknown_fields_are_dropped_and_summary_phones_are_redacted(phone: str, salt: str):
    store = InMemoryForgettableStore(ttl_seconds=60)
    digest = hash_caller_id(phone, salt=salt)
    store.remember(
        digest,
        language="en",
        summary=f"Call {phone} at sailor@example.com",
        name=NAME,
        phone=phone,
    )
    recalled = store.recall(digest)
    assert recalled is not None
    assert "name" not in recalled
    assert "phone" not in recalled
    blob = json.dumps(recalled)
    assert phone not in blob
    assert "5555550199" not in blob
    assert NAME not in blob
    assert "sailor@example.com" not in blob
    assert "[redacted]" in str(recalled["summary"])


def test_audit_log_contains_the_hash_and_not_the_phone(
    phone: str,
    salt: str,
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level(logging.INFO, logger="voice_ai.compliance")
    store = InMemoryForgettableStore(ttl_seconds=60)
    digest = hash_caller_id(phone, salt=salt)
    store.remember(digest, language="en", summary="wind")
    event = handle_opt_out(digest, store)
    assert event.caller_hash == digest
    text = caplog.text
    assert digest in text
    assert "outcome=deleted" in text
    assert phone not in text
    assert "5555550199" not in text
    assert NAME not in text

    caplog.clear()
    handle_opt_out(phone, store)
    rejected = caplog.text
    assert "outcome=rejected" in rejected
    assert phone not in rejected
    assert "555" not in rejected
    assert "caller_hash" not in rejected


def test_store_errors_do_not_leak_into_the_audit_log(
    phone: str,
    salt: str,
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level(logging.INFO, logger="voice_ai.compliance")
    digest = hash_caller_id(phone, salt=salt)
    failed = handle_opt_out(digest, BoomStore())
    assert failed.outcome == "error"
    assert failed.caller_hash == digest
    assert phone not in caplog.text
    assert "store failed" not in caplog.text

    caplog.clear()
    echoed = handle_opt_out(digest, EchoStore())
    assert echoed.outcome == "error"
    assert phone not in json.dumps(echoed.to_dict())
    assert phone not in caplog.text


def test_sentence_index_rejects_booleans():
    store = InMemoryForgettableStore(ttl_seconds=60)
    with pytest.raises(TypeError):
        store.remember("ab" * 32, sentence_index=True)
