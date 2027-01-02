"""The store of the live calls: ``save`` hands the record over, a thread writes it."""

from __future__ import annotations

import errno
import logging
import threading
from pathlib import Path

import pytest

from tests.resilience.conftest import MemoryDisk
from voice_ai.resilience import BackgroundJsonMemoryStore, JsonMemoryStore, hash_caller_id, memory

FILM = ("departure", 3)


@pytest.fixture
def disk(monkeypatch: pytest.MonkeyPatch) -> MemoryDisk:
    return MemoryDisk(monkeypatch)


@pytest.fixture
def store(tmp_path: Path, clock, disk: MemoryDisk) -> BackgroundJsonMemoryStore:
    opened = BackgroundJsonMemoryStore(tmp_path / "callers.json", ttl_seconds=30, now=clock)
    yield opened
    disk.answer()
    opened.close()


@pytest.fixture
def ada(salt: str) -> str:
    return hash_caller_id("caller-ada", salt=salt)


@pytest.fixture
def bob(salt: str) -> str:
    return hash_caller_id("caller-bob", salt=salt)


def _save(store: JsonMemoryStore, caller_hash: str, summary: str) -> None:
    store.save(caller_hash, language="en-US", film=FILM, summary=summary)


def _on_disk(store: JsonMemoryStore, caller_hash: str) -> str | None:
    """What the direct store reads in the same file, so what a rollback would read."""

    record = JsonMemoryStore(store.path, ttl_seconds=30, now=store._now).load(caller_hash)
    return None if record is None else record.summary


def test_save_returns_while_the_disk_is_stalled(
    store: BackgroundJsonMemoryStore, disk: MemoryDisk, ada: str
) -> None:
    disk.stall()
    _save(store, ada, "Asked about the wind.")
    assert disk.writing.wait(timeout=5)
    _save(store, ada, "Asked about the next stop.")
    assert not store.path.exists()
    waiting = store.load(ada)
    assert waiting is not None
    assert waiting.summary == "Asked about the next stop."

    disk.answer()
    store.close()
    assert _on_disk(store, ada) == "Asked about the next stop."


def test_one_write_catches_up_with_the_newest_record_of_each_caller(
    store: BackgroundJsonMemoryStore, disk: MemoryDisk, ada: str, bob: str
) -> None:
    disk.stall()
    _save(store, ada, "Reply 0.")
    assert disk.writing.wait(timeout=5)
    for number in range(1, 200):
        _save(store, ada, f"Reply {number}.")
        _save(store, bob, f"Answer {number}.")

    disk.answer()
    store.close()
    assert disk.writes == 2
    assert _on_disk(store, ada) == "Reply 199."
    assert _on_disk(store, bob) == "Answer 199."


def test_a_forgotten_caller_does_not_come_back(
    store: BackgroundJsonMemoryStore, disk: MemoryDisk, ada: str, bob: str
) -> None:
    disk.stall()
    _save(store, ada, "Being written.")
    assert disk.writing.wait(timeout=5)
    _save(store, ada, "Waiting.")
    _save(store, bob, "Also waiting.")

    forgetting = threading.Thread(target=store.forget, args=(ada,))
    forgetting.start()
    forgetting.join(timeout=0.05)
    assert forgetting.is_alive(), "forget returned before the write in progress ended"
    disk.answer()
    forgetting.join(timeout=5)
    assert not forgetting.is_alive()
    assert store.load(ada) is None

    store.close()
    assert _on_disk(store, ada) is None
    assert _on_disk(store, bob) == "Also waiting."

    # A save that arrives while forget is deleting on disk must not restore the caller.
    _save(store, ada, "Saved again.")
    store.close()
    assert _on_disk(store, ada) == "Saved again."
    disk.stall()
    forgetting = threading.Thread(target=store.forget, args=(ada,))
    forgetting.start()
    assert disk.writing.wait(timeout=5)
    _save(store, ada, "During the delete.")
    disk.answer()
    forgetting.join(timeout=5)
    assert not forgetting.is_alive()
    store.close()
    assert store.load(ada) is None
    assert _on_disk(store, ada) is None


def test_forget_raises_when_the_disk_fails(
    store: BackgroundJsonMemoryStore, disk: MemoryDisk, ada: str
) -> None:
    _save(store, ada, "Asked about the wind.")
    store.close()
    disk.failure = OSError(errno.EIO, "Input/output error")
    with pytest.raises(OSError):
        store.forget(ada)


def test_a_failed_write_is_logged_without_details_and_the_next_one_works(
    store: BackgroundJsonMemoryStore, disk: MemoryDisk, ada: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    disk.failure = OSError(errno.ENOSPC, "No space left on device", str(store.path))
    _save(store, ada, "Asked about the wind.")
    store.close()
    assert [record.getMessage() for record in caplog.records] == [
        "conversation memory not saved (OSError)"
    ]

    disk.failure = None
    _save(store, ada, "Asked about the next stop.")
    store.close()
    assert _on_disk(store, ada) == "Asked about the next stop."


def test_close_does_not_wait_forever_and_nothing_is_written_after_it(
    store: BackgroundJsonMemoryStore,
    disk: MemoryDisk,
    ada: str,
    bob: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(memory, "_CLOSE_SECONDS", 0.05)
    disk.stall()
    _save(store, ada, "Being written.")
    assert disk.writing.wait(timeout=5)
    _save(store, bob, "Waiting.")
    writer = store._writer
    store.close()
    assert [record.levelno for record in caplog.records] == [logging.ERROR]

    disk.answer()
    writer.join(timeout=5)
    assert disk.writes == 1
    assert _on_disk(store, bob) is None


def test_expired_records_are_not_loaded_and_go_with_the_next_write(
    store: BackgroundJsonMemoryStore, disk: MemoryDisk, clock, ada: str, bob: str
) -> None:
    disk.stall()
    _save(store, ada, "Being written.")
    assert disk.writing.wait(timeout=5)
    _save(store, bob, "Waiting.")
    clock.now += 30
    assert store.load(bob) is None

    disk.answer()
    store.close()
    text = store.path.read_text(encoding="utf-8")
    assert "Being written." not in text
    assert "Waiting." not in text
