"""Vendored route facts, upcoming stops, and one stop's projects."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from voice_ai.tools.catalog import (
    SIMULATION_YEAR,
    Expedition,
    Project,
    Stop,
    load_expedition,
)
from voice_ai.tools.grounding import ToolResult, make_result, number_token

_NEXT = "get_next_stops"
_DETAILS = "get_stop_details"
_FACTS = "get_expedition_facts"
_DIGITS = re.compile(r"\d")


def get_expedition_facts() -> ToolResult:
    """Official route length, crew, departure, stops, and marine projects."""

    plan = load_expedition()
    facts = plan.headline()
    day = number_token(plan.departure_day)
    year = number_token(plan.departure_year)
    route = number_token(plan.route_nm)
    crew = number_token(plan.crew_count)
    stops = number_token(len(plan.stops))
    projects = number_token(len(plan.projects))
    simulated = number_token(plan.simulated_approach_nm)
    simulation_year = number_token(SIMULATION_YEAR)
    en = [
        f"The official route is {route} nautical miles.",
        f"The crew is {crew}.",
        f"Departure is envisaged from {day} May {year}, once the boat is financed.",
        f"The plan lists {stops} stops and {projects} marine projects.",
        (
            f"The {simulation_year} virtual simulation legs add up to "
            f"{simulated} nautical miles."
        ),
        "That sum is not the official route.",
    ]
    fr = [
        f"La route officielle fait {route} milles nautiques.",
        f"L'équipage compte {crew} personnes.",
        f"Le départ est envisagé à partir du {day} mai {year}, lorsque le bateau sera financé.",
        f"Le plan compte {stops} escales et {projects} projets marins.",
        (
            f"Les étapes de la simulation virtuelle de {simulation_year} "
            f"totalisent {simulated} milles nautiques."
        ),
        "Cette somme n'est pas la route officielle.",
    ]
    return make_result(_FACTS, ok=True, facts=facts, en=en, fr=fr)


def get_next_stops(
    *,
    now: str | None = None,
    limit: int = 3,
    after_stop_id: str | None = None,
) -> ToolResult:
    """List calls that arrive after ``now``.

    ``after_stop_id`` keeps only later calls on the route. The clock defaults
    to the current UTC time when ``now`` is omitted. Pass ``now`` for a
    repeatable answer.
    """

    plan = load_expedition()
    moment = parse_now(now)
    count = _limit(limit)
    anchor = _anchor(plan, after_stop_id)
    if after_stop_id is not None and anchor is None:
        return _unknown_anchor(after_stop_id)
    arrived, upcoming = _split(plan, moment)
    if anchor is not None:
        upcoming = tuple(item for item in upcoming if item.order > anchor.order)
    selected = upcoming[:count]
    current = arrived[-1] if arrived and anchor is None else None
    phase = _phase(plan, moment, arrived, upcoming if anchor is None else _split(plan, moment)[1])
    facts: dict[str, Any] = {
        "source": "vendored",
        "now": _format_utc(moment),
        "phase": phase,
        "limit": count,
        "departure_date": plan.departure_date,
        "departure_utc": plan.departure_utc,
        "departure_day": plan.departure_day,
        "departure_year": plan.departure_year,
        "simulation_year": SIMULATION_YEAR,
        "approach_role": "2026_virtual_simulation_legs",
        "current_stop": current.to_dict() if current is not None else None,
        "after_stop": anchor.to_dict() if anchor is not None else None,
        "next_stops": [item.to_dict() for item in selected],
        "next_count": len(selected),
    }
    en, fr = _next_speech(plan, phase, current, anchor, selected)
    return make_result(_NEXT, ok=True, facts=facts, en=en, fr=fr)


def get_stop_details(*, stop_id: str) -> ToolResult:
    """One vendored stop and the marine projects linked to it."""

    if not isinstance(stop_id, str):
        raise TypeError("stop_id must be a string")
    token = stop_id.strip()
    if not token:
        raise ValueError("stop_id is empty")
    plan = load_expedition()
    stop = plan.stop(token)
    if stop is None:
        facts = {"source": "vendored", "found": False, "stop_id": token}
        return make_result(
            _DETAILS,
            ok=False,
            facts=facts,
            en=["I do not have that stop in the vendored route."],
            fr=["Je n'ai pas cette escale dans la route enregistrée."],
        )
    projects = plan.projects_for(stop.id)
    closest = min(projects, key=lambda item: (item.distance_nm, item.id)) if projects else None
    facts = {
        "source": "vendored",
        "found": True,
        "simulation_year": SIMULATION_YEAR,
        "approach_role": "2026_virtual_simulation_legs",
        "stop": stop.to_dict(),
        "projects": [item.to_dict() for item in projects],
        "project_count": len(projects),
        "closest_project": closest.to_dict() if closest is not None else None,
    }
    en, fr = _detail_speech(stop, projects, closest)
    return make_result(_DETAILS, ok=True, facts=facts, en=en, fr=fr)


def _next_speech(
    plan: Expedition,
    phase: str,
    current: Stop | None,
    anchor: Stop | None,
    selected: tuple[Stop, ...],
) -> tuple[list[str], list[str]]:
    en: list[str] = []
    fr: list[str] = []
    if anchor is not None:
        en.append(f"After {anchor.name_en}, the following calls are still ahead.")
        fr.append(f"Après {anchor.name_fr}, les escales suivantes sont encore devant.")
    elif phase == "before_departure":
        day = number_token(plan.departure_day)
        year = number_token(plan.departure_year)
        en.append(
            f"Departure from La Rochelle is envisaged from {day} May {year}, "
            "once the boat is financed."
        )
        fr.append(
            f"Le départ de La Rochelle est envisagé à partir du {day} mai {year}, "
            "lorsque le bateau sera financé."
        )
    elif phase == "complete":
        if current is not None:
            en.append(f"The current stop is {current.name_en}.")
            fr.append(f"L'escale en cours est {current.name_fr}.")
        en.append("The route in the logbook has no further stop.")
        fr.append("La route du journal n'a plus d'escale à venir.")
    elif current is not None:
        en.append(f"The current stop is {current.name_en}.")
        fr.append(f"L'escale en cours est {current.name_fr}.")
    else:
        en.append("The boat is between stops.")
        fr.append("Le bateau est entre les escales.")
    if not selected:
        if anchor is not None:
            en.append("There is no further stop ahead.")
            fr.append("Il n'y a aucune escale suivante.")
        return en, fr
    first = selected[0]
    en.append(f"The next stop is {first.name_en}.")
    fr.append(f"La prochaine escale est {first.name_fr}.")
    if first.approach_nm is not None:
        en_approach, fr_approach = _simulated_approach(first.approach_nm)
        en.append(en_approach)
        fr.append(fr_approach)
    if len(selected) > 1:
        rest_en = ", ".join(item.name_en for item in selected[1:])
        rest_fr = ", ".join(item.name_fr for item in selected[1:])
        en.append(f"Also next: {rest_en}.")
        fr.append(f"Ensuite: {rest_fr}.")
    return en, fr


def _detail_speech(
    stop: Stop,
    projects: tuple[Project, ...],
    closest: Project | None,
) -> tuple[list[str], list[str]]:
    en = [f"{stop.name_en} is on the route."]
    fr = [f"{stop.name_fr} est sur la route."]
    if stop.role == "departure":
        en.append("This call is the departure.")
        fr.append("C'est le départ.")
    elif stop.role == "arrival":
        en.append("This call is the return.")
        fr.append("C'est le retour.")
    else:
        order = number_token(stop.order)
        en.append(f"It is stop {order} on the plan.")
        fr.append(f"C'est l'escale numéro {order} du plan.")
    if stop.transport == "flight":
        en.append("This call is reached by flight.")
        fr.append("Cette escale se fait par avion.")
    elif stop.transport == "sea":
        en.append("This call is reached by sea.")
        fr.append("Cette escale se fait par la mer.")
    if stop.approach_nm is not None:
        en_approach, fr_approach = _simulated_approach(stop.approach_nm)
        en.append(en_approach)
        fr.append(fr_approach)
    if stop.stay_days is not None:
        token = number_token(stop.stay_days)
        unit = "day" if stop.stay_days == 1 else "days"
        en.append(f"The stay is {token} {unit}.")
        fr.append(f"L'escale dure {token} jours.")
    berth_en = _clean_label(stop.berth_en)
    berth_fr = _clean_label(stop.berth_fr)
    if berth_en is not None:
        en.append(f"The berth is {berth_en}.")
    if berth_fr is not None:
        fr.append(f"Le poste est {berth_fr}.")
    if projects:
        count = number_token(len(projects))
        if len(projects) == 1:
            en.append(f"{count} marine project is linked to this stop.")
            fr.append(f"{count} projet marin est lié à cette escale.")
        else:
            en.append(f"{count} marine projects are linked to this stop.")
            fr.append(f"{count} projets marins sont liés à cette escale.")
    if closest is not None:
        distance = number_token(closest.distance_nm)
        en.append(f"The closest is {closest.name_en}, at {distance} nautical miles.")
        fr.append(f"Le plus proche est {closest.name_fr}, à {distance} milles nautiques.")
    return en, fr


def _simulated_approach(distance_nm: int) -> tuple[str, str]:
    token = number_token(distance_nm)
    year = number_token(SIMULATION_YEAR)
    return (
        f"In the {year} virtual simulation, the approach is {token} nautical miles.",
        f"Dans la simulation virtuelle de {year}, l'approche fait {token} milles nautiques.",
    )


def _unknown_anchor(stop_id: str) -> ToolResult:
    facts = {"source": "vendored", "found": False, "after_stop_id": stop_id.strip()}
    return make_result(
        _NEXT,
        ok=False,
        facts=facts,
        en=["I do not have that stop in the vendored route."],
        fr=["Je n'ai pas cette escale dans la route enregistrée."],
    )


def _anchor(plan: Expedition, stop_id: str | None) -> Stop | None:
    if stop_id is None:
        return None
    if not isinstance(stop_id, str):
        raise TypeError("after_stop_id must be a string")
    token = stop_id.strip()
    if not token:
        raise ValueError("after_stop_id is empty")
    return plan.stop(token)


def _split(plan: Expedition, moment: datetime) -> tuple[tuple[Stop, ...], tuple[Stop, ...]]:
    arrived: list[Stop] = []
    upcoming: list[Stop] = []
    for stop in plan.stops:
        if stop.arrival_utc is None:
            continue
        arrival = _parse_utc(stop.arrival_utc)
        if arrival <= moment:
            arrived.append(stop)
        else:
            upcoming.append(stop)
    return tuple(arrived), tuple(upcoming)


def _phase(
    plan: Expedition,
    moment: datetime,
    arrived: tuple[Stop, ...],
    upcoming: tuple[Stop, ...],
) -> str:
    if moment < _parse_utc(plan.departure_utc):
        return "before_departure"
    if arrived and not upcoming:
        return "complete"
    if arrived:
        return "alongside"
    return "underway"


def parse_now(value: str | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if not isinstance(value, str):
        raise TypeError("now must be a string")
    text = value.strip()
    if not text:
        raise ValueError("now is empty")
    return _parse_utc(text)


def _parse_utc(value: str) -> datetime:
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("timestamp is not ISO-8601") from exc
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def _format_utc(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _limit(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("limit must be an integer")
    if value < 1:
        raise ValueError("limit must be at least 1")
    return value


def _clean_label(value: str | None) -> str | None:
    if value is None or _DIGITS.search(value):
        return None
    text = " ".join(value.split())
    if not text or "://" in text:
        return None
    return text
