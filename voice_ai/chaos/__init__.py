"""Deterministic chaos faults and cross-caller memory isolation.

``python -m voice_ai.chaos --run`` exercises a dropped socket, a Track 1 tool
failure, a slow model, and three interleaved callers. The run does not open
a socket, does not read a secret, and does not move money.
"""

from voice_ai.chaos.faults import (
    FAULT_IDS,
    run_faults,
    run_slow_llm,
    run_tool_failure,
    run_websocket_drop,
)
from voice_ai.chaos.hosts import FORBIDDEN_HOSTS
from voice_ai.chaos.isolation import run_isolation
from voice_ai.chaos.report import ChaosReport
from voice_ai.chaos.runner import run_chaos

__all__ = [
    "FAULT_IDS",
    "FORBIDDEN_HOSTS",
    "ChaosReport",
    "run_chaos",
    "run_faults",
    "run_isolation",
    "run_slow_llm",
    "run_tool_failure",
    "run_websocket_drop",
]
