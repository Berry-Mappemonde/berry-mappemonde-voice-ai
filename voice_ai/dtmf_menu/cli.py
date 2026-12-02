"""Offline demo: keypad trace plus a zero-PII post-call summary.

``python -m voice_ai.dtmf_menu --demo-summary`` prints a fixed trace.
The sample caller line contains an email, a phone number, and a digit run.
Those values are redacted before they are stored or printed.
"""

from __future__ import annotations

import argparse
import sys

from voice_ai.dtmf_menu.router import MENU, DtmfMenuRouter, DtmfRoute
from voice_ai.dtmf_menu.summary import CallSummary, CallSummaryGenerator

DEMO_EMAIL = "sailor@example.com"
DEMO_PHONE = "+1 202 555 0147"
DEMO_CARD = "9" * 16


def demo_secrets() -> tuple[str, str, str]:
    """Return the fixture values that must not appear in demo output."""
    return DEMO_EMAIL, DEMO_PHONE, DEMO_CARD


def demo_utterance() -> str:
    """Caller line used only to prove redaction. Do not log the return value."""
    email, phone, card = demo_secrets()
    return f"Write to {email} or call {phone}. Keypad {card}."


def build_demo(language: str = "en") -> tuple[tuple[DtmfRoute, ...], CallSummary]:
    """Route the four menu keys and one multi-digit refusal, then summarize."""
    router = DtmfMenuRouter()
    routes = [router.route(key, language=language) for key, _action in MENU]
    _email, _phone, card = demo_secrets()
    routes.append(router.route(card, language=language))
    summary = CallSummaryGenerator().generate(
        routes,
        utterances=(demo_utterance(),),
        sms_sent=False,
    )
    return tuple(routes), summary


def format_trace(routes: tuple[DtmfRoute, ...] | list[DtmfRoute], language: str) -> str:
    """Render the routing trace. Refusals show a reason and a count."""
    lines = ["# DTMF routing trace", f"language: {language}", ""]
    for route in routes:
        if route.accepted:
            lines.append(f"key={route.key} action={route.action} accepted=true")
        else:
            refusal = route.refusal
            reason = "invalid_digit" if refusal is None else refusal.reason
            count = 0 if refusal is None else refusal.digit_count
            lines.append(
                f'key=rejected action=refused accepted=false reason="{reason}" digit_count={count}'
            )
        lines.append(f"spoken: {route.spoken}")
        lines.append("")
    return "\n".join(lines)


def render_demo(language: str = "en") -> str:
    """Full deterministic demo text: trace, JSON summary, Markdown summary."""
    routes, summary = build_demo(language)
    trace = format_trace(routes, language).rstrip("\n")
    payload = summary.to_json().rstrip("\n")
    markdown = summary.to_markdown().rstrip("\n")
    return f"{trace}\n\n## JSON\n{payload}\n\n## Markdown\n{markdown}\n"


def main(argv: list[str] | None = None) -> int:
    """Print the demo. Exit 2 when ``--demo-summary`` is missing or the CLI is misused."""
    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.dtmf_menu",
        description=(
            "Offline DTMF navigation and a zero-PII post-call summary. "
            "The demo does not use the network and does not move money."
        ),
    )
    parser.add_argument(
        "--demo-summary",
        action="store_true",
        help="Print a deterministic DTMF trace and a zero-PII post-call summary.",
    )
    parser.add_argument(
        "--lang",
        choices=("en", "fr"),
        default="en",
        help="Spoken language for the demo trace: en or fr.",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code is None or code == 0:
            return 0
        return int(code)

    if not args.demo_summary:
        print("error: --demo-summary is required", file=sys.stderr)
        return 2

    sys.stdout.write(render_demo(args.lang))
    return 0
