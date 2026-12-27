"""Load and check the curated offline knowledge dataset.

The JSON file next to this module is the whole corpus. Loading it reads
that file and nothing else. Spoken sentences must already satisfy
``filter_numbers`` against their own ``facts``.
"""

from __future__ import annotations

import json
import math
import re
from copy import deepcopy
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from voice_ai.naviguide.spoken_guard import filter_numbers, spelled_numbers_to_digits
from voice_ai.offline_pack.facts import (
    DEPARTURE,
    FILM_FRAMING_EN,
    FILM_FRAMING_FR,
    MARITIME_DEPARTURE,
    OFFICIAL_CREW_COUNT,
    OFFICIAL_DEPARTURE_DATE,
    OFFICIAL_ROUTE_NM,
    SIMULATED_APPROACH_NM,
    SIMULATION_UNTIL_DEPARTURE,
    SIMULATION_YEAR,
    SPELLED_CONTACT,
    unsafe_departure,
)

DATA_PATH = Path(__file__).resolve().parent / "knowledge.json"
SCHEMA_VERSION = 2
_SOURCE_RE = re.compile(
    r"voice_ai/tools/data/expedition\.json#"
    r"(?:departure_date|route_nm|crew_count|boat|stops|(?:stops/id|projects/stop_id)=[a-z0-9-]+)"
)
ASSOCIATION_TOPIC = "association"
# Each association sheet has a section named after its ID in this public note.
ASSOCIATION_SOURCES = "docs/enterprise-ai/association-sources.md"
ASSOCIATION_IDS = frozenset({
    "association-identity",
    "association-bureau",
    "association-membership",
    "association-school-exchange",
    "association-twinning",
    "association-living-lab",
    "association-contact",
})
TOPICS = frozenset({
    ASSOCIATION_TOPIC,
    "expedition",
    "stopover",
    "oceanography",
    "conservation",
    "safety",
    "transparency",
    "hackathon",
    "film",
})
_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
_LONG_DIGITS = re.compile(r"\d{13,}")
_SCHEME = ":" + "//"
# A web or mail address, written ("x.org") or spelled ("x dot org", "x point org").
_ADDRESS_RE = re.compile(
    r"\bwww\b|\w\.[^\W\d_]{2,}|\barobase\b|\b(?:dot|point)\s+(?:com|eu|fr|io|net|online|org)\b",
    re.IGNORECASE,
)
_MONEY_BANS = (
    "enter your card",
    "your card number",
    "please donate",
    "send a donation",
    "entrez votre carte",
    "votre numero de carte",
    "faites un don",
    "envoyez un paiement",
)
_REQUIRED_SNIPPETS: dict[str, dict[str, tuple[str, ...]]] = {
    "association-identity": {
        "en": (DEPARTURE["en"],),
        "fr": (DEPARTURE["fr"],),
    },
    "association-membership": {
        "en": ("one year from the day you join", "I can’t take payments over the phone."),
        "fr": ("une année glissante", "Je ne prends aucun paiement par téléphone."),
    },
    "association-school-exchange": {
        "en": ("Pupils in each class", "ask the other class"),
        "fr": ("Les élèves de chaque classe", "à l’autre classe"),
    },
    "association-contact": {
        "en": (SPELLED_CONTACT["en"],),
        "fr": (SPELLED_CONTACT["fr"],),
    },
    "stop-la-rochelle": {
        "en": (MARITIME_DEPARTURE["en"],),
        "fr": (MARITIME_DEPARTURE["fr"],),
    },
    "hackathon-deadline": {
        "en": ("25 January 2027", "not the departure", DEPARTURE["en"]),
        "fr": ("25 janvier 2027", "pas le départ", DEPARTURE["fr"]),
    },
    "official-route": {
        "en": (
            "38747",
            "official route",
            "39384",
            "not the official route",
            FILM_FRAMING_EN,
        ),
        "fr": (
            "38747",
            "route officielle",
            "39384",
            "n'est pas la route officielle",
            FILM_FRAMING_FR,
        ),
    },
    "official-crew": {
        "en": ("crew is 6", "crew count is 6"),
        "fr": ("compte 6 personnes", "L'effectif est de 6"),
    },
    "film-simulation": {
        "en": (
            FILM_FRAMING_EN,
            "not the real departure",
            "not to a live position",
            DEPARTURE["en"],
            SIMULATION_UNTIL_DEPARTURE["en"],
        ),
        "fr": (
            FILM_FRAMING_FR,
            "pas le vrai départ",
            "non à une position en direct",
            DEPARTURE["fr"],
            SIMULATION_UNTIL_DEPARTURE["fr"],
        ),
    },
}
_ABSENT_SNIPPETS: dict[str, tuple[str, ...]] = {
    "official-departure": ("2026", "39384", "38747"),
    "official-crew": ("2026", "39384", "38747"),
    "official-route": ("official route is 39384", "route officielle fait 39384"),
    "film-simulation": ("39384", "38747"),
}


@dataclass(frozen=True, slots=True)
class KnowledgePassage:
    """One bilingual card in the offline pack."""

    id: str
    topic: str
    title_en: str
    title_fr: str
    text_en: str
    text_fr: str
    keywords_en: tuple[str, ...]
    keywords_fr: tuple[str, ...]
    facts: dict[str, Any]
    # Catalog metadata stays outside the ranking fields and speech facts.
    source: str = ""
    status: str = "draft"
    date: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "keywords_en", tuple(self.keywords_en))
        object.__setattr__(self, "keywords_fr", tuple(self.keywords_fr))
        object.__setattr__(self, "facts", deepcopy(dict(self.facts)))


@dataclass(frozen=True, slots=True)
class KnowledgePack:
    """The curated corpus after it has passed the local checks."""

    schema_version: int
    provenance: str
    copied_from: str
    passages: tuple[KnowledgePassage, ...]

    def passage(self, passage_id: str) -> KnowledgePassage:
        for item in self.passages:
            if item.id == passage_id:
                return item
        raise KeyError(passage_id)


@lru_cache(maxsize=1)
def load_knowledge(path: str | None = None) -> KnowledgePack:
    """Read the dataset, check P0-3, and return the pack.

    ``path`` overrides the bundled file. The default path is absolute, so
    the load does not depend on the process working directory.
    """

    data_path = Path(path) if path is not None else DATA_PATH
    raw_text = data_path.read_text(encoding="utf-8")
    _reject_remote_markers(raw_text)
    payload = json.loads(raw_text)
    if not isinstance(payload, dict):
        raise TypeError("knowledge dataset must be an object")
    schema_version = payload.get("schema_version")
    # Explicit file overrides can still read pre-metadata exports.
    legacy = path is not None and type(schema_version) is int and schema_version == 1
    if not legacy and (type(schema_version) is not int or schema_version != SCHEMA_VERSION):
        raise ValueError(f"unsupported schema_version: {schema_version!r}")
    provenance = _plain(payload.get("provenance"), "provenance")
    copied_from = _plain(payload.get("copied_from"), "copied_from")
    if copied_from != "voice_ai/tools/data/expedition.json":
        raise ValueError("copied_from is not the vendored expedition plan")
    _check_invariants(payload.get("invariants"))
    passages = _passages(payload.get("passages"), legacy=legacy)
    _check_collection(passages, legacy=legacy)
    return KnowledgePack(
        schema_version=schema_version,
        provenance=provenance,
        copied_from=copied_from,
        passages=passages,
    )


def _has_scheme(text: str) -> bool:
    return _SCHEME in text


def _reject_remote_markers(raw_text: str) -> None:
    if _has_scheme(raw_text):
        raise ValueError("knowledge dataset must not contain a URL")
    if "@" in raw_text:
        raise ValueError("knowledge dataset must not contain an address")


def _check_invariants(value: Any) -> None:
    if not isinstance(value, dict):
        raise TypeError("invariants must be an object")
    expected = {
        "departure_date": OFFICIAL_DEPARTURE_DATE,
        "route_nm": OFFICIAL_ROUTE_NM,
        "crew_count": OFFICIAL_CREW_COUNT,
        "simulated_approach_nm": SIMULATED_APPROACH_NM,
        "simulation_year": SIMULATION_YEAR,
        "approach_sum_is_not_route": True,
    }
    if value != expected:
        raise ValueError("dataset invariants do not match P0-3")
    if value["simulated_approach_nm"] == value["route_nm"]:
        raise ValueError("simulated approach sum must stay distinct from the route")


def _passages(value: Any, *, legacy: bool) -> tuple[KnowledgePassage, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError("passages must be a non-empty list")
    parsed: list[KnowledgePassage] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise TypeError(f"passage {index} must be an object")
        passage = _passage(item, index, legacy=legacy)
        if passage.id in seen:
            raise ValueError(f"duplicate passage id: {passage.id}")
        seen.add(passage.id)
        _check_passage(passage)
        parsed.append(passage)
    return tuple(parsed)


def _passage(item: dict[str, Any], index: int, *, legacy: bool) -> KnowledgePassage:
    passage_id = item.get("id")
    if not isinstance(passage_id, str) or _ID_RE.fullmatch(passage_id) is None:
        raise ValueError(f"passage {index} has an invalid id")
    topic = item.get("topic")
    if topic not in TOPICS:
        raise ValueError(f"{passage_id} has an unknown topic")
    facts = item.get("facts")
    if not isinstance(facts, dict):
        raise TypeError(f"{passage_id} facts must be an object")
    _json_value(facts, passage_id)
    source, status, revision = "", "draft", ""
    if not legacy:
        source, status, revision = item.get("source"), item.get("status"), item.get("date")
        if not isinstance(source, str) or (source and not _is_source(source, passage_id, topic)):
            raise ValueError(f"{passage_id} has an invalid source")
        if status not in ("draft", "superseded", "validated") or (
            status == "validated" and not source
        ):
            raise ValueError(f"{passage_id} has an invalid status or lacks evidence")
        if not isinstance(revision, str) or date.fromisoformat(revision).isoformat() != revision:
            raise ValueError(f"{passage_id} has an invalid date")
    return KnowledgePassage(
        id=passage_id,
        topic=topic,
        source=source,
        status=status,
        date=revision,
        title_en=_plain(item.get("title_en"), f"{passage_id} title_en"),
        title_fr=_plain(item.get("title_fr"), f"{passage_id} title_fr"),
        text_en=_prose(item.get("text_en"), f"{passage_id} text_en"),
        text_fr=_prose(item.get("text_fr"), f"{passage_id} text_fr"),
        keywords_en=_keywords(item.get("keywords_en"), f"{passage_id} keywords_en"),
        keywords_fr=_keywords(item.get("keywords_fr"), f"{passage_id} keywords_fr"),
        facts=facts,
    )


def _is_source(source: str, passage_id: str, topic: str) -> bool:
    if topic == ASSOCIATION_TOPIC:
        return source == f"{ASSOCIATION_SOURCES}#{passage_id}"
    return _SOURCE_RE.fullmatch(source) is not None


def _check_passage(passage: KnowledgePassage) -> None:
    if passage.text_en.casefold() == passage.text_fr.casefold():
        raise ValueError(f"{passage.id} repeats the same text in both languages")
    for language, text in (("en", passage.text_en), ("fr", passage.text_fr)):
        _check_money(passage.id, text)
        if _LONG_DIGITS.search(text):
            raise ValueError(f"{passage.id} {language} has a long digit run")
        for spelled in (False, True):
            kept, dropped = filter_numbers(text, passage.facts, spelled=spelled)
            if dropped or kept != text:
                raise ValueError(
                    f"{passage.id} {language} is not grounded "
                    f"(spelled={spelled}, dropped={dropped})"
                )
        for sentence in _sentences(text):
            _check_sentence(passage.id, language, sentence)
    _check_addresses(passage)
    if passage.topic == ASSOCIATION_TOPIC:
        _check_figures(passage)
    if passage.id == "official-departure" and (
        passage.title_en != "Planned departure"
        or passage.title_fr != "Départ envisagé"
        or passage.text_en != DEPARTURE["en"]
        or passage.text_fr != DEPARTURE["fr"]
    ):
        raise ValueError("official-departure needs the complete conditional wording only")
    for language, snippets in _REQUIRED_SNIPPETS.get(passage.id, {}).items():
        text = passage.text_en if language == "en" else passage.text_fr
        for snippet in snippets:
            if snippet not in text:
                raise ValueError(f"{passage.id} {language} is missing {snippet!r}")
    blob = f"{passage.text_en}\n{passage.text_fr}"
    for snippet in _ABSENT_SNIPPETS.get(passage.id, ()):
        if snippet in blob:
            raise ValueError(f"{passage.id} contains forbidden snippet {snippet!r}")


def _check_addresses(passage: KnowledgePassage) -> None:
    """Refuse a web or mail address in spoken text. The spelled contact is the exception."""

    for language, title, text in (
        ("en", passage.title_en, passage.text_en),
        ("fr", passage.title_fr, passage.text_fr),
    ):
        if passage.id == "association-contact":
            text = text.replace(SPELLED_CONTACT[language], "", 1)
        if _ADDRESS_RE.search(title) or _ADDRESS_RE.search(text):
            raise ValueError(f"{passage.id} {language} reads out an address")


def _check_figures(passage: KnowledgePassage) -> None:
    """Both texts speak every figure in the facts. A key ending in ``_en`` or ``_fr`` limits it."""

    for text, language, other in ((passage.text_en, "en", "_fr"), (passage.text_fr, "fr", "_en")):
        figures = {
            str(value)
            for key, value in passage.facts.items()
            if type(value) is int and not key.endswith(other)
        }
        if set(re.findall(r"\d+", spelled_numbers_to_digits(text))) != figures:
            raise ValueError(f"{passage.id} {language} does not speak the figures in its facts")


def _check_sentence(passage_id: str, language: str, sentence: str) -> None:
    if unsafe_departure(sentence):
        raise ValueError(f"{passage_id} {language} has an unconfirmed departure claim")
    folded = sentence.casefold()
    if "2026" in sentence and "virtual simulation" not in folded and (
        "simulation virtuelle" not in folded
    ):
        raise ValueError(f"{passage_id} {language} states 2026 without the simulation frame")
    if "39384" in sentence and "not the official route" not in folded and (
        "n'est pas la route officielle" not in folded
    ):
        raise ValueError(f"{passage_id} {language} states 39384 as if it were the route")
    if "38747" in sentence and "official route" not in folded and (
        "route officielle" not in folded
    ):
        raise ValueError(f"{passage_id} {language} states 38747 without calling it the route")


def _check_money(passage_id: str, text: str) -> None:
    folded = fold_money(text)
    for snippet in _MONEY_BANS:
        if snippet in folded:
            raise ValueError(f"{passage_id} asks for money")


def fold_money(text: str) -> str:
    """Accent-fold a money scan. Apostrophes become spaces."""

    normalized = text.casefold().replace("’", "'")
    return "".join(char for char in normalized if char.isascii() or char.isalpha() or char == "'")


def _check_collection(passages: tuple[KnowledgePassage, ...], *, legacy: bool) -> None:
    topics = {item.topic for item in passages}
    # Version 1 exports predate the association sheets.
    missing = TOPICS - topics - ({ASSOCIATION_TOPIC} if legacy else set())
    if missing:
        raise ValueError(f"missing topics: {sorted(missing)}")
    sheets = {item.id for item in passages if item.topic == ASSOCIATION_TOPIC}
    if ASSOCIATION_TOPIC in topics and sheets != ASSOCIATION_IDS:
        raise ValueError("the pack needs exactly the seven association sheets")
    cards = [item for item in passages if item.topic == "stopover" and "stop_id" in item.facts]
    overviews = [item for item in passages if item.id == "stopover-overview"]
    if len(overviews) != 1:
        raise ValueError("the pack needs exactly one stopover overview")
    if len(cards) != 19:
        raise ValueError("the pack needs the 19 vendored calls")
    stop_ids = [item.facts["stop_id"] for item in cards]
    if len(set(stop_ids)) != len(stop_ids):
        raise ValueError("duplicate stop_id in stopover cards")
    approaches: list[int] = []
    for item in cards:
        transport = item.facts.get("transport")
        if transport == "sea":
            distance = item.facts.get("approach_nm")
            if isinstance(distance, bool) or not isinstance(distance, int):
                raise ValueError(f"{item.id} sea call is missing approach_nm")
            approaches.append(distance)
        elif "approach_nm" in item.facts:
            raise ValueError(f"{item.id} records a sea approach on a non-sea call")
    if sum(approaches) != SIMULATED_APPROACH_NM:
        raise ValueError("stop approaches do not sum to the simulated figure")
    if sum(approaches) == OFFICIAL_ROUTE_NM:
        raise ValueError("stop approaches must not equal the official route")
    crew = _find(passages, "official-crew")
    if crew.facts.get("crew_count") != OFFICIAL_CREW_COUNT:
        raise ValueError("crew passage facts disagree with the crew count")
    route = _find(passages, "official-route")
    if route.facts.get("route_nm") != OFFICIAL_ROUTE_NM:
        raise ValueError("route passage facts disagree with the official route")
    if route.facts.get("simulated_approach_nm") != SIMULATED_APPROACH_NM:
        raise ValueError("route passage facts disagree with the simulated sum")
    if route.facts.get("simulation_year") != SIMULATION_YEAR:
        raise ValueError("route passage facts disagree with the simulation year")
    departure = _find(passages, "official-departure")
    if departure.facts.get("departure_date") != OFFICIAL_DEPARTURE_DATE:
        raise ValueError("departure passage facts disagree with the departure date")


def _find(passages: tuple[KnowledgePassage, ...], passage_id: str) -> KnowledgePassage:
    for item in passages:
        if item.id == passage_id:
            return item
    raise ValueError(f"missing passage {passage_id}")


def _sentences(text: str) -> list[str]:
    parts = [part.strip() for part in _SENTENCE_RE.split(text.strip()) if part.strip()]
    return parts or [text.strip()]


def _plain(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise TypeError(label)
    text = " ".join(value.split())
    if not text or _has_scheme(text):
        raise ValueError(label)
    return text


def _prose(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise TypeError(label)
    text = " ".join(value.split())
    if len(text) < 12 or _has_scheme(text):
        raise ValueError(label)
    return text


def _keywords(value: Any, label: str) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) < 3:
        raise ValueError(label)
    keywords: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise TypeError(label)
        text = " ".join(item.split())
        if not text or _has_scheme(text) or "@" in text:
            raise ValueError(label)
        keywords.append(text)
    return tuple(keywords)


def _json_value(value: Any, label: str) -> None:
    if value is None or isinstance(value, (str, bool)):
        return
    if isinstance(value, int):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{label} has a non-finite number")
        return
    if isinstance(value, list):
        for item in value:
            _json_value(item, label)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"{label} facts key")
            _json_value(item, label)
        return
    raise TypeError(f"{label} facts are not JSON")
