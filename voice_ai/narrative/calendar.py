"""Map the 18 simulation chapters onto the 10 official 2027 legs.

Chapter distances are the vendored approach figures. Their sum is the
simulated approach total. The official route is a different figure and is
never split into those chapters.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from voice_ai.narrative.legs import opening_nm_label

# P0-3 figures. The call list and each approach distance are read from the
# vendored expedition file. This module does not import the tools package,
# whose import chain is unrelated to narration.
ROUTE_NM = 38747
SIMULATED_APPROACH_NM = 39384
SIMULATION_YEAR = 2026
CREW_COUNT = 6
DEPARTURE_DATE = "2027-05-15"
DEPARTURE_UTC = "2027-05-15T08:00:00Z"
_EXPEDITION_PATH = Path(__file__).resolve().parents[1] / "tools" / "data" / "expedition.json"

SIMULATION_CHAPTER_COUNT = 18
OFFICIAL_LEG_COUNT = 10
OFFICIAL_DEPARTURE_EN = "15 May 2027"
OFFICIAL_DEPARTURE_FR = "15 mai 2027"

# Geographic groups of the 18 film chapters. Counts are the groups themselves.
_LEG_SPECS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("2027-01", "Méditerranée", "Mediterranean", ("leg-0",)),
    ("2027-02", "Atlantique", "Atlantic", ("leg-1",)),
    ("2027-03", "Caraïbes", "Caribbean", ("leg-2", "leg-3", "leg-4")),
    ("2027-04", "Guyane", "Guiana", ("leg-5",)),
    ("2027-05", "Atlantique nord", "North Atlantic", ("leg-6", "leg-7", "leg-8", "leg-9")),
    ("2027-06", "Pacifique", "Pacific", ("leg-10",)),
    ("2027-07", "Océanie", "Oceania", ("leg-11", "leg-12")),
    ("2027-08", "Océan Indien", "Indian Ocean", ("leg-13",)),
    ("2027-09", "Îles Éparses", "Scattered Islands", ("leg-14", "leg-15", "leg-16")),
    ("2027-10", "Retour à La Rochelle", "Return to La Rochelle", ("leg-17",)),
)

_MONTHS_FR = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)
_MONTHS_EN = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


@dataclass(frozen=True, slots=True)
class Call:
    """One vendored call. Distances come from the expedition file."""

    id: str
    order: int
    name_en: str
    name_fr: str
    role: str
    transport: str
    arrival_utc: str | None
    approach_nm: int | None


@dataclass(frozen=True, slots=True)
class SimulationChapter:
    """One film chapter of the 2026 virtual simulation."""

    id: str
    origin: Call
    dest: Call
    depart_sim: str
    arrive_sim: str
    approach_nm: int | None
    transport: str

    @property
    def depart_official(self) -> str:
        return shift_year(self.depart_sim, 1)

    @property
    def arrive_official(self) -> str:
        return shift_year(self.arrive_sim, 1)


def _parse(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


def shift_year(iso: str, years: int) -> str:
    """Move the calendar year. A missing civil day is refused, not invented."""

    moment = _parse(iso)
    try:
        shifted = moment.replace(year=moment.year + years)
    except ValueError as exc:
        raise ValueError(f"cannot shift {iso} by {years} years") from exc
    rendered = shifted.astimezone(moment.tzinfo).strftime("%Y-%m-%dT%H:%M:%SZ")
    return rendered


def speak_date(iso: str, lang: str) -> str:
    moment = _parse(iso)
    if str(lang or "").lower().startswith("en"):
        return f"{moment.day} {_MONTHS_EN[moment.month - 1]} {moment.year}"
    day = "1er" if moment.day == 1 else str(moment.day)
    return f"{day} {_MONTHS_FR[moment.month - 1]} {moment.year}"


def _simulation_iso(official_iso: str) -> str:
    """The film clock is the official clock moved back one year, not a new voyage."""

    return shift_year(official_iso, -1)


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    if type(value) is not int:
        raise RuntimeError("approach distance must be an integer or null")
    return value


def load_calls() -> tuple[Call, ...]:
    """Read the vendored calls. The file is local. The headline figures must match."""

    document = json.loads(_EXPEDITION_PATH.read_text(encoding="utf-8"))
    if document.get("route_nm") != ROUTE_NM:
        raise RuntimeError("official route in the vendored file drifted")
    if document.get("simulated_approach_nm") != SIMULATED_APPROACH_NM:
        raise RuntimeError("simulation sum in the vendored file drifted")
    if document.get("simulation_year") != SIMULATION_YEAR:
        raise RuntimeError("simulation year in the vendored file drifted")
    if document.get("crew_count") != CREW_COUNT:
        raise RuntimeError("crew count in the vendored file drifted")
    if document.get("departure_date") != DEPARTURE_DATE:
        raise RuntimeError("official departure in the vendored file drifted")
    if document.get("departure_utc") != DEPARTURE_UTC:
        raise RuntimeError("official departure timestamp in the vendored file drifted")
    calls: list[Call] = []
    for row in document.get("stops") or []:
        if not isinstance(row, dict):
            raise TypeError("a vendored call is not an object")
        calls.append(
            Call(
                id=str(row["id"]),
                order=int(row["order"]),
                name_en=str(row["name_en"]),
                name_fr=str(row["name_fr"]),
                role=str(row["role"]),
                transport=str(row["transport"]),
                arrival_utc=row.get("arrival_utc"),
                approach_nm=_optional_int(row.get("approach_nm")),
            )
        )
    calls.sort(key=lambda call: call.order)
    return tuple(calls)


def load_chapters() -> tuple[SimulationChapter, ...]:
    """Build the 18 chapters from the vendored stops. No extra distances."""

    stops = list(load_calls())
    if len(stops) != SIMULATION_CHAPTER_COUNT + 1:
        raise RuntimeError(f"expected {SIMULATION_CHAPTER_COUNT + 1} calls, found {len(stops)}")
    chapters: list[SimulationChapter] = []
    for index, dest in enumerate(stops[1:]):
        origin = stops[index]
        origin_iso = DEPARTURE_UTC if origin.arrival_utc is None else origin.arrival_utc
        if dest.arrival_utc is None:
            raise RuntimeError(f"{dest.id} has no arrival timestamp")
        chapters.append(
            SimulationChapter(
                id=f"leg-{index}",
                origin=origin,
                dest=dest,
                depart_sim=_simulation_iso(origin_iso),
                arrive_sim=_simulation_iso(dest.arrival_utc),
                approach_nm=dest.approach_nm,
                transport=dest.transport,
            )
        )
    approaches = [chapter.approach_nm for chapter in chapters if chapter.approach_nm is not None]
    if sum(approaches) != SIMULATED_APPROACH_NM:
        raise RuntimeError(
            f"simulation approaches sum to {sum(approaches)}, not {SIMULATED_APPROACH_NM}"
        )
    if SIMULATED_APPROACH_NM == ROUTE_NM:
        raise RuntimeError("simulation sum must stay distinct from the official route")
    if len(chapters) != SIMULATION_CHAPTER_COUNT:
        raise RuntimeError("chapter count drifted")
    return tuple(chapters)


def official_legs(chapters: tuple[SimulationChapter, ...] | None = None) -> tuple[dict, ...]:
    """Ten official 2027 legs. Each one names the simulation chapters it covers."""

    rows = chapters if chapters is not None else load_chapters()
    by_id = {chapter.id: chapter for chapter in rows}
    covered: list[str] = []
    legs: list[dict] = []
    for leg_id, name_fr, name_en, chapter_ids in _LEG_SPECS:
        selected = tuple(by_id[chapter_id] for chapter_id in chapter_ids)
        covered.extend(chapter_ids)
        simulation_nm = [chapter.approach_nm for chapter in selected if chapter.approach_nm is not None]
        legs.append(
            {
                "id": leg_id,
                "name_fr": name_fr,
                "name_en": name_en,
                "chapter_ids": list(chapter_ids),
                "from_fr": selected[0].origin.name_fr,
                "to_fr": selected[-1].dest.name_fr,
                "from_en": selected[0].origin.name_en,
                "to_en": selected[-1].dest.name_en,
                "depart_official": selected[0].depart_official,
                "arrive_official": selected[-1].arrive_official,
                "simulation_approach_nm": simulation_nm,
                "official_route_nm": None,
            }
        )
    if len(legs) != OFFICIAL_LEG_COUNT:
        raise RuntimeError("official leg count drifted")
    if covered != [chapter.id for chapter in rows]:
        raise RuntimeError("official legs do not cover each simulation chapter once")
    return tuple(legs)


def alignment_brief(lang: str = "fr") -> str:
    """One sentence that keeps the simulation sum and the official route apart."""

    if str(lang or "").lower().startswith("en"):
        return (
            f"The 2026 virtual simulation has {SIMULATION_CHAPTER_COUNT} chapters "
            f"whose approaches add up to {SIMULATED_APPROACH_NM} nautical miles. "
            f"{SIMULATED_APPROACH_NM} nautical miles is not the official route. "
            f"The official route is {ROUTE_NM} nautical miles. "
            f"The official departure is {OFFICIAL_DEPARTURE_EN}. "
            f"The crew is {CREW_COUNT}. "
            f"The official 2027 expedition is told in {OFFICIAL_LEG_COUNT} legs."
        )
    return (
        f"La simulation virtuelle de 2026 compte {SIMULATION_CHAPTER_COUNT} chapitres "
        f"dont les approches totalisent {SIMULATED_APPROACH_NM} milles nautiques. "
        f"{SIMULATED_APPROACH_NM} milles nautiques n'est pas la route officielle. "
        f"La route officielle fait {ROUTE_NM} milles nautiques. "
        f"Le départ officiel est le {OFFICIAL_DEPARTURE_FR}. "
        f"L'équipage compte {CREW_COUNT} personnes. "
        f"L'expédition officielle de 2027 se raconte en {OFFICIAL_LEG_COUNT} étapes."
    )


def chapter_text(chapter: SimulationChapter, lang: str) -> str:
    """Deterministic chapter. Every number is a vendored date or approach."""

    english = str(lang or "").lower().startswith("en")
    framing = "In the 2026 virtual simulation" if english else "Dans la simulation virtuelle de 2026"
    depart = speak_date(chapter.depart_sim, lang)
    arrive = speak_date(chapter.arrive_sim, lang)
    origin = chapter.origin.name_en if english else chapter.origin.name_fr
    dest = chapter.dest.name_en if english else chapter.dest.name_fr
    if chapter.transport == "flight" or chapter.approach_nm is None:
        if english:
            body = (
                f"{framing}, on {depart}, the crew flies from {origin} to {dest}. "
                f"Arrival on {arrive}. This simulated leg is not a sea passage."
            )
        else:
            body = (
                f"{framing}, le {depart}, l'équipage s'envole de {origin} pour {dest}. "
                f"Arrivée le {arrive}. Cette étape de simulation n'est pas une traversée en mer."
            )
    else:
        label = opening_nm_label(chapter.approach_nm, lang)
        if english:
            body = (
                f"{framing}, on {depart}, Berry-Mappemonde leaves {origin} for {dest}. "
                f"{label}. Arrival on {arrive}."
            )
        else:
            body = (
                f"{framing}, le {depart}, Berry-Mappemonde quitte {origin} pour {dest}. "
                f"{label}. Arrivée le {arrive}."
            )
    if chapter.id == "leg-0":
        if english:
            road = f"{framing}, the expedition leaves Saint-Maur by road for La Rochelle."
        else:
            road = f"{framing}, l'expédition quitte Saint-Maur par la route pour La Rochelle."
        body = f"{road} {body}"
    if chapter.id == "leg-17":
        if english:
            body += " In the 2026 virtual simulation, today, the boat is in La Rochelle."
        else:
            body += " Dans la simulation virtuelle de 2026, aujourd'hui, le bateau est à La Rochelle."
    return body


def chapter_record(chapter: SimulationChapter, lang: str, leg_id: str) -> dict:
    return {
        "id": chapter.id,
        "fromName": chapter.origin.name_fr,
        "toName": chapter.dest.name_fr,
        "fromNameEn": chapter.origin.name_en,
        "toNameEn": chapter.dest.name_en,
        "tA": chapter.depart_sim,
        "tB": chapter.arrive_sim,
        "tAOfficial": chapter.depart_official,
        "tBOfficial": chapter.arrive_official,
        "approachNm": chapter.approach_nm,
        "transport": chapter.transport,
        "text": chapter_text(chapter, lang),
        "simulationYear": SIMULATION_YEAR,
        "officialLegId": leg_id,
    }


def load_alignment(lang: str = "fr") -> dict:
    """Chapters, ten official legs, and the separation between the two distances."""

    chapters = load_chapters()
    legs = official_legs(chapters)
    leg_of = {chapter_id: leg["id"] for leg in legs for chapter_id in leg["chapter_ids"]}
    return {
        "simulation_year": SIMULATION_YEAR,
        "framing_en": "2026 virtual simulation",
        "framing_fr": "simulation virtuelle de 2026",
        "official_departure": DEPARTURE_DATE,
        "official_route_nm": ROUTE_NM,
        "simulated_approach_nm": SIMULATED_APPROACH_NM,
        "crew": CREW_COUNT,
        "chapter_count": SIMULATION_CHAPTER_COUNT,
        "official_leg_count": OFFICIAL_LEG_COUNT,
        "brief": alignment_brief(lang),
        "chapters": [chapter_record(chapter, lang, leg_of[chapter.id]) for chapter in chapters],
        "official_legs": [dict(leg) for leg in legs],
        "ends_in_la_rochelle": True,
    }
