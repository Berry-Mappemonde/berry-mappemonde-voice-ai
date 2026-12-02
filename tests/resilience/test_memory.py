"""Conversation memory: save, load, TTL, forget, and no raw phone numbers on disk."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from voice_ai.resilience import (
    ConversationMemoryStore,
    JsonMemoryStore,
    SqliteMemoryStore,
    hash_caller_id,
)
from voice_ai.resilience.caller_hash import redact_phone_numbers

SUMMARY = "Asked about the wind on the next leg."
FILM = ("departure", 3)


@pytest.fixture(params=["json", "sqlite"])
def store(request: pytest.FixtureRequest, tmp_path: Path, clock):
    if request.param == "json":
        opened = JsonMemoryStore(tmp_path / "memory.json", ttl_seconds=30, now=clock)
    else:
        opened = SqliteMemoryStore(tmp_path / "memory.sqlite", ttl_seconds=30, now=clock)
    yield opened
    opened.close()


def test_hash_is_salted_sha256_and_hides_the_caller(phone: str, salt: str):
    first = hash_caller_id(phone, salt=salt)
    assert first == hash_caller_id(phone, salt=salt)
    assert first != hash_caller_id(phone, salt=salt + "-other")
    # Without the NUL separator these two inputs hash the same byte string.
    assert hash_caller_id("bc", salt="aaaaaaaa") != hash_caller_id("c", salt="aaaaaaaab")
    assert len(first) == 64
    assert first != phone
    assert phone not in first
    assert "+" not in first


def test_phone_shaped_text_is_redacted():
    raw = "Call +1 555 555 0199 or 06 12 34 56 78. The year 2026-12-02 stays."
    cleaned = redact_phone_numbers(raw)
    assert "+1 555 555 0199" not in cleaned
    assert "06 12 34 56 78" not in cleaned
    assert "2026-12-02" in cleaned
    assert "[redacted]" in cleaned
    assert not any(character.isdigit() for character in cleaned.split("2026-12-02")[0])


def test_round_trip_saves_language_film_and_summary(store: ConversationMemoryStore, phone: str, salt: str):
    caller_hash = hash_caller_id(phone, salt=salt)
    store.save(caller_hash, language="fr", film=FILM, summary=SUMMARY)
    loaded = store.load(caller_hash)
    assert loaded is not None
    assert loaded.language == "fr-FR"
    assert loaded.film == FILM
    assert loaded.chapter_id == "departure"
    assert loaded.sentence_index == 3
    assert loaded.summary == SUMMARY
    assert loaded.updated_at == 1_700_000_000.0
    assert isinstance(store, ConversationMemoryStore)


def test_save_replaces_the_previous_cursor(store: ConversationMemoryStore, phone: str, salt: str):
    caller_hash = hash_caller_id(phone, salt=salt)
    store.save(caller_hash, language="en-US", film=("departure", 1), summary="First.")
    store.save(caller_hash, language="en", film=("azores", 0), summary="Second.")
    loaded = store.load(caller_hash)
    assert loaded is not None
    assert loaded.language == "en-US"
    assert loaded.film == ("azores", 0)
    assert loaded.summary == "Second."


def test_load_returns_none_after_ttl_and_drops_the_row(
    store: ConversationMemoryStore,
    clock,
    phone: str,
    salt: str,
    tmp_path: Path,
):
    caller_hash = hash_caller_id(phone, salt=salt)
    store.save(caller_hash, language="en-US", film=FILM, summary=SUMMARY)
    clock.now += 29
    assert store.load(caller_hash) is not None
    clock.now += 1
    assert store.load(caller_hash) is None
    assert store.load(caller_hash) is None
    blob = _blob(tmp_path)
    assert SUMMARY.encode() not in blob
    assert b"departure" not in blob


def test_forget_removes_the_caller_and_is_idempotent(
    store: ConversationMemoryStore,
    phone: str,
    salt: str,
    tmp_path: Path,
):
    caller_hash = hash_caller_id(phone, salt=salt)
    store.save(caller_hash, language="en-US", film=FILM, summary=SUMMARY)
    store.forget(caller_hash)
    assert store.load(caller_hash) is None
    store.forget(caller_hash)
    assert SUMMARY.encode() not in _blob(tmp_path)


def test_raw_phone_number_never_appears_on_disk_or_in_logs(
    store: ConversationMemoryStore,
    phone: str,
    salt: str,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level(logging.DEBUG)
    caller_hash = hash_caller_id(phone, salt=salt)
    summary = "Please call +1 555 555 0199 or 06 12 34 56 78 tonight."
    store.save(caller_hash, language="en-US", film=FILM, summary=summary)
    loaded = store.load(caller_hash)
    assert loaded is not None
    assert phone not in loaded.summary
    assert "06 12 34 56 78" not in loaded.summary
    assert "[redacted]" in loaded.summary
    blob = _blob(tmp_path)
    assert phone.encode() not in blob
    assert b"+15555550199" not in blob
    assert b"06 12 34 56 78" not in blob
    assert b"+1" not in blob
    assert caller_hash.encode() in blob
    assert phone not in caplog.text
    assert "+15555550199" not in caplog.text
    with pytest.raises(ValueError) as caught:
        store.save(phone, language="en-US", film=FILM, summary="no")
    assert phone not in str(caught.value)
    assert phone.encode() not in _blob(tmp_path)


def test_summary_is_clipped_to_a_short_line(store: ConversationMemoryStore, salt: str):
    caller_hash = hash_caller_id("caller-1", salt=salt)
    store.save(
        caller_hash,
        language="en-US",
        film=("departure", 0),
        summary="word " * 80,
    )
    loaded = store.load(caller_hash)
    assert loaded is not None
    assert len(loaded.summary) <= 280
    assert loaded.summary.endswith("...")


def test_invalid_film_and_language_are_rejected(store: ConversationMemoryStore, salt: str):
    caller_hash = hash_caller_id("caller-1", salt=salt)
    with pytest.raises(ValueError):
        store.save(caller_hash, language="de", film=FILM, summary="Hello")
    with pytest.raises(ValueError):
        store.save(caller_hash, language="en", film=("12345678901", 0), summary="Hello")
    with pytest.raises(TypeError):
        store.save(caller_hash, language="en", film=("departure", True), summary="Hello")
    assert store.load(caller_hash) is None


def _blob(root: Path) -> bytes:
    chunks = [path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()]
    return b"\n".join(chunks)
