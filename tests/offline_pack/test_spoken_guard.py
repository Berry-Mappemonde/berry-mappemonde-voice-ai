"""Retrieved answers stay inside the vendored number guard."""

from __future__ import annotations

import json

from voice_ai.naviguide.spoken_guard import NO_NUMBER_FILTER, filter_numbers
from voice_ai.naviguide_ext.guard import guard_spoken_reply
from voice_ai.offline_pack import grounded_answer, render_answer


def test_every_passage_is_grounded_in_its_own_facts(retriever):
    for passage in retriever.knowledge():
        for text in (passage.text_en, passage.text_fr):
            assert text.strip()
            for spelled in (False, True):
                kept, dropped = filter_numbers(text, passage.facts, spelled=spelled)
                assert dropped == 0
                assert kept == text


def test_rendered_answers_survive_the_guard_and_the_wrapper(retriever):
    queries = (
        ("official route", "en"),
        ("route officielle", "fr"),
        ("lifejacket", "en"),
        ("homme à la mer", "fr"),
        ("virtual simulation", "en"),
        ("paiement", "fr"),
    )
    for query, language in queries:
        found = retriever.retrieve(query, k=3, language=language)
        answer = render_answer(found, language)
        kept, dropped = grounded_answer(found, language)
        assert dropped == 0
        assert kept == answer
        other = "fr" if language == "en" else "en"
        other_answer = render_answer(found, other)
        other_kept, other_dropped = filter_numbers(other_answer, found.facts, spelled=True)
        assert other_dropped == 0
        assert other_kept == other_answer
        guarded = guard_spoken_reply(answer, found.facts, lang=language)
        assert guarded.dropped_count == 0
        assert guarded.used_fallback is False
        assert guarded.text == answer
        assert found.facts is not NO_NUMBER_FILTER
        assert isinstance(found.facts, dict)


def test_invented_and_unframed_figures_are_dropped(retriever):
    departure = retriever.retrieve("official departure date", k=1, language="en")
    kept, dropped = filter_numbers("The real departure is in 2026.", departure.facts, spelled=True)
    assert kept == "" and dropped == 1
    kept, dropped = filter_numbers("The official departure is 15 May 2027.", departure.facts)
    assert dropped == 0 and "2027" in kept
    kept, dropped = filter_numbers(
        "The simulation sum is 39384 nautical miles.",
        departure.facts,
    )
    assert dropped == 1 and "39384" not in kept

    safety = retriever.retrieve("lifejacket harness jackline", k=1, language="en")
    blob = json.dumps(safety.facts)
    assert "39384" not in blob
    assert "2026" not in blob
    assert safety.facts["route_nm"] == 38747
    assert safety.facts["crew_count"] == 6
    kept, dropped = filter_numbers("We saw forty-two dolphins.", safety.facts, spelled=True)
    assert dropped == 1 and kept == ""
    kept, dropped = filter_numbers("The crew is six.", safety.facts, spelled=True)
    assert dropped == 0 and kept == "The crew is six."
    guarded = guard_spoken_reply(
        "I counted 424242 dolphins.",
        safety.facts,
        lang="en",
    )
    assert guarded.used_fallback is True
    assert "424242" not in guarded.text
    assert guarded.text

    route = retriever.retrieve("39384", k=1, language="fr")
    assert route.passages[0].id == "official-route"
    assert "39384" in json.dumps(route.facts)
    kept, dropped = filter_numbers(route.passages[0].text_fr, route.facts, spelled=True)
    assert dropped == 0
    assert "n'est pas la route officielle" in kept
