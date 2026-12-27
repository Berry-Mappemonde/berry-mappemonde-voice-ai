"""Rebuild the small offline Tour 1 inputs from read-only, pinned local sources."""

from __future__ import annotations

import argparse
import hashlib
import json
import tarfile
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "voice_ai" / "tools" / "data"
FROZEN = "c4a0d2dc06cea61b"
PORTS = (
    "Horta",
    "Angra do Heroísmo",
    "Praia da Vitória",
    "Ponta Delgada",
    "Porto Santo",
    "Caniçal",
    "Funchal",
)
GRIDS = {
    "wave-01": "c8c73cabbbe5e7fbf6f71a37f1552ab9f208817f",
    "wave-07": "1902333b2b9776dce51c7aa56d98e1359b5b5bce",
    "wind-01": "1df65f1f52b74dc5d1ae854ad4d34138fa9bb7d1",
    "wind-07": "057c91c269779a643a92f057b6974c5a65588b3e",
}


def check(path: Path, blob: str) -> None:
    raw = path.read_bytes()
    if hashlib.sha1(f"blob {len(raw)}\0".encode() + raw, usedforsecurity=False).hexdigest() != blob:
        raise ValueError(f"Unexpected source revision for {path.name}")


def official(path: Path) -> dict:
    blob = "f91cb5416e281c9ac9de0220f73bd8339c1781b7"
    check(path, blob)
    with tarfile.open(path) as archive:

        def payload(name: str) -> dict:
            (member,) = [m for m in archive if m.isfile() and m.name.endswith(f"/{name}.json")]
            row = json.load(archive.extractfile(member))
            if row["key"].split(":")[0] != FROZEN or row["family"] != name:
                raise ValueError(name)
            return row["payload"]

        chapters = payload("film")["variants"]["fr"]["0"]["chapters"]
        moments = payload("moments")["moments"]
        marks = payload("climo")["clock"]["marks"]
    legs = []
    # Do not join by legIdx. The earlier 15-leg clock omits the Halifax detour.
    # Retain only descriptive evidence, never positions or dates from this clock.
    for chapter in chapters[1:]:
        evidence = []
        for e in chapter.get("events", []):
            if e["kind"] in {"zee", "climo", "coast", "sci"}:
                evidence.append([e["id"], e["kind"], e["card"]["title"]])
        legs.append([chapter["fromName"], chapter["toName"], "film", evidence])
    for i in range(10, 16):
        evidence = [
            [f"{m['seq']}:{j}", "zee" if c["kind"] == "zee-enter" else c["kind"], c["title"]]
            for m in moments
            if m["legIdx"] == i
            for j, c in enumerate(m["changes"])
            if c["kind"] in {"zee-enter", "coast", "climo"}
        ]
        legs.append([marks[i - 2]["name"], marks[i - 1]["name"], "moments", evidence])
    return {
        "source": "a4100faab6cfa19a60ad766c67b08b965c2fe103",
        "blob": blob,
        "route_key": FROZEN,
        "legs": legs,
    }


def witness(root: Path) -> dict:
    # This optional extractor is the only component that needs NumPy.
    import numpy as np

    seed = root / "seed/ports_of_entry.geojson"
    blob = "64322c34c306c06ab8ff65c16cadc6f04b9d2f99"
    check(seed, blob)
    rows = {}
    for feature in json.loads(seed.read_text(encoding="utf-8"))["features"]:
        p = feature["properties"]
        if p["zone_name"] not in {"Azores", "Madeira"} or p["validated"] is not True:
            continue
        lon, lat = feature["geometry"]["coordinates"]
        rows[p["city"]] = {
            "city": p["city"],
            "zone": p["zone_name"],
            "port": p["name"],
            "id": p["id"],
            "note": p["note"],
            "lat": lat,
            "lon": lon,
        }
    if set(rows) != set(PORTS):
        raise ValueError("Unexpected port set")
    for key, digest in GRIDS.items():
        kind = key.split("-")[0]
        path = root / "backend/data/climatology" / kind / (key + ".npz")
        check(path, digest)
        with np.load(path, allow_pickle=False) as grid:
            data = dict(grid)
        for row in rows.values():
            # Same nearest marine cell policy as the local monthly atlas services.
            i = int(np.argmin(abs(data["lats"] - row["lat"])))
            j = int(np.argmin(abs(data["lons"] - row["lon"])))
            lat, lon = float(data["lats"][i]), float(data["lons"][j])
            if (
                not data["sea_mask"][i, j]
                or data["sample_count"][i, j] <= 0
                or max(abs(row["lat"] - lat), abs(row["lon"] - lon)) > 0.75
            ):
                raise ValueError(f"Missing {key} climatology at {row['city']}")
            cell = {"lat": round(lat, 3), "lon": round(lon, 3)}
            if kind == "wave":
                if str(data["stat"][0]) != "p50_p90":
                    raise ValueError(key)
                cell["hs_p50_m"] = round(float(data["hs_p50"][i, j]), 2)
                cell["hs_p90_m"] = round(float(data["hs_p90"][i, j]), 2)
            else:
                pct = data["sector_pct"][i, j]
                sector = int(pct.argmax())
                cell["from_deg"] = sector * 45
                cell["frequency_pct"] = round(float(pct[sector]), 1)
            row[key] = cell
    return {
        "source": "3e91231ab0726a1eaecc53af4ab476e83f38a75f",
        "seed": blob,
        "grids": GRIDS,
        "status": "independent witness",
        "ports": [rows[name] for name in PORTS],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--atlas", type=Path, required=True)
    args = parser.parse_args()
    outputs = {"tour1_passages": official(args.archive), "tour1_islands": witness(args.atlas)}
    for stem, data in outputs.items():
        (DATA / (stem + ".json")).write_text(
            json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8"
        )
