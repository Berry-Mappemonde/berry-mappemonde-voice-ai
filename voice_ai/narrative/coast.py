"""Coast order, arrival harbors, and the Corsica trace.

A coast that is the arrival port is not sailed past. ``Pierre`` is not
Saint-Pierre. ``L'Île-Rousse`` matches the ``rousse`` form, and Corsican
ports follow the trace from Calvi toward Bonifacio.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Callable
from typing import Any

from voice_ai.narrative.stops import norm_stop, same_stop, short_name

_EARTH_NM = 3440.065
ARRIVAL_COAST_NM = 12.0
HARBOR_NEAR_NM = 25.0
LOGGER = logging.getLogger(__name__)

_AIR_ONLY_KEYS = frozenset({"halifax", "saint-pierre"})

_COAST_GEO = (
    (re.compile(r"camari[nñ]as|mux[ií]a|finisterre|la coru[nñ]a|corme", re.IGNORECASE), ("la Galice", "Galicia", "coast")),
    (re.compile(r"cascais|lisboa|lisbon|peniche|sines", re.IGNORECASE), ("le Portugal", "Portugal", "coast")),
    (re.compile(r"tanger|tangier|algeciras|ceuta|europa point|^gibraltar$", re.IGNORECASE), ("le détroit de Gibraltar", "the Strait of Gibraltar", "strait")),
    (re.compile(r"porto torres|cagliari|olbia|alghero", re.IGNORECASE), ("la Sardaigne", "Sardinia", "island")),
    (re.compile(r"^calvi$|bastia|bonifacio|porto-vecchio|rousse", re.IGNORECASE), ("la Corse", "Corsica", "island")),
    (re.compile(r"almer[ií]a|motril|m[aá]laga|cartagena", re.IGNORECASE), ("l'Andalousie", "Andalusia", "coast")),
    (re.compile(r"mah[oó]n|palma|ibiza|ciutadella", re.IGNORECASE), ("les Baléares", "the Balearic Islands", "island")),
)

_COAST_PORT_SHORT = (
    (re.compile(r"camari[nñ]as", re.IGNORECASE), "Camariñas"),
    (re.compile(r"mux[ií]a", re.IGNORECASE), "Muxía"),
    (re.compile(r"cascais", re.IGNORECASE), "Cascais"),
    (re.compile(r"tanger|tangier", re.IGNORECASE), "Tanger"),
    (re.compile(r"algeciras", re.IGNORECASE), "Algeciras"),
    (re.compile(r"\bceuta\b", re.IGNORECASE), "Ceuta"),
    (re.compile(r"europa point", re.IGNORECASE), "Europa Point"),
    (re.compile(r"almer[ií]a", re.IGNORECASE), "Almería"),
    (re.compile(r"mah[oó]n", re.IGNORECASE), "Mahón"),
    (re.compile(r"porto torres", re.IGNORECASE), "Porto Torres"),
    (re.compile(r"\bcalvi\b", re.IGNORECASE), "Calvi"),
    (re.compile(r"rousse", re.IGNORECASE), "L'Île-Rousse"),
    (re.compile(r"bastia", re.IGNORECASE), "Bastia"),
    (re.compile(r"porto[- ]?vecchio", re.IGNORECASE), "Porto-Vecchio"),
    (re.compile(r"bonifacio", re.IGNORECASE), "Bonifacio"),
    (re.compile(r"finisterre", re.IGNORECASE), "Finisterre"),
    (re.compile(r"sines", re.IGNORECASE), "Sines"),
    (re.compile(r"peniche", re.IGNORECASE), "Peniche"),
)

_CORSE_TRACE_RANK = (
    (re.compile(r"\bcalvi\b", re.IGNORECASE), 0),
    (re.compile(r"rousse", re.IGNORECASE), 1),
    (re.compile(r"bastia", re.IGNORECASE), 2),
    (re.compile(r"porto[- ]?vecchio", re.IGNORECASE), 3),
    (re.compile(r"bonifacio", re.IGNORECASE), 4),
)
_GALICE_PAIR_RE = re.compile(r"camari[nñ]as|mux[ií]a", re.IGNORECASE)
_HARBOR_OF_TOWN_RE = re.compile(
    r"^(?:le\s+)?port\s+(?:de\s+la\s+|de\s+l['’]|de\s+|du\s+|d['’])(?P<town>.+)$",
    re.IGNORECASE,
)
_MARINA_PREFIX_RE = re.compile(
    r"^(?:marina|port)\s+(?:de\s+l['’]|de\s+)?",
    re.IGNORECASE,
)

HarborFn = Callable[[list | None, dict | None, str], str]


def nm_between(lat1: Any, lon1: Any, lat2: Any, lon2: Any) -> float | None:
    try:
        phi1 = math.radians(float(lat1))
        phi2 = math.radians(float(lat2))
        d_phi = math.radians(float(lat2) - float(lat1))
        d_lambda = math.radians(float(lon2) - float(lon1))
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(item) for item in (phi1, phi2, d_phi, d_lambda)):
        return None
    haversine = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    return 2.0 * _EARTH_NM * math.asin(min(1.0, math.sqrt(haversine)))


def looks_english_title(name: str) -> bool:
    return bool(re.match(r"^The\s+[A-Z]", str(name or "").strip()))


def change_place_name(change: dict) -> str:
    ports = change.get("ports") if isinstance(change.get("ports"), list) else []
    if ports and str(ports[0]).strip():
        return str(ports[0]).strip()
    title = str(change.get("title") or "").strip()
    fact = str(change.get("fact") or "").strip()
    kind = str(change.get("kind") or "")
    if kind == "escale":
        title = title.replace("Arrivée à ", "").replace("Arrival at ", "").strip()
    return title or fact


def coast_port_short(name: str) -> str:
    raw = str(name or "").strip()
    if not raw:
        return ""
    for pattern, spoken in _COAST_PORT_SHORT:
        if pattern.search(raw):
            return spoken
    return short_name(raw)


def coast_geo(name: str) -> tuple[str, str, str] | None:
    for pattern, triple in _COAST_GEO:
        if pattern.search(str(name or "")):
            return triple
    return None


def _coast_port_is_listed(name: str) -> bool:
    raw = str(name or "").strip()
    return bool(raw) and any(pattern.search(raw) for pattern, _spoken in _COAST_PORT_SHORT)


def _coast_port_trace_rank(name: str, geo_fr: str) -> int:
    if "corse" not in (geo_fr or "").casefold():
        return 999
    for pattern, rank in _CORSE_TRACE_RANK:
        if pattern.search(str(name or "")):
            return rank
    return 500


def prefer_coast_ports(ports: list[str], geo: dict | None = None) -> list[str]:
    """At most two ports. Corsica follows the trace. Galicia keeps its pair."""

    seen: set[str] = set()
    unique: list[str] = []
    for port in ports:
        label = str(port).strip()
        key = label.casefold()
        if not label or key in seen:
            continue
        seen.add(key)
        unique.append(label)
    if len(unique) <= 2:
        return unique
    geo_fr = ((geo or {}).get("fr") or "").casefold()
    if "corse" in geo_fr:
        unique.sort(key=lambda port: (_coast_port_trace_rank(port, geo_fr), port.casefold()))
        return unique[:2]
    if "galice" in geo_fr:
        pair = [port for port in unique if _GALICE_PAIR_RE.search(port)]
        if len(pair) >= 2:
            return pair[:2]
        rest = [port for port in unique if port not in pair]
        return (pair + rest)[:2]
    listed = [port for port in unique if _coast_port_is_listed(port)]
    other = [port for port in unique if port not in listed]
    return (listed + other)[:2]


def _item_place(item: dict) -> tuple[str, str]:
    kind = str(item.get("kind") or "")
    if item.get("title") or item.get("fact"):
        name = change_place_name(item)
        if name:
            return name, kind or "port"
    return short_name(str(item.get("name") or "")), kind or "port"


def _harbor_names_other_town(name: str, dest_name: str) -> bool:
    found = _HARBOR_OF_TOWN_RE.match((name or "").strip())
    if not found:
        return False
    town = norm_stop(found.group("town"))
    dest = norm_stop(dest_name or "")
    if not town or not dest:
        return False
    return not (town in dest or dest in town)


def _marina_title_matches_coast(marina_name: str, coast_place: str) -> bool:
    if same_stop(marina_name, coast_place):
        return True
    stripped = _MARINA_PREFIX_RE.sub("", (marina_name or "").strip())
    stripped = re.sub(r"^de\s+", "", stripped.strip(), flags=re.IGNORECASE)
    return same_stop(stripped, coast_place)


def arrival_harbor(items: list | None, dest: dict | None, lang: str) -> str:
    """Nearest marina or port. Identity is exact, not a substring."""

    del lang
    dest = dest or {}
    dest_name = short_name(str(dest.get("name") or ""))
    dest_lat, dest_lon = dest.get("lat"), dest.get("lon")
    scored: list[tuple[tuple, str]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "")
        if kind not in {"marina", "port", "poe"}:
            continue
        name, _kind = _item_place(item)
        if not name or looks_english_title(name):
            continue
        dist = nm_between(dest_lat, dest_lon, item.get("lat"), item.get("lon"))
        near = bool(dest_name) and same_stop(dest_name, name)
        if not near and (dist is None or dist > HARBOR_NEAR_NM):
            continue
        if not near and _harbor_names_other_town(name, dest_name):
            continue
        scored.append(((0 if near else 1, dist if dist is not None else 999.0), name))
    if scored:
        scored.sort(key=lambda row: row[0])
        return scored[0][1]
    return dest_name


def coast_is_arrival(
    change: dict,
    dest_name: str,
    items: list | None,
    dest: dict | None,
    lang: str,
    *,
    harbor_fn: HarborFn | None = None,
) -> bool:
    """True when a skirted coast is the harbor the leg arrives at."""

    place = change_place_name(change) or short_name(str(change.get("title") or ""))
    if not place:
        return False
    if dest_name and (same_stop(place, dest_name) or same_stop(place, short_name(dest_name))):
        return True
    lookup = harbor_fn or arrival_harbor
    try:
        harbor = lookup(items, dest, lang) if dest else ""
    except (KeyError, TypeError, ValueError) as exc:
        LOGGER.warning("_arrival_harbor failed: %s", exc)
        harbor = ""
    if harbor and same_stop(place, harbor):
        return True
    for item in items or []:
        if not isinstance(item, dict):
            continue
        name, _kind = _item_place(item)
        if name and (
            same_stop(place, name)
            or (
                str(item.get("kind") or "") == "marina"
                and _marina_title_matches_coast(name, place)
            )
        ):
            return True
    if str(change.get("kind") or "") == "coast" and dest_name and dest:
        dist = nm_between(dest.get("lat"), dest.get("lon"), change.get("lat"), change.get("lon"))
        if dist is not None and dist <= ARRIVAL_COAST_NM and not _harbor_names_other_town(place, dest_name):
            return True
    return False


def _air_stop_key(name: str) -> str:
    folded = str(name or "").casefold()
    if "cayenne" in folded:
        return "cayenne"
    if "halifax" in folded:
        return "halifax"
    if "miquelon" in folded or "saint-pierre" in folded or "saint pierre" in folded:
        return "saint-pierre"
    return ""


def is_air_only_stop(name: str) -> bool:
    return _air_stop_key(name) in _AIR_ONLY_KEYS


def is_air_leg(origin: str, dest: str) -> bool:
    left, right = _air_stop_key(origin), _air_stop_key(dest)
    return (left == "cayenne" and right == "halifax") or (left == "halifax" and right == "cayenne")


def known_stop(place: str, stops: list | None) -> bool:
    if not place or not stops:
        return False
    head = re.split(r"\s+[-–—]\s+", place.strip(), maxsplit=1)[0]
    for raw in stops:
        if isinstance(raw, dict):
            name = str(raw.get("name") or raw.get("to") or "")
        else:
            name = str(raw or "")
        if same_stop(place, name) or (head and head != place.strip() and same_stop(head, name)):
            return True
    return False


def _index_row(rows: list[dict], name: str) -> int | None:
    for index, row in enumerate(rows):
        if known_stop(name, [row]):
            return index
    return None


def _as_mark(mark: Any) -> dict | None:
    if isinstance(mark, dict) and str(mark.get("name") or "").strip():
        return mark
    if isinstance(mark, str) and mark.strip():
        return {"name": mark.strip()}
    return None


def insert_missing_air(rows: list[dict], clock_marks: list | None) -> list[dict]:
    """Insert a missing air stop. With no earlier anchor it goes at the head."""

    out = [dict(row) for row in rows if isinstance(row, dict)]
    clock = [mark for item in (clock_marks or []) if (mark := _as_mark(item)) is not None]
    for index, mark in enumerate(clock):
        name = str(mark.get("name") or "")
        if not is_air_only_stop(name) or known_stop(name, out):
            continue
        anchor = None
        for previous in reversed(clock[:index]):
            anchor = _index_row(out, str(previous.get("name") or ""))
            if anchor is not None:
                break
        row: dict[str, Any] = {"name": name}
        nm = mark.get("filmNm") if isinstance(mark.get("filmNm"), (int, float)) else mark.get("nm")
        if isinstance(nm, (int, float)) and not isinstance(nm, bool):
            row["nm"] = float(nm)
        if anchor is None:
            out.insert(0, row)
        else:
            out.insert(anchor + 1, row)
    return out
