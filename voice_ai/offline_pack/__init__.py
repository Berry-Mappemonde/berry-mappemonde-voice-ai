"""Offline expedition knowledge for the Captain.

The pack is a curated local dataset plus a deterministic retriever.
Importing it does not open a socket. Spoken figures stay inside
``voice_ai.naviguide.spoken_guard.filter_numbers``.
"""

from voice_ai.offline_pack.dataset import (
    KnowledgePack,
    KnowledgePassage,
    load_knowledge,
)
from voice_ai.offline_pack.facts import (
    OFFICIAL_CREW_COUNT,
    OFFICIAL_DEPARTURE_DATE,
    OFFICIAL_ROUTE_NM,
    SIMULATED_APPROACH_NM,
    SIMULATION_YEAR,
    official_facts,
    speech_base_facts,
)
from voice_ai.offline_pack.retriever import (
    LANGUAGE_BOOST,
    OfflineKnowledgeRetriever,
    RetrievalResult,
    RetrievedPassage,
    grounded_answer,
    render_answer,
)

__all__ = [
    "LANGUAGE_BOOST",
    "OFFICIAL_CREW_COUNT",
    "OFFICIAL_DEPARTURE_DATE",
    "OFFICIAL_ROUTE_NM",
    "SIMULATED_APPROACH_NM",
    "SIMULATION_YEAR",
    "KnowledgePack",
    "KnowledgePassage",
    "OfflineKnowledgeRetriever",
    "RetrievalResult",
    "RetrievedPassage",
    "grounded_answer",
    "load_knowledge",
    "official_facts",
    "render_answer",
    "speech_base_facts",
]
