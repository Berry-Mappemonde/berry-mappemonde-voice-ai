"""VA-29 bilingual expedition quiz: flows, keypad, facts, and the number guard."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

import pytest

from voice_ai.naviguide.spoken_guard import filter_numbers as vendor_filter_numbers
from voice_ai.naviguide_ext.guard import filter_numbers as guard_filter_numbers
from voice_ai.outreach.quiz import (
    CREW_COUNT,
    DEPARTURE_DATE,
    QUESTION_COUNT,
    QUESTIONS,
    ROUTE_NM,
    SIMULATION_YEAR,
    ExpeditionQuizEngine,
    QuizTurn,
    guard_quiz_speech,
    parse_quiz_choice,
)
from voice_ai.resilience.caller_hash import require_caller_hash
from voice_ai.tools.catalog import CREW_COUNT as CATALOG_CREW
from voice_ai.tools.catalog import DEPARTURE_DATE as CATALOG_DEPARTURE
from voice_ai.tools.catalog import ROUTE_NM as CATALOG_ROUTE
from voice_ai.tools.catalog import SIMULATION_YEAR as CATALOG_SIMULATION
from voice_ai.tools.catalog import load_expedition

_PHONE = "+15555550123"
_FRAMED = (
    "not the real departure",
    "not that departure",
    "pas le vrai départ",
    "pas ce départ",
    "n'est pas le vrai départ",
)


def _caller(label: str) -> str:
    return hashlib.sha256(f"va-29-{label}".encode()).hexdigest()


def _play(lang: str, answers: tuple[str, ...], label: str) -> list[QuizTurn]:
    engine = ExpeditionQuizEngine()
    caller = _caller(label)
    turns = [engine.start(caller, lang=lang)]
    for answer in answers:
        turns.append(engine.answer(caller, answer))
    return turns


def _assert_2026_framed(speech: str) -> None:
    parts = re.split(r"(?<=[.!?])\s+", speech.strip())
    for sentence in parts:
        if "2026" not in sentence:
            continue
        folded = sentence.casefold()
        assert "virtual simulation" in folded or "simulation virtuelle" in folded
        assert any(phrase in folded for phrase in _FRAMED)


def _assert_turn_grounded(turn: QuizTurn) -> None:
    assert turn.dropped == 0
    assert turn.speech
    assert turn.total == QUESTION_COUNT
    assert turn.caller_hash not in turn.speech
    assert " ".join(segment.speech for segment in turn.segments if segment.speech) == turn.speech
    for token in ("http://", "https://", "www.", "**", "`"):
        assert token not in turn.speech
    for segment in turn.segments:
        assert segment.speech
        for spelled in (False, True):
            kept, dropped = vendor_filter_numbers(
                segment.speech, dict(segment.facts), spelled=spelled
            )
            assert dropped == 0
            assert kept == segment.speech
        _assert_2026_framed(segment.speech)
    for spelled in (False, True):
        kept, dropped = vendor_filter_numbers(turn.speech, dict(turn.facts), spelled=spelled)
        assert dropped == 0
        assert kept == turn.speech
    _assert_2026_framed(turn.speech)


def test_official_facts_match_the_vendored_logbook() -> None:
    assert DEPARTURE_DATE == CATALOG_DEPARTURE == "2027-05-15"
    assert ROUTE_NM == CATALOG_ROUTE == 38747
    assert CREW_COUNT == CATALOG_CREW == 6
    assert SIMULATION_YEAR == CATALOG_SIMULATION == 2026
    assert QUESTION_COUNT == 3
    plan = load_expedition()
    assert plan.departure_date == "2027-05-15"
    assert plan.route_nm == 38747
    assert plan.crew_count == 6
    assert plan.projects
    assert {item.to_dict()["theme"] for item in plan.projects} == {"marine-conservation"}
    assert [question.id for question in QUESTIONS] == ["departure", "route", "crew"]
    assert [question.correct_digit for question in QUESTIONS] == ["2", "3", "1"]
    assert QUESTIONS[0].facts["departure_date"] == "2027-05-15"
    assert QUESTIONS[0].facts["departure_day"] == 15
    assert QUESTIONS[0].facts["departure_year"] == 2027
    assert QUESTIONS[0].facts["simulation_year"] == 2026
    assert QUESTIONS[1].facts["route_nm"] == 38747
    assert "crew_count" not in QUESTIONS[1].facts
    assert QUESTIONS[2].facts["crew_count"] == 6
    assert QUESTIONS[2].facts["stopover_theme"] == "marine-conservation"
    assert guard_filter_numbers is vendor_filter_numbers


def test_english_three_question_flow() -> None:
    turns = _play("en", ("15 May 2027", "3", "marine conservation"), "en-flow")
    for turn in turns:
        _assert_turn_grounded(turn)
    welcome, first, second, summary = turns
    assert welcome.phase == "question"
    assert welcome.question_index == 0
    assert welcome.score == 0
    assert "from 15 May 2027, once the boat is financed" in welcome.speech
    assert "school classes" in welcome.speech
    assert first.correct is True
    assert first.choice == "2"
    assert first.score == 1
    assert first.question_id == "route"
    assert "38747 nautical miles" in first.speech
    assert second.correct is True
    assert second.choice == "3"
    assert second.score == 2
    assert second.question_id == "crew"
    assert "crew of 6" in second.speech
    assert summary.finished is True
    assert summary.phase == "summary"
    assert summary.correct is True
    assert summary.score == 3
    assert summary.question_id is None
    assert "Your score is 3 out of 3." in summary.speech
    assert "Departure is envisaged from 15 May 2027, once the boat is financed." in summary.speech
    assert "The official route is 38747 nautical miles." in summary.speech
    assert "The crew is 6." in summary.speech
    assert "marine conservation" in summary.speech
    score_segments = [segment for segment in summary.segments if segment.kind == "score"]
    assert score_segments
    assert "route_nm" not in score_segments[0].facts
    assert "38747" not in score_segments[0].speech


def test_french_three_question_flow() -> None:
    turns = _play("fr", ("15 mai 2027", "3", "conservation marine"), "fr-flow")
    for turn in turns:
        _assert_turn_grounded(turn)
    welcome, first, second, summary = turns
    assert welcome.language == "fr"
    assert "à partir du 15 mai 2027, lorsque le bateau sera financé" in welcome.speech
    assert "classes" in welcome.speech
    assert first.correct is True and first.score == 1
    assert "38747 milles nautiques" in first.speech
    assert second.correct is True and second.score == 2
    assert "équipage de 6" in second.speech
    assert summary.finished is True
    assert summary.score == 3
    assert "Votre score est 3 sur 3." in summary.speech
    assert "Le départ est envisagé à partir du 15 mai 2027, lorsque le bateau sera financé." in summary.speech
    assert "La route officielle fait 38747 milles nautiques." in summary.speech
    assert "L'équipage compte 6 personnes." in summary.speech
    assert "conservation marine" in summary.speech
    assert "simulation virtuelle" in summary.speech


@pytest.mark.parametrize(
    ("question_id", "utterance", "expected"),
    [
        ("departure", "1", "1"),
        ("departure", "2", "2"),
        ("departure", "3", "3"),
        ("departure", "press 2", "2"),
        ("departure", "dtmf 3", "3"),
        ("departure", "keypad 1", "1"),
        ("departure", "touche 2", "2"),
        ("departure", "tapez 1", "1"),
        ("departure", "appuyez sur 3", "3"),
        ("departure", "first", "1"),
        ("departure", "second", "2"),
        ("departure", "third", "3"),
        ("departure", "premier", "1"),
        ("departure", "deuxième", "2"),
        ("departure", "troisième", "3"),
        ("departure", "15 May 2027", "2"),
        ("departure", "15 mai 2027", "2"),
        ("departure", "quinze mai deux mille vingt sept", "2"),
        ("departure", "15 May two thousand twenty seven", "2"),
        ("departure", "2026", "3"),
        ("departure", "the 2026 virtual simulation", "3"),
        ("departure", "no date has been proposed", "1"),
        ("departure", "aucune date proposée", "1"),
        ("departure", "once the boat is financed", "2"),
        ("departure", "lorsque le bateau sera financé", "2"),
        ("departure", "6", None),
        ("route", "3", "3"),
        ("route", "38747", "3"),
        ("route", "38747 nautical miles", "3"),
        ("route", "thirty eight thousand seven hundred forty seven", "3"),
        ("route", "trente huit mille sept cent quarante sept", "3"),
        ("route", "coastal", "1"),
        ("route", "39384", "1"),
        ("route", "not in the logbook", "2"),
        ("route", "absente du journal", "2"),
        ("crew", "1", "1"),
        ("crew", "6", "1"),
        ("crew", "six", "1"),
        ("crew", "marine conservation", "1"),
        ("crew", "conservation marine", "1"),
        ("crew", "solo", "2"),
        ("crew", "solitaire", "2"),
        ("crew", "sans conservation", "2"),
        ("crew", "3", "3"),
        ("crew", "unknown", "3"),
        ("crew", "   ", None),
        ("missing", "1", None),
    ],
)
def test_keypad_and_voice_choices(question_id: str, utterance: str, expected: str | None) -> None:
    assert parse_quiz_choice(question_id, utterance) == expected


def test_wrong_keypad_and_keywords_keep_the_official_facts() -> None:
    engine = ExpeditionQuizEngine()
    caller = _caller("wrong")
    engine.start(caller, lang="en")
    first = engine.answer(caller, "press 1")
    assert first.correct is False
    assert first.score == 0
    assert first.choice == "1"
    assert "from 15 May 2027, once the boat is financed" in first.speech
    assert "virtual simulation" in first.speech
    _assert_turn_grounded(first)
    route = engine.answer(caller, "coastal")
    assert route.correct is False
    assert route.score == 0
    assert "38747 nautical miles" in route.speech
    assert "39384" not in route.speech
    _assert_turn_grounded(route)
    summary = engine.answer(caller, "3")
    assert summary.correct is False
    assert summary.finished is True
    assert summary.score == 0
    assert "Your score is 0 out of 3." in summary.speech
    assert "The crew is 6." in summary.speech
    _assert_turn_grounded(summary)


def test_simulation_distance_is_not_spoken_as_the_route() -> None:
    engine = ExpeditionQuizEngine()
    caller = _caller("sim-distance")
    engine.start(caller, lang="en")
    engine.answer(caller, "2")
    turn = engine.answer(caller, "39384")
    assert turn.correct is False
    assert "39384" not in turn.speech
    assert "38747" in turn.speech
    _assert_turn_grounded(turn)
    plan = load_expedition()
    banned = {str(plan.simulated_approach_nm)}
    banned.update(str(item.approach_nm) for item in plan.stops if item.approach_nm)
    banned.update(str(item.distance_nm) for item in plan.projects)
    for number in banned:
        assert re.search(rf"\b{re.escape(number)}\b", turn.speech) is None


def test_2026_answer_is_the_virtual_simulation() -> None:
    engine = ExpeditionQuizEngine()
    caller = _caller("year-2026")
    engine.start(caller, lang="fr")
    turn = engine.answer(caller, "2026")
    assert turn.correct is False
    assert turn.choice == "3"
    assert "à partir du 15 mai 2027, lorsque le bateau sera financé" in turn.speech
    assert "simulation virtuelle" in turn.speech
    assert "mai 2026" not in turn.speech
    _assert_turn_grounded(turn)


def test_quit_and_resume_keep_the_same_question() -> None:
    engine = ExpeditionQuizEngine()
    caller = _caller("pause")
    engine.start(caller, lang="en")
    engine.answer(caller, "15 May 2027")
    paused = engine.quit(caller)
    assert paused.paused is True
    assert paused.score == 1
    assert paused.phase == "paused"
    assert "paused" in paused.speech.lower()
    _assert_turn_grounded(paused)
    held = engine.answer(caller, "3")
    assert held.paused is True
    assert held.score == 1
    assert engine.snapshot(caller) == {
        "caller_hash": caller,
        "language": "en",
        "status": "paused",
        "question_index": 1,
        "question_id": "route",
        "score": 1,
        "answered": 1,
        "total": 3,
    }
    voice_pause = engine.answer(caller, "pause")
    assert voice_pause.paused is True
    resumed = engine.answer(caller, "resume")
    assert resumed.paused is False
    assert resumed.question_id == "route"
    assert resumed.score == 1
    assert "38747" in resumed.speech
    _assert_turn_grounded(resumed)
    nxt = engine.answer(caller, "third")
    assert nxt.correct is True
    assert nxt.score == 2
    assert nxt.question_id == "crew"


def test_language_switch_keeps_score_and_question() -> None:
    engine = ExpeditionQuizEngine()
    caller = _caller("lang")
    started = engine.switch_language(caller, "fr-FR")
    assert started.phase == "idle"
    assert started.language == "fr"
    welcome = engine.start(caller)
    assert welcome.language == "fr"
    assert "mai 2027" in welcome.speech
    english = engine.answer(caller, "speak english")
    assert english.language == "en"
    assert english.score == 0
    assert english.question_index == 0
    assert "15 May 2027" in english.speech
    _assert_turn_grounded(english)
    engine.answer(caller, "second")
    french = engine.switch_language(caller, "fr")
    assert french.language == "fr"
    assert french.score == 1
    assert french.question_id == "route"
    assert "milles nautiques" in french.speech
    _assert_turn_grounded(french)
    engine.answer(caller, "troisième")
    assert engine.snapshot(caller)["score"] == 2
    assert engine.snapshot(caller)["language"] == "fr"


def test_callers_do_not_share_a_session() -> None:
    engine = ExpeditionQuizEngine()
    first = _caller("class-a")
    second = _caller("class-b")
    engine.start(first, lang="en")
    engine.start(second, lang="fr")
    engine.answer(first, "2")
    assert engine.snapshot(first)["score"] == 1
    assert engine.snapshot(first)["question_id"] == "route"
    assert engine.snapshot(second)["score"] == 0
    assert engine.snapshot(second)["question_id"] == "departure"
    assert engine.snapshot(second)["language"] == "fr"


def test_restart_and_unparsed_answers() -> None:
    engine = ExpeditionQuizEngine()
    caller = _caller("restart")
    idle = engine.answer(caller, "hello")
    assert idle.phase == "idle"
    assert "start" in idle.speech.lower()
    engine.start(caller, lang="en")
    engine.answer(caller, "2")
    muddy = engine.answer(caller, "first and second")
    assert muddy.correct is None
    assert muddy.score == 1
    assert muddy.question_id == "route"
    assert "did not catch" in muddy.speech.lower()
    _assert_turn_grounded(muddy)
    again = engine.answer(caller, "start")
    assert again.score == 0
    assert again.question_index == 0
    assert again.finished is False
    missing = engine.quit(_caller("nobody"))
    assert missing.phase == "idle"
    assert engine.snapshot(_caller("nobody")) is None


def test_raw_phone_numbers_are_rejected_and_never_echoed() -> None:
    engine = ExpeditionQuizEngine()
    digest = _caller("hash-contract")
    assert require_caller_hash(digest) == digest
    with pytest.raises(ValueError) as rejected:
        engine.start(_PHONE)
    assert _PHONE not in str(rejected.value)
    assert "15555550123" not in str(rejected.value)
    with pytest.raises(ValueError):
        require_caller_hash(_PHONE)
    with pytest.raises(ValueError) as upper:
        engine.start("A" * 64)
    assert "A" * 64 not in str(upper.value)
    with pytest.raises(ValueError):
        engine.answer(12, "1")
    caller = _caller("echo")
    engine.start(caller, lang="en")
    uttered = f"please call {_PHONE} about the purple elephant"
    turn = engine.answer(caller, uttered)
    assert _PHONE not in turn.speech
    assert "15555550123" not in turn.speech
    assert "purple" not in turn.speech
    assert "elephant" not in turn.speech
    assert _PHONE not in repr(turn)
    blob = json.dumps(engine.snapshot(caller))
    assert _PHONE not in blob
    assert "purple" not in blob
    assert "utterance" not in blob
    _assert_turn_grounded(turn)


def test_guard_drops_unverified_numbers() -> None:
    kept, dropped = guard_quiz_speech(
        "The official route is 38747 nautical miles. I counted forty-two birds.",
        QUESTIONS[1].facts,
        lang="en",
    )
    assert dropped >= 1
    assert "38747" in kept
    assert "forty-two" not in kept
    assert "42" not in kept
    whales, whale_dropped = guard_quiz_speech(
        "The crew is 6. We saw 42 whales.",
        QUESTIONS[2].facts,
        lang="en",
    )
    assert whale_dropped >= 1
    assert "42" not in whales
    assert "6" in whales
    fallback, fallback_dropped = guard_quiz_speech("We saw 42 whales.", {}, lang="fr")
    assert fallback_dropped >= 1
    assert fallback == "Je reste sur les chiffres du journal."
    assert "42" not in fallback


def test_engine_speaks_only_what_the_guard_keeps(monkeypatch: pytest.MonkeyPatch) -> None:
    from voice_ai.naviguide_ext import guard as guard_module

    def drop_all(text: str, facts: Any, spelled: bool = False) -> tuple[str, int]:
        del text, facts, spelled
        return "", 1

    engine = ExpeditionQuizEngine()
    monkeypatch.setattr(guard_module, "filter_numbers", drop_all)
    turn = engine.start(_caller("drop"), lang="en")
    assert turn.dropped > 0
    assert "2027" not in turn.speech
    assert "38747" not in turn.speech
    assert {segment.speech for segment in turn.segments} == {
        "I will stay with the figures in the logbook."
    }


def test_every_returned_segment_is_passed_to_filter_numbers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from voice_ai.naviguide_ext import guard as guard_module

    seen: list[tuple[str, bool]] = []
    real = guard_module.filter_numbers

    def spy(text: str, facts: Any, spelled: bool = False) -> tuple[str, int]:
        seen.append((text, spelled))
        return real(text, facts, spelled=spelled)

    engine = ExpeditionQuizEngine()
    monkeypatch.setattr(guard_module, "filter_numbers", spy)
    turn = engine.start(_caller("spy"), lang="en")
    assert seen
    assert any(spelled for _text, spelled in seen)
    for segment in turn.segments:
        assert any(text == segment.speech and spelled for text, spelled in seen)
