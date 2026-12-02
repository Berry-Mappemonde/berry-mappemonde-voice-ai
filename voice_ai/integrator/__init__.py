"""Post-merge subpackage audit and optional FastAPI extension loader.

``SubpackageAudit`` reads the checkout and ``pyproject.toml``.
``mount_available_extensions`` attaches routers that are already importable.
Neither path opens a socket.
"""

from __future__ import annotations

from voice_ai.integrator.audit import AuditError, SubpackageAudit

__all__ = [
    "KNOWN_EXTENSIONS",
    "AuditError",
    "ExtensionReport",
    "SubpackageAudit",
    "mount_available_extensions",
]


def __getattr__(name: str) -> object:
    """Load the FastAPI helper only when a caller asks for it."""
    if name not in {"ExtensionReport", "KNOWN_EXTENSIONS", "mount_available_extensions"}:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from voice_ai.integrator.extensions import (
        KNOWN_EXTENSIONS,
        ExtensionReport,
        mount_available_extensions,
    )

    values = {
        "ExtensionReport": ExtensionReport,
        "KNOWN_EXTENSIONS": KNOWN_EXTENSIONS,
        "mount_available_extensions": mount_available_extensions,
    }
    value = values[name]
    globals()[name] = value
    return value
