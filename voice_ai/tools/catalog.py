"""Vendored expedition plan.

Official figures are fixed: the route is 38747 nautical miles, the crew is 6,
and departure is 15 May 2027. ``simulated_approach_nm`` is the sum of the
2026 virtual-simulation leg approaches. It is not the official route.
Stops and marine projects are static data in ``data/expedition.json``.
This module only reads that local file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

_DATA_PATH = Path(__file__).resolve().parent / "data" / "expedition.json"

ROUTE_NM = 38747
SIMULATED_APPROACH_NM = 39384
SIMULATION_YEAR = 2026
ROUTE_ROLE = "official_naviguide_route"
APPROACH_ROLE = "2026_virtual_simulation_legs"
CREW_COUNT = 6
DEPARTURE_DATE = "2027-05-15"
BOAT = "Berry-Mappemonde"
VESSEL = "catamaran"

_ROLES = {"departure", "stop", "arrival"}
_TRANSPORTS = {"departure", "sea", "flight"}


@dataclass(frozen=True, slots=True)
class Stop:
    """One call on the vendored route."""

    id: str
    order: int
    name_en: str
    name_fr: str
    role: str
    transport: str
    arrival_utc: str | None
    stay_days: int | None
    approach_nm: int | None
    berth_en: str | None
    berth_fr: str | None
    latitude: float
    longitude: float

    def to_dict(self) -> dict[str, Any]:
        """Facts a tool may quote. The position stays out, so no tool can speak it."""

        return {
            "id": self.id,
            "order": self.order,
            "name_en": self.name_en,
            "name_fr": self.name_fr,
            "role": self.role,
            "transport": self.transport,
            "arrival_utc": self.arrival_utc,
            "stay_days": self.stay_days,
            "approach_nm": self.approach_nm,
            "berth_en": self.berth_en,
            "berth_fr": self.berth_fr,
        }


@dataclass(frozen=True, slots=True)
class Project:
    """A marine conservation project named on the approach to a stop."""

    id: str
    stop_id: str
    name_en: str
    name_fr: str
    distance_nm: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "stop_id": self.stop_id,
            "name_en": self.name_en,
            "name_fr": self.name_fr,
            "distance_nm": self.distance_nm,
            "theme": "marine-conservation",
        }


@dataclass(frozen=True, slots=True)
class Expedition:
    """The static plan the Captain is allowed to quote."""

    boat: str
    vessel: str
    route_nm: int
    simulated_approach_nm: int
    crew_count: int
    departure_date: str
    departure_utc: str
    departure_day: int
    departure_month: int
    departure_year: int
    stops: tuple[Stop, ...]
    projects: tuple[Project, ...]

    def stop(self, stop_id: str) -> Stop | None:
        for item in self.stops:
            if item.id == stop_id:
                return item
        return None

    def projects_for(self, stop_id: str) -> tuple[Project, ...]:
        return tuple(item for item in self.projects if item.stop_id == stop_id)

    def headline(self) -> dict[str, Any]:
        return {
            "source": "vendored",
            "boat": self.boat,
            "vessel": self.vessel,
            "route_nm": self.route_nm,
            "route_role": ROUTE_ROLE,
            "distance_unit": "nautical_miles",
            "simulated_approach_nm": self.simulated_approach_nm,
            "approach_role": APPROACH_ROLE,
            "simulation_year": SIMULATION_YEAR,
            "crew_count": self.crew_count,
            "departure_date": self.departure_date,
            "departure_utc": self.departure_utc,
            "departure_day": self.departure_day,
            "departure_month": self.departure_month,
            "departure_year": self.departure_year,
            "stop_count": len(self.stops),
            "project_count": len(self.projects),
            "stops": [item.to_dict() for item in self.stops],
            "projects": [item.to_dict() for item in self.projects],
        }


@lru_cache(maxsize=1)
def load_expedition() -> Expedition:
    """Load and validate the vendored plan. The file is read once."""

    raw = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError("expedition data must be an object")
    _require(raw.get("boat") == BOAT, "boat")
    _require(raw.get("vessel") == VESSEL, "vessel")
    _require(raw.get("route_nm") == ROUTE_NM, "route_nm")
    _require(raw.get("route_role") == ROUTE_ROLE, "route_role")
    _require(raw.get("simulated_approach_nm") == SIMULATED_APPROACH_NM, "simulated_approach_nm")
    _require(raw.get("approach_role") == APPROACH_ROLE, "approach_role")
    _require(raw.get("simulation_year") == SIMULATION_YEAR, "simulation_year")
    _require(raw.get("crew_count") == CREW_COUNT, "crew_count")
    departure_date = raw.get("departure_date")
    departure_utc = raw.get("departure_utc")
    _require(departure_date == DEPARTURE_DATE, "departure_date")
    _require(
        isinstance(departure_utc, str) and departure_utc.startswith(DEPARTURE_DATE),
        "departure_utc",
    )
    year_text, month_text, day_text = DEPARTURE_DATE.split("-")
    stops = _stops(raw.get("stops"))
    approaches = sum(item.approach_nm or 0 for item in stops)
    _require(approaches == SIMULATED_APPROACH_NM, "approach sum")
    _require(approaches != ROUTE_NM, "approach sum is not the official route")
    projects = _projects(raw.get("projects"), {item.id for item in stops})
    return Expedition(
        boat=BOAT,
        vessel=VESSEL,
        route_nm=ROUTE_NM,
        simulated_approach_nm=SIMULATED_APPROACH_NM,
        crew_count=CREW_COUNT,
        departure_date=DEPARTURE_DATE,
        departure_utc=departure_utc,
        departure_day=int(day_text),
        departure_month=int(month_text),
        departure_year=int(year_text),
        stops=stops,
        projects=projects,
    )


def _stops(value: Any) -> tuple[Stop, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError("stops must be a non-empty list")
    parsed: list[Stop] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise TypeError(f"stop {index} must be an object")
        stop = _stop(item, index)
        if stop.id in seen:
            raise ValueError(f"duplicate stop id: {stop.id}")
        seen.add(stop.id)
        if stop.order != index:
            raise ValueError(f"stop {stop.id} is out of order")
        parsed.append(stop)
    arrivals = [item.arrival_utc for item in parsed if item.arrival_utc is not None]
    if arrivals != sorted(arrivals):
        raise ValueError("stop arrivals are not chronological")
    if any(item < DEPARTURE_DATE for item in arrivals):
        raise ValueError("a stop arrives before departure")
    return tuple(parsed)


def _stop(item: dict[str, Any], index: int) -> Stop:
    stop_id = _token(item.get("id"), f"stop {index} id")
    name_en = _label(item.get("name_en"), f"{stop_id} name_en")
    name_fr = _label(item.get("name_fr"), f"{stop_id} name_fr")
    role = item.get("role")
    transport = item.get("transport")
    if role not in _ROLES:
        raise ValueError(f"{stop_id} role")
    if transport not in _TRANSPORTS:
        raise ValueError(f"{stop_id} transport")
    return Stop(
        id=stop_id,
        order=_whole(item.get("order"), f"{stop_id} order"),
        name_en=name_en,
        name_fr=name_fr,
        role=role,
        transport=transport,
        arrival_utc=_optional_timestamp(item.get("arrival_utc"), stop_id),
        stay_days=_optional_positive(item.get("stay_days"), f"{stop_id} stay_days"),
        approach_nm=_optional_positive(item.get("approach_nm"), f"{stop_id} approach_nm"),
        berth_en=_optional_label(item.get("berth_en"), f"{stop_id} berth_en"),
        berth_fr=_optional_label(item.get("berth_fr"), f"{stop_id} berth_fr"),
        latitude=_degrees(item.get("latitude"), 90, f"{stop_id} latitude"),
        longitude=_degrees(item.get("longitude"), 180, f"{stop_id} longitude"),
    )


def _projects(value: Any, stop_ids: set[str]) -> tuple[Project, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError("projects must be a non-empty list")
    parsed: list[Project] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise TypeError(f"project {index} must be an object")
        project_id = _token(item.get("id"), f"project {index} id")
        if project_id in seen:
            raise ValueError(f"duplicate project id: {project_id}")
        seen.add(project_id)
        stop_id = _token(item.get("stop_id"), f"{project_id} stop_id")
        if stop_id not in stop_ids:
            raise ValueError(f"{project_id} references an unknown stop")
        parsed.append(
            Project(
                id=project_id,
                stop_id=stop_id,
                name_en=_label(item.get("name_en"), f"{project_id} name_en"),
                name_fr=_label(item.get("name_fr"), f"{project_id} name_fr"),
                distance_nm=_positive(item.get("distance_nm"), f"{project_id} distance_nm"),
            )
        )
    return tuple(parsed)


def _require(condition: bool, label: str) -> None:
    if not condition:
        raise ValueError(f"invalid expedition field: {label}")


def _token(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(label)
    if "://" in value or any(char.isspace() for char in value):
        raise ValueError(label)
    return value


def _label(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise TypeError(label)
    text = " ".join(value.split())
    if not text or "://" in text:
        raise ValueError(label)
    return text


def _optional_label(value: Any, label: str) -> str | None:
    if value is None:
        return None
    return _label(value, label)


def _whole(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(label)
    return value


def _degrees(value: Any, limit: int, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not -limit <= value <= limit:
        raise ValueError(label)
    return float(value)


def _positive(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(label)
    return value


def _optional_positive(value: Any, label: str) -> int | None:
    if value is None:
        return None
    return _positive(value, label)


def _optional_timestamp(value: Any, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) < 20 or "://" in value:
        raise ValueError(f"{label} arrival_utc")
    if not value.endswith("Z") or "T" not in value:
        raise ValueError(f"{label} arrival_utc")
    return value
