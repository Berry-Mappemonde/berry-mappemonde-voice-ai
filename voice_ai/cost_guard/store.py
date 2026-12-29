"""In-memory and file-backed kill switch for the voice spend cap.

The record stores four fields: whether the shut-off is active, the configured
cap, the last trip time, and how many qualifying callbacks have been seen.
A value at or above the cap latches the shut-off. Only ``reset`` clears it.
"""

from __future__ import annotations

import json
import logging
import os
import re
import stat
import threading
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from time import monotonic

from voice_ai.app.signatures import install_secret_redaction
from voice_ai.cost_guard.config import CAP_ENV, STATE_PATH_ENV
from voice_ai.cost_guard.errors import CostGuardConfigError, CostGuardStateError, UsagePayloadError

logger = logging.getLogger(__name__)
install_secret_redaction(logger)

_CENTS = Decimal("0.01")
_MAX_COUNT = 1_000_000_000
_MAX_STATE_BYTES = 4096
# A watched file is read this often. A slow answer from the disk is logged. After
# too long without an answer, the record counts as unreadable and blocks calls.
_WATCH_SECONDS = 0.25
_SLOW_ANSWER_SECONDS = 1.0
_MAX_SILENCE_SECONDS = 10.0
_USD_RE = re.compile(r"^(?:0|[1-9]\d{0,11})(?:\.\d{1,18})?$")
_STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_FIELDS = frozenset({"active", "cap_usd", "last_triggered_at", "trigger_count"})


def format_timestamp(moment: datetime) -> str:
    """Return ``moment`` as a UTC timestamp with a ``Z`` suffix."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    else:
        moment = moment.astimezone(UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_usd(value: object) -> Decimal:
    """Parse a non-negative decimal string and round it to cents."""
    if isinstance(value, bool) or not isinstance(value, str):
        raise TypeError("USD amount must be a string")
    text = value.strip()
    if not _USD_RE.fullmatch(text):
        raise ValueError("USD amount is not a decimal")
    return Decimal(text).quantize(_CENTS, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class KillSwitchState:
    """Zero-PII view of the kill switch."""

    active: bool
    cap_usd: Decimal
    last_triggered_at: str | None
    trigger_count: int

    def as_dict(self) -> dict[str, object]:
        return {
            "active": self.active,
            "cap_usd": f"{self.cap_usd:.2f}",
            "last_triggered_at": self.last_triggered_at,
            "trigger_count": self.trigger_count,
        }


class KillSwitchStore:
    """Latch a shut-off when spend hits the cap.

    ``path`` selects the file record. Omit it for an in-memory record.
    The configured cap always wins over a cap written in an older file.
    """

    def __init__(
        self,
        cap_usd: str,
        *,
        path: str | Path | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        try:
            self._cap = parse_usd(cap_usd)
        except (TypeError, ValueError) as exc:
            raise CostGuardConfigError("cap_usd is not a USD amount") from exc
        self._path = _state_path(path)
        self._clock = clock or _utc_now
        self._lock = threading.Lock()
        self._memory: KillSwitchState | None = self._fresh() if self._path is None else None
        self._unwritten: list[str] = []  # times of the trips that the file does not have
        self._watch: _Watch | None = None

    @classmethod
    def from_env(cls) -> KillSwitchStore:
        """Build a store from ``VOICE_AI_COST_CAP_USD`` and the optional path."""
        cap = os.environ.get(CAP_ENV, "").strip()
        if not cap:
            raise CostGuardConfigError(f"{CAP_ENV} is not set")
        raw_path = os.environ.get(STATE_PATH_ENV, "").strip()
        return cls(cap, path=raw_path or None)

    def status(self) -> KillSwitchState:
        """Return the current record. A missing file is an idle switch."""
        watch = self._watch
        if watch is not None:
            return watch.status()
        with self._lock:
            return self._settle()

    def start_watching(self) -> None:
        """Read the file in a thread from now on, so ``status`` never waits for the disk.

        All calls share one event loop, and each one asks for the status several times
        a second. A disk pause inside ``status`` would hold every call.
        """
        if self._path is not None and self._watch is None:
            self._watch = _Watch(self._settle, self._lock)

    def stop_watching(self) -> None:
        """End the thread. ``status`` then reads the file itself, as before."""
        if self._watch is not None:
            self._watch.stop()
            self._watch = None

    def observe(self, current_value: str, *, triggered_at: str | None = None) -> KillSwitchState:
        """Trip when ``current_value`` is greater than or equal to the cap.

        A later value under the cap leaves an active switch latched. A trip that the
        disk refuses still applies: it stays in memory until the file can be written.
        """
        try:
            amount = parse_usd(current_value)
        except (TypeError, ValueError) as exc:
            raise UsagePayloadError("CurrentValue is not a USD amount") from exc
        if triggered_at is not None and not _STAMP_RE.fullmatch(triggered_at):
            raise UsagePayloadError("triggered_at is not a UTC timestamp")
        with self._lock:
            if amount < self._cap:
                return self._settle()
            moment = triggered_at if triggered_at is not None else format_timestamp(self._clock())
            self._unwritten.append(moment)
            logger.warning("cost guard kill switch tripped")
            state = self._settle()
            if self._unwritten:
                logger.error(
                    "cost guard trip not written: it applies from memory, "
                    "and a restart before it is written loses it"
                )
            self._publish(state)
            return state

    def reset(self) -> KillSwitchState:
        """Clear the shut-off. The trip count and last time stay in the record."""
        with self._lock:
            state = self._with_unwritten(self._load())
            cleared = KillSwitchState(
                active=False,
                cap_usd=self._cap,
                last_triggered_at=state.last_triggered_at,
                trigger_count=state.trigger_count,
            )
            self._save(cleared)
            self._unwritten.clear()
            logger.warning("cost guard kill switch reset")
            self._publish(cleared)
            return cleared

    def _settle(self) -> KillSwitchState:
        """Return the record, after writing the trips that the file does not have.

        A trip that the disk refuses, for example because it is full, stays in memory.
        It counts in the result all the same, and the next read tries to write it again.
        A file that cannot be read is never overwritten. The caller holds the lock.
        """
        try:
            state = self._with_unwritten(self._load())
        except CostGuardStateError:
            if not self._unwritten:
                raise
            return self._with_unwritten(self._fresh())
        if self._unwritten:
            with suppress(CostGuardStateError):
                self._save(state)
                self._unwritten.clear()
        return state

    def _with_unwritten(self, state: KillSwitchState) -> KillSwitchState:
        if not self._unwritten:
            return state
        return KillSwitchState(
            active=True,
            cap_usd=self._cap,
            last_triggered_at=self._unwritten[-1],
            trigger_count=min(state.trigger_count + len(self._unwritten), _MAX_COUNT),
        )

    def _publish(self, state: KillSwitchState) -> None:
        watch = self._watch
        if watch is not None:
            watch.answered(state)

    def _fresh(self) -> KillSwitchState:
        return KillSwitchState(
            active=False,
            cap_usd=self._cap,
            last_triggered_at=None,
            trigger_count=0,
        )

    def _load(self) -> KillSwitchState:
        if self._path is None:
            if self._memory is None:
                raise CostGuardStateError("state file cannot be read")
            return self._memory
        try:
            try:
                info = self._path.stat()
            except FileNotFoundError:
                return self._fresh()
            if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_STATE_BYTES:
                raise CostGuardStateError("state file cannot be read")
            text = self._path.read_text(encoding="utf-8")
            data = json.loads(text)
        except CostGuardStateError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise CostGuardStateError("state file cannot be read") from exc
        return self._state_from_json(data)

    def _state_from_json(self, data: object) -> KillSwitchState:
        if not isinstance(data, Mapping) or set(data) != _FIELDS:
            raise CostGuardStateError("state file fields are not the kill-switch record")
        active = data.get("active")
        count = data.get("trigger_count")
        last = data.get("last_triggered_at")
        try:
            parse_usd(data.get("cap_usd"))
        except (TypeError, ValueError) as exc:
            raise CostGuardStateError("state file fields are not the kill-switch record") from exc
        if type(active) is not bool or type(count) is not int:
            raise CostGuardStateError("state file fields are not the kill-switch record")
        if count < 0 or count > _MAX_COUNT:
            raise CostGuardStateError("state file fields are not the kill-switch record")
        if last is not None and (not isinstance(last, str) or not _STAMP_RE.fullmatch(last)):
            raise CostGuardStateError("state file fields are not the kill-switch record")
        return KillSwitchState(
            active=active,
            cap_usd=self._cap,
            last_triggered_at=last,
            trigger_count=count,
        )

    def _save(self, state: KillSwitchState) -> None:
        if self._path is None:
            self._memory = state
            return
        payload = json.dumps(state.as_dict(), indent=2, sort_keys=True) + "\n"
        temporary = self._path.with_name(self._path.name + ".tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(payload, encoding="utf-8")
            os.replace(temporary, self._path)
        except OSError as exc:
            with suppress(OSError):  # a read-only disk refuses this too
                temporary.unlink(missing_ok=True)
            raise CostGuardStateError("state file cannot be written") from exc


class _Watch:
    """The last answer of the disk, kept in memory and renewed by a thread.

    ``lock`` belongs to the store and is held during disk access, so ``status`` must
    never take it. It keeps the answers in order: a read that began before a trip was
    written cannot hide that trip.
    """

    def __init__(self, load: Callable[[], KillSwitchState], lock: threading.Lock) -> None:
        self._load = load
        self._lock = lock
        self._stopped = threading.Event()
        self._refresh()
        threading.Thread(target=self._run, name="cost-guard", daemon=True).start()

    def status(self) -> KillSwitchState:
        state, answered_at = self._answer
        if state is None or monotonic() - answered_at > _MAX_SILENCE_SECONDS:
            raise CostGuardStateError("state file cannot be read")
        return state

    def answered(self, state: KillSwitchState | None) -> None:
        """Keep the state that applies from now on. ``None`` is an unreadable file."""
        self._answer = (state, monotonic())

    def stop(self) -> None:
        self._stopped.set()

    def _run(self) -> None:
        while not self._stopped.wait(_WATCH_SECONDS):
            self._refresh()

    def _refresh(self) -> None:
        asked_at = monotonic()
        with self._lock:
            try:
                state = self._load()
            except CostGuardStateError:
                state = None
            self.answered(state)
        seconds = monotonic() - asked_at
        if seconds > _SLOW_ANSWER_SECONDS:
            logger.warning("the disk took %.1f s to give the cost guard state", seconds)


def _state_path(path: str | Path | None) -> Path | None:
    if path is None:
        return None
    text = str(path).strip()
    if not text:
        return None
    state_path = Path(text)
    try:
        try:
            mode = state_path.stat().st_mode
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISREG(mode):
                raise CostGuardConfigError("state path is not a regular file")
        for parent in state_path.absolute().parents:
            try:
                mode = parent.stat().st_mode
            except FileNotFoundError:
                continue
            if stat.S_ISDIR(mode) and os.access(parent, os.W_OK | os.X_OK):
                return state_path
            break
    except (OSError, ValueError) as exc:
        raise CostGuardConfigError("state path is unusable") from exc
    raise CostGuardConfigError("state path needs a writable directory")


def _utc_now() -> datetime:
    return datetime.now(UTC)
