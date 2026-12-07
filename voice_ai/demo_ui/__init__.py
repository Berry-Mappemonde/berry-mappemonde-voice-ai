"""Self-contained browser judge demo for the Captain.

``create_demo_app`` wraps ``create_captain_app`` with a fake-model captain.
``create_captain_app`` can also mount this router on its own demo captain
when ``VOICE_AI_ENABLE_DEMO_UI`` is on. That mount does not replace the phone
captain. The page at ``/demo`` is inline HTML, CSS, and JavaScript. It does
not load a remote script, stylesheet, font, or map tile, and it never takes
a payment.
"""

from fastapi import APIRouter

from voice_ai.demo_ui.app import create_demo_app, isolated_demo_captain, packaged_snapshot_dir
from voice_ai.demo_ui.router import create_demo_router

__all__ = [
    "create_demo_app",
    "create_demo_router",
    "get_router",
    "isolated_demo_captain",
    "packaged_snapshot_dir",
]


def get_router() -> APIRouter:
    """Judge-demo routes for ``mount_available_extensions``.

    The captain is the local fake-model demo captain. This does not open a
    socket and does not take a payment.
    """

    return create_demo_router(orchestrator=isolated_demo_captain())
