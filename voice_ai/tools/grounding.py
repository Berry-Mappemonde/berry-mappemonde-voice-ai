"""Tool results whose spoken lines stay inside the number guard.

A Captain tool may say a figure only when that figure is already in its
``facts``. ``voice_ai.naviguide.spoken_guard.filter_numbers`` is the check,
for the plain digit scan and for spelled-out numbers, in English and French.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any


class GroundingError(RuntimeError):
    """A spoken summary contains a figure that is not in its facts."""


def finite_number(value: Any) -> float | None:
    """Return a finite float, or None when ``value`` is not one.

    Booleans are rejected. Negative zero is folded to zero.
    """

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    if number == 0:
        return 0.0
    return number


def json_number(value: Any) -> int | float | None:
    """Finite number as an int when it is integral, otherwise a float."""

    number = finite_number(value)
    if number is None:
        return None
    if number.is_integer() and abs(number) < 10**15:
        return int(number)
    return number


def number_token(value: Any) -> str:
    """Digits that ``filter_numbers`` accepts when ``value`` is in the facts."""

    number = json_number(value)
    if number is None:
        raise ValueError("number is not finite")
    if isinstance(number, int):
        return str(number)
    return json.dumps(number)


def join_sentences(parts: list[str]) -> str:
    """Join short spoken sentences with single spaces."""

    sentences: list[str] = []
    for part in parts:
        text = " ".join(part.split())
        if not text:
            continue
        if text[-1] not in ".!?":
            text += "."
        sentences.append(text)
    return " ".join(sentences)


def ensure_grounded(spoken: Mapping[str, str], facts: Mapping[str, Any]) -> None:
    """Raise when any English or French sentence would be dropped."""

    for lang in ("en", "fr"):
        text = spoken[lang]
        if not isinstance(text, str) or not text.strip():
            raise GroundingError(f"{lang} summary is empty")
        for spelled in (False, True):
            kept, dropped = _filter(text, facts, spelled=spelled)
            if dropped or kept != text:
                raise GroundingError(
                    f"{lang} summary is not grounded "
                    f"(spelled={spelled}, dropped={dropped})"
                )


def _filter(text: str, facts: Mapping[str, Any], *, spelled: bool) -> tuple[str, int]:
    # Imported lazily so a caller can monkeypatch the public function before use.
    from voice_ai.naviguide.spoken_guard import filter_numbers

    return filter_numbers(text, facts, spelled=spelled)


@dataclass(frozen=True, slots=True)
class ToolResult:
    """Spoken summary plus the facts that justify its figures."""

    name: str
    ok: bool
    spoken: Mapping[str, str]
    facts: Mapping[str, Any]

    def __post_init__(self) -> None:
        if set(self.spoken) != {"en", "fr"}:
            raise ValueError("spoken must contain en and fr")
        spoken = {
            "en": join_sentences([str(self.spoken["en"])]),
            "fr": join_sentences([str(self.spoken["fr"])]),
        }
        facts = deepcopy(dict(self.facts))
        ensure_grounded(spoken, facts)
        object.__setattr__(self, "spoken", spoken)
        object.__setattr__(self, "facts", facts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "ok": self.ok,
            "spoken": {"en": self.spoken["en"], "fr": self.spoken["fr"]},
            "facts": deepcopy(dict(self.facts)),
        }


def make_result(
    name: str,
    *,
    ok: bool,
    facts: Mapping[str, Any],
    en: list[str],
    fr: list[str],
) -> ToolResult:
    """Build a grounded result from English and French sentence lists."""

    return ToolResult(
        name=name,
        ok=ok,
        spoken={"en": join_sentences(en), "fr": join_sentences(fr)},
        facts=dict(facts),
    )
