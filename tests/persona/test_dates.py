"""A free reply gives a date only when a fact of the answer records that date."""

import pytest

from voice_ai.offline_pack.dataset import load_knowledge
from voice_ai.offline_pack.facts import DEPARTURE, MARITIME_DEPARTURE
from voice_ai.persona.dates import asks_when, gives_unrecorded_date
from voice_ai.persona.guard import DATE_REFUSAL, guard_spoken_reply, verified_expedition_facts

FACTS = verified_expedition_facts()
CARD = load_knowledge().passage("hackathon-deadline")
DEADLINE = verified_expedition_facts({"passages": [{"id": CARD.id, "facts": CARD.facts}]})


# The figures below are allowed for other reasons: 19 stopovers, a crew of 6,
# 20 legs, and the 15 and 2027 of the planned departure.
@pytest.mark.parametrize(
    "lang,line",
    [
        ("en", "We will be in Nova Scotia on 19 August 2027."),
        ("en", "We will be in Nova Scotia on August 19th, 2027."),
        ("en", "We will be in Nova Scotia on the nineteenth of August."),
        ("en", "We arrive on Aug. 19."),
        ("en", "We arrive on Sept. 19 in Halifax."),
        ("en", "The stop is planned between August 15 and 19."),
        ("en", "We reach Corsica on the first of June."),
        ("en", "The date is 2027-06-15."),
        ("en", "We arrive on 8/19."),
        ("en", "We leave 15/05."),
        ("en", "We leave 15-05."),
        ("en", "We leave on 15-05."),
        ("en", "Departure 15/05."),
        ("en", "We leave 05/15."),
        ("en", "We leave 15 / 05."),
        ("en", "We leave 15 - 05."),
        ("en", "We leave on 15 / 05."),
        ("en", "We leave by 15 - 05."),
        ("en", "We leave 15/ 05."),
        ("en", "We leave 15 /05."),
        ("en", "We leave 15–05."),
        ("en", "We leave 15—05."),
        ("en", "We leave 15⁄05."),
        ("en", "We leave 15／05."),
        ("en", "We leave 15. 05."),
        ("en", "We leave 15 . 05."),
        ("en", "We leave on 15 . 05."),
        ("en", "We leave 15 .05."),
        ("en", "We leave 15∕05."),
        ("en", "We leave 15\u00a0/\u00a005."),
        ("en", "We leave 15 05."),
        ("en", "We leave 15 5."),
        ("en", "We leave 5 15."),
        ("en", "We leave 05 15."),
        ("en", "We leave on 15 05."),
        ("en", "Departure 15 05."),
        ("en", "We sail on 15 05 from La Rochelle."),
        ("en", "We leave 15, 05."),
        ("en", "We leave 15 , 05."),
        ("en", "We leave 15\u00a005."),
        ("en", "We leave 15\u202f05."),
        ("en", "We leave 15\u200905."),
        ("en", "We leave fifteen oh five."),
        ("en", "We leave fifteen zero five."),
        ("en", "We leave fifteen 05."),
        ("en", "We leave the fifteenth of the fifth."),
        ("fr", "Nous partons 15/05."),
        ("fr", "Nous partons 15 05."),
        ("fr", "Nous partons le 15 05."),
        ("fr", "Nous partons le 05 15."),
        ("fr", "Nous partons le 15, 05."),
        ("fr", "Nous partons le quinze zéro cinq."),
        ("fr", "Nous partons le quinze du cinq."),
        ("fr", "Nous partons le 15 / 05."),
        ("fr", "Nous partons le 15 - 05."),
        ("fr", "Nous partons 15–05."),
        ("fr", "Nous partons 15. 05."),
        ("fr", "Nous partons 15 . 05."),
        ("fr", "Nous partons le 15 . 05."),
        ("fr", "Nous partons 15 .05."),
        ("en", "Probably in August."),
        ("en", "Sometime in june or july."),
        ("en", "The arrival is in May."),
        ("en", "It will be March when we get there."),
        ("en", "We will be in Nova Scotia in 2027."),
        ("en", "We will be in Mayotte in two thousand twenty-seven."),
        ("en", "The visit is planned for the summer of 2027."),
        ("en", "The association was founded on 6 June."),
        ("en", "In the 2026 virtual simulation, we reached Martinique on 6 July."),
        ("en", "The deadline is 25 January 2027."),
        ("fr", "Nous serons en Nouvelle-Écosse le 19 août 2027."),
        ("fr", "Nous serons en Nouvelle-Écosse le dix-neuf août."),
        ("fr", "Nous serons en Corse le 1er juin."),
        ("fr", "Nous serons en Corse le premier juin."),
        ("fr", "L’escale est prévue du 15 au 19 août."),
        ("fr", "Nous arrivons le 6 févr. à Halifax."),
        ("fr", "Nous arrivons le 19 sept."),
        ("fr", "La date est le 15/06/2027."),
        ("fr", "Au mois d’août."),
        ("fr", "Nous devrions atteindre la Martinique début juillet."),
        ("fr", "Nous traversons en mars."),
        ("fr", "L’expédition a lieu en 2027."),
        ("fr", "Nous serons à Mayotte en deux mille vingt-sept."),
        ("fr", "Les inscriptions des écoles ferment le 15 septembre."),
    ],
)
def test_a_date_no_fact_records_is_refused(lang, line):
    assert gives_unrecorded_date(line, FACTS)
    result = guard_spoken_reply(line, FACTS, lang=lang)
    assert result.used_fallback
    assert result.text == DATE_REFUSAL[lang]


def test_the_date_refusal_is_the_approved_wording():
    assert DATE_REFUSAL == {
        "en": "I don't have that date in my current logbook.",
        "fr": "Je n'ai pas cette date dans mon journal de bord actuel.",
    }
    # Like the figure line, it falls back to English and never raises.
    for lang, spoken in (("fr-FR", "fr"), ("en-US", "en"), ("", "en")):
        assert guard_spoken_reply("19 August 2027.", lang=lang).text == DATE_REFUSAL[spoken]


def test_a_refused_figure_keeps_its_own_line():
    line = "I don't have that figure in my current logbook."
    assert guard_spoken_reply("The depth is 99 metres.", FACTS).text == line
    assert guard_spoken_reply("We stop in August. The depth is 99 metres.", FACTS).text == line
    kept = guard_spoken_reply("We stop in August. The first call is Corsica.", FACTS)
    assert (kept.text, kept.dropped_count) == ("The first call is Corsica.", 1)


@pytest.mark.parametrize(
    "lang,line",
    [
        *DEPARTURE.items(),
        *MARITIME_DEPARTURE.items(),
        ("en", "I don’t have a date for Nova Scotia."),
        ("en", "The 20 legs may change."),
        ("en", "The crew of 6 may change."),
        ("en", "May I help you find a stop on the map?"),
        ("en", "May the wind be with us."),
        ("en", "We march to the harbour."),
        ("en", "The Captain has an august voice."),
        ("en", "Tonight we can see Mars and Jupiter."),
        ("en", "The first call is Corsica."),
        ("en", "Halifax is the 19th call."),
        ("en", "The leg is short. 19 stopovers follow."),
        ("en", "The official route is 38,747 nautical miles."),
        ("en", "Calls 19-20 are still ahead."),
        ("en", "Calls 19 / 20 are still ahead."),
        ("en", "Calls 19–20 are still ahead."),
        ("en", "Calls 19 20 are still ahead."),
        ("en", "The crew of 6 sails 20 legs."),
        ("en", "The official route is 38 747 nautical miles."),
        ("en", "The embedded NAVIGUIDE film is the 2026 virtual simulation."),
        ("fr", "Mais nous pouvons parler de la route."),
        ("fr", "La première escale est la Corse."),
        ("fr", "Halifax est la sixième escale."),
        ("fr", "Le bateau neuf attend son financement."),
        ("fr", "Ce soir, la planète Mars est visible."),
        ("fr", "L’équipage compte 6 personnes. 19 escales sont prévues."),
        ("en", "…"),
    ],
)
def test_a_sentence_without_a_date_is_kept(lang, line):
    result = guard_spoken_reply(line, FACTS, lang=lang)
    assert (result.text, result.dropped_count) == (line, 0)


@pytest.mark.parametrize(
    "line,recorded",
    [
        ("The deadline is 25 January 2027.", True),
        ("The deadline is January 25th.", True),
        ("The deadline is Jan. 25, 2027.", True),
        ("The deadline is the twenty-fifth of January.", True),
        ("The deadline is 25/01/2027.", True),
        ("The deadline is 25/01.", True),
        ("The deadline is 25-01.", True),
        ("The deadline is 01/25.", True),
        ("The deadline is 25 / 01.", True),
        ("The deadline is 25 - 01.", True),
        ("The deadline is 25. 01.", True),
        ("The deadline is 25 . 01.", True),
        ("The deadline is 25 .01.", True),
        ("The deadline is 25 01.", True),
        ("The deadline is 25, 01.", True),
        ("The deadline is 25 , 01.", True),
        ("La date limite est le 25 / 01.", True),
        ("La date limite est le 25 . 01.", True),
        ("La date limite est le 25 01.", True),
        ("La date limite est le 25, 01.", True),
        ("The deadline is in January 2027.", True),
        ("La date limite est le vingt-cinq janvier.", True),
        ("The deadline is 19 January 2027.", False),
        ("The deadline is Jan. 19, 2027.", False),
        ("The deadline is 25 February 2027.", False),
        ("The deadline is 25 January 2028.", False),
        ("The deadline is 1/1/2027.", False),
        ("La date limite est le 15 janvier.", False),
        # The departure is on record too, but only its approved sentences may give the date.
        ("The planned day is 15 May 2027.", False),
    ],
)
def test_the_whole_date_must_be_the_recorded_one(line, recorded):
    assert gives_unrecorded_date(line, DEADLINE) is not recorded


def test_the_cards_give_no_unrecorded_date_but_planned_arrivals():
    for card in load_knowledge().passages:
        for text in (card.text_en, card.text_fr):
            for sentence in text.split(". "):
                if gives_unrecorded_date(sentence, {"facts": card.facts}):
                    assert card.topic == "stopover", (card.id, sentence)
                    assert "arriv" in sentence.casefold(), (card.id, sentence)


@pytest.mark.parametrize(
    "question,about_time",
    [
        ("When will you be in Nova Scotia?", True),
        ("Which month do you reach Corsica?", True),
        ("Are you in Halifax in August?", True),
        ("Quand serez-vous en Nouvelle-Écosse ?", True),
        ("Serez-vous en Corse cet été ?", True),
        ("Quelle est votre arrivée prévue en Guyane ?", True),
        ("Tell me about Nova Scotia.", False),
        ("Parlez-moi de l’équipage.", False),
    ],
)
def test_questions_about_time(question, about_time):
    assert asks_when(question) is about_time
