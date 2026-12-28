"""Caller identities for one load run.

Phones stay inside the process. Reports receive the salted hash only.
Markers are disjoint tokens so a transcript leak is visible.
"""

from __future__ import annotations

from dataclasses import dataclass

from voice_ai.orchestrator.routing import select_tool
from voice_ai.resilience import hash_caller_id

CALLER_SALT = "va18-load-salt"
MAX_CALLERS = 48

_WORDS: tuple[str, ...] = (
    "alpha",
    "bravo",
    "charlie",
    "delta",
    "echo",
    "foxtrot",
    "golf",
    "hotel",
    "india",
    "juliet",
    "kilo",
    "lima",
    "mike",
    "november",
    "oscar",
    "papa",
    "quebec",
    "romeo",
    "sierra",
    "tango",
    "uniform",
    "victor",
    "whiskey",
    "yankee",
    "zulu",
    "amber",
    "birch",
    "cedar",
    "dawn",
    "ember",
    "flint",
    "grove",
    "harbor",
    "ivory",
    "juniper",
    "kelp",
    "maple",
    "north",
    "orchard",
    "pebble",
    "quartz",
    "ridge",
    "spruce",
    "thistle",
    "umber",
    "violet",
    "willow",
    "yarrow",
)

SCENARIOS: tuple[str, ...] = (
    "concurrency",
    "barge-in",
    "reconnect",
    "latency",
    "payment",
)


@dataclass(frozen=True, slots=True)
class ToolQuery:
    """One Track 1 utterance and the phrase its spoken answer must contain."""

    tool: str
    voice_en: str
    voice_fr: str
    expect_en: str
    expect_fr: str

    def voice(self, language: str) -> str:
        return self.voice_fr if language == "fr" else self.voice_en

    def expect(self, language: str) -> str:
        return self.expect_fr if language == "fr" else self.expect_en


QUERIES: tuple[ToolQuery, ...] = (
    ToolQuery(
        "get_stop_details",
        "Tell me about Ajaccio.",
        "Parle moi d Ajaccio.",
        "Ajaccio (Corsica) is on the route.",
        "Ajaccio (Corse) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about Fort-de-France.",
        "Parle moi de Fort-de-France.",
        "Fort-de-France (Martinique) is on the route.",
        "Fort-de-France (Martinique) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about Pointe-a-Pitre.",
        "Parle moi de Pointe-a-Pitre.",
        "Pointe-à-Pitre (Guadeloupe) is on the route.",
        "Pointe-à-Pitre (Guadeloupe) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about Gustavia.",
        "Parle moi de Gustavia.",
        "Gustavia (Saint-Barthélemy) is on the route.",
        "Gustavia (Saint-Barthélemy) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about Marigot.",
        "Parle moi de Marigot.",
        "Marigot (Saint Martin) is on the route.",
        "Marigot (Saint-Martin) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about Cayenne.",
        "Parle moi de Cayenne.",
        "Cayenne (French Guiana) is on the route.",
        "Cayenne (Guyane) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about Halifax.",
        "Parle moi de Halifax.",
        "Halifax (Nova Scotia) is on the route.",
        "Halifax (Nouvelle-Écosse) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about Saint-Pierre.",
        "Parle moi de Saint-Pierre.",
        "Saint-Pierre (Saint Pierre and Miquelon) is on the route.",
        "Saint-Pierre (Saint-Pierre-et-Miquelon) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about Papeete.",
        "Parle moi de Papeete.",
        "Papeete (French Polynesia) is on the route.",
        "Papeete (Polynésie française) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about Mata Utu.",
        "Parle moi de Mata Utu.",
        "Mata-Utu (Wallis and Futuna) is on the route.",
        "Mata-Utu (Wallis-et-Futuna) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about Noumea.",
        "Parle moi de Noumea.",
        "Noumea (New Caledonia) is on the route.",
        "Nouméa (Nouvelle-Calédonie) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about Dzaoudzi.",
        "Parle moi de Dzaoudzi.",
        "Dzaoudzi (Mayotte) is on the route.",
        "Dzaoudzi (Mayotte) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about Tromelin.",
        "Parle moi de Tromelin.",
        "Tromelin (French Southern and Antarctic Lands) is on the route.",
        "Tromelin (TAAF) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about Saint-Gilles.",
        "Parle moi de Saint-Gilles.",
        "Saint-Gilles (Réunion) is on the route.",
        "Saint-Gilles (La Réunion) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about Europa.",
        "Parle moi d Europa.",
        "Europa (French Southern and Antarctic Lands) is on the route.",
        "Europa (TAAF) est sur la route.",
    ),
    ToolQuery(
        "get_stop_details",
        "Tell me about La Rochelle.",
        "Parle moi de La Rochelle.",
        "La Rochelle is on the route.",
        "La Rochelle est sur la route.",
    ),
    ToolQuery(
        "get_boat_position_and_weather",
        "Where is the boat?",
        "Ou est le bateau ?",
        "The boat is near Fort-de-France.",
        "Le bateau est près de Fort-de-France.",
    ),
    ToolQuery(
        "get_expedition_facts",
        "How long is the route?",
        "Combien de milles nautiques ?",
        "The official route is",
        "La route officielle fait",
    ),
    ToolQuery(
        "get_film_chapter_info",
        "Describe the film chapter.",
        "Decris le chapitre du film.",
        "Saint-Maur to Open water",
        "Saint-Maur à Open water",
    ),
    ToolQuery(
        "get_next_stops",
        "What is the next stop?",
        "Quelle est la prochaine escale ?",
        "The next stop is",
        "La prochaine escale est",
    ),
)


def marker_for(index: int) -> str:
    """A single token that is not a substring of any other marker."""

    if index < 0 or index >= len(_WORDS):
        raise ValueError("caller index is outside the marker list")
    return "marker" + _WORDS[index]


def require_caller_count(callers: int) -> int:
    """Return ``callers`` when it fits the marker list."""

    if isinstance(callers, bool) or not isinstance(callers, int):
        raise TypeError("callers must be an integer")
    if callers < 1 or callers > MAX_CALLERS:
        raise ValueError(f"callers must be from 1 to {MAX_CALLERS}")
    return callers


@dataclass(frozen=True, slots=True)
class CallerPlan:
    """One simulated caller. ``phone`` is not written into the report."""

    index: int
    language: str
    call_sid: str
    phone: str
    caller_hash: str
    marker: str
    sentences: int
    query: ToolQuery

    @property
    def bcp47(self) -> str:
        return "fr-FR" if self.language == "fr" else "en-US"

    @property
    def tool_voice(self) -> str:
        return self.query.voice(self.language)

    @property
    def tool_expect(self) -> str:
        return self.query.expect(self.language)

    @property
    def model_voice(self) -> str:
        if self.language == "fr":
            return f"Note {self.marker} dans le journal."
        return f"Please note {self.marker} in the logbook."

    @property
    def model_expect(self) -> str:
        return f"Noted {self.marker}."

    def prompt(self, voice: str) -> dict[str, object]:
        return {
            "type": "prompt",
            "voicePrompt": voice,
            "lang": self.bcp47,
            "last": True,
        }

    def setup(self, *, reconnect: bool = False) -> dict[str, object]:
        payload: dict[str, object] = {
            "type": "setup",
            "callSid": self.call_sid,
            "from": self.phone,
        }
        if reconnect:
            payload["connectionType"] = "reconnect"
        return payload


def build_plans(callers: int) -> tuple[CallerPlan, ...]:
    """Alternate English and French callers with distinct hashes and queries."""

    count = require_caller_count(callers)
    _check_markers()
    _check_queries()
    plans: list[CallerPlan] = []
    for index in range(count):
        language = "fr" if index % 2 else "en"
        phone = f"+155510{index:05d}"
        plans.append(
            CallerPlan(
                index=index,
                language=language,
                call_sid=f"CAva18{index:04d}",
                phone=phone,
                caller_hash=hash_caller_id(phone, salt=CALLER_SALT),
                marker=marker_for(index),
                sentences=index + 1,
                query=QUERIES[index % len(QUERIES)],
            )
        )
    return tuple(plans)


def _check_markers() -> None:
    tokens = [marker_for(index) for index in range(len(_WORDS))]
    for left in tokens:
        for right in tokens:
            if left != right and left in right:
                raise RuntimeError("caller markers are not disjoint")


def _check_queries() -> None:
    for query in QUERIES:
        if select_tool(query.voice_en) != query.tool:
            raise RuntimeError("English tool phrase does not route")
        if select_tool(query.voice_fr) != query.tool:
            raise RuntimeError("French tool phrase does not route")
