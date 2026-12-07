"""Offline demo for the bilingual expedition quiz.

``python -m voice_ai.outreach --lang en --demo`` speaks three scripted
questions in English. ``--lang fr`` does the same in French. The demo hashes
a fixed school label. It does not read a phone number and it does not open a
socket.
"""

from __future__ import annotations

import argparse
import hashlib
import sys

from voice_ai.outreach.quiz import QUESTION_COUNT, ExpeditionQuizEngine, normalize_quiz_language

_DEMO_LABEL = b"va-29-school-demo"
_DEMO_ANSWERS = {
    "en": ("15 May 2027", "3", "marine conservation"),
    "fr": ("15 mai 2027", "3", "conservation marine"),
}


def demo_caller_hash() -> str:
    """Salt-free SHA-256 of the public school-demo label. Not a phone number."""

    return hashlib.sha256(_DEMO_LABEL).hexdigest()


def run_demo(lang: str = "en") -> str:
    """Play the three-question script and return the spoken lines."""

    language = normalize_quiz_language(lang)
    engine = ExpeditionQuizEngine()
    caller = demo_caller_hash()
    turns = [engine.start(caller, lang=language)]
    for answer in _DEMO_ANSWERS[language]:
        turns.append(engine.answer(caller, answer))
    if any(turn.dropped for turn in turns):
        raise RuntimeError("demo speech failed the number guard")
    last = turns[-1]
    if not last.finished or last.score != QUESTION_COUNT:
        raise RuntimeError("demo did not complete the quiz")
    return "\n\n".join(turn.speech for turn in turns) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Run the offline demo. Return 0 on success, 2 on a bad invocation."""

    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.outreach",
        description=(
            "Speak the offline Berry-Mappemonde expedition quiz. "
            "Three questions, English or French, with no network call."
        ),
    )
    parser.add_argument(
        "--lang",
        choices=("en", "fr"),
        default="en",
        help="Quiz language: en or fr.",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run the scripted three-question demo and print the spoken lines.",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 2 if code is None else int(code)
    if not args.demo:
        parser.print_help(sys.stderr)
        return 2
    try:
        sys.stdout.write(run_demo(args.lang))
    except (RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0
