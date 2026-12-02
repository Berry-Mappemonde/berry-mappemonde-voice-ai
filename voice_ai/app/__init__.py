"""FastAPI Conversation Relay helpers for the voice plane.

The served process is ``voice_ai.orchestrator.app:create_captain_app``.
``create_app`` remains the library app used by ``RelaySession`` tests.
Importing this package does not build either app.
"""

__all__ = ["app", "create_app"]


def __getattr__(name: str) -> object:
    if name in {"app", "create_app"}:
        from voice_ai.app import main as main_module

        value = getattr(main_module, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
