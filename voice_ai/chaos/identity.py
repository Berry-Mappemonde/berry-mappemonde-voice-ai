"""Fixture caller ids for the isolation suite.

The values are synthetic. The suite hashes them before they are stored.
Nothing here is a credential, and nothing here is a live phone number.
"""

from __future__ import annotations

CHAOS_SALT = "chaos-suite-salt"

CALLER_IDS: dict[str, str] = {
    "A": "+15555550101",
    "B": "+15555550102",
    "C": "+15555550103",
}

PROBE_CALLER_ID = "+15555550199"


def raw_caller_ids() -> tuple[str, ...]:
    """Every synthetic caller id the suite must keep out of storage."""

    return tuple(CALLER_IDS[label] for label in ("A", "B", "C")) + (PROBE_CALLER_ID,)
