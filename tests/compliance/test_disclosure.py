"""Opening disclosures: AI notice, P0-3 facts, and no payment over the phone."""

from __future__ import annotations

import json

import pytest

from voice_ai.compliance.consent import (
    CREW_COUNT,
    DEPARTURE_DATE,
    DEPARTURE_EN,
    DEPARTURE_FR,
    DISCLOSURE_EN,
    DISCLOSURE_FR,
    FILM_YEAR,
    ROUTE_NM,
    ROUTE_NM_EN,
    ConsentPolicyManager,
    opening_disclosure,
)
from voice_ai.tools.catalog import CREW_COUNT as CATALOG_CREW
from voice_ai.tools.catalog import DEPARTURE_DATE as CATALOG_DEPARTURE
from voice_ai.tools.catalog import ROUTE_NM as CATALOG_ROUTE
from voice_ai.tools.catalog import SIMULATION_YEAR

PHONE = "+1 555 555 0199"


def test_official_facts_match_the_expedition_catalog():
    assert DEPARTURE_DATE == CATALOG_DEPARTURE == "2027-05-15"
    assert ROUTE_NM == CATALOG_ROUTE == 38747
    assert CREW_COUNT == CATALOG_CREW == 6
    assert FILM_YEAR == SIMULATION_YEAR == 2026
    assert ROUTE_NM_EN == "38,747"
    assert DEPARTURE_EN == "Departure is envisaged from 15 May 2027, once the boat is financed."
    assert DEPARTURE_FR == "Le départ est envisagé à partir du 15 mai 2027, lorsque le bateau sera financé."


def test_english_disclosure_states_the_ai_and_the_official_voyage():
    disclosure = ConsentPolicyManager().opening_disclosure("en-US")
    assert disclosure.language == "en"
    assert disclosure.text == DISCLOSURE_EN
    text = disclosure.text
    assert "AI voice assistant" in text
    assert "Berry-Mappemonde" in text
    assert "not with a person" in text
    assert DEPARTURE_EN in text
    assert "2027-05-15" not in text
    assert "38,747" in text
    assert "38747" in text
    assert "nautical miles" in text
    assert "crew of 6" in text
    assert "The 2026 film is a virtual simulation." in text
    assert "not the official departure" in text
    assert "departs on 15 May 2026" not in text
    assert "No payment or donation is taken over the phone." in text


def test_french_disclosure_states_the_ai_and_the_official_voyage():
    disclosure = opening_disclosure("fr_FR")
    assert disclosure.language == "fr"
    assert disclosure.text == DISCLOSURE_FR
    text = disclosure.text
    assert "assistant vocal" in text
    assert "intelligence artificielle" in text
    assert "Berry-Mappemonde" in text
    assert "pas avec une personne" in text
    assert DEPARTURE_FR in text
    assert "2027-05-15" not in text
    assert "38 747" in text
    assert "38747" in text
    assert "milles nautiques" in text
    assert "équipage de 6" in text
    assert "film de 2026 est une simulation virtuelle" in text
    assert "pas le départ officiel" in text
    assert "part le 15 mai 2026" not in text
    assert "Aucun paiement ni aucun don n'est pris au téléphone." in text
    assert "oublie-moi" in text
    assert "supprime mes données" in text
    assert "efface mes données" in text


@pytest.mark.parametrize("language", ["en", "fr", "en-US", "fr-FR"])
def test_disclosure_references_ai_transparency(language: str):
    disclosure = ConsentPolicyManager().opening_disclosure(language)
    fields = disclosure.ai_transparency
    assert fields["ai_generated"] is True
    assert fields["ai_source"] == "consent-disclosure"
    assert fields["ai_model"] is None
    assert fields["assistant"] == "ai_voice_assistant"
    assert fields["notice"] == "caller_is_speaking_with_an_ai"
    assert fields["organization"] == "Berry-Mappemonde"
    body = disclosure.to_dict()
    assert "ai_transparency" in body
    assert body["ai_transparency"]["ai_generated"] is True
    rendered = json.dumps(body)
    assert PHONE not in rendered
    assert "http://" not in rendered
    assert "https://" not in rendered
    assert "naviguide.fr" not in rendered


def test_unsupported_language_is_rejected_without_echoing_the_value():
    with pytest.raises(ValueError) as caught:
        opening_disclosure("es")
    assert "es" not in str(caught.value)
    with pytest.raises(ValueError) as caught_phone:
        ConsentPolicyManager().opening_disclosure(PHONE)
    assert PHONE not in str(caught_phone.value)
    with pytest.raises(TypeError):
        opening_disclosure(None)  # type: ignore[arg-type]
