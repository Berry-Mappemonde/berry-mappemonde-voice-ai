"""Regression cases adapted from the MIT name, translation and harbour checks."""

import json
from dataclasses import replace

import pytest

from voice_ai.narrative.film_facts import Cue, FactError, guard
from voice_ai.narrative.film_routes import Fact, official_route
from voice_ai.narrative.film_selection import generate, select, verify
from voice_ai.narrative.film_toponyms import DATA, water_card
from voice_ai.persona.film import FilmNarration
from voice_ai.worker.snapshot import _compact_film


@pytest.mark.parametrize("language", ["fr", "en"])
def test_unconfirmed_berth_is_absent_from_the_new_spoken_film(language):
    # Observe the independent legacy defect without requiring it to persist forever.
    current = _compact_film(language)
    route = official_route()
    full = generate(route, 0)[language]
    heard = " ".join(line.text for line in FilmNarration.from_payload(full, language=language))
    assert "La Rochelle" in heard and "Saint-Maur" in heard
    assert "Saint-Martin-de-Ré" not in heard and "Saint-Denis-d’Oléron" not in heard
    assert current == _compact_film(language)
    with pytest.raises(FactError):
        guard(
            route[18],
            select(route, 0)[18],
            language,
            full["chapters"][18]["text"] + " Port de Saint-Martin-de-Ré.",
        )


@pytest.mark.parametrize(
    "lang,index,old,new",
    [
        ("fr", 0, "15 mai 2027", "15 mai 2026"),
        ("en", 0, "15 May 2027", "May 15, 2028"),
        ("fr", 0, "15 mai 2027", "31 mai 2028"),
        ("fr", 0, "six", "trente"),
        ("en", 0, "six", "sixteen"),
        ("fr", 5, "41", "417"),
        ("en", 5, "41", "4.1"),
        ("fr", 0, "Saint-Maur", "Saint-Martin"),
        ("en", 7, "Halifax", "Nova Scotia"),
        ("fr", 8, "Saint-Pierre", "Pierre"),
        ("en", 9, "Halifax", "halifax harbor"),
        ("fr", 13, "fidjiennes", "françaises"),
        ("en", 13, "Fijian", "French"),
        ("fr", 12, "Argo", "Argo 590568"),
        ("en", 5, "nautical miles", "knots"),
        ("en", 1, "38,747", "39,384"),
        ("fr", 1, "38 747", "39 384"),
    ],
)
def test_every_change_must_match_the_original_sheet(lang, index, old, new):
    route = official_route()
    selection = select(route, 0)
    films = generate(route, 0)
    row = films[lang]["chapters"][index]
    assert old in row["text"]
    row["text"] = row["text"].replace(old, new)
    with pytest.raises(FactError):
        verify(route, selection, films)


def test_swap_the_same_names_or_add_a_word_at_sentence_start():
    sheet = official_route()[0]
    choice = select(official_route(), 150)[0]
    line = " ".join(c.line(sheet, "fr") for c in choice)
    guard(sheet, choice, "fr", line.replace("Saint-Maur", "Saint‑Maur"))
    swapped = (
        line.replace("Saint-Maur", "TEMP")
        .replace("La Rochelle", "Saint-Maur")
        .replace("TEMP", "La Rochelle")
    )
    for text in (swapped, "Paris. " + line, "", line + " " + line):
        with pytest.raises(FactError):
            guard(sheet, choice, "fr", text)


def test_frames_cannot_introduce_unbound_facts():
    sheet = official_route()[1]
    for bad in (
        "Madrid et {dest}.",
        "À {dest}, sept nœuds.",
        "À {dest}, 6 nœuds.",
        "À {dest}, les eaux de Calvi.",
        "À {dest}, en 2027.",
    ):
        with pytest.raises(ValueError):
            Cue("bad", "route", 100, bad, "We sail to {dest}.").check(sheet)
    with pytest.raises(ValueError, match="Unpaired"):
        Cue("bad", "route", 100, "À {origin}.", "In {dest}.").check(sheet)


def test_water_identifiers_are_unambiguous_and_sourced():
    table = json.loads((DATA / "toponymsTable.json").read_text(encoding="utf-8"))
    assert len({row["id"] for row in table["territories"]}) == 115
    assert table["sources"]
    waters = [w for s in official_route() for w in s.waters]
    assert all(w.source and w.title for w in waters)
    for w in waters:
        if w.status != "verified":
            assert not w.fr and not w.en
        else:
            assert w.fr and w.en and w.identity
            assert "Zone économique" not in w.fr and "EEZ" not in w.en
    assert any(w.identity == "pt_madeira" and w.fr == "les eaux de Madère" for w in waters)
    assert any(w.identity == "mf" and "French side" in w.en for w in waters)
    assert any(w.identity == "ck" and "the Cook Islands" in w.en for w in waters)
    assert (
        water_card("Zone économique exclusive française (Fra", "fixture").status
        == "withheld-unmapped"
    )
    assert (
        water_card("Overlapping claim Mayotte: France / Comores", "fixture").status
        == "withheld-disputed"
    )


def test_non_marine_evidence_is_refused():
    for sheet in (official_route()[0], official_route()[7]):
        with pytest.raises(ValueError):
            replace(sheet, facts={**sheet.facts, "approach": Fact("123", "123", "bogus")})


def test_water_from_another_chapter_or_swapped_date_never_enters_the_sheet():
    sheets = official_route()
    with pytest.raises(ValueError, match="Unverified water"):
        replace(sheets[1], facts={**sheets[1].facts, "water_fj": sheets[13].facts["water_fj"]})
    with pytest.raises(ValueError, match="Mismatched water"):
        replace(sheets[1], waters=(replace(sheets[1].waters[0], en="Other waters"),))
    with pytest.raises(ValueError, match="Mismatched arrival"):
        replace(sheets[1], facts={**sheets[1].facts, "arrival": sheets[2].facts["arrival"]})


def test_a_wrongly_labelled_or_over_budget_pair_is_unplayable():
    route = official_route()
    selected = select(route, 0)
    films = generate(route, 0)
    films["en"]["lang"] = "fr"
    with pytest.raises(ValueError, match="Wrong language"):
        verify(route, selected, films)
    films["en"]["lang"] = "en"
    for plan in films.values():
        plan["targetSeconds"] = 150
    with pytest.raises(ValueError, match="Over budget"):
        verify(route, selected, films)
