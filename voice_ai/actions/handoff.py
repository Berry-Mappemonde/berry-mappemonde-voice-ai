"""Warm handoff tickets for Clément and the crew.

A ticket is an in-memory record: which call it belongs to, why the Captain
stopped, a short note, and an optional callback number. Nothing here starts a
SIP transfer or a live bridge. Logs and ``repr`` omit the callback number.
A phone number or an email address written into the free-text note is removed
before the note is stored. The note is never promoted into the callback field.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from voice_ai.actions.common import require_call_id, require_language
from voice_ai.actions.redact import get_logger, scrub_summary

logger = get_logger(__name__)

HANDOFF_REASONS: frozenset[str] = frozenset({"human_requested", "unsupported", "safety"})
HANDOFF_AUDIENCE = "clement_and_crew"
AUDIENCE_LABEL = "Clément and the crew"
SUMMARY_LIMIT = 280

_E164 = re.compile(r"\A\+[1-9]\d{7,14}\Z")
_TRANSFER_URI = re.compile(r"(?:sips|sip)\s*:")

_DEFAULT_SUMMARY: dict[str, dict[str, str]] = {
    "en": {
        "human_requested": "Caller asked to speak with Clement and the crew.",
        "unsupported": "Caller reached a case the Captain cannot handle.",
        "safety": "Caller reached a safety case. The crew should take over.",
    },
    "fr": {
        "human_requested": "L'appelant demande à parler à Clément et à l'équipage.",
        "unsupported": "Cas hors de ce que le capitaine peut traiter.",
        "safety": "Cas de sécurité. L'équipage doit reprendre l'appel.",
    },
}


class HandoffError(Exception):
    """Base error for a handoff that was not recorded."""


class HandoffRejected(HandoffError):
    """The request asked for a live transfer or an unusable callback number."""


def _reject_transfer_uri(text: str) -> None:
    folded = text.casefold().replace("%3a", ":")
    if _TRANSFER_URI.search(folded):
        raise HandoffRejected("live transfer is not available")


def _require_callback(number: object) -> str | None:
    if number is None:
        return None
    if not isinstance(number, str) or _E164.fullmatch(number) is None:
        raise HandoffRejected("callback number must be E.164")
    return number


def _summary_for(language: str, reason: str, summary: str) -> str:
    _reject_transfer_uri(summary)
    cleaned = scrub_summary(summary)
    if not cleaned:
        cleaned = _DEFAULT_SUMMARY[language][reason]
    if len(cleaned) > SUMMARY_LIMIT:
        cleaned = cleaned[:SUMMARY_LIMIT].rstrip()
    return cleaned


@dataclass(frozen=True, slots=True)
class HandoffTicket:
    """Structured warm-handoff ticket. ``repr`` hides the callback number.

    ``warm`` is always true and ``live_transfer`` is always false: the crew
    receives a callback ticket, not a bridged call.
    """

    ticket_id: str
    call_id: str
    language: str
    reason: str
    summary: str
    callback_number: str | None

    @property
    def audience(self) -> str:
        return HANDOFF_AUDIENCE

    @property
    def audience_label(self) -> str:
        return AUDIENCE_LABEL

    @property
    def warm(self) -> bool:
        return True

    @property
    def live_transfer(self) -> bool:
        return False

    @property
    def callback_requested(self) -> bool:
        return self.callback_number is not None

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready ticket for Clément and the crew."""
        return {
            "type": "warm_handoff",
            "ticket_id": self.ticket_id,
            "call_id": self.call_id,
            "language": self.language,
            "reason": self.reason,
            "audience": self.audience,
            "audience_label": self.audience_label,
            "summary": self.summary,
            "callback_requested": self.callback_requested,
            "callback_number": self.callback_number,
            "warm": self.warm,
            "live_transfer": self.live_transfer,
        }

    def __repr__(self) -> str:
        callback = "present" if self.callback_number else "absent"
        return (
            "HandoffTicket("
            f"ticket_id={self.ticket_id!r}, call_id={self.call_id!r}, "
            f"language={self.language!r}, reason={self.reason!r}, "
            f"summary={self.summary!r}, callback_number={callback!r})"
        )


@runtime_checkable
class HumanHandoffManager(Protocol):
    """Opens a warm-handoff ticket. There is no live-transfer method."""

    def open_ticket(
        self,
        *,
        call_id: str,
        language: str,
        reason: str,
        summary: str = "",
        callback_number: str | None = None,
    ) -> HandoffTicket:
        """Build a ticket for Clément and the crew."""

    def forget(self, *, call_id: str, callback_number: str | None) -> None:
        """Delete the tickets of this call, and those that would call this number."""


class MockHandoffManager:
    """In-memory ``HumanHandoffManager``. Tickets stay on this instance."""

    def __init__(self) -> None:
        self.tickets: list[HandoffTicket] = []
        self._opened = 0

    def open_ticket(
        self,
        *,
        call_id: str,
        language: str,
        reason: str,
        summary: str = "",
        callback_number: str | None = None,
    ) -> HandoffTicket:
        """Record one warm-handoff ticket and return it."""
        checked_call = require_call_id(call_id)
        lang = require_language(language)
        if reason not in HANDOFF_REASONS:
            raise ValueError("unsupported handoff reason")
        if not isinstance(summary, str):
            raise TypeError("summary must be a string")
        callback = _require_callback(callback_number)
        note = _summary_for(lang, reason, summary)
        self._opened += 1
        ticket = HandoffTicket(
            ticket_id=f"wh-{checked_call}-{self._opened}",
            call_id=checked_call,
            language=lang,
            reason=reason,
            summary=note,
            callback_number=callback,
        )
        self.tickets.append(ticket)
        logger.info(
            "handoff_ticket_opened ticket_id=%s call_id=%s language=%s reason=%s "
            "callback_present=%s",
            ticket.ticket_id,
            ticket.call_id,
            ticket.language,
            ticket.reason,
            ticket.callback_requested,
        )
        return ticket

    def forget(self, *, call_id: str, callback_number: str | None) -> None:
        """Delete the tickets of this call, and those that would call this number."""
        self.tickets[:] = [
            ticket
            for ticket in self.tickets
            if ticket.call_id != call_id
            and (callback_number is None or ticket.callback_number != callback_number)
        ]
