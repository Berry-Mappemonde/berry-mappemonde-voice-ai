"""W6 evaluation grid for the Captain.

``python -m voice_ai.eval`` runs the deterministic fake-LLM suite and prints
a Markdown table plus a JSON scorecard. Critical safety failures exit non-zero.
No network calls are made.
"""

from voice_ai.eval.cli import main
from voice_ai.eval.runner import run_evaluation

__all__ = ["main", "run_evaluation"]
