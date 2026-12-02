"""Offline release-readiness gates for the Captain package.

``python -m voice_ai.release_check`` runs every gate on the local tree and
prints a text or JSON report. Importing this package does not open a socket.
"""

from voice_ai.release_check.cli import main
from voice_ai.release_check.runner import run_release_check

__all__ = ["main", "run_release_check"]
