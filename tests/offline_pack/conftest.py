"""Path bootstrap and shared fixtures for the offline pack."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from voice_ai.offline_pack import OfflineKnowledgeRetriever, load_knowledge


@pytest.fixture(scope="session")
def knowledge():
    return load_knowledge()


@pytest.fixture(scope="session")
def retriever():
    return OfflineKnowledgeRetriever()
