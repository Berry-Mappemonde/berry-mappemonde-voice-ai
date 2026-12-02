"""In-process load, barge-in, reconnect, and latency harness.

``python -m voice_ai.load`` drives concurrent simulated callers against
``create_captain_app``. The model is a fake provider and the snapshots are
local files. The run does not open a socket to any host.
"""

from voice_ai.load.report import LoadReport
from voice_ai.load.runner import run_load

__all__ = ["LoadReport", "run_load"]
