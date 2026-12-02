"""Keep voice-profile tests off the developer environment."""

from __future__ import annotations

import pytest

_CLEARED = (
    "ELEVENLABS_MODEL",
    "ELEVENLABS_SIMILARITY",
    "ELEVENLABS_SPEED",
    "ELEVENLABS_STABILITY",
    "ELEVENLABS_VOICE_ID_EN",
    "ELEVENLABS_VOICE_ID_FR",
)


@pytest.fixture(autouse=True)
def _clear_voice_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _CLEARED:
        monkeypatch.delenv(name, raising=False)
