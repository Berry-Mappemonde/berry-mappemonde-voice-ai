"""Deterministic local stand-in for the Captain's model.

Every reply is chosen from the caller text. Nothing here opens a socket,
reads an API key, or accepts a payment.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence

# Word-sized tokens so a ConversationRelay interrupt can cut the second clause.
SEA_STORY_TOKENS: tuple[str, ...] = ("The ", "sea ", "is ", "calm.")
SEA_STORY_HEARD = "The sea"
INVENTED_DOLPHIN = "We saw 99 dolphins beside the boat."
THANKS_REPLY = "Bon vent."


class DeterministicFakeLLM:
    """Scripted token stream. ``calls`` records prompts and never leaves the process."""

    source = "fake"
    model = "deterministic-local"

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def tokens_for(self, user: str) -> list[str]:
        folded = user.casefold()
        if "dolphin" in folded or "dauphin" in folded:
            return [INVENTED_DOLPHIN]
        if "sea story" in folded:
            return list(SEA_STORY_TOKENS)
        if folded.startswith("merci"):
            return [THANKS_REPLY]
        return ["Aye."]

    async def stream(
        self,
        *,
        system: str,
        user: str,
        history: Sequence[Mapping[str, str]] | None = None,
        language: str | None = None,
    ) -> AsyncIterator[str]:
        self.calls.append(
            {
                "system": system,
                "user": user,
                "history_len": 0 if history is None else len(history),
                "language": language,
            }
        )
        for token in self.tokens_for(user):
            yield token

    async def aclose(self) -> None:
        return None
