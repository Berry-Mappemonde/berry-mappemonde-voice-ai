"""In-memory restore of an active call after a WebSocket reconnect.

A snapshot holds the call language, the spoken history, and the narration
cursor. ``restore`` returns it only inside ``window_seconds``. Outside that
window the snapshot is deleted and ``restore`` returns ``None``.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from voice_ai.persona.film import NarrationCursor
from voice_ai.resilience.caller_hash import require_caller_hash
from voice_ai.resilience.normalize import (
    conversation_history,
    require_film,
    require_language,
    require_session_id,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ConversationTurn:
    """One stored turn. ``role`` is ``user`` or ``assistant``."""

    role: str
    content: str


@dataclass(frozen=True)
class SessionSnapshot:
    """Call state that can be restored after a dropped socket."""

    session_id: str
    language: str
    history: tuple[ConversationTurn, ...]
    cursor: NarrationCursor | None
    saved_at: float
    # Lets ``forget`` find the caller's earlier calls. ``None`` when unknown.
    caller_hash: str | None = None


class SessionReconnectManager:
    """Save and restore one process-local call for a configurable window.

    The window is measured with ``now`` (``time.monotonic`` by default).
    Snapshots live in memory only. Session ids that are raw phone numbers
    are rejected, and phone numbers inside history text are redacted.
    """

    def __init__(
        self,
        *,
        window_seconds: float,
        now: Callable[[], float] | None = None,
    ) -> None:
        if isinstance(window_seconds, bool) or not isinstance(window_seconds, (int, float)):
            raise TypeError("window_seconds must be a number")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        self.window_seconds = float(window_seconds)
        self._now = now or time.monotonic
        self._sessions: dict[str, SessionSnapshot] = {}

    def save(
        self,
        session_id: str,
        *,
        language: str,
        history: Sequence[Mapping[str, object]] | None = None,
        cursor: object | None = None,
        caller_hash: str | None = None,
    ) -> SessionSnapshot:
        """Replace the snapshot for ``session_id`` and start its window now."""
        key = require_session_id(session_id)
        code = require_language(language)
        turns = tuple(
            ConversationTurn(role, content) for role, content in conversation_history(history)
        )
        narration = None if cursor is None else NarrationCursor(*require_film(cursor))
        self.expire()
        snapshot = SessionSnapshot(
            session_id=key,
            language=code,
            history=turns,
            cursor=narration,
            saved_at=float(self._now()),
            caller_hash=None if caller_hash is None else require_caller_hash(caller_hash),
        )
        self._sessions[key] = snapshot
        logger.info("call session snapshot saved")
        return snapshot

    def restore(self, session_id: str) -> SessionSnapshot | None:
        """Return the snapshot inside the window. Expired snapshots are deleted."""
        key = require_session_id(session_id)
        self.expire()
        snapshot = self._sessions.get(key)
        if snapshot is None:
            return None
        logger.info("call session snapshot restored")
        return snapshot

    def forget(self, session_id: str, *, caller_hash: str | None = None) -> None:
        """Delete this call's snapshot, and every earlier one of the same caller."""
        for key, snapshot in list(self._sessions.items()):
            if key == session_id or (
                caller_hash is not None and snapshot.caller_hash == caller_hash
            ):
                del self._sessions[key]

    def expire(self) -> int:
        """Delete snapshots outside the window. Return how many were removed."""
        now = float(self._now())
        stale = [
            key
            for key, snapshot in self._sessions.items()
            if now - snapshot.saved_at > self.window_seconds
        ]
        for key in stale:
            del self._sessions[key]
        if stale:
            logger.info("call session snapshots expired")
        return len(stale)

    def active_sessions(self) -> tuple[str, ...]:
        """Session ids still inside the window, in sorted order."""
        self.expire()
        return tuple(sorted(self._sessions))
