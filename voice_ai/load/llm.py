"""Deterministic in-process language models for the load harness.

Neither provider opens a socket. ``GhostLLM`` yields one token and then waits
until the relay cancels it. A token yielded from that cancellation is a ghost
and must never be spoken or stored.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import AsyncIterator, Mapping, Sequence

_MARKER = re.compile(r"marker[a-z]+")
GHOST_TOKEN = "GHOSTRESUME"


class MarkedLLM:
    """Echo a caller's marker so each transcript is unique."""

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self.first_token_s: list[float] = []

    async def stream(
        self,
        *,
        system: str,
        user: str,
        history: Sequence[Mapping[str, str]] | None = None,
        language: str | None = None,
    ) -> AsyncIterator[str]:
        started = time.perf_counter()
        self.calls.append(
            {
                "system": system,
                "user": user,
                "history": None if history is None else [dict(turn) for turn in history],
                "language": language,
            }
        )
        match = _MARKER.search(user)
        token = f"Noted {match.group(0)}." if match else "Noted."
        self.first_token_s.append(time.perf_counter() - started)
        yield token

    async def aclose(self) -> None:
        return None


class GhostLLM:
    """Yield the kept token, then block until the relay cancels the stream."""

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def stream(
        self,
        *,
        system: str,
        user: str,
        history: Sequence[Mapping[str, str]] | None = None,
        language: str | None = None,
    ) -> AsyncIterator[str]:
        del system
        self.calls.append(
            {
                "user": user,
                "history": None if history is None else [dict(turn) for turn in history],
                "language": language,
            }
        )
        if "continue" in user.casefold():
            yield "Continued."
            return
        match = _MARKER.search(user)
        marker = match.group(0) if match else "marker"
        yield f"Noted {marker}."
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            yield GHOST_TOKEN
            return

    async def aclose(self) -> None:
        return None
