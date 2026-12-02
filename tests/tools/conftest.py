"""Shared paths and the spoken-number check for Captain tools."""

from __future__ import annotations

from pathlib import Path

import pytest

from voice_ai.naviguide.spoken_guard import filter_numbers
from voice_ai.tools.grounding import ToolResult

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FRESH = FIXTURES / "fresh"
STALE = FIXTURES / "stale"
BROKEN = FIXTURES / "broken"
HARNESS = Path(__file__).resolve().parents[2] / "voice_ai" / "harness" / "fixtures"
TOOLS_ROOT = Path(__file__).resolve().parents[2] / "voice_ai" / "tools"

FORBIDDEN_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)


def assert_spoken_grounded(result: ToolResult) -> None:
    """The summary survives ``filter_numbers`` and rejects an invented figure."""

    assert isinstance(result, ToolResult)
    assert set(result.spoken) == {"en", "fr"}
    for text in result.spoken.values():
        assert text.strip()
        for spelled in (False, True):
            kept, dropped = filter_numbers(text, result.facts, spelled=spelled)
            assert dropped == 0
            assert kept == text
        tainted = f"{text} I counted 99999 dolphins."
        kept, dropped = filter_numbers(tainted, result.facts)
        assert dropped == 1
        assert "99999" not in kept


@pytest.fixture
def grounded():
    return assert_spoken_grounded
