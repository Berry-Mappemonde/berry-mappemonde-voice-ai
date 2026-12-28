"""Digit-free status lines for local snapshots.

These sentences describe freshness only. Figures belong in the tool that
read the payload, next to the facts that contain them.
"""

from __future__ import annotations

from voice_ai.tools.snapshots import SnapshotRecord

_STATUS: dict[str, dict[str, tuple[str, str]]] = {
    # A fresh report needs no comment. "weather" is the sea and the wind together.
    "sea": {
        "missing": (
            "I have no sea report right now.",
            "Je n'ai pas de relevé de mer pour le moment.",
        ),
        "unreadable": (
            "I can't read my sea report.",
            "Je n'arrive pas à lire mon relevé de mer.",
        ),
        "stale": (
            "My sea report is old, so things may have changed.",
            "Mon relevé de mer est ancien, la situation a pu changer.",
        ),
        "fresh": ("", ""),
    },
    "wind": {
        "missing": (
            "I have no wind report right now.",
            "Je n'ai pas de relevé de vent pour le moment.",
        ),
        "unreadable": (
            "I can't read my wind report.",
            "Je n'arrive pas à lire mon relevé de vent.",
        ),
        "stale": (
            "My wind report is old, so things may have changed.",
            "Mon relevé de vent est ancien, la situation a pu changer.",
        ),
        "fresh": ("", ""),
    },
    "weather": {
        "missing": (
            "I have no weather report right now.",
            "Je n'ai pas de relevé météo pour le moment.",
        ),
        "unreadable": (
            "I can't read my weather report.",
            "Je n'arrive pas à lire mon relevé météo.",
        ),
        "stale": (
            "My weather report is old, so things may have changed.",
            "Mon relevé météo est ancien, la situation a pu changer.",
        ),
        "fresh": ("", ""),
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
    """Return ``(english, french)`` for one snapshot's freshness.

    Both are empty for a fresh sea or wind report.
    """

    templates = _STATUS[subject]
    if not record.present:
        return templates["missing"]
    if not record.readable:
        return templates["unreadable"]
    if record.stale is False:
        return templates["fresh"]
    return templates["stale"]
