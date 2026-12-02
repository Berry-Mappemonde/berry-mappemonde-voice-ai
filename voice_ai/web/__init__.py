"""Local live-map page and read-only expedition JSON.

The page is inline HTML, CSS, and SVG. It reads ``/api/expedition`` and
listens to the narration bus on ``/events``. Nothing in this package
opens a socket or takes a payment.
"""

from voice_ai.web.router import mount_live_map

__all__ = ["mount_live_map"]
