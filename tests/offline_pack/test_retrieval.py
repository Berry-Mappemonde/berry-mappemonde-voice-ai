"""English and French retrieval quality for the offline pack."""

from __future__ import annotations

import pytest

CASES = (
    ("official departure date", "en", "official-departure"),
    ("date de départ officielle", "fr", "official-departure"),
    ("quand part l'expédition", "fr", "official-departure"),
    ("when does the expedition leave", "en", "official-departure"),
    ("38747", None, "official-route"),
    ("39384", "en", "official-route"),
    ("38,747 nautical miles", "en", "official-route"),
    ("route officielle milles nautiques", "fr", "official-route"),
    ("crew count", "en", "official-crew"),
    ("effectif équipage", "fr", "official-crew"),
    ("combien de personnes", "fr", "official-crew"),
    ("virtual simulation film", "en", "film-simulation"),
    ("simulation virtuelle film", "fr", "film-simulation"),
    ("not the real departure", "en", "film-simulation"),
    ("lifejacket harness jackline", "en", "safety-harness"),
    ("gilet harnais ligne de vie", "fr", "safety-harness"),
    ("man overboard", "en", "safety-mob"),
    ("homme à la mer", "fr", "safety-mob"),
    ("VHF channel 16", "en", "safety-distress"),
    ("canal VHF 16", "fr", "safety-distress"),
    ("Twilio Voice AI Hackathon", "en", "hackathon-mission"),
    ("submission deadline", "en", "hackathon-deadline"),
    ("date limite de dépôt", "fr", "hackathon-deadline"),
    ("donate card paypal", "en", "transparency-payment"),
    ("aucun paiement carte", "fr", "transparency-payment"),
    ("spoken number guard", "en", "transparency-numbers"),
    ("garde-fou des nombres", "fr", "transparency-numbers"),
    ("are you human", "en", "transparency-identity"),
    ("êtes-vous humain", "fr", "transparency-identity"),
    ("Ajaccio Corsica", "en", "stop-ajaccio"),
    ("Pointe-à-Pitre Guadeloupe", "fr", "stop-pointe-a-pitre"),
    ("damselfish corals", "en", "conservation-pointe-a-pitre"),
    ("poissons-demoiselles", "fr", "conservation-pointe-a-pitre"),
    ("trade winds Atlantic", "en", "ocean-atlantic"),
    ("alizés Atlantique", "fr", "ocean-atlantic"),
    ("cyclone Mayotte", "en", "ocean-indian"),
    ("10000 children corals", "en", "conservation-noumea"),
    ("ISEO Europa", "en", "conservation-europa"),
    ("CleanMyIsland", "en", "conservation-pointe-a-pitre"),
    ("catamaran Berry-Mappemonde", "en", "boat-identity"),
    ("list the stopovers", "en", "stopover-overview"),
    ("liste des escales", "fr", "stopover-overview"),
    ("Étang Z'Abricots", "fr", "stop-fort-de-france"),
    ("Halifax flight", "en", "stop-halifax"),
    ("Halifax return by sea", "en", "stop-halifax-return"),
    ("Cayenne flight return", "en", "stop-cayenne-return"),
    ("Papeete", "en", "stop-papeete"),
    ("reef early squall", "en", "safety-weather"),
    ("watch rotation lookout", "en", "safety-watch"),
    ("La Rochelle departure", "en", "stop-la-rochelle"),
    ("Saint-Martin-de-Ré return", "en", "stop-la-rochelle-return"),
    ("Cape Verde marine protected", "en", "conservation-fort-de-france"),
    ("Kosa Réunion", "fr", "conservation-saint-gilles"),
    ("Tia'i fenua", "fr", "conservation-mata-utu"),
    ("shark spy", "en", "conservation-mata-utu"),
    ("Est-ce une simulation ?", "fr", "film-simulation"),
    ("Is this a simulation?", "en", "film-simulation"),
    ("Où est basée l'association ?", "fr", "association-identity"),
    ("What is Berry-Mappemonde?", "en", "association-identity"),
    ("Qui préside l'association ?", "fr", "association-bureau"),
    ("Who is the treasurer?", "en", "association-bureau"),
    ("Comment devenir membre ?", "fr", "association-membership"),
    ("How much is membership?", "en", "association-membership"),
    ("Combien coûte l'adhésion ?", "fr", "association-membership"),
    ("C'est combien l'adhésion ?", "fr", "association-membership"),
    ("Combien coûte la cotisation ?", "fr", "association-membership"),
    ("Combien coûte l'inscription ?", "fr", "association-membership"),
    ("Comment s'inscrire ?", "fr", "association-membership"),
    ("Avez-vous des projets avec les écoles ?", "fr", "association-school-exchange"),
    ("Tell me about the school exchange.", "en", "association-school-exchange"),
    ("C'est quoi les jumelages ?", "fr", "association-twinning"),
    ("Which towns are twinned?", "en", "association-twinning"),
    ("C'est quoi le Living Lab ?", "fr", "association-living-lab"),
    ("What is the Living Lab?", "en", "association-living-lab"),
    ("Quelle est votre adresse mail ?", "fr", "association-contact"),
    ("How can I contact the association?", "en", "association-contact"),
)


@pytest.mark.parametrize(("query", "language", "expected"), CASES)
def test_top_passage_matches_the_question(retriever, query, language, expected):
    found = retriever.retrieve(query, k=3, language=language)
    top = found.passages[0]
    assert top.id == expected
    assert top.text_en and top.text_fr
    assert top.text_en.casefold() != top.text_fr.casefold()
    if language is None:
        return
    assert top.language == language
    assert top.text == (top.text_en if language == "en" else top.text_fr)


def test_unfiltered_query_keeps_the_matching_language(retriever):
    english = retriever.retrieve("official departure date", k=1)
    french = retriever.retrieve("date de départ officielle", k=1)
    assert english.passages[0].id == french.passages[0].id == "official-departure"
    assert english.passages[0].language == "en"
    assert french.passages[0].language == "fr"
    assert "15 May 2027" in english.passages[0].text
    assert "15 mai 2027" in french.passages[0].text


def test_topk_is_stable_unique_and_ordered(retriever):
    first = retriever.retrieve("Caribbean coral", k=1, language="en")
    wider = retriever.retrieve("Caribbean coral", k=4, language="en")
    again = retriever.retrieve("Caribbean coral", k=4, language="en")
    assert wider.passages[0].id == first.passages[0].id
    assert [item.id for item in wider.passages] == [item.id for item in again.passages]
    assert [item.score for item in wider.passages] == [item.score for item in again.passages]
    assert len({item.id for item in wider.passages}) == len(wider.passages)
    scores = [item.score for item in wider.passages]
    assert scores == sorted(scores, reverse=True)
    assert all(item.language == "en" for item in wider.passages)


def test_language_tag_variants_filter_the_side(retriever):
    french = retriever.retrieve("Ajaccio", k=1, language="fr_FR")
    english = retriever.retrieve("Ajaccio", k=1, language="EN")
    assert french.passages[0].language == "fr"
    assert english.passages[0].language == "en"
    assert french.passages[0].id == english.passages[0].id == "stop-ajaccio"
    assert "Corse" in french.passages[0].text
    assert "Corsica" in english.passages[0].text
