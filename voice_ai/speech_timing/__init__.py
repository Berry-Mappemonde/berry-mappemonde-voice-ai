"""Compare the real voice's speaking rate with the rates the code assumes.

During a call, each barge-in logs one ``speech timing`` line: the language,
whether the story was playing, and how many characters and words Twilio
played in how many milliseconds. Nothing in that line is caller text.
``python -m voice_ai.speech_timing`` reads those lines back. It reports the
measured rate per language against ``FILM_ESTIMATE_CPS`` (which sizes the
2, 3, 5 and 10 minute story editions) and ``DEFAULT_WORDS_PER_MINUTE`` (which
paces the story ahead of playback), and passes each within 10 per cent.
"""

from voice_ai.speech_timing.report import (
    DEFAULT_TOLERANCE,
    MIN_SAMPLE_MS,
    Measurement,
    TimingSample,
    measure,
    parse_samples,
)

__all__ = [
    "DEFAULT_TOLERANCE",
    "MIN_SAMPLE_MS",
    "Measurement",
    "TimingSample",
    "measure",
    "parse_samples",
]
