"""In-process ConversationRelay simulator for the W7 demo.

The package replays scripted Twilio frames against ``create_captain_app``
and writes subtitles, a guardrail trace, and a three-minute storyboard.
It does not open a socket and it does not take a payment.
"""

from voice_ai.audio_sim.cli import main, run_simulation

__all__ = ["main", "run_simulation"]
