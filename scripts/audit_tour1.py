"""Run the two offline films. All output stays in a caller-supplied review directory."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from voice_ai.narrative.budget import FILM_ESTIMATE_CPS, script_chars, sentences
from voice_ai.narrative.cache import NarrativeCache
from voice_ai.narrative.film_lines import candidates
from voice_ai.narrative.film_routes import islands_route, official_route
from voice_ai.narrative.film_selection import LANGUAGES, generate, select, verify
from voice_ai.narrative.pregenerate import pregenerate_plan
from voice_ai.narrative.stops import same_stop
from voice_ai.worker.snapshot import _compact_film

ROOT = Path(__file__).resolve().parents[1]
LENGTHS = (150, 180, 0)


def save(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def table(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _openers(text: str):
    return [" ".join(re.findall(r"[\w’-]+", s.casefold())[:5]) for s in sentences(text)]


def metrics(chapters, index, seen, lang, other):
    chapter = chapters[index]
    text = chapter["text"]
    starts = _openers(text)
    repeated = 0
    for start in starts:
        repeated += start in seen
        seen.add(start)
    previous = chapters[index - 1]["toName"] if index else None
    other_row = other[index] if index < len(other) else {}
    return {
        "language": lang,
        "chapter": chapter["id"],
        "origin": chapter["fromName"],
        "destination": chapter["toName"],
        "characters": len(text),
        "estimated_s": round(len(text) / FILM_ESTIMATE_CPS, 2),
        "sentences": len(starts),
        "repeated_openings": repeated,
        "route_continuous": previous is None or same_stop(previous, chapter["fromName"]),
        "paired_cursor": (
            other_row.get("id") == chapter["id"]
            and len(starts) == len(sentences(other_row.get("text", "")))
            and chapter.get("cueIds") == other_row.get("cueIds")
        ),
    }


def baseline(out: Path):
    historical = [
        *sorted((ROOT / "tests/fixtures/naviguide").glob("film*.json")),
        *sorted((ROOT / "tests/narrative/fixtures").glob("stock*.json")),
    ]
    sources = [
        *historical,
        *sorted((ROOT / "voice_ai/demo_ui/packaged").glob("film_chapters.*.json")),
        *(
            ROOT / "voice_ai" / rel
            for rel in (
                "worker/film_data.py",
                "tools/data/expedition.json",
                "narrative/calendar.py",
                "narrative/pregenerate.py",
                "narrative/film_script.py",
                "tools/data/toponymsTable.json",
                "tools/data/tour1_islands.json",
                "tools/data/tour1_passages.json",
            )
        ),
    ]
    save(
        out / "sources.json",
        {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
    )
    originals = {}
    for lang in LANGUAGES:
        originals.setdefault("demo", {})[lang] = json.loads(
            (ROOT / f"voice_ai/demo_ui/packaged/film_chapters.{lang}.json").read_text(
                encoding="utf-8"
            )
        )["payload"]["chapters"]
        originals.setdefault("phone", {})[lang] = _compact_film(lang)["chapters"]
        for seconds in LENGTHS:
            originals.setdefault(f"rules-{seconds or 'full'}", {})[lang] = pregenerate_plan(
                lang, seconds, cache=NarrativeCache(use_default=False)
            )["chapters"]
    for p in historical:
        payload = json.loads(p.read_text(encoding="utf-8"))
        originals[p.stem] = (
            {"fr": payload["chapters"]}
            if "chapters" in payload
            else {l: payload[l]["chapters"] for l in LANGUAGES}
        )
    save(out / "references.json", originals)
    rows = []
    for name, pair in originals.items():
        for lang, chapters in pair.items():
            seen = set()
            for i, chapter in enumerate(chapters):
                r = metrics(chapters, i, seen, lang, pair.get("fr" if lang == "en" else "en", []))
                findings = []
                if "Saint-Martin-de-Ré" in chapter["text"]:
                    findings.append("unconfirmed berth")
                if not r["route_continuous"]:
                    findings.append("missing passage")
                if i == len(chapters) - 1 and "Saint-Maur" not in chapter["text"]:
                    findings.append("road return absent")
                rows.append(
                    dict(
                        reference=name,
                        **r,
                        observations=" | ".join(findings),
                        fact_check="historic, no independent cue binding",
                    )
                )
    table(out / "baseline.csv", rows)


def review(name, route, seconds, take):
    pair = generate(route, seconds, take=take)
    picked = select(route, seconds, take=take)
    verify(route, picked, pair)
    scores = []
    for lang in LANGUAGES:
        seen = set()
        chapters = pair[lang]["chapters"]
        other = pair["fr" if lang == "en" else "en"]["chapters"]
        chars = script_chars(chapters)
        for i, (sheet, cues) in enumerate(zip(route, picked, strict=True)):
            row = metrics(chapters, i, seen, lang, other)
            used = sorted({k for cue in cues for k in cue.slots(lang)})
            possible = {cue.key for cue in candidates(sheet)}
            omitted = sorted(possible - {c.key for c in cues})
            scores.append(
                dict(
                    route=name,
                    target_s=seconds or "full",
                    take=take,
                    **row,
                    mode=sheet.transport,
                    validated_facts=len(used),
                    facts=" ".join(used),
                    omitted_cues=" ".join(omitted),
                    spoken_guard="pass",
                    enriched=len(cues) > 1,
                )
            )
        if seconds and chars > seconds * FILM_ESTIMATE_CPS:
            raise ValueError("Budget drift")
    return pair, scores


def run(out: Path, takes: int) -> None:
    out.mkdir(parents=True, exist_ok=True)
    baseline(out)
    reviews = []
    attempts = []
    history = []
    water = []
    for name, route in (("official", official_route()), ("witness", islands_route())):
        save(
            out / (name + "-sheets.json"),
            [
                {
                    "id": s.id,
                    "mode": s.transport,
                    "start": s.start,
                    "end": s.end,
                    "facts": {k: asdict(v) for k, v in s.facts.items()},
                }
                for s in route
            ],
        )
        for sheet in route:
            water.extend(dict(chapter=sheet.id, **asdict(card)) for card in sheet.waters)
        for seconds in LENGTHS:
            variants = []
            for take in range(takes):
                pair, scores = review(name, route, seconds, take)
                history.extend(scores)
                if not all(r["paired_cursor"] and r["route_continuous"] for r in scores):
                    raise ValueError("Broken bilingual chain")
                durations = [
                    round(script_chars(pair[l]["chapters"]) / FILM_ESTIMATE_CPS, 2)
                    for l in LANGUAGES
                ]
                repeats = sum(r["repeated_openings"] for r in scores)
                enriched = sum(r["enriched"] for r in scores if r["language"] == "fr")
                # Reward coverage, then fit both languages. No human taste score.
                gap = sum(seconds - s for s in durations) if seconds else 0
                merit = round(
                    4 * enriched - gap - 3 * repeats - abs(durations[0] - durations[1]), 2
                )
                summary = {
                    "route": name,
                    "target_s": seconds or "full",
                    "take": take,
                    "chapters": len(route),
                    "enriched": enriched,
                    "fr_s": durations[0],
                    "en_s": durations[1],
                    "repeated_openings": repeats,
                    "merit": merit,
                }
                variants.append((summary, pair, scores))
            winner, films, scores = max(variants, key=lambda x: x[0]["merit"])
            reviews.extend(scores)
            attempts.extend(dict(r, selected=r == winner) for r, _, _ in variants)
            dest = out / name / str(seconds or "full")
            dest.mkdir(parents=True, exist_ok=True)
            for lang, plan in films.items():
                save(dest / f"film_chapters.{lang}.json", {"payload": plan})
            print(winner)
    table(out / "chapters.csv", reviews)
    table(out / "chapter-iterations.csv", history)
    table(out / "iterations.csv", attempts)
    table(out / "waters.csv", water)
    print(Counter(r["status"] for r in water))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--takes", type=int, default=8)
    args = parser.parse_args()
    run(args.directory, args.takes)
