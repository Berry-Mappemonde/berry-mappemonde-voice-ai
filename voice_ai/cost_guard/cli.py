"""Offline CLI for ``python -m voice_ai.cost_guard --simulate-cap``."""

from __future__ import annotations

import argparse
import sys

from voice_ai.cost_guard.errors import CostGuardError
from voice_ai.cost_guard.store import KillSwitchStore
from voice_ai.cost_guard.twiml import assert_unavailable_twiml, render_active_twiml
from voice_ai.cost_guard.usage import apply_usage_trigger

_SIM_CAP = "5.00"
_SIM_PAYLOAD = {
    "CurrentValue": "5.00",
    "TriggerValue": "5.00",
    "TriggerBy": "price",
    "UsageCategory": "totalprice",
    "DateFired": "Wed, 02 Dec 2026 16:00:00 +0000",
}


def main(argv: list[str] | None = None) -> int:
    """Run the offline cap simulation. Exit 0 when the shut-off and TwiML check out."""
    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.cost_guard",
        description=(
            "Simulate a usage-trigger cap trip on an in-memory kill switch "
            "and print the bilingual unavailable TwiML. No network calls."
        ),
    )
    parser.add_argument(
        "--simulate-cap",
        action="store_true",
        help="Trip a local cap and emit the unavailable TwiML.",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return _exit_code(exc.code)
    if not args.simulate_cap:
        parser.print_usage(sys.stderr)
        return 2
    return simulate_cap()


def simulate_cap() -> int:
    """Trip an in-memory switch at the sample cap and emit TwiML."""
    store = KillSwitchStore(_SIM_CAP)
    before = store.status()
    if before.active or before.trigger_count != 0:
        print("cost-guard simulation failed: store was not idle", file=sys.stderr)
        return 1
    try:
        state = apply_usage_trigger(store, _SIM_PAYLOAD)
        xml = render_active_twiml(state)
        assert_unavailable_twiml(xml)
    except CostGuardError as exc:
        print(f"cost-guard simulation failed: {exc}", file=sys.stderr)
        return 1
    if not state.active or state.trigger_count != 1:
        print("cost-guard simulation failed: kill switch did not trip", file=sys.stderr)
        return 1
    if state.last_triggered_at != "2026-12-02T16:00:00Z":
        print("cost-guard simulation failed: trip time was not applied", file=sys.stderr)
        return 1
    public = state.as_dict()
    sys.stdout.write("cost-guard simulation ok\n")
    sys.stdout.write("active=true\n")
    sys.stdout.write(f"cap_usd={public['cap_usd']}\n")
    sys.stdout.write(f"trigger_count={state.trigger_count}\n")
    sys.stdout.write(f"last_triggered_at={state.last_triggered_at}\n")
    sys.stdout.write("twiml=ok\n")
    sys.stdout.write("network_calls=0\n")
    sys.stdout.write(xml)
    if not xml.endswith("\n"):
        sys.stdout.write("\n")
    return 0


def _exit_code(code: object) -> int:
    if code is None:
        return 0
    if isinstance(code, int):
        return code
    return 2
