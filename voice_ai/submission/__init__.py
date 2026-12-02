"""Offline Devpost submission pack and judge-freeze validator.

``python -m voice_ai.submission --validate`` checks the paste.
``python -m voice_ai.submission --manifest`` prints it.
Neither command opens a socket.
"""

from voice_ai.submission.cli import main
from voice_ai.submission.render import build_manifest, render_json, render_markdown
from voice_ai.submission.validate import validate

__all__ = [
    "build_manifest",
    "main",
    "render_json",
    "render_markdown",
    "validate",
]
