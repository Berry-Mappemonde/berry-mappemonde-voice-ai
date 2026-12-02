"""Self-contained browser judge demo for the Captain.

``create_demo_app`` wraps ``create_captain_app``. The page at ``/demo`` is
inline HTML, CSS, and JavaScript. It does not load a remote script, stylesheet,
font, or map tile, and it never takes a payment.
"""

from voice_ai.demo_ui.app import create_demo_app, packaged_snapshot_dir
from voice_ai.demo_ui.router import create_demo_router

__all__ = ["create_demo_app", "create_demo_router", "packaged_snapshot_dir"]
