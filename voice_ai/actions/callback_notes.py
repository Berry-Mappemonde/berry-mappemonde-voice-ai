"""Email the crew a callback note through Brevo, once the caller has said yes.

A note holds the caller's number, the language, the time and a random reference.
It never holds what the caller said. Without the three settings nothing is sent.

Only a salted hash of the number is kept, in memory, for the daily limit. It goes
when anyone next talks to the Captain on a later day.
Brevo's message ID is not kept. Nothing private is logged.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

import httpx

logger = logging.getLogger(__name__)

BREVO_URL = "https://api.brevo.com/v3/smtp/email"
DAILY_CAP = 20
TIMEOUT_SECONDS = 3.0
_PARIS = ZoneInfo("Europe/Paris")
_LANGUAGES = {"en": "English", "fr": "français"}
_KEY = re.compile(r"[!-~]+")
_ADDRESS = re.compile(r"[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]+")

# "refused" means that no note exists. "unsure" means that one may exist.
NoteResult = Literal["sent", "unsure", "refused", "limit"]


class CallbackNotes:
    """Shared by every call, so that the daily limits hold across calls."""

    def __init__(
        self,
        *,
        api_key: str = "",
        to: str = "",
        sender: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._api_key, self._to, self._sender = api_key, to, sender
        self._transport = transport
        self._now = now if now is not None else lambda: datetime.now(UTC)
        self._day: date | None = None
        self._count = 0
        # Hash of the number -> "sent" or "unsure".
        self._notes: dict[str, str] = {}
        self._sending: dict[str, asyncio.Task[NoteResult]] = {}
        # Results that the caller has not been told yet, because he was cut off.
        self._untold: dict[str, NoteResult] = {}

    @classmethod
    def from_env(cls) -> CallbackNotes:
        checks = {"BREVO_API_KEY": _KEY, "CALLBACK_NOTE_TO": _ADDRESS, "CALLBACK_NOTE_FROM": _ADDRESS}
        values = {name: os.environ.get(name, "").strip() for name in checks}
        bad = [name for name, check in checks.items() if not check.fullmatch(values[name])]
        if bad:
            if any(values.values()):
                logger.warning("callback notes are off: check %s", ", ".join(bad))
            return cls()
        return cls(
            api_key=values["BREVO_API_KEY"],
            to=values["CALLBACK_NOTE_TO"],
            sender=values["CALLBACK_NOTE_FROM"],
        )

    @property
    def ready(self) -> bool:
        return bool(self._api_key)

    def _start_day(self) -> None:
        today = self._now().astimezone(_PARIS).date()
        if today != self._day:
            self._day, self._count = today, 0
            self._notes = {key: "unsure" for key in self._sending}
            self._untold = {key: "unsure" for key in self._sending}

    def is_untold(self, caller_key: str) -> bool:
        """True when the caller has not been told what became of the note."""

        self._start_day()
        return caller_key in self._untold

    def told(self, caller_key: str) -> None:
        self._untold.pop(caller_key, None)

    def tell_again(self, caller_key: str, result: NoteResult) -> None:
        self._untold[caller_key] = result

    def open_to(self, caller_key: str) -> bool:
        """True when today's limits leave room for a note about this number."""

        self._start_day()
        return self._count < DAILY_CAP and caller_key not in self._notes

    async def send(self, caller_key: str, number: str, language: str) -> NoteResult:
        """Send one note. Call this only after a clear yes. It is never retried."""

        if not self.ready:
            return "refused"
        if not self.open_to(caller_key):
            return "limit"
        self._count += 1
        self._notes[caller_key] = self._untold[caller_key] = "unsure"
        task = asyncio.create_task(self._send(caller_key, number, language))
        self._sending[caller_key] = task
        # If the caller talks or hangs up now, the result must still be known.
        return await asyncio.shield(task)

    async def forget(self, caller_key: str) -> str | None:
        """Drop what is kept about a number. Return "sent" or "unsure" if a note exists."""

        if (sending := self._sending.get(caller_key)) is not None:
            await asyncio.shield(sending)
        self._untold.pop(caller_key, None)
        return self._notes.pop(caller_key, None)

    async def outcome(self, caller_key: str) -> NoteResult:
        """What became of a note that the caller has not been told about."""

        if (sending := self._sending.get(caller_key)) is not None:
            return await asyncio.shield(sending)
        return self._untold.get(caller_key, "refused")

    async def wait(self) -> None:
        """Let the notes that are being sent finish."""

        await asyncio.gather(*self._sending.values())

    async def _send(self, caller_key: str, number: str, language: str) -> NoteResult:
        try:
            result = await self._post(number, language)
        finally:
            del self._sending[caller_key]
        self._untold[caller_key] = result
        if result == "refused":
            self._notes.pop(caller_key, None)
            self._count = max(0, self._count - 1)
        else:
            self._notes[caller_key] = result
        logger.info("callback note result=%s", result)
        return result

    async def _post(self, number: str, language: str) -> NoteResult:
        reference = secrets.token_hex(4)
        when = self._now().astimezone(_PARIS)
        note = {
            "sender": {"email": self._sender},
            "to": [{"email": self._to}],
            "subject": f"Rappel demandé / Callback requested ({reference})",
            "textContent": (
                f"Numéro / Number: {number}\n"
                f"Langue / Language: {_LANGUAGES[language]}\n"
                f"Heure / Time: {when:%Y-%m-%d %H:%M} (Paris)\n"
                f"Référence / Reference: {reference}\n"
            ),
        }
        try:
            async with (
                asyncio.timeout(TIMEOUT_SECONDS),
                httpx.AsyncClient(transport=self._transport) as client,
            ):
                response = await client.post(
                    BREVO_URL, headers={"api-key": self._api_key}, json=note
                )
        except (httpx.ConnectError, httpx.ConnectTimeout):
            return "refused"
        except Exception as exc:  # noqa: BLE001 - whatever failed, he must not confirm
            logger.warning("callback note not confirmed: %s", type(exc).__name__)
            return "unsure"
        if response.status_code == 201:
            return "sent"
        logger.warning("callback note not accepted: status %s", response.status_code)
        return "refused" if 400 <= response.status_code < 500 else "unsure"
