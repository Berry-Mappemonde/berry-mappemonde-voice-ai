"""Command line for the VA-21 ConversationRelay demo.

Run from the repository root:

    python -m voice_ai.audio_sim --out-dir va-21-demo

The process does not open a socket, call Twilio, call ElevenLabs, or take a payment.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from voice_ai.audio_sim.render import build_artifacts, write_artifacts
from voice_ai.audio_sim.replay import normalize_now
from voice_ai.audio_sim.replay import run_simulation as replay_call

_SID = r"CA-[A-Z0-9-]{2,32}"


def _now_arg(value: str) -> str:
    try:
        return normalize_now(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _sid_arg(value: str) -> str:
    if re.fullmatch(_SID, value) is None:
        raise argparse.ArgumentTypeError("call sid must look like CA-VA21-DEMO")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.audio_sim",
        description=(
            "Replay a scripted ConversationRelay call in-process and write "
            "EN/FR subtitles, a guardrail trace, and a three-minute storyboard. "
            "Official departure is 15 May 2027. The 2026 film is the virtual simulation."
        ),
    )
    parser.add_argument(
        "--out-dir",
        default="va-21-demo",
        help="Directory for captain.en.srt, captain.fr.srt, the VTT pair, trace.json, and storyboard.md.",
    )
    parser.add_argument(
        "--snapshot-dir",
        default=None,
        help="Local snapshot directory. Defaults to the packaged harness fixtures.",
    )
    parser.add_argument(
        "--call-sid",
        default="CA-VA21-DEMO",
        type=_sid_arg,
        help="Synthetic call sid stored in the trace. Default: CA-VA21-DEMO.",
    )
    parser.add_argument(
        "--now",
        default="2026-12-02T12:00:00Z",
        type=_now_arg,
        help="Virtual UTC timestamp for the next-stop tool. Must be before 2027-05-15.",
    )
    return parser


def run_simulation(
    *,
    out_dir: str | Path,
    snapshot_dir: str | Path | None = None,
    call_sid: str = "CA-VA21-DEMO",
    now: str = "2026-12-02T12:00:00Z",
) -> dict[str, str]:
    """Run the demo and write its files. Returns the file contents."""

    simulation = replay_call(snapshot_dir=snapshot_dir, call_sid=call_sid, now=now)
    files = build_artifacts(simulation)
    write_artifacts(Path(out_dir), files)
    return files


def main(argv: list[str] | None = None) -> int:
    """Return 0 on success, 2 for bad arguments, and 1 when the demo cannot be built."""

    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return int(code)
    try:
        run_simulation(
            out_dir=args.out_dir,
            snapshot_dir=args.snapshot_dir,
            call_sid=args.call_sid,
            now=args.now,
        )
    except (FileNotFoundError, RuntimeError, ValueError, OSError) as exc:
        print(f"va-21 simulation failed: {exc}", file=sys.stderr)
        return 1
    print("va-21 conversation relay simulation complete")
    return 0
