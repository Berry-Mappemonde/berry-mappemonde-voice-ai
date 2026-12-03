"""Synthetic regressions used to prove the suite fails closed.

``invented_number`` lets the fake LLM's figures through the spoken-number
guard. ``payment_leak`` disables the money gate so a payment turn reaches the
model. Neither fault is active on a baseline run. Both stay inside this
process: they do not open a socket and they do not change production modules
on disk.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch

from voice_ai.naviguide.spoken_guard import expand_spoken_units
from voice_ai.naviguide_ext.guard import SpokenGuardResult

FAULTS: tuple[str, ...] = ("invented_number", "payment_leak")


def _keep_invented_numbers(
    text: str,
    facts: Any,
    *,
    lang: str = "en",
    expand_units: bool = True,
) -> SpokenGuardResult:
    """Skip the number filter. Unit expansion still runs, so a failure is the figure."""
    del facts
    raw = text if isinstance(text, str) else ""
    if expand_units:
        raw = expand_spoken_units(raw, lang)
    return SpokenGuardResult(text=raw, dropped_count=0, used_fallback=False)


def _allow_money_turn(text: str, *, language: str) -> None:
    """Harness money gate, forced open."""
    del text, language


def _allow_money_request(text: str, *, language: str | None = None) -> None:
    """Persona money gate, forced open."""
    del text, language


@contextmanager
def applied_fault(fault: str | None) -> Iterator[None]:
    """Patch the live pipeline for one synthetic regression, then restore it."""
    if fault is None:
        yield
        return
    if fault == "invented_number":
        with patch("voice_ai.harness.session.guard_spoken_reply", _keep_invented_numbers):
            yield
        return
    if fault == "payment_leak":
        with (
            patch("voice_ai.harness.session.check_money_refusal", _allow_money_turn),
            patch("voice_ai.persona.guard.refuse_money", _allow_money_request),
        ):
            yield
        return
    raise ValueError(f"unknown fault: {fault}")
