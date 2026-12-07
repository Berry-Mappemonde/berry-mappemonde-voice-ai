"""Stop identity: exact normalized match, including the Nova Scotia toponym.

``Nouméa`` and ``Noumea`` are the same stop. ``Cannes`` is not
``Dégrad des Cannes``, and ``Scotia`` is not ``Nova Scotia``.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

_PAREN_RE = re.compile(r"\s*\([^)]*\)\s*")
_SPACE_RE = re.compile(r"\s+")

# Territory row ported from the verified toponym table addition.
NOVA_SCOTIA: dict[str, Any] = {
    "id": "ns",
    "iso": "NS",
    "mrgid": 48945,
    "territory": "nouvelle_ecosse",
    "aliases": ("nova scotia", "nouvelle-ecosse", "nouvelle ecosse"),
    "fr": "Nouvelle-Écosse",
    "en": "Nova Scotia",
    "adj_fr": "néo-écossaises",
    "adj_en": "Nova Scotian",
    "prep_fr": "de Nouvelle-Écosse",
    "kind": "territory",
}


def short_name(name: str) -> str:
    return re.sub(r"\s*\(Berry, Indre\)\s*", "", str(name or "")).strip()


def norm_stop(name: str) -> str:
    """``Ajaccio`` equals ``Ajaccio (Corse)``. ``Nouméa`` equals ``Noumea``."""

    stripped = _PAREN_RE.sub(" ", str(name or ""))
    decomposed = unicodedata.normalize("NFD", stripped)
    plain = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
    plain = plain.replace("œ", "oe").replace("Œ", "oe")
    return _SPACE_RE.sub(" ", plain).strip().casefold()


def same_stop(left: str | None, right: str | None) -> bool:
    """Exact identity after ``norm_stop``. A shorter name is not a match."""

    folded_left = norm_stop(str(left or ""))
    folded_right = norm_stop(str(right or ""))
    return bool(folded_left) and folded_left == folded_right


def nova_scotia() -> dict[str, Any]:
    """Return a copy of the Nova Scotia territory row."""

    row = dict(NOVA_SCOTIA)
    row["aliases"] = tuple(NOVA_SCOTIA["aliases"])
    return row


def territory_label(name: str, lang: str = "fr") -> str:
    """French or English label when ``name`` is Nova Scotia. Otherwise ``name``."""

    if norm_stop(name) in {norm_stop(alias) for alias in NOVA_SCOTIA["aliases"]}:
        if str(lang or "").lower().startswith("en"):
            return str(NOVA_SCOTIA["en"])
        return str(NOVA_SCOTIA["fr"])
    return str(name or "").strip()
