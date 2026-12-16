"""A twenty-second voice report held for moderation.

Submitting stores the report with status ``pending_moderation``. Nothing
here publishes it, places a call, or sends a message.
"""

from __future__ import annotations

from dataclasses import dataclass

from voice_ai.orchestrator.routing import _contains, normalize_utterance

VOICE_REPORT_SECONDS = 20
PENDING_MODERATION = "pending_moderation"

_REPORT_PHRASES = (
    "voice report",
    "rapport vocal",
    "informe de voz",
    "informe vocal",
)
_CONFIRMATION = {
    "fr": "Votre rapport vocal de vingt secondes est en attente de modération.",
    "en": "Your twenty-second voice report is waiting for moderation.",
    "es": "Su informe de voz de veinte segundos queda pendiente de moderación.",
}


@dataclass(frozen=True, slots=True)
class VoiceReport:
    """One stored report. ``status`` stays ``pending_moderation``."""

    duration_seconds: int
    status: str
    language: str
    transcript: str


class PendingModerationQueue:
    """In-memory queue. The only status it writes is ``pending_moderation``."""

    name = PENDING_MODERATION

    def __init__(self) -> None:
        self._items: list[VoiceReport] = []

    def submit(
        self,
        *,
        transcript: str,
        language: str,
        duration_seconds: int = VOICE_REPORT_SECONDS,
    ) -> VoiceReport:
        if isinstance(duration_seconds, bool) or duration_seconds != VOICE_REPORT_SECONDS:
            raise ValueError("a voice report is 20 seconds")
        if language not in _CONFIRMATION:
            raise ValueError("voice report language must be fr, en, or es")
        if not isinstance(transcript, str) or not transcript.strip():
            raise ValueError("voice report transcript is empty")
        report = VoiceReport(
            duration_seconds=VOICE_REPORT_SECONDS,
            status=PENDING_MODERATION,
            language=language,
            transcript=transcript.strip(),
        )
        self._items.append(report)
        return report

    def pending(self) -> tuple[VoiceReport, ...]:
        return tuple(self._items)


def wants_voice_report(text: str) -> bool:
    """True when the caller asks to leave a voice report."""

    return _contains(normalize_utterance(text), _REPORT_PHRASES)


def voice_report_language(text: str, call_language: str) -> str:
    """Language stored on the report: the phrase, otherwise the call."""

    folded = normalize_utterance(text)
    if _contains(folded, ("informe de voz", "informe vocal")):
        return "es"
    if _contains(folded, ("rapport vocal",)):
        return "fr"
    if _contains(folded, ("voice report",)):
        return "en"
    if str(call_language or "").casefold().startswith("fr"):
        return "fr"
    return "en"


def voice_report_confirmation(language: str) -> str:
    """Spoken confirmation. It does not publish the report."""

    return _CONFIRMATION[language]
