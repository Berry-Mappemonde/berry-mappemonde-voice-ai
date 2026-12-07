"""Number pronunciation stays the same when Conversation Relay speech streams."""

import pytest

from voice_ai.orchestrator.speech import SpeechBuffer, clean_speech


@pytest.mark.parametrize(
    ("language", "text", "expected"),
    [
        ("en", "15 May 2027.", "fifteen May twenty twenty-seven."),
        ("en", "May 15, 2027.", "May fifteen, twenty twenty-seven."),
        ("fr", "15 mai 2027.", "quinze mai deux mille vingt-sept."),
        ("en", "2027 boats.", "two thousand twenty-seven boats."),
        (
            "en",
            "0, 100, 1000 and 38,747.",
            "zero, one hundred, one thousand and thirty-eight thousand seven hundred forty-seven.",
        ),
        (
            "fr",
            "0, 100, 1000 et 38 747.",
            "zéro, cent, mille et trente-huit mille sept cent quarante-sept.",
        ),
        ("en", "The change is +1 000 000.", "The change is plus one million."),
        ("en", "Wind 12.5 kn.", "Wind twelve point five knots."),
        ("fr", "Vent 12,5 kn.", "Vent douze virgule cinq nœuds."),
        ("en", "Meet at 09:30 or 09:05.", "Meet at nine thirty or nine oh five."),
        (
            "fr",
            "Rendez-vous à 09:30 ou à 01:05.",
            "Rendez-vous à neuf heures trente ou à une heure cinq.",
        ),
        ("en", "Argo float 4903331.", "Argo float four nine zero three three three one."),
        ("en", "Boat ID 00123456.", "Boat ID zero zero one two three four five six."),
        ("fr", "MMSI:227 123 456.", "MMSI deux deux sept un deux trois quatre cinq six."),
        ("en", "Call +12025550142.", "Call plus one two zero two five five five zero one four two."),
        (
            "en",
            "Call +1 (202) 555-0142.",
            "Call plus one two zero two five five five zero one four two.",
        ),
        (
            "fr",
            "Téléphone 06 12 34 56 78.",
            "Téléphone zéro six un deux trois quatre cinq six sept huit.",
        ),
        ("en", "2025550142.", "two zero two five five five zero one four two."),
        # The film's opening line carries the same date twice: written out, then ISO.
        (
            "en",
            "The official expedition departs on 15 May 2027, dated 2027-05-15.",
            (
                "The official expedition departs on fifteen May twenty twenty-seven, "
                "dated the fifteenth of May, twenty twenty-seven."
            ),
        ),
        (
            "fr",
            "L'expédition officielle part le 15 mai 2027, à la date 2027-05-15.",
            (
                "L'expédition officielle part le quinze mai deux mille vingt-sept, "
                "à la date du quinze mai deux mille vingt-sept."
            ),
        ),
        ("fr", "À la date 2027-06-01.", "À la date du premier juin deux mille vingt-sept."),
        ("fr", "Départ 2027-05-15.", "Départ le quinze mai deux mille vingt-sept."),
        ("en", "Arrival 2027-06-01.", "Arrival the first of June, twenty twenty-seven."),
        ("fr", "Arrivée 2027-06-01.", "Arrivée le premier juin deux mille vingt-sept."),
        ("en", "Leap day 2028-02-29.", "Leap day the twenty-ninth of February, twenty twenty-eight."),
        # An article already written before the date is kept, and not doubled.
        ("fr", "Départ le 2027-05-15.", "Départ le quinze mai deux mille vingt-sept."),
        ("fr", "Le 2027-06-01, départ.", "Le premier juin deux mille vingt-sept, départ."),
        (
            "fr",
            "Valable à la date du 2027-05-15.",
            "Valable à la date du quinze mai deux mille vingt-sept.",
        ),
        ("fr", "Escale au 2027-05-15.", "Escale au quinze mai deux mille vingt-sept."),
        (
            "fr",
            "Escale jusqu'au 2027-05-15.",
            "Escale jusqu'au quinze mai deux mille vingt-sept.",
        ),
        (
            "fr",
            "Escale jusqu’au 2027-05-15.",
            "Escale jusqu’au quinze mai deux mille vingt-sept.",
        ),
        (
            "fr",
            "En mer depuis le 2027-06-01.",
            "En mer depuis le premier juin deux mille vingt-sept.",
        ),
        ("en", "Leave the 2027-05-15.", "Leave the fifteenth of May, twenty twenty-seven."),
        ("en", "THE 2027-05-15.", "THE fifteenth of May, twenty twenty-seven."),
        # Without an article before it, the date still brings its own.
        ("en", "Leave on 2027-05-15.", "Leave on the fifteenth of May, twenty twenty-seven."),
        ("en", "2027-05-15 is the day.", "the fifteenth of May, twenty twenty-seven is the day."),
        ("fr", "2027-06-01 est le jour.", "le premier juin deux mille vingt-sept est le jour."),
        ("fr", "Départ. 2027-05-15.", "Départ. le quinze mai deux mille vingt-sept."),
        (
            "fr",
            "Du 2027-05-15 au 2027-05-20.",
            "Du quinze mai deux mille vingt-sept au vingt mai deux mille vingt-sept.",
        ),
        # "de" and "à" before a date contract with its article: "du", "au".
        (
            "fr",
            "À partir de 2027-05-15.",
            "À partir du quinze mai deux mille vingt-sept.",
        ),
        (
            "fr",
            "De 2027-05-15 à 2027-05-20.",
            "Du quinze mai deux mille vingt-sept au vingt mai deux mille vingt-sept.",
        ),
        (
            "fr",
            "Ouvert jusqu'à 2027-05-15.",
            "Ouvert jusqu'au quinze mai deux mille vingt-sept.",
        ),
        (
            "fr",
            "Ouvert jusqu’à 2027-06-01.",
            "Ouvert jusqu’au premier juin deux mille vingt-sept.",
        ),
        ("fr", "La date de 2027-05-15.", "La date du quinze mai deux mille vingt-sept."),
        # Not before a valid date, "de" and "à" stay as written.
        ("fr", "Vent de 12 nœuds.", "Vent de douze nœuds."),
        ("fr", "Noté de 2027-13-40.", "Noté de 2027-13-40."),
        ("fr", "Escale à Brest.", "Escale à Brest."),
        # English text is never contracted.
        ("en", "From de 2027-05-15.", "From de the fifteenth of May, twenty twenty-seven."),
        # Only a whole word counts: "Ville" ends in "le" and "lathe" in "the".
        ("fr", "Ville 2027-05-15.", "Ville le quinze mai deux mille vingt-sept."),
        ("en", "Lathe 2027-05-15.", "Lathe the fifteenth of May, twenty twenty-seven."),
        # A date that does not exist is left exactly as written.
        ("en", "Logged 2027-13-40.", "Logged 2027-13-40."),
        ("fr", "Noté 2027-13-40.", "Noté 2027-13-40."),
        ("en", "Logged 2027-02-29 at 09:30.", "Logged 2027-02-29 at nine thirty."),
    ],
)
def test_number_speech(language: str, text: str, expected: str) -> None:
    assert clean_speech(text, language) == expected

    buffer = SpeechBuffer(language)
    streamed = "".join(buffer.feed(character) for character in text) + buffer.finish()
    assert streamed == expected


@pytest.mark.parametrize(
    ("language", "tokens", "expected"),
    [
        (
            "fr",
            ["**Départ ", "le** ", "2027", "-05", "-15", "."],
            "Départ le quinze mai deux mille vingt-sept.",
        ),
        (
            "fr",
            ["À la date **du** ", "2027-05-15."],
            "À la date du quinze mai deux mille vingt-sept.",
        ),
        (
            "fr",
            ["Arrivée le" + " " * 40, "2027-05-15."],
            "Arrivée le quinze mai deux mille vingt-sept.",
        ),
        (
            "fr",
            ["À partir de", " 2027", "-05", "-15."],
            "À partir du quinze mai deux mille vingt-sept.",
        ),
        (
            "fr",
            ["À partir de", " 2027-05-15 ", "ensuite."],
            "À partir du quinze mai deux mille vingt-sept ensuite.",
        ),
        (
            "fr",
            ["À partir de ", "**2027-05-15** ", "ensuite."],
            "À partir du quinze mai deux mille vingt-sept ensuite.",
        ),
        (
            "fr",
            ["Ouvert jusqu’à ", "2027-05-15 ", "puis fermé."],
            "Ouvert jusqu’au quinze mai deux mille vingt-sept puis fermé.",
        ),
        (
            "en",
            ["*Departure is the* ", "2027-05-15."],
            "Departure is the fifteenth of May, twenty twenty-seven.",
        ),
        (
            "en",
            ["Visit www.example.com/the ", "2027-05-15."],
            "Visit the fifteenth of May, twenty twenty-seven.",
        ),
    ],
)
def test_streamed_date_sees_the_article_spoken_before_it(
    language: str, tokens: list[str], expected: str
) -> None:
    # The article arrives in an earlier token, wrapped in markup, spacing or a link.
    assert clean_speech("".join(tokens), language) == expected

    buffer = SpeechBuffer(language)
    streamed = "".join(buffer.feed(token) for token in tokens) + buffer.finish()
    assert streamed == expected
