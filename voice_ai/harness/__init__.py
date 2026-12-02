"""Text harness for the Captain. No live call and no payment.

``python -m voice_ai.harness`` opens a terminal chat. Tests call
``run_session`` with a scripted line list and the fake LLM provider.
"""

from voice_ai.harness.session import (
    build_provider,
    check_money_refusal,
    main,
    run_session,
)
from voice_ai.harness.snapshots import (
    default_snapshot_dir,
    load_snapshot_facts,
    resolve_snapshot_dir,
)

__all__ = [
    "build_provider",
    "check_money_refusal",
    "default_snapshot_dir",
    "load_snapshot_facts",
    "main",
    "resolve_snapshot_dir",
    "run_session",
]
