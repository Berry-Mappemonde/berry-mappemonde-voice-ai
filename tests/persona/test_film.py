"""Chapter-by-chapter narration from frozen film JSON. No language model."""

import json
import re
from pathlib import Path

import pytest

from voice_ai.naviguide.spoken_guard import split_short_sentences
from voice_ai.persona import ChapterStarted, FilmNarration
from voice_ai.persona import film as film_module
from voice_ai.persona.framing import frame_spoken_film

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "naviguide"
SYNTHETIC_EN = Path(__file__).resolve().parent / "fixtures" / "film_chapters.en.json"
RAW_FILM = FIXTURES / "film_150_raw_2026-10-29.json"
INTEGRAL_FILM = FIXTURES / "film_integral_written_2026-10-29.json"

_BOUNDARY = re.compile(r"[.!?…](?=\s+\S)")


class _Collector:
    def __init__(self) -> None:
        self.events: list[ChapterStarted] = []

    def on_chapter_started(self, event: ChapterStarted) -> None:
        self.events.append(event)


def _expected_spoken(text: str, language: str) -> str:
    """Split the way ``FilmNarration`` does, then apply the simulation frame."""

    spoken = split_short_sentences(text).strip()
    if not spoken:
        return ""
    parts = [part.strip() for part in re.split(r"(?<=[.!?…])\s+", spoken) if part.strip()]
    return " ".join(frame_spoken_film(part, language) for part in parts)


def _expected_sentence_count(text: str) -> int:
    """Count sentences the same way a whitespace-after-punctuation split would."""
    spoken = split_short_sentences(text).strip()
    if not spoken:
        return 0
    return len(_BOUNDARY.findall(spoken)) + 1


def _play(path: Path, language: str | None = None) -> tuple[FilmNarration, _Collector, list]:
    collector = _Collector()
    film = FilmNarration.load(path, language=language, on_chapter_started=collector)
    lines = list(film)
    return film, collector, lines


def test_synthetic_english_snapshot_pauses_and_resumes_exactly():
    collector = _Collector()
    film = FilmNarration.load(SYNTHETIC_EN, on_chapter_started=collector)
    assert film.language == "en"
    assert film.chapter_ids == ("leg-0", "leg-1", "leg-2")
    assert collector.events == []

    opening = film.next_sentence()
    assert opening is not None
    assert opening.chapter_id == "leg-0"
    assert opening.sentence_index == 0
    assert opening.text == "The expedition left Saint-Maur."
    assert len(collector.events) == 1
    started = collector.events[0]
    assert started.type == "chapter_started"
    assert started.chapter_id == "leg-0"
    assert started.index == 0
    assert started.language == "en"
    assert started.metadata["fromName"] == "Saint-Maur"
    assert started.metadata["toName"] == "Ajaccio (Corsica)"
    assert started.metadata["tA"] == "2026-05-15T08:00:00Z"
    assert started.metadata["sentence_index"] == 0
    assert started.metadata["source"] == "https://naviguide.fr/voyage/official/film"
    assert started.metadata["fetched_at"] == "2026-10-29T03:00:00Z"
    assert started.metadata["query"] == {"lang": "en", "seconds": 30, "style": "spoken"}
    assert "text" not in started.metadata
    json.loads(json.dumps(started.to_dict()))

    cursor = film.pause()
    assert cursor == ("leg-0", 1)
    assert len(collector.events) == 1

    second = film.next_sentence()
    assert second is not None
    assert (second.chapter_id, second.sentence_index) == ("leg-0", 1)
    assert second.text == "The same day, the boat sailed for Ajaccio."
    assert len(collector.events) == 1

    film.resume(cursor.chapter_id, cursor.sentence_index)
    assert film.pause() == ("leg-0", 1)
    assert len(collector.events) == 1
    replay = film.next_sentence()
    assert replay is second
    assert replay.text is second.text

    boundary = film.pause()
    assert boundary == ("leg-1", 0)
    entered = film.next_sentence()
    assert entered is not None
    assert entered.text == "On June 4 the boat left Ajaccio."
    assert collector.events[-1].chapter_id == "leg-1"
    assert collector.events[-1].index == 1
    assert collector.events[-1].metadata["sentence_index"] == 0
    assert collector.events[-1].metadata["fromName"] == "Ajaccio (Corsica)"

    before = len(collector.events)
    film.resume("leg-1", 0)
    assert len(collector.events) == before
    same_chapter = film.next_sentence()
    assert same_chapter is entered
    assert len(collector.events) == before

    film.resume("leg-2", 1)
    assert len(collector.events) == before
    jumped = film.next_sentence()
    assert jumped is not None
    assert jumped.text == "The leg ended at Pointe-a-Pitre."
    assert jumped.sentence_index == 1
    assert collector.events[-1].chapter_id == "leg-2"
    assert collector.events[-1].index == 2
    assert collector.events[-1].language == "en"
    assert collector.events[-1].metadata["sentence_index"] == 1
    assert len(collector.events) == before + 1

    assert film.next_sentence() is None
    assert film.pause() is None
    assert film.cursor is None


def test_resume_does_not_split_sentences_again(monkeypatch: pytest.MonkeyPatch):
    film = FilmNarration.load(SYNTHETIC_EN)
    film.next_sentence()
    cursor = film.pause()
    assert cursor is not None

    def fail(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("split_short_sentences was called during playback")

    monkeypatch.setattr(film_module, "split_short_sentences", fail)
    film.resume(cursor.chapter_id, cursor.sentence_index)
    line = film.next_sentence()
    assert line is not None
    assert line.text == "The same day, the boat sailed for Ajaccio."
    film.resume("leg-2", 0)
    later = film.next_sentence()
    assert later is not None
    assert later.text == "The boat then sailed north."


def test_mutating_an_event_does_not_change_stored_sentences():
    collector = _Collector()
    film = FilmNarration.load(SYNTHETIC_EN, on_chapter_started=collector)
    first = film.next_sentence()
    assert first is not None
    collector.events[0].metadata["fromName"] = "MUTATED"
    second = film.next_sentence()
    assert second is not None
    assert second.metadata["fromName"] == "Saint-Maur"
    assert first.metadata["fromName"] == "Saint-Maur"


def test_callable_listener_receives_chapter_started():
    seen: list[ChapterStarted] = []
    film = FilmNarration.load(SYNTHETIC_EN, on_chapter_started=seen.append)
    line = film.next_sentence()
    assert line is not None
    assert len(seen) == 1
    assert seen[0].type == "chapter_started"
    assert seen[0].to_dict()["type"] == "chapter_started"


def test_raw_fixture_iterates_every_chapter_and_resumes():
    document = json.loads(RAW_FILM.read_text(encoding="utf-8"))
    collector = _Collector()
    film = FilmNarration.load(RAW_FILM, language="fr", on_chapter_started=collector)
    assert film.language == "fr"
    assert film.chapter_ids == tuple(chapter["id"] for chapter in document["chapters"])
    assert film.chapter_ids == tuple(f"leg-{index}" for index in range(18))

    lines = list(film)
    assert film.pause() is None
    spoken_by_id: dict[str, list[str]] = {}
    for line in lines:
        spoken_by_id.setdefault(line.chapter_id, []).append(line.text)

    for chapter in document["chapters"]:
        spoken = spoken_by_id[chapter["id"]]
        assert spoken
        assert " ".join(spoken) == _expected_spoken(chapter["text"], "fr")
        assert len(spoken) == _expected_sentence_count(chapter["text"])

    leg0 = document["chapters"][0]["text"]
    opening = leg0[: leg0.index(". ") + 1]
    assert spoken_by_id["leg-0"][0] == frame_spoken_film(opening, "fr")
    assert len(spoken_by_id["leg-0"]) == 3

    assert [event.chapter_id for event in collector.events] == list(film.chapter_ids)
    assert [event.index for event in collector.events] == list(range(18))
    assert {event.language for event in collector.events} == {"fr"}
    assert {event.type for event in collector.events} == {"chapter_started"}
    first_meta = collector.events[0].metadata
    assert first_meta["tA"] == document["chapters"][0]["tA"]
    assert first_meta["tB"] == document["chapters"][0]["tB"]
    assert first_meta["fromName"] == "Saint-Maur"
    assert first_meta["toName"] == document["chapters"][0]["toName"]
    assert first_meta["anchors"] == document["chapters"][0]["anchors"]
    assert first_meta["targetSeconds"] == document["targetSeconds"]
    assert first_meta["sentence_index"] == 0
    json.loads(json.dumps(collector.events[0].to_dict()))

    replay = FilmNarration.load(RAW_FILM, language="fr")
    first = replay.next_sentence()
    cursor = replay.pause()
    assert cursor == ("leg-0", 1)
    second = replay.next_sentence()
    assert second is not None
    events_before_resume = _Collector()
    replay_with_events = FilmNarration.load(RAW_FILM, language="fr", on_chapter_started=events_before_resume)
    replay_with_events.next_sentence()
    saved = replay_with_events.pause()
    assert saved is not None
    taken = replay_with_events.next_sentence()
    assert taken is not None
    count = len(events_before_resume.events)
    replay_with_events.resume(saved.chapter_id, saved.sentence_index)
    again = replay_with_events.next_sentence()
    assert again is taken
    assert again.text is taken.text
    assert len(events_before_resume.events) == count
    assert first is not None
    assert second.text.startswith("Le jour même")


def test_integral_fixture_reads_each_language_without_mixing():
    document = json.loads(INTEGRAL_FILM.read_text(encoding="utf-8"))
    for language in ("en", "fr"):
        _film, collector, lines = _play(INTEGRAL_FILM, language)
        chapters = document[language]["chapters"]
        assert _film.chapter_ids == tuple(chapter["id"] for chapter in chapters)
        assert [event.index for event in collector.events] == list(range(18))
        assert {event.language for event in collector.events} == {language}
        assert collector.events[0].metadata["_source"] == document["_source"]
        by_id: dict[str, list[str]] = {}
        for line in lines:
            by_id.setdefault(line.chapter_id, []).append(line.text)
        for chapter in chapters:
            spoken = by_id[chapter["id"]]
            assert " ".join(spoken) == _expected_spoken(chapter["text"], language)
            assert len(spoken) == _expected_sentence_count(chapter["text"])
        opening = by_id["leg-0"][0]
        if language == "en":
            assert opening.startswith("The Berry-Mappemonde expedition left")
        else:
            assert "expédition Berry-Mappemonde" in opening
            assert not opening.startswith("The Berry-Mappemonde")


def test_snapshot_wrapper_and_bilingual_body(tmp_path: Path):
    french = {
        "source": "https://naviguide.fr/voyage/official/film",
        "query": {"lang": "fr", "seconds": 150},
        "fetchedAt": "2026-10-29T03:00:00Z",
        "body": {
            "chapters": [
                {
                    "id": "leg-0",
                    "tA": "2026-05-15T08:00:00Z",
                    "fromName": "Saint-Maur",
                    "toName": "Ajaccio",
                    "text": "Bonjour du bord. Le bateau est en mer.",
                }
            ]
        },
    }
    french_path = tmp_path / "film_chapters.fr.json"
    french_path.write_text(json.dumps(french), encoding="utf-8")
    collector = _Collector()
    film = FilmNarration.load(french_path, on_chapter_started=collector)
    assert film.language == "fr"
    lines = list(film)
    assert [line.text for line in lines] == ["Bonjour du bord.", "Le bateau est en mer."]
    assert collector.events[0].metadata["fetched_at"] == "2026-10-29T03:00:00Z"
    assert collector.events[0].language == "fr"

    bilingual = {
        "source": "https://naviguide.fr/voyage/official/film",
        "fetched_at": "2026-10-29T03:00:00Z",
        "body": {
            "fr": {"chapters": [{"id": "leg-0", "text": "Texte français. Deuxième phrase."}]},
            "en": {"chapters": [{"id": "leg-0", "text": "English text. Second sentence."}]},
        },
    }
    path = tmp_path / "film_chapters.en.json"
    path.write_text(json.dumps(bilingual), encoding="utf-8")
    english = FilmNarration.load(path)
    french_from_same = FilmNarration.load(path, language="fr")
    assert [line.text for line in english] == ["English text.", "Second sentence."]
    assert [line.text for line in french_from_same] == [
        "Texte français.",
        "Deuxième phrase.",
    ]

    bare = FilmNarration.from_payload(
        [{"id": "leg-9", "text": "One stored sentence."}],
        language="en",
    )
    only = bare.next_sentence()
    assert only is not None
    assert (only.chapter_id, only.sentence_index) == ("leg-9", 0)
    assert only.text == "One stored sentence."


def test_resume_rejects_unknown_positions():
    film = FilmNarration.load(SYNTHETIC_EN)
    with pytest.raises(ValueError, match="unknown chapter"):
        film.resume("leg-99", 0)
    with pytest.raises(ValueError, match="no sentence"):
        film.resume("leg-0", 9)
    with pytest.raises(ValueError, match="sentence_index"):
        film.resume("leg-0", -1)
    with pytest.raises(TypeError):
        film.resume("leg-0", True)  # type: ignore[arg-type]


def test_narration_has_no_language_model_hook():
    source = Path(film_module.__file__).read_text(encoding="utf-8")
    assert "complete(" not in source
    assert "LanguageModel" not in source
    assert "split_short_sentences" in source
