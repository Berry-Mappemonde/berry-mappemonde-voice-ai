"""The film answer never turns the planned departure into a firm date."""

from __future__ import annotations

import pytest

from tests.tools.conftest import FRESH
from voice_ai.offline_pack.facts import DEPARTURE, unsafe_departure
from voice_ai.persona.guard import guard_spoken_reply
from voice_ai.tools import get_film_chapter_info


@pytest.mark.parametrize("chapter_id", [None, "leg-0"])
def test_film_answer_gives_the_approved_departure_sentence(chapter_id, grounded):
    result = get_film_chapter_info(snapshot_dir=FRESH, chapter_id=chapter_id)
    grounded(result)
    for lang, departure in DEPARTURE.items():
        spoken = result.spoken[lang]
        assert spoken.endswith(f" {departure}")
        assert not unsafe_departure(departure)
        assert guard_spoken_reply(spoken, result.facts, lang=lang).text == spoken
    assert "2026 virtual simulation, not the live voyage" in result.spoken["en"]
    assert "simulation virtuelle de 2026, pas le voyage en cours" in result.spoken["fr"]
