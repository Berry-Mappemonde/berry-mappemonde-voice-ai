"""Check source selectors against the public data, independently of speech."""

import json
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import pytest

from voice_ai.offline_pack import OfflineKnowledgeRetriever, load_knowledge
from voice_ai.offline_pack.dataset import DATA_PATH

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "docs/enterprise-ai/passage-sources.md"


def test_public_catalog_matches_report(knowledge):
    assert knowledge.schema_version == 2
    assert len(knowledge.passages) == 60
    sheets = {p.id for p in knowledge.passages if p.topic == "association"}
    assert len(sheets) == 7
    corrected = {"official-departure", "stop-la-rochelle", "film-simulation", "hackathon-deadline"}
    for p in knowledge.passages:
        revised = p.id in corrected | sheets
        assert p.date == ("2026-12-27" if revised else "2026-12-02")
        assert p.status == ("validated" if revised and p.source else "draft")
        assert date.fromisoformat(p.date).isoformat() == p.date
    unknown = {p.id for p in knowledge.passages if p.source == ""}
    assert len(unknown) == 20
    missing = REPORT.read_text(encoding="utf-8").split("## Missing evidence")[1]
    assert unknown == {p.id for p in knowledge.passages if f"`{p.id}`" in missing}


def test_sources_resolve_to_the_right_records(knowledge):
    plan = json.loads((ROOT / knowledge.copied_from).read_text(encoding="utf-8"))
    selectors = {
        "official-departure": "departure_date",
        "official-route": "route_nm",
        "official-crew": "crew_count",
        "boat-identity": "boat",
        "stopover-overview": "stops",
    }
    for stop in plan["stops"]:
        key = stop["id"]
        card = knowledge.passage(f"stop-{key}")
        selectors[card.id] = f"stops/id={key}"
        assert card.facts["stop_id"] == key
        for field in ("role", "transport", "approach_nm", "stay_days"):
            assert card.facts.get(field) == stop[field]
        if stop["arrival_utc"]:
            arrival = datetime.fromisoformat(stop["arrival_utc"])
            assert card.facts["order"] == stop["order"]
            assert card.facts["arrival_day"] == arrival.day
            assert card.facts["arrival_year"] == arrival.year
        projects = [p for p in plan["projects"] if p["stop_id"] == key]
        if projects:
            group = knowledge.passage(f"conservation-{key}")
            selectors[group.id] = f"projects/stop_id={key}"
            assert group.facts["stop_id"] == key
            assert group.facts["project_count"] == len(projects)
            assert group.facts["distances_nm"] == [p["distance_nm"] for p in projects]
            for lang in ("en", "fr"):
                assert group.facts[f"names_{lang}"] == [p[f"name_{lang}"] for p in projects]

    expedition = [p for p in knowledge.passages if p.topic != "association"]
    assert {p.id: p.source for p in expedition if p.source} == {
        key: f"{knowledge.copied_from}#{selector}" for key, selector in selectors.items()
    }
    for key in ("official-departure", "official-route", "official-crew"):
        for field, value in knowledge.passage(key).facts.items():
            if field in plan:
                assert value == plan[field]
    for lang in ("en", "fr"):
        identity = getattr(knowledge.passage("boat-identity"), f"text_{lang}")
        assert plan["boat"] in identity and plan["vessel"] in identity
        remaining = getattr(knowledge.passage("stopover-overview"), f"text_{lang}")
        for stop in plan["stops"]:
            _, found, remaining = remaining.partition(stop[f"name_{lang}"])
            assert found


def test_metadata_never_changes_bm25_hits_scores_or_spoken_facts(knowledge):
    clean = OfflineKnowledgeRetriever(
        [replace(p, source="", date="", status="draft") for p in knowledge.passages]
    )
    current = OfflineKnowledgeRetriever(knowledge.passages)
    for card in knowledge.passages:
        for lang in ("en", "fr"):
            query = getattr(card, f"title_{lang}")
            assert current.retrieve(query, language=lang) == clean.retrieve(query, language=lang)
    assert not current.retrieve("superseded").passages


@pytest.mark.parametrize(
    "key,bad",
    [
        ("date", "2026-02-30"),
        ("source", "../local"),
        ("status", "confidential"),
        ("source", None),
        ("date", None),
        ("status", None),
    ],
)
def test_bad_or_missing_metadata_fails_closed(tmp_path, key, bad):
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    card = data["passages"][0]
    if bad is None:
        del card[key]
    else:
        card[key] = bad
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_knowledge(str(path))


def test_unproven_source_never_validated_and_legacy_never_invents_metadata(tmp_path):
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    data["passages"][0].update(source="", status="validated")
    path = tmp_path / "pack.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_knowledge(str(path))
    data["schema_version"] = 1
    for card in data["passages"]:
        for key in ("date", "source", "status"):
            del card[key]
    path.write_text(json.dumps(data), encoding="utf-8")
    legacy = load_knowledge(str(path))
    assert legacy.schema_version == 1
    assert all(not p.source and not p.date and p.status == "draft" for p in legacy.passages)
    # A real version 1 export has no association sheet.
    data["passages"] = [card for card in data["passages"] if card["topic"] != "association"]
    path = tmp_path / "version-1.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert len(load_knowledge(str(path)).passages) == 53


@pytest.mark.parametrize(
    "key",
    ["official-departure", "stop-la-rochelle", "film-simulation", "hackathon-deadline"],
)
def test_loader_rejects_unconditional_dates(tmp_path, key):
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    card = next(item for item in data["passages"] if item["id"] == key)
    card["text_en"] = card["text_en"].replace(", once the boat is financed", "")
    path = tmp_path / "missing-condition.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match=key):
        load_knowledge(str(path))
