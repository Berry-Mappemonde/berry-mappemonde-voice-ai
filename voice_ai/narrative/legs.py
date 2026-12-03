"""Leg distances from the voyage clock, the same source as a plan review.

``legNm`` is a difference of odometer readings already on the clock, or the
figure carried by a review leg. This module does not invent a distance.
"""

from __future__ import annotations

from typing import Any

from voice_ai.narrative.coast import is_air_leg
from voice_ai.narrative.stops import same_stop


def _number(row: dict | None, *keys: str) -> float | None:
    for key in keys:
        value = (row or {}).get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def legs_from_clock(clock: dict | None) -> list[dict[str, Any]]:
    """One leg per consecutive named mark. ``legNm`` is the odometer gap."""

    if not isinstance(clock, dict):
        return []
    marks = clock.get("marks")
    if not isinstance(marks, list):
        return []
    legs: list[dict[str, Any]] = []
    previous: dict | None = None
    for mark in marks:
        if not isinstance(mark, dict):
            continue
        name = str(mark.get("name") or "").strip()
        if not name:
            continue
        if previous is not None:
            start = _number(previous, "filmNm", "nm")
            end = _number(mark, "filmNm", "nm")
            leg_nm = None
            if start is not None and end is not None and (end - start) > 1:
                leg_nm = end - start
            legs.append({"from": str(previous.get("name") or ""), "to": name, "legNm": leg_nm})
        previous = mark
    return legs


def _review_legs(review: dict | None) -> list[dict]:
    if not isinstance(review, dict):
        return []
    legs = review.get("legs")
    if not isinstance(legs, list):
        return []
    return [leg for leg in legs if isinstance(leg, dict)]


def review_leg_for_chapter(review: dict | None, from_name: str, to_name: str) -> dict | None:
    origin = from_name or ""
    dest = to_name or ""
    if not origin or not dest:
        return None
    for leg in _review_legs(review):
        if (
            same_stop(str(leg.get("from") or ""), origin)
            and same_stop(str(leg.get("to") or ""), dest)
        ) or (
            same_stop(str(leg.get("from") or ""), dest)
            and same_stop(str(leg.get("to") or ""), origin)
        ):
            return leg
    return None


def window_leg_nm(window: dict) -> float | None:
    """Clock leg first, then the window's own odometer gap."""

    origin = window.get("from") if isinstance(window.get("from"), dict) else {}
    dest = window.get("to") if isinstance(window.get("to"), dict) else {}
    origin_name = str(origin.get("name") or window.get("fromName") or "").strip()
    dest_name = str(dest.get("name") or window.get("toName") or "").strip()
    clock = window.get("clock")
    if isinstance(clock, dict) and origin_name and dest_name:
        for leg in legs_from_clock(clock):
            if same_stop(str(leg.get("from") or ""), origin_name) and same_stop(
                str(leg.get("to") or ""), dest_name
            ):
                leg_nm = leg.get("legNm")
                if isinstance(leg_nm, (int, float)) and not isinstance(leg_nm, bool) and leg_nm > 1:
                    return float(leg_nm)

    def endpoint(row: dict | None) -> float | None:
        return _number(row, "nm", "filmNm")

    start_nm, end_nm = endpoint(origin), endpoint(dest)
    if start_nm is not None and end_nm is not None and (end_nm - start_nm) > 1:
        return end_nm - start_nm
    start_film, end_film = _number(origin, "filmNm"), _number(dest, "filmNm")
    if start_film is not None and end_film is not None and (end_film - start_film) > 1:
        return end_film - start_film
    return None


def _is_air_window(window: dict) -> bool:
    if str(window.get("mode") or "") == "air":
        return True
    origin = str(window.get("fromName") or (window.get("from") or {}).get("name") or "")
    dest = str(window.get("toName") or (window.get("to") or {}).get("name") or "")
    return is_air_leg(origin, dest)


def chapter_metrics(window: dict, review: dict | None = None) -> dict[str, Any]:
    """``legNm`` from the review when it names the window, otherwise the clock."""

    dest = str(window.get("toName") or window.get("destName") or (window.get("to") or {}).get("name") or "")
    origin = str(window.get("fromName") or (window.get("from") or {}).get("name") or "")
    leg = review_leg_for_chapter(review, origin, dest)
    nm = None
    days = None
    knots = None
    if leg:
        if isinstance(leg.get("legNm"), (int, float)) and not isinstance(leg.get("legNm"), bool):
            nm = float(leg["legNm"])
        if isinstance(leg.get("daysAtSea"), (int, float)) and not isinstance(leg.get("daysAtSea"), bool):
            days = float(leg["daysAtSea"])
        if isinstance(leg.get("plannedKnots"), (int, float)) and not isinstance(leg.get("plannedKnots"), bool):
            knots = float(leg["plannedKnots"])
    if nm is None and not _is_air_window(window):
        nm = window_leg_nm(window)
    return {"legNm": nm, "daysAtSea": days, "plannedKnots": knots}


def opening_nm_label(nm: Any, lang: str) -> str:
    """``1 819 milles`` or ``1,819 miles`` from a distance that was already supplied."""

    try:
        value = round(float(nm))
    except (TypeError, ValueError):
        return ""
    if isinstance(nm, bool) or value <= 0:
        return ""
    if str(lang or "").lower().startswith("en"):
        return f"{value:,} miles"
    return f"{value:,} milles".replace(",", " ")
