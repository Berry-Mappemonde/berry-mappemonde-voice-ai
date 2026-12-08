"""Parse ``speech timing`` log lines and judge the measured speaking rate."""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from voice_ai.narration.pacing import DEFAULT_WORDS_PER_MINUTE
from voice_ai.narrative.budget import FILM_ESTIMATE_CPS, film_spoken_char_cap

DEFAULT_TOLERANCE = 0.10
# Shorter stretches are mostly the voice starting up, not its speaking rate.
MIN_SAMPLE_MS = 2000
MIN_SAMPLES = 5
MIN_TOTAL_SECONDS = 30.0

_LINE = re.compile(
    r"speech timing lang=(?P<lang>[a-z]{2}) narrating=(?P<narrating>[01]) "
    r"chars=(?P<chars>\d+) words=(?P<words>\d+) ms=(?P<ms>\d+)"
)


@dataclass(frozen=True)
class TimingSample:
    """One barge-in: what Twilio had played, in counts, and for how long."""

    language: str
    narrating: bool
    chars: int
    words: int
    ms: int


@dataclass(frozen=True)
class Measurement:
    """The measured rate for one language, judged against the code's rates."""

    language: str
    source: str
    samples: int
    seconds: float
    chars_per_second: float | None
    words_per_minute: float | None
    cps_deviation: float | None
    wpm_deviation: float | None
    cps_median: float | None
    cps_low: float | None
    cps_high: float | None
    verdict: str


def parse_samples(lines: Iterable[str]) -> list[TimingSample]:
    """Return every ``speech timing`` sample in ``lines``. Other lines are skipped."""

    samples = []
    for line in lines:
        match = _LINE.search(line)
        if match is None:
            continue
        samples.append(
            TimingSample(
                language=match["lang"],
                narrating=match["narrating"] == "1",
                chars=int(match["chars"]),
                words=int(match["words"]),
                ms=int(match["ms"]),
            )
        )
    return samples


def measure(
    samples: Sequence[TimingSample],
    *,
    tolerance: float = DEFAULT_TOLERANCE,
    min_sample_ms: int = MIN_SAMPLE_MS,
) -> list[Measurement]:
    """Judge each language. Story samples are used when there are enough of them."""

    results = []
    for language in sorted({sample.language for sample in samples}):
        usable = [s for s in samples if s.language == language and s.ms >= min_sample_ms]
        story = [s for s in usable if s.narrating]
        chosen, source = (story, "story") if _enough(story) else (usable, "all speech")
        results.append(_judge(language, source, chosen, tolerance))
    return results


def _enough(samples: Sequence[TimingSample]) -> bool:
    seconds = sum(sample.ms for sample in samples) / 1000
    return len(samples) >= MIN_SAMPLES and seconds >= MIN_TOTAL_SECONDS


def _judge(
    language: str, source: str, samples: Sequence[TimingSample], tolerance: float
) -> Measurement:
    seconds = sum(sample.ms for sample in samples) / 1000
    if not _enough(samples):
        return Measurement(
            language, source, len(samples), round(seconds, 1),
            None, None, None, None, None, None, None, "not enough data",
        )
    cps = sum(sample.chars for sample in samples) / seconds
    wpm = sum(sample.words for sample in samples) / (seconds / 60)
    cps_deviation = cps / FILM_ESTIMATE_CPS - 1
    wpm_deviation = wpm / DEFAULT_WORDS_PER_MINUTE - 1
    within = abs(cps_deviation) <= tolerance and abs(wpm_deviation) <= tolerance
    # Per-barge-in rates: a wide spread means the samples disagree, so check by ear.
    rates = sorted(sample.chars / (sample.ms / 1000) for sample in samples)
    return Measurement(
        language,
        source,
        len(samples),
        round(seconds, 1),
        round(cps, 2),
        round(wpm, 1),
        round(cps_deviation, 4),
        round(wpm_deviation, 4),
        round(statistics.median(rates), 2),
        round(rates[0], 2),
        round(rates[-1], 2),
        "pass" if within else "fail",
    )


def render(results: Sequence[Measurement], tolerance: float) -> str:
    """Plain-text report, one block per language."""

    if not results:
        return "No speech timing lines found. Barge in a few times during the story, then retry."
    assumed = (
        f"Assumed: {FILM_ESTIMATE_CPS} characters a second (story editions), "
        f"{DEFAULT_WORDS_PER_MINUTE:g} words a minute (pacing). Tolerance ±{tolerance:.0%}."
    )
    lines = [assumed]
    for result in results:
        lines.append("")
        lines.append(
            f"{result.language}: {result.verdict.upper()} "
            f"({result.samples} samples, {result.seconds:g} s heard, {result.source})"
        )
        if result.chars_per_second is None:
            lines.append(
                f"  Need at least {MIN_SAMPLES} barge-ins of {MIN_SAMPLE_MS // 1000} s or more, "
                f"{MIN_TOTAL_SECONDS:g} s in total."
            )
            continue
        assert result.cps_deviation is not None and result.wpm_deviation is not None
        lines.append(
            f"  {result.chars_per_second:g} characters a second ({result.cps_deviation:+.1%}), "
            f"{result.words_per_minute:g} words a minute ({result.wpm_deviation:+.1%})"
        )
        lines.append(
            f"  Per barge-in: median {result.cps_median:g}, "
            f"range {result.cps_low:g} to {result.cps_high:g} characters a second"
        )
        five_minutes = film_spoken_char_cap(300) / result.chars_per_second / 60
        lines.append(f"  A full 5-minute story edition plays for about {five_minutes:.1f} minutes.")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Exit 0 when every language passes, 1 on a fail, 2 when there isn't enough data."""

    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.speech_timing",
        description="Judge the real voice's speaking rate from Captain logs.",
    )
    parser.add_argument("log", nargs="?", help="log file; standard input when omitted")
    parser.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = parser.parse_args(argv)
    if not math.isfinite(args.tolerance) or args.tolerance <= 0:
        parser.error("--tolerance must be a positive number")
    if args.log:
        text = Path(args.log).read_text(encoding="utf-8", errors="replace")
    else:
        text = sys.stdin.read()
    results = measure(parse_samples(text.splitlines()), tolerance=args.tolerance)
    if args.json:
        print(json.dumps([asdict(result) for result in results], indent=2))
    else:
        print(render(results, args.tolerance))
    verdicts = {result.verdict for result in results}
    if not results or "not enough data" in verdicts:
        return 2 if "fail" not in verdicts else 1
    return 1 if "fail" in verdicts else 0
