"""Conversation memory keyed only by a salted SHA-256 caller hash.

JSON and SQLite stores keep the language preference, the film cursor
``(chapter_id, sentence_index)``, and a short summary. Rows expire after a
TTL. ``forget`` deletes one caller. Raw phone numbers are not a key, a column,
or a log field.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from voice_ai.resilience.caller_hash import require_caller_hash
from voice_ai.resilience.normalize import concise_summary, require_film, require_language

logger = logging.getLogger(__name__)

_VERSION = 1
_CLOSE_SECONDS = 5.0
_FIELDS = ("language", "chapter_id", "sentence_index", "summary", "updated_at")


@dataclass(frozen=True)
class MemoryRecord:
    """One caller's remembered preferences. ``film`` is the narration cursor."""

    language: str
    chapter_id: str
    sentence_index: int
    summary: str
    updated_at: float

    @property
    def film(self) -> tuple[str, int]:
        return (self.chapter_id, self.sentence_index)


@runtime_checkable
class ConversationMemoryStore(Protocol):
    """Save, load, and forget caller memory addressed by a caller hash."""

    def save(
        self,
        caller_hash: str,
        *,
        language: str,
        film: tuple[str, int],
        summary: str,
    ) -> None:
        """Insert or replace the record for ``caller_hash``."""

    def load(self, caller_hash: str) -> MemoryRecord | None:
        """Return the record, or ``None`` when it is missing or past its TTL."""

    def forget(self, caller_hash: str) -> None:
        """Delete the record for ``caller_hash``. Missing rows are a no-op."""


class _DurableMemory:
    """Shared TTL and validation. Subclasses persist the sanitized record."""

    def __init__(
        self,
        *,
        ttl_seconds: float,
        now: Callable[[], float] | None = None,
    ) -> None:
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float)):
            raise TypeError("ttl_seconds must be a number")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self.ttl_seconds = float(ttl_seconds)
        self._now = now or _wall_clock
        self._lock = threading.Lock()

    def save(
        self,
        caller_hash: str,
        *,
        language: str,
        film: tuple[str, int],
        summary: str,
    ) -> None:
        digest = require_caller_hash(caller_hash)
        code = require_language(language)
        chapter_id, sentence_index = require_film(film)
        text = concise_summary(summary)
        updated_at = float(self._now())
        record = MemoryRecord(
            language=code,
            chapter_id=chapter_id,
            sentence_index=sentence_index,
            summary=text,
            updated_at=updated_at,
        )
        self._persist(digest, record)

    def _persist(self, caller_hash: str, record: MemoryRecord) -> None:
        with self._lock:
            self._purge(record.updated_at)
            self._upsert(caller_hash, record)
        logger.info("conversation memory saved")

    def load(self, caller_hash: str) -> MemoryRecord | None:
        digest = require_caller_hash(caller_hash)
        now = float(self._now())
        with self._lock:
            self._purge(now)
            record = self._fetch(digest)
        if record is None:
            return None
        logger.info("conversation memory loaded")
        return record

    def forget(self, caller_hash: str) -> None:
        digest = require_caller_hash(caller_hash)
        now = float(self._now())
        with self._lock:
            self._purge(now)
            self._delete(digest)
        logger.info("conversation memory forgotten")

    def close(self) -> None:
        """Release persistence resources. The JSON store has nothing to close."""

    def _purge(self, now: float) -> None:
        raise NotImplementedError

    def _upsert(self, caller_hash: str, record: MemoryRecord) -> None:
        raise NotImplementedError

    def _fetch(self, caller_hash: str) -> MemoryRecord | None:
        raise NotImplementedError

    def _delete(self, caller_hash: str) -> None:
        raise NotImplementedError

    def _expired(self, updated_at: float, now: float) -> bool:
        return updated_at <= now - self.ttl_seconds


class JsonMemoryStore(_DurableMemory):
    """One JSON document. The only caller key is the salted hash."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        *,
        ttl_seconds: float,
        now: Callable[[], float] | None = None,
    ) -> None:
        super().__init__(ttl_seconds=ttl_seconds, now=now)
        self.path = Path(path)

    def _read(self) -> dict[str, MemoryRecord]:
        if not self.path.exists():
            return {}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("conversation memory file is unreadable") from exc
        records = _mapping_records(payload)
        if records is None:
            raise ValueError("conversation memory file is unreadable")
        loaded: dict[str, MemoryRecord] = {}
        for key, value in records.items():
            record = _record_from_json(key, value)
            if record is not None:
                loaded[key] = record
        return loaded

    def _write(self, records: dict[str, MemoryRecord]) -> None:
        body = {
            "records": {key: _record_to_json(record) for key, record in records.items()},
            "version": _VERSION,
        }
        text = json.dumps(body, ensure_ascii=False, indent=2, sort_keys=True)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            temporary.write_text(text + "\n", encoding="utf-8")
            os.replace(temporary, self.path)
        finally:
            if temporary.exists():
                temporary.unlink()

    def _purge(self, now: float) -> None:
        records = self._read()
        fresh = {
            key: record
            for key, record in records.items()
            if not self._expired(record.updated_at, now)
        }
        unchanged = fresh.keys() == records.keys() and self.path.exists()
        if unchanged or (not self.path.exists() and not fresh):
            return
        self._write(fresh)

    def _upsert(self, caller_hash: str, record: MemoryRecord) -> None:
        records = self._read()
        records[caller_hash] = record
        self._write(records)

    def _fetch(self, caller_hash: str) -> MemoryRecord | None:
        return self._read().get(caller_hash)

    def _delete(self, caller_hash: str) -> None:
        records = self._read()
        if caller_hash not in records and not self.path.exists():
            return
        records.pop(caller_hash, None)
        self._write(records)


class BackgroundJsonMemoryStore(JsonMemoryStore):
    """``JsonMemoryStore`` for live calls: ``save`` never waits for the disk.

    All calls share one event loop, so a disk pause inside ``save`` would hold
    every call. Here ``save`` hands the record to a writer thread and returns.
    While the disk is slow, only the newest record of each caller waits, and
    one write then catches up. A failed write is logged and the call goes on.

    ``load`` and ``forget`` still use the disk in the calling thread. ``load``
    sees a record that is waiting. ``forget`` drops it, then deletes on disk
    after any write in progress. A save that arrives during that delete is
    dropped too, so a late write cannot bring a caller back.

    A failed write is not put back in the waiting map. Retrying at once would
    spin while the disk stays full, and ``close`` would wait on that loop. The
    next successful save writes the newest record. If the call ends on the
    failed answer, that last record is lost, as it was when the write ran on
    the call loop.
    """

    def __init__(
        self,
        path: str | os.PathLike[str],
        *,
        ttl_seconds: float,
        now: Callable[[], float] | None = None,
    ) -> None:
        super().__init__(path, ttl_seconds=ttl_seconds, now=now)
        # ``_lock`` is held during disk access, so ``save`` must never take it.
        # It takes this one, which only guards the two fields below.
        self._waiting_lock = threading.Lock()
        self._waiting: dict[str, MemoryRecord] = {}
        self._writer: threading.Thread | None = None

    def load(self, caller_hash: str) -> MemoryRecord | None:
        digest = require_caller_hash(caller_hash)
        with self._waiting_lock:
            record = self._waiting.get(digest)
        if record is None:
            return super().load(digest)
        return None if self._expired(record.updated_at, float(self._now())) else record

    def forget(self, caller_hash: str) -> None:
        digest = require_caller_hash(caller_hash)
        with self._waiting_lock:
            self._waiting.pop(digest, None)
        super().forget(digest)

    def _delete(self, caller_hash: str) -> None:
        try:
            super()._delete(caller_hash)
        finally:
            # Still under ``_lock``: a save that came during the deletion goes too.
            with self._waiting_lock:
                self._waiting.pop(caller_hash, None)

    def close(self) -> None:
        """Write the waiting records, for at most ``_CLOSE_SECONDS``."""
        with self._waiting_lock:
            writer = self._writer
        if writer is None:
            return
        writer.join(timeout=_CLOSE_SECONDS)
        if writer.is_alive():
            with self._waiting_lock:
                self._waiting.clear()
            logger.error("conversation memory not saved before the stop: the disk is too slow")

    def _persist(self, caller_hash: str, record: MemoryRecord) -> None:
        with self._waiting_lock:
            self._waiting[caller_hash] = record
            if self._writer is None:
                writer = threading.Thread(
                    target=self._write_waiting, name="caller-memory", daemon=True
                )
                writer.start()
                self._writer = writer

    def _write_waiting(self) -> None:
        while True:
            with self._lock:
                # Taken under ``_lock``, so that ``forget`` finds a record either
                # still waiting or already on disk, never in between.
                with self._waiting_lock:
                    batch, self._waiting = self._waiting, {}
                    if not batch:
                        self._writer = None
                        return
                try:
                    now = float(self._now())
                    records = self._read() | batch
                    self._write(
                        {
                            key: record
                            for key, record in records.items()
                            if not self._expired(record.updated_at, now)
                        }
                    )
                except Exception as exc:  # noqa: BLE001 - the error text can contain the path
                    # The batch is left out of ``_waiting`` on purpose: see the class docstring.
                    logger.error("conversation memory not saved (%s)", type(exc).__name__)
                else:
                    logger.info("conversation memory saved")


class SqliteMemoryStore(_DurableMemory):
    """SQLite table ``caller_memory``. Values are bound parameters, never interpolated."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        *,
        ttl_seconds: float,
        now: Callable[[], float] | None = None,
    ) -> None:
        super().__init__(ttl_seconds=ttl_seconds, now=now)
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path, isolation_level="DEFERRED")
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=DELETE")
        self._db.execute("PRAGMA secure_delete=ON")
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS caller_memory (
                caller_hash TEXT PRIMARY KEY,
                language TEXT NOT NULL,
                chapter_id TEXT NOT NULL,
                sentence_index INTEGER NOT NULL,
                summary TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _purge(self, now: float) -> None:
        self._db.execute(
            "DELETE FROM caller_memory WHERE updated_at <= ?",
            (now - self.ttl_seconds,),
        )
        self._commit()

    def _upsert(self, caller_hash: str, record: MemoryRecord) -> None:
        self._db.execute(
            """
            INSERT INTO caller_memory (
                caller_hash, language, chapter_id, sentence_index, summary, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(caller_hash) DO UPDATE SET
                language = excluded.language,
                chapter_id = excluded.chapter_id,
                sentence_index = excluded.sentence_index,
                summary = excluded.summary,
                updated_at = excluded.updated_at
            """,
            (
                caller_hash,
                record.language,
                record.chapter_id,
                record.sentence_index,
                record.summary,
                record.updated_at,
            ),
        )
        self._commit()

    def _fetch(self, caller_hash: str) -> MemoryRecord | None:
        row = self._db.execute(
            """
            SELECT language, chapter_id, sentence_index, summary, updated_at
            FROM caller_memory WHERE caller_hash = ?
            """,
            (caller_hash,),
        ).fetchone()
        if row is None:
            return None
        return MemoryRecord(
            language=str(row["language"]),
            chapter_id=str(row["chapter_id"]),
            sentence_index=int(row["sentence_index"]),
            summary=str(row["summary"]),
            updated_at=float(row["updated_at"]),
        )

    def _delete(self, caller_hash: str) -> None:
        self._db.execute("DELETE FROM caller_memory WHERE caller_hash = ?", (caller_hash,))
        self._commit()

    def _commit(self) -> None:
        self._db.commit()
        self._db.execute("VACUUM")


def _mapping_records(payload: object) -> dict[str, object] | None:
    """Return the records object, an empty map, or ``None`` when the file is not a document."""
    if not isinstance(payload, dict):
        return None
    records = payload.get("records")
    if isinstance(records, dict):
        return records
    return {}


def _wall_clock() -> float:
    return time.time()


def _record_to_json(record: MemoryRecord) -> dict[str, object]:
    return {
        "chapter_id": record.chapter_id,
        "language": record.language,
        "sentence_index": record.sentence_index,
        "summary": record.summary,
        "updated_at": record.updated_at,
    }


def _record_from_json(key: object, value: object) -> MemoryRecord | None:
    if not isinstance(key, str):
        return None
    try:
        require_caller_hash(key)
    except ValueError:
        return None
    if not isinstance(value, dict):
        return None
    if any(name not in value for name in _FIELDS):
        return None
    try:
        language = require_language(value.get("language"))
        chapter_id, sentence_index = require_film(
            (value.get("chapter_id"), value.get("sentence_index"))
        )
        summary = concise_summary(value.get("summary"))
        updated_at = value.get("updated_at")
        if isinstance(updated_at, bool) or not isinstance(updated_at, (int, float)):
            return None
    except (TypeError, ValueError):
        return None
    return MemoryRecord(
        language=language,
        chapter_id=chapter_id,
        sentence_index=sentence_index,
        summary=summary,
        updated_at=float(updated_at),
    )
