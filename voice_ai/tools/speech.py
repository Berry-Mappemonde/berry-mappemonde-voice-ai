"""Digit-free status lines for local snapshots.

These sentences describe freshness only. Figures belong in the tool that
read the payload, next to the facts that contain them.
"""

from __future__ import annotations

from voice_ai.tools.snapshots import SnapshotRecord

_STATUS: dict[str, dict[str, tuple[str, str]]] = {
    "sea": {
        "missing": (
            "I have no local sea snapshot.",
            "Je n'ai pas de relevé de mer en local.",
        ),
        "unreadable": (
            "The sea snapshot could not be read.",
            "Le relevé de mer est illisible.",
        ),
        "stale": (
            "The sea snapshot is stale.",
            "Le relevé de mer est périmé.",
        ),
        "fresh": (
            "The sea snapshot is fresh.",
            "Le relevé de mer est à jour.",
        ),
    },
    "wind": {
        "missing": (
            "I have no local wind snapshot.",
            "Je n'ai pas de relevé de vent en local.",
        ),
        "unreadable": (
            "The wind snapshot could not be read.",
            "Le relevé de vent est illisible.",
        ),
        "stale": (
            "The wind snapshot is stale.",
            "Le relevé de vent est périmé.",
        ),
        "fresh": (
            "The wind snapshot is fresh.",
            "Le relevé de vent est à jour.",
        ),
    },
    "film": {
        "missing": (
            "I have no local film snapshot.",
            "Je n'ai pas de relevé local du film.",
        ),
        "unreadable": (
            "The film snapshot could not be read.",
            "Le relevé du film est illisible.",
        ),
        "stale": (
            "The film snapshot is stale.",
            "Le relevé du film est périmé.",
        ),
        "fresh": (
            "The film snapshot is fresh.",
            "Le relevé du film est à jour.",
        ),
    },
}


def _lines() -> tuple[str, ...]:
    collected: list[str] = []
    for subject in _STATUS.values():
        for pair in subject.values():
            collected.extend(pair)
    return tuple(collected)


STATUS_LINES: tuple[str, ...] = _lines()


def snapshot_status(record: SnapshotRecord, subject: str) -> tuple[str, str]:
    """Return ``(english, french)`` for one snapshot's freshness."""

    templates = _STATUS[subject]
    if not record.present:
        return templates["missing"]
    if not record.readable:
        return templates["unreadable"]
    if record.stale is False:
        return templates["fresh"]
    return templates["stale"]
