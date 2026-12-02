"""Bilingual expedition quiz for callers and school classes.

The quiz speaks only the official Berry-Mappemonde logbook: departure on
15 May 2027, a route of 38747 nautical miles, a crew of 6, and marine
conservation at the stopovers. A 2026 date is the virtual simulation, not
the departure. Sessions are keyed by a caller hash. Nothing here opens a
socket or takes a payment.
"""

from voice_ai.outreach.quiz import (
    CREW_COUNT,
    DEPARTURE_DATE,
    QUESTION_COUNT,
    QUESTIONS,
    ROUTE_NM,
    SIMULATION_YEAR,
    ExpeditionQuizEngine,
    QuizQuestion,
    QuizTurn,
    SpeechSegment,
    guard_quiz_speech,
    normalize_quiz_language,
    parse_quiz_choice,
)

__all__ = [
    "CREW_COUNT",
    "DEPARTURE_DATE",
    "QUESTIONS",
    "QUESTION_COUNT",
    "ROUTE_NM",
    "SIMULATION_YEAR",
    "ExpeditionQuizEngine",
    "QuizQuestion",
    "QuizTurn",
    "SpeechSegment",
    "guard_quiz_speech",
    "normalize_quiz_language",
    "parse_quiz_choice",
]
