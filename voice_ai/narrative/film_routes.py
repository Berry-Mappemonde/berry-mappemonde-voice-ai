"""Independent bilingual chapter sheets. Neither narration nor callers supply facts."""

from __future__ import annotations

import itertools
import json
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from voice_ai.narrative.calendar import CREW_COUNT, ROUTE_NM, load_calls, official_legs, speak_date
from voice_ai.narrative.coast import coast_geo
from voice_ai.narrative.film_toponyms import DATA, Water, water_card
from voice_ai.narrative.stops import same_stop

PUBLIC = "expedition.json"
STEPS = "calendar.official_legs"
ARCHIVE = "tour1_passages.json"
ISLANDS = "tour1_islands.json"


@dataclass(frozen=True)
class Fact:
    fr: str
    en: str
    source: str

    def say(self, lang: str) -> str:
        if lang not in ("fr", "en"):
            raise ValueError(lang)
        return getattr(self, lang)


@dataclass(frozen=True)
class Sheet:
    id: str
    transport: str
    facts: Mapping[str, Fact]
    start: str | None = None
    end: str | None = None
    waters: tuple[Water, ...] = ()

    def __post_init__(self):
        if (
            self.transport not in ("road", "flight", "sea")
            or not {"origin", "dest"} <= self.facts.keys()
        ):
            raise ValueError(f"Incomplete leg {self.id}")
        if any(not (f.fr.strip() and f.en.strip() and f.source) for f in self.facts.values()):
            raise ValueError(f"Missing evidence in {self.id}")
        if self.transport != "sea" and (
            self.waters
            or any(
                k.startswith(("water_", "distance", "approach", "project_", "wind_"))
                for k in self.facts
            )
        ):
            raise ValueError(f"Marine evidence on {self.transport} leg {self.id}")
        approved = {}
        for card in self.waters:
            if card != water_card(card.title, card.source):
                raise ValueError(f"Mismatched water source in {self.id}")
            if card.status == "verified":
                approved.setdefault("water_" + card.identity, Fact(card.fr, card.en, card.source))
        if any(f != approved.get(k) for k, f in self.facts.items() if k.startswith("water_")):
            raise ValueError(f"Unverified water in {self.id}")
        for key, instant in (("departure", self.start), ("arrival", self.end)):
            if key in self.facts and (
                not instant
                or any(
                    self.facts[key].say(lang) != speak_date(instant, lang) for lang in ("fr", "en")
                )
            ):
                raise ValueError(f"Mismatched {key} in {self.id}")
        object.__setattr__(self, "facts", MappingProxyType(dict(self.facts)))

    def at(self, key: str, lang: str) -> str:
        return self.facts[key].say(lang)


def _read(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def _literal(value: str, source: str) -> Fact:
    return Fact(value, value, source)


def _number(value: int, source: str) -> Fact:
    return Fact(f"{value:,}".replace(",", " "), f"{value:,}", source)


def _endpoints(leg: dict) -> dict[str, Fact]:
    facts = {}
    for field, key in (("from", "origin"), ("to", "dest")):
        fr, en = (leg[f"{field}_{lang}"] for lang in ("fr", "en"))
        facts[key] = Fact(fr.split(" (")[0], en.split(" (")[0], STEPS)
        if " (" in fr and " (" in en:
            facts[key + "_region"] = Fact(fr.split(" (")[1][:-1], en.split(" (")[1][:-1], STEPS)
    return facts


# Only titles with an unambiguous bilingual rendering are eligible for narration.
_WINDS = {
    "vents d'ouest": ("vents d’ouest", "westerlies"),
    "alizés de nord-est": ("alizés de nord-est", "northeast trade winds"),
    "alizés de sud-est": ("alizés de sud-est", "southeast trade winds"),
    "tramontane": ("tramontane", "tramontane"),
}
_COASTS = {
    "Basse-Terre",
    "Saint John's",
    "Paramaribo",
    "Dili",
    "Saint-Denis",
    "Jamestown",
    "Pago Pago",
}


def _crossing(leg: dict, evidence: list, facts: dict) -> tuple[Water, ...]:
    origin, dest, family, events = evidence
    if (origin, dest) != (leg["from_fr"], leg["to_fr"]):
        raise ValueError(f"Unmatched passage for {leg['id']}")
    waters = []
    for ref, kind, title in events:
        src = f"{ARCHIVE}#{family}/{ref}"
        if kind == "zee":
            card = water_card(title, src)
            waters.append(card)
            if card.status == "verified":
                facts.setdefault("water_" + card.identity, Fact(card.fr, card.en, src))
        elif kind == "climo" and title in _WINDS:
            index = sum(k.startswith("wind_") for k in facts)
            facts[f"wind_{index}"] = Fact(*_WINDS[title], src)
        elif kind == "coast":
            if title in _COASTS and not same_stop(title, dest):
                facts.setdefault("coast", _literal(title, src))
            elif title == "le détroit de Gibraltar — Tanger — Algeciras":
                strait = coast_geo(title)
                if strait is None:
                    raise ValueError("Unknown strait")
                facts["strait"] = Fact(strait[0], strait[1], src)
                facts["south"] = Fact("Tanger", "Tangier", src)
                facts["north"] = _literal("Algeciras", src)
            elif title == "la Corse — Calvi — Bastia — Porto-Vecchio":
                facts["coastline"] = Fact(
                    "Calvi, Bastia et Porto-Vecchio", "Calvi, Bastia and Porto-Vecchio", src
                )
        elif kind == "sci" and title.startswith("Argo ") and title[5:].isdigit():
            facts["float"] = _literal(title.split()[0], src)
    return tuple(waters)


def official_route() -> tuple[Sheet, ...]:
    """Bind descriptive simulation cards to matching passages, with the public clock."""
    data = _read(PUBLIC)
    archive = _read(ARCHIVE)
    if (data["route_nm"], data["crew_count"]) != (ROUTE_NM, CREW_COUNT):
        raise ValueError("Official totals have changed")
    legs = official_legs()
    calls = load_calls()
    if len(archive["legs"]) != len(legs) - 2:
        raise ValueError("Incomplete archive index")
    route = []
    for i, leg in enumerate(legs):
        mode = leg["transport"]
        facts = _endpoints(leg)
        start, end = leg["depart_official"], leg["arrive_official"]
        waters = ()
        if i == 0:
            facts["departure"] = Fact(speak_date(start, "fr"), speak_date(start, "en"), STEPS)
            facts["crew"] = (
                _literal("six", PUBLIC) if CREW_COUNT == 6 else _number(CREW_COUNT, PUBLIC)
            )
            facts["boat"] = _literal(data["boat"], PUBLIC)
        elif end:
            facts["arrival"] = Fact(speak_date(end, "fr"), speak_date(end, "en"), STEPS)
            stop = calls[i]
            if mode == "sea":
                waters = _crossing(leg, archive["legs"][i - 1], facts)
                if stop.approach_nm:
                    facts["approach"] = _number(stop.approach_nm, f"{PUBLIC}#{stop.id}/approach_nm")
                if stop.id == "papeete":
                    facts["catamaran"] = Fact("le catamaran", "the catamaran", PUBLIC + "#vessel")
                if stop.id == "ajaccio":
                    facts["route_nm"] = _number(ROUTE_NM, PUBLIC)
                # A project belongs to the passage, not automatically to the port.
                for p in data["projects"]:
                    if p["stop_id"] == stop.id and 0 <= p["distance_nm"] <= 30:
                        src = f"{PUBLIC}#{p['id']}"
                        facts["project_" + p["id"]] = Fact(p["name_fr"], p["name_en"], src)
                        if p["id"] == "damselfish-corals":
                            facts["reef"] = Fact(
                                "les coraux préférés des poissons-demoiselles",
                                "the corals that damselfish prefer",
                                src,
                            )
                        if p["id"] == "kosa":
                            facts["citizens"] = Fact("Kosa", "Kosa", src)
                        if p["id"] == "iseo":
                            facts["islets"] = Fact("les Îles Éparses", "the Scattered Islands", src)
                            facts["study"] = _literal("ISEO", src)
                        if p["id"] == "animlagon":
                            facts["lagoon"] = _literal("Animlagon", src)
                        if p["id"] == "conch-survey":
                            facts["conch"] = Fact(
                                "Saint-Christophe-et-Niévès", "St Kitts and Nevis", src
                            )
                if stop.id == "la-rochelle-return":
                    facts["boat"] = _literal(data["boat"], PUBLIC)
            if stop.id in {"halifax", "saint-pierre", "halifax-return", "cayenne-return"}:
                # Transport change also documented in the October raw film, legs 6–9.
                src = "film_150_raw_2026-10-29.json#" + leg["chapter_ids"][0]
                if stop.id in {"halifax", "cayenne-return"}:
                    facts["vessel"] = Fact("le catamaran", "the catamaran", src)
                else:
                    facts["vessel"] = Fact("un second voilier", "a second sailboat", src)
        route.append(Sheet(f"leg-{i}", mode, facts, start, end, waters))
    return tuple(route)


_COMPASS = (
    ("nord", "north"),
    ("nord-est", "northeast"),
    ("est", "east"),
    ("sud-est", "southeast"),
    ("sud", "south"),
    ("sud-ouest", "southwest"),
    ("ouest", "west"),
    ("nord-ouest", "northwest"),
)


def _atlas(row: dict, prefix: str) -> dict[str, Fact]:
    src = f"{ISLANDS}#{row['id']}"
    facts = {prefix + "port": _literal(row["port"], src)}
    if row["city"] == "Ponta Delgada":
        facts["port"] = Fact("port de Ponta Delgada", "port of Ponta Delgada", src)
    if row["city"] == "Caniçal" and "Port commercial" in row["note"]:
        facts["role"] = Fact("port de commerce", "commercial harbour", src)
    for name in ("Faial", "Terceira", "São Miguel"):
        if name in row["note"]:
            facts[prefix + "island"] = _literal(name, src)
    for month, code in (("jan", "01"), ("jul", "07")):
        wind, wave = row["wind-" + code], row["wave-" + code]
        direction = wind["from_deg"]
        if direction not in range(0, 360, 45):
            raise ValueError("Unknown wind direction")
        facts[prefix + month + "_wind"] = Fact(*_COMPASS[direction // 45], src + "/wind-" + code)
        pct = str(round(wind["frequency_pct"]))
        facts[prefix + month + "_pct"] = _literal(pct, src + "/wind-" + code)
        for quantile in ("p50", "p90"):
            height = wave[f"hs_{quantile}_m"]
            if height <= 0:
                raise ValueError("Missing wave height")
            # Use a spoken unit at decimetre precision rather than strings of centimetres.
            decimetres = round(height * 10)
            whole, fraction = divmod(decimetres, 10)
            fr = f"{whole} mètre" + ("s" if whole > 1 else "")
            en = f"{whole} metre" + ("s" if whole != 1 else "")
            if fraction:
                fr += f" {fraction * 10}"
                en = f"{whole}.{fraction} metres"
            facts[prefix + month + "_" + quantile] = Fact(fr, en, src + "/wave-" + code)
    return facts


def islands_route() -> tuple[Sheet, ...]:
    """A separate, undated control itinerary. No track, timings or distance."""
    ports = _read(ISLANDS)["ports"]
    if len(ports) != 7 or len({p["id"] for p in ports}) != 7:
        raise ValueError("Incomplete witness")
    sheets = []
    for i, (a, b) in enumerate(itertools.pairwise(ports)):
        facts = {
            "origin": _literal(a["city"], a["id"]),
            "dest": _literal(b["city"], b["id"]),
            **_atlas(b, ""),
        }
        if i == 0:
            facts.update(_atlas(a, "start_"))
            facts["end_port"] = _literal(ports[-1]["city"], ports[-1]["id"])
            facts["calls"] = Fact("sept", "seven", ISLANDS)
            facts["marina"] = _literal(a["port"].split(" / ")[-1], a["id"])
            facts["zone"] = Fact("Açores", "the Azores", a["id"])
            facts["years"] = Fact("1993 à 2019", "1993 to 2019", ISLANDS + "/wave")
            facts["median"] = Fact("la moitié", "half", ISLANDS + "/wave/p50")
        if b["city"] == "Funchal" and b["zone"] == "Madeira":
            facts["zone_end"] = Fact("Madère", "Madeira", b["id"])
            if not all(a[key] == b[key] for key in ("wave-01", "wave-07")):
                raise ValueError("The two stops no longer share a wave cell")
        if a["zone"] != b["zone"]:
            facts["zone"] = Fact("Madère", "Madeira", b["id"])
        facts["jan"] = Fact("janvier", "January", ISLANDS + "/01")
        facts["jul"] = Fact("juillet", "July", ISLANDS + "/07")
        if i == 1:
            if "Terceira" not in a["note"] or "Terceira" not in b["note"]:
                raise ValueError("Island mismatch")
            facts["start_port"] = _literal(a["port"], a["id"])
            facts["wind_period"] = Fact("1994 à 2020", "1994 to 2020", ISLANDS + "/wind")
        if i == 2:
            facts["ratio"] = Fact(
                "un relevé sur dix", "one reading in ten", ISLANDS + "/wave-01/p90"
            )
        if i == 3:
            if (
                a["wind-07"]["from_deg"] != b["wind-07"]["from_deg"]
                or a["wind-07"]["frequency_pct"] >= b["wind-07"]["frequency_pct"]
            ):
                raise ValueError("Wind comparison no longer valid")
            facts["prev_zone"] = Fact("les Açores", "the Azores", a["id"])
            facts["earlier_wind"] = _literal(
                str(round(a["wind-07"]["frequency_pct"])), a["id"] + "/wind-07"
            )
        if i == 4 and (
            facts["jan_wind"].fr != facts["jul_wind"].fr
            or b["wind-07"]["frequency_pct"] <= b["wind-01"]["frequency_pct"]
        ):
            raise ValueError("Wind sectors diverged")
        sheets.append(Sheet(f"island-{i}", "sea", facts))
    return tuple(sheets)
