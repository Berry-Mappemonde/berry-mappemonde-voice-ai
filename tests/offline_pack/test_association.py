"""The seven association sheets: approved words, public sources, figures and addresses."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from voice_ai.offline_pack import load_knowledge
from voice_ai.offline_pack.dataset import ASSOCIATION_IDS, ASSOCIATION_SOURCES, DATA_PATH
from voice_ai.offline_pack.facts import (
    DEPARTURE,
    SIMULATION_UNTIL_DEPARTURE,
    SPELLED_CONTACT,
    unsafe_departure,
)

REGISTRY = Path(__file__).resolve().parents[2] / ASSOCIATION_SOURCES
# Approved by the association on 27 December 2026. Changing a word needs a new approval.
APPROVED = {
    "association-identity": {
        "fr": (
            "Berry-Mappemonde est une association loi 1901 basée à Saint-Maur, dans l’Indre. "
            "Elle prépare un voyage à la voile pour relier le Berry aux treize territoires "
            "français d’outre-mer. Le départ est envisagé à partir du 15 mai 2027, lorsque le "
            "bateau sera financé."
        ),
        "en": (
            "Berry-Mappemonde is a French nonprofit association based in Saint-Maur, in the "
            "Indre department. It is planning a sailing expedition to connect Berry with "
            "France’s thirteen overseas territories. Departure is envisaged from 15 May 2027, "
            "once the boat is financed."
        ),
    },
    "association-bureau": {
        "fr": (
            "Clément Filisetti préside Berry-Mappemonde. David Scieux est le trésorier et "
            "Nicolas Boiteux est le secrétaire."
        ),
        "en": (
            "Clément Filisetti is the president of Berry-Mappemonde. David Scieux is the "
            "treasurer and Nicolas Boiteux is the secretary."
        ),
    },
    "association-membership": {
        "fr": (
            "Pour adhérer à Berry-Mappemonde, rendez-vous sur la page de l’association sur "
            "HelloAsso. La cotisation est de dix euros, valable une année glissante. Je ne "
            "prends aucun paiement par téléphone."
        ),
        "en": (
            "To join Berry-Mappemonde, visit the association’s page on HelloAsso. Membership "
            "costs ten euros and is valid for one year from the day you join. I can’t take "
            "payments over the phone."
        ),
    },
    "association-school-exchange": {
        "fr": (
            "Berry-Mappemonde souhaite mettre en relation des classes du Berry et des "
            "territoires d’outre-mer. Les élèves de chaque classe pourraient présenter leur "
            "territoire et poser leurs questions à l’autre classe."
        ),
        "en": (
            "Berry-Mappemonde aims to connect classes in Berry with classes in France’s "
            "overseas territories. Pupils in each class could introduce their home region and "
            "ask the other class questions."
        ),
    },
    "association-twinning": {
        "fr": (
            "L’association souhaite rapprocher des communes du Berry et des communes "
            "d’outre-mer. L’idée est que leurs habitants puissent poursuivre les échanges après "
            "l’escale."
        ),
        "en": (
            "The association hopes to build twinning links between towns in Berry and towns in "
            "France’s overseas territories. The aim is for residents to stay in touch after the "
            "stopover."
        ),
    },
    "association-living-lab": {
        "fr": (
            "Avec son projet de Living Lab, Berry-Mappemonde imagine un laboratoire d’idées à "
            "bord. À chaque escale, l’équipage voudrait découvrir les solutions locales et "
            "réfléchir avec les habitants aux besoins de leur territoire."
        ),
        "en": (
            "Berry-Mappemonde envisions its Living Lab as a place to explore ideas on board. At "
            "each stop, the crew hopes to learn about local solutions and discuss the "
            "community’s needs with residents."
        ),
    },
    "association-contact": {
        "fr": (
            "Pour écrire à l’association, l’adresse est contact, arobase, berrymappemonde, "
            "point org. Berrymappemonde s’écrit en un seul mot, sans tiret."
        ),
        "en": (
            "You can email the association at contact at berrymappemonde dot org. "
            "Berrymappemonde is one word, with no hyphen."
        ),
    },
}


def _load(tmp_path: Path, data: dict) -> None:
    path = tmp_path / "pack.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    load_knowledge(str(path))


@pytest.fixture
def pack() -> dict:
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


def _card(pack: dict, key: str) -> dict:
    return next(card for card in pack["passages"] if card["id"] == key)


def test_sheets_are_the_approved_texts(knowledge):
    sheets = [p for p in knowledge.passages if p.topic == "association"]
    assert {p.id: {"fr": p.text_fr, "en": p.text_en} for p in sheets} == APPROVED
    assert set(APPROVED) == ASSOCIATION_IDS


def test_each_sheet_points_to_its_section_in_the_public_note(knowledge):
    note = REGISTRY.read_text(encoding="utf-8")
    sections = {part.partition("\n")[0]: part for part in note.split("\n## ")[1:]}
    for key in APPROVED:
        sheet = knowledge.passage(key)
        assert sheet.source == f"{ASSOCIATION_SOURCES}#{key}"
        assert (sheet.status, sheet.date) == ("validated", "2026-12-27")
        assert "https://" in sections[key]
        assert "**Check again:**" in sections[key]
    assert set(re.findall(r"\]\(https://([^/)]+)", note)) == {
        "berrymappemonde.org",
        "www.helloasso.com",
    }
    for link in re.findall(r"\]\((\.\.[^)]+)\)", note):
        assert (REGISTRY.parent / link).is_file()


def test_figures_are_the_same_in_both_languages(knowledge):
    facts = {key: knowledge.passage(key).facts for key in APPROVED}
    assert facts.pop("association-identity") == {
        "association_law_year_fr": 1901,
        "territory_count": 13,
        "departure_day": 15,
        "departure_year": 2027,
    }
    assert facts.pop("association-membership") == {
        "membership_fee_eur": 10,
        "membership_period": "rolling_year",
        "payment_by_phone": False,
    }
    assert not any(facts.values())


@pytest.mark.parametrize("lang", ["en", "fr"])
def test_a_sheet_never_gives_the_date_alone(knowledge, lang):
    for key in APPROVED:
        text = getattr(knowledge.passage(key), f"text_{lang}")
        assert "2027" not in text.replace(DEPARTURE[lang], "")
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            assert not unsafe_departure(sentence)


@pytest.mark.parametrize(
    ("key", "field", "words", "replacement"),
    [
        ("association-identity", "text_en", ", once the boat is financed", ""),
        ("association-identity", "text_fr", ", lorsque le bateau sera financé", ""),
        ("association-identity", "text_en", "thirteen", "twelve"),
        ("association-identity", "text_fr", "aux treize territoires", "aux territoires"),
        ("association-membership", "text_en", "one year from the day you join", "the calendar year"),
        ("association-membership", "text_fr", "une année glissante", "une année civile"),
        ("association-membership", "text_en", " I can’t take payments over the phone.", ""),
        ("association-membership", "text_fr", " Je ne prends aucun paiement par téléphone.", ""),
        ("association-membership", "text_en", "ten euros", "a small fee"),
        ("association-membership", "text_fr", "dix euros", "douze euros"),
        ("association-school-exchange", "text_en", " and ask the other class questions", ""),
        ("association-school-exchange", "text_fr", "Les élèves de chaque classe", "Les élèves"),
        ("association-contact", "text_en", SPELLED_CONTACT["en"], "the address on our site"),
        ("association-contact", "text_fr", SPELLED_CONTACT["fr"], "sur notre site"),
        ("film-simulation", "text_en", f" {SIMULATION_UNTIL_DEPARTURE['en']}", ""),
        ("film-simulation", "text_fr", f" {SIMULATION_UNTIL_DEPARTURE['fr']}", ""),
    ],
)
def test_loader_refuses_a_sheet_without_its_approved_rule(
    tmp_path, pack, key, field, words, replacement
):
    card = _card(pack, key)
    assert words in card[field]
    card[field] = card[field].replace(words, replacement)
    with pytest.raises(ValueError, match=key):
        _load(tmp_path, pack)


@pytest.mark.parametrize("key", ["association-contact", "association-membership", "boat-identity"])
@pytest.mark.parametrize("field", ["title_en", "text_fr"])
@pytest.mark.parametrize(
    "address",
    [
        "https://berrymappemonde.org/fr/",
        "www.helloasso.com",
        "helloasso.com/associations/berry-mappemonde",
        "berrymappemonde.org",
        "contact@berrymappemonde.org",
        "contact at berrymappemonde dot org",
        "contact, arobase, berrymappemonde, point org",
        "helloasso point com",
    ],
)
def test_loader_refuses_any_other_address_in_spoken_text(tmp_path, pack, key, field, address):
    card = _card(pack, key)
    card[field] = f"{card[field]} {address}"
    with pytest.raises(ValueError, match="address|URL"):
        _load(tmp_path, pack)


@pytest.mark.parametrize(
    ("key", "source"),
    [
        ("association-bureau", "docs/enterprise-ai/association-sources.md"),
        ("association-bureau", "docs/enterprise-ai/association-sources.md#association-contact"),
        ("association-bureau", "voice_ai/tools/data/expedition.json#crew_count"),
        ("official-crew", "docs/enterprise-ai/association-sources.md#official-crew"),
    ],
)
def test_loader_refuses_the_source_of_another_record(tmp_path, pack, key, source):
    _card(pack, key)["source"] = source
    with pytest.raises(ValueError, match=f"{key} has an invalid source"):
        _load(tmp_path, pack)


def test_pack_needs_exactly_the_seven_sheets(tmp_path, pack):
    sheet = _card(pack, "association-twinning")
    extra = {**sheet, "id": "association-partners", "source": "", "status": "draft"}
    without = [card for card in pack["passages"] if card is not sheet]
    for passages in (without, [*pack["passages"], extra]):
        with pytest.raises(ValueError, match="exactly the seven association sheets"):
            _load(tmp_path, {**pack, "passages": passages})
    expedition = [card for card in pack["passages"] if card["topic"] != "association"]
    with pytest.raises(ValueError, match="missing topics"):
        _load(tmp_path, {**pack, "passages": expedition})


@pytest.mark.parametrize("lang", ["en", "fr"])
def test_film_card_says_simulation_until_departure(knowledge, lang):
    text = getattr(knowledge.passage("film-simulation"), f"text_{lang}")
    assert SIMULATION_UNTIL_DEPARTURE[lang] in text
