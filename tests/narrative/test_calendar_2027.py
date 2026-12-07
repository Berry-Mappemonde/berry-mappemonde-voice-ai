"""2026 virtual simulation chapters aligned to the ten official 2027 legs."""

from __future__ import annotations

from voice_ai.narrative.calendar import (
    CREW_COUNT,
    DEPARTURE_DATE,
    OFFICIAL_LEG_COUNT,
    ROUTE_NM,
    SIMULATED_APPROACH_NM,
    SIMULATION_CHAPTER_COUNT,
    SIMULATION_YEAR,
    alignment_brief,
    load_alignment,
    load_chapters,
    official_legs,
    shift_year,
)
from voice_ai.narrative.stops import nova_scotia, same_stop, territory_label

_SEPARATION_FR = "n'est pas la route officielle"
_SEPARATION_EN = "is not the official route"


def test_eighteen_chapters_map_onto_ten_official_legs() -> None:
    chapters = load_chapters()
    legs = official_legs(chapters)
    assert len(chapters) == SIMULATION_CHAPTER_COUNT == 18
    assert len(legs) == OFFICIAL_LEG_COUNT == 10
    covered = [chapter_id for leg in legs for chapter_id in leg["chapter_ids"]]
    assert covered == [chapter.id for chapter in chapters]
    assert len(set(covered)) == 18


def test_simulation_sum_stays_apart_from_the_official_route() -> None:
    chapters = load_chapters()
    approaches = [chapter.approach_nm for chapter in chapters if chapter.approach_nm is not None]
    assert sum(approaches) == SIMULATED_APPROACH_NM == 39384
    assert ROUTE_NM == 38747
    assert SIMULATED_APPROACH_NM != ROUTE_NM
    assert CREW_COUNT == 6
    assert DEPARTURE_DATE == "2027-05-15"
    assert SIMULATION_YEAR == 2026
    for leg in official_legs(chapters):
        assert leg["official_route_nm"] is None
        assert leg["simulation_approach_nm"] == [
            chapter.approach_nm
            for chapter in chapters
            if chapter.id in leg["chapter_ids"] and chapter.approach_nm is not None
        ]


def test_simulation_clock_is_the_official_clock_minus_one_year() -> None:
    chapters = load_chapters()
    opening = chapters[0]
    closing = chapters[-1]
    assert opening.depart_sim.startswith("2026-05-15")
    assert opening.depart_official.startswith("2027-05-15")
    assert shift_year(opening.depart_sim, 1) == opening.depart_official
    assert shift_year(closing.arrive_sim, 1) == closing.arrive_official
    for chapter in chapters:
        assert chapter.depart_official.startswith(str(int(chapter.depart_sim[:4]) + 1))
        assert chapter.arrive_official.startswith(str(int(chapter.arrive_sim[:4]) + 1))


def test_briefs_frame_the_film_and_the_ending() -> None:
    french = load_alignment("fr")
    english = load_alignment("en")
    assert _SEPARATION_FR in french["brief"]
    assert _SEPARATION_EN in english["brief"]
    assert "39384" in french["brief"] and "38747" in french["brief"]
    assert "39384" in english["brief"] and "38747" in english["brief"]
    assert french["official_departure"] == "2027-05-15"
    assert "15 mai 2027" in alignment_brief("fr")
    assert "15 May 2027" in alignment_brief("en")
    last_fr = french["chapters"][-1]["text"]
    last_en = english["chapters"][-1]["text"]
    assert "Dans la simulation virtuelle de 2026, aujourd'hui, le bateau est à La Rochelle." in last_fr
    assert "In the 2026 virtual simulation, today, the boat is in La Rochelle." in last_en
    for chapter in french["chapters"]:
        assert "simulation virtuelle de 2026" in chapter["text"]
        assert "38747" not in chapter["text"]
        assert "39384" not in chapter["text"]
    for chapter in english["chapters"]:
        assert "2026 virtual simulation" in chapter["text"]


def test_nova_scotia_toponym_is_exact() -> None:
    row = nova_scotia()
    assert row["en"] == "Nova Scotia"
    assert row["fr"] == "Nouvelle-Écosse"
    assert row["adj_en"] == "Nova Scotian"
    assert row["mrgid"] == 48945
    assert territory_label("Nova Scotia", "fr") == "Nouvelle-Écosse"
    assert territory_label("Nouvelle-Écosse", "en") == "Nova Scotia"
    assert same_stop("Nouméa", "Noumea") is True
    assert same_stop("Scotia", "Nova Scotia") is False
    assert same_stop("Cannes", "Dégrad des Cannes") is False
    halifax = next(chapter for chapter in load_chapters() if chapter.dest.id == "halifax")
    assert halifax.dest.name_en == "Halifax (Nova Scotia)"
    assert halifax.dest.name_fr == "Halifax (Nouvelle-Écosse)"
