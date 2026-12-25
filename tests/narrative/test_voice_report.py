"""A voice report is twenty seconds and stays in pending_moderation."""

from __future__ import annotations

import subprocess
import sys

import pytest

from voice_ai.narrative.voice_report import (
    PENDING_MODERATION,
    VOICE_REPORT_SECONDS,
    PendingModerationQueue,
    voice_report_confirmation,
    voice_report_language,
    wants_voice_report,
)


def test_submit_stores_twenty_seconds_pending_moderation() -> None:
    queue = PendingModerationQueue()
    report = queue.submit(transcript="The harbor is calm.", language="en")
    assert queue.name == PENDING_MODERATION
    assert report.duration_seconds == VOICE_REPORT_SECONDS == 20
    assert report.status == PENDING_MODERATION == "pending_moderation"
    assert queue.pending() == (report,)
    assert "moderation" in voice_report_confirmation("en")
    assert "moderación" in voice_report_confirmation("es")
    assert "modération" in voice_report_confirmation("fr")


@pytest.mark.parametrize("seconds", [0, 19, 21, 30, True])
def test_any_other_duration_is_refused(seconds: object) -> None:
    queue = PendingModerationQueue()
    with pytest.raises(ValueError, match="20 seconds"):
        queue.submit(transcript="The harbor is calm.", language="fr", duration_seconds=seconds)  # type: ignore[arg-type]
    assert queue.pending() == ()


def test_the_module_imports_on_its_own() -> None:
    completed = subprocess.run(
        [sys.executable, "-c", "import voice_ai.narrative.voice_report"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_phrase_language() -> None:
    assert wants_voice_report("I want to leave a voice report.")
    assert wants_voice_report("Je laisse un rapport vocal.")
    assert wants_voice_report("Dejo un informe de voz.")
    assert not wants_voice_report("Tell me the story.")
    assert voice_report_language("informe vocal", "en-US") == "es"
    assert voice_report_language("rapport vocal", "en-US") == "fr"
    assert voice_report_language("voice report", "fr-FR") == "en"
