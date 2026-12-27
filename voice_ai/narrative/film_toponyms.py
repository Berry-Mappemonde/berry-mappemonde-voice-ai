"""Bilingual water names keyed by exact archived titles, never a country substring.

Adapted from server/toponyms.py (MIT, see vendor/naviguide/LICENSE-NAVIGUIDE-MIT).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "tools" / "data"
_TABLE = {
    row["id"]: row
    for row in json.loads((DATA / "toponymsTable.json").read_text(encoding="utf-8"))["territories"]
}

# Crosswalk for complete card titles. A truncated title, unlisted subdivision
# or contested boundary must not fall through to the sovereign state.
_ZONES = {
    "espagnole": "es",
    "portugaise": "pt",
    "marocaine": "ma",
    "française (France métropolitaine)": "fr",
    "espagnole (Canary Islands)": "ic",
    "portugaise (Madeira)": "pt_madeira",
    "(Cape Verdean)": "cv",
    "(Barbadian)": "bb",
    "(Saint Vincentian)": "vc",
    "française (Martinique)": "mq",
    "française (Guadeloupe)": "gp",
    "française (Saint-Barthélemy)": "bl",
    "française (Saint-Martin)": "mf",
    "néerlandaise (Sint-Eustatius)": "bq_eustatius",
    "vénézuélienne": "ve",
    "(Surinamese)": "sr",
    "française (Guyane)": "gf",
    "française (Polynésie française)": "pf",
    "néo-zélandaise (Cook Islands)": "ck",
    "américaine (American Samoa)": "as",
    "samoane": "ws",
    "(Tongan)": "to",
    "fidjienne": "fj",
    "française (Nouvelle-Calédonie)": "nc",
    "(Papua New Guinean)": "pg",
    "australienne": "au",
    "indonésienne": "id",
    "(Timorese)": "tl",
    "(Sri Lankan)": "lk",
    "(Maldivian)": "mv",
    "(Seychellois)": "sc",
    "(Madagascan)": "mg",
    "française (La Réunion)": "re",
    "(Mauritian)": "mu",
    "française (Terres australes et antarctiques françaises)": "tf",
    "sud-africaine": "za",
}
_TITLES = {f"Zone économique exclusive {key}": value for key, value in _ZONES.items()}
_TITLES["Haute mer"] = "high_seas"


@dataclass(frozen=True)
class Water:
    source: str
    title: str
    status: str
    identity: str = ""
    fr: str = ""
    en: str = ""


def water_card(title: str, source: str) -> Water:
    if title.startswith("Overlapping claim "):
        return Water(source, title, "withheld-disputed")
    identity = _TITLES.get(title)
    if identity is None:
        return Water(source, title, "withheld-unmapped")
    row = _TABLE[identity]
    if row["kind"] == "high_seas":
        return Water(source, title, "verified", identity, "la haute mer", "the high seas")
    tail = row["prep_fr"] or row["adj_fr"]
    english = row["en"] if row["prep_fr"] else row["adj_en"]
    if not tail or not english:
        return Water(source, title, "withheld-incomplete", identity)
    if identity in {"ic", "ck", "tf"}:
        english = "the " + english
    en = f"the waters of {english}" if row["prep_fr"] else f"{english} waters"
    return Water(source, title, "verified", identity, f"les eaux {tail}", en)
