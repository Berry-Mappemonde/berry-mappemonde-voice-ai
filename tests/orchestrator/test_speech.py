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
