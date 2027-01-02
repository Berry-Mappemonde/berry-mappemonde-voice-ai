"""Adaptive dosage, bilingual playback and boundary tests."""

from dataclasses import replace

import pytest

from voice_ai.narrative.budget import script_chars
from voice_ai.narrative.film_facts import FactError
from voice_ai.narrative.film_routes import islands_route, official_route
from voice_ai.narrative.film_selection import PRIMARY, RESERVE, generate, select, verify


@pytest.mark.parametrize("load_route", [official_route, islands_route])
@pytest.mark.parametrize("seconds", [120, 150, 180, 300, 600, 0])
def test_common_cursor_and_adaptive_budget(load_route, seconds):
    route = load_route()
    films = generate(route, seconds)
    for plan in films.values():
        rows = plan["chapters"]
        assert len(rows) == len(route)
        if seconds:
            assert script_chars(rows) <= 15 * seconds
        if seconds == 150:
            assert script_chars(rows) >= 15 * seconds * 0.93
        texts = [c["text"] for c in rows]
        assert len(set(texts)) == len(texts)
        for s, c in zip(route, rows, strict=True):
            assert c["id"] == s.id and c["text"]
            assert c["fromName"] in c["text"] and c["toName"] in c["text"]
            assert len(c["sentenceCharIdx"]) == len(c["cueIds"])
            assert c["sentenceCharIdx"][0] == 0
    assert [row["cueIds"] for row in films["en"]["chapters"]] == [
        row["cueIds"] for row in films["fr"]["chapters"]
    ]


def test_rebuild_per_play_is_reproducible_and_does_not_mutate_a_previous_film():
    route = official_route()
    left = generate(route, 150)
    right = generate(route, 150)
    assert left == right
    assert any(left != generate(route, 150, take=n) for n in range(1, 9))
    left["en"]["chapters"][0]["text"] = "caller A"
    assert right == generate(route, 150)
    assert script_chars(right["en"]["chapters"]) < script_chars(
        generate(route, "full")["en"]["chapters"]
    )


def test_model_order_uses_only_in_scope_ids_and_valid_rankings():
    route = official_route()
    first = ["leg-4/conch"]
    reserve = ["leg-17/sentinels"]
    primary = select(route, 150, offers={PRIMARY: first})
    backup = select(route, 150, offers={RESERVE: reserve})
    assert primary != backup
    assert select(route, 150, offers={PRIMARY: first, RESERVE: reserve}) == primary
    for malformed in ([], ["leg-0/fake"], ["leg-4/conch"] * 2, "rewrite", [None]):
        assert select(route, 150, offers={PRIMARY: malformed, RESERVE: reserve}) == backup
    assert select(route, 150, offers={PRIMARY: ["insert text"]}) == select(route, 150)


def test_reduced_evidence_rebuilds_the_candidate_pool():
    route = list(official_route())
    route[12] = replace(route[12], facts={k: v for k, v in route[12].facts.items() if k != "float"})
    assert "Argo" not in generate(route, 0)["fr"]["chapters"][12]["text"]
    with pytest.raises(ValueError, match="Missing"):
        replace(
            route[0], facts={**route[0].facts, "crew": replace(route[0].facts["crew"], source="")}
        )


def test_bad_routes_fail_instead_of_silently_losing_a_chapter():
    route = official_route()
    with pytest.raises(ValueError, match="Insufficient"):
        generate(route, 30)
    with pytest.raises(ValueError, match="Discontinuous"):
        generate(route[:2] + route[3:])
    with pytest.raises(ValueError, match="duplicate"):
        generate(route + route)
    with pytest.raises(ValueError, match="Incomplete"):
        replace(route[0], facts={})
    films = generate(route)
    films["fr"]["chapters"][0]["anchors"][0]["charIdx"] = 999
    with pytest.raises(FactError, match="metadata"):
        verify(route, select(route, 150), films)
