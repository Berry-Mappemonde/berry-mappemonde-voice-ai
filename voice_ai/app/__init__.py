"""FastAPI Conversation Relay orchestrator for the voice plane.

The ``/twiml`` and ``/ws`` flow follows Twilio's public Conversation Relay
protocol. It is original code in this repository. See the README Provenance
section for the unlicensed reference starter that was not copied.
"""

from voice_ai.app.main import app, create_app

__all__ = ["app", "create_app"]
