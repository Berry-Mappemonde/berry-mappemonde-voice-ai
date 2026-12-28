"""The texts name the companies that receive a caller's words, in the order of the live chain."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from voice_ai.submission.render import build_manifest

ROOT = Path(__file__).resolve().parents[1]
COMPANIES = {"azure": "Microsoft Azure", "nebius": "Nebius"}
DRAFT = "docs/DEVPOST-SUBMISSION-DRAFT.md"
PACK = "voice_ai/submission/pack/devpost.md"
GUIDE = "docs/VA-35-DEVPOST-SUBMISSION-PACK.md"
ARCHITECTURE = "docs/ARCHITECTURE.md"


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _live_companies() -> list[str]:
    """The companies in the ``LLM_CHAIN`` value that the runbook gives for the live service."""

    text = _read("docs/DEPLOYMENT.md")
    chain = re.search(r"The live service sets `LLM_CHAIN` to `([^`]+)`", text)
    assert chain is not None
    return [COMPANIES[entry.split(":", 1)[0]] for entry in chain.group(1).split(",")]


@pytest.mark.parametrize("name", ["README.md", ARCHITECTURE, DRAFT, PACK, GUIDE])
def test_each_text_names_the_live_companies_in_order(name: str) -> None:
    places = [_read(name).find(company) for company in _live_companies()]
    assert -1 not in places
    assert places == sorted(places)


@pytest.mark.parametrize("name", [DRAFT, PACK, GUIDE])
def test_the_public_texts_name_no_provider_that_is_not_live(name: str) -> None:
    assert re.findall(r"\b(?:Gemini|Google|NVIDIA|NIM)\b", _read(name)) == []


def test_the_manifest_lists_the_live_companies() -> None:
    assert build_manifest()["built_with"][-2:] == _live_companies()


def _sentences(text: str) -> list[str]:
    return re.split(r"[.!?]\**\s", text)


@pytest.mark.parametrize("name", [DRAFT, PACK, GUIDE, ARCHITECTURE])
def test_each_text_says_reserve_retention_and_no_promise_about_europe_at_nebius(name: str) -> None:
    text = _read(name)
    assert "Nebius is only a reserve" in text
    assert "Zero Data Retention is on" in text
    about_europe = [part for part in _sentences(text) if "Europe" in part]
    assert about_europe
    assert all("not guarantee" in part and "Nebius" in part for part in about_europe)


@pytest.mark.parametrize("name", [DRAFT, PACK, GUIDE, ARCHITECTURE])
def test_each_text_says_that_azure_alone_processes_in_the_eu_data_zone(name: str) -> None:
    about_the_zone = [part for part in _sentences(_read(name)) if "EU data zone" in part]
    assert about_the_zone
    assert all("Azure" in part and "process" in part for part in about_the_zone)
    assert not any("Nebius" in part or "store" in part for part in about_the_zone)


def test_the_draft_cites_microsoft_for_the_zone_and_keeps_storage_apart() -> None:
    sentences = _sentences(_read(DRAFT))
    (zone,) = [part for part in sentences if "EU data zone" in part]
    assert "/foundry-models/concepts/deployment-types" in zone
    (storage,) = [part for part in sentences if "Azure geography" in part]
    assert "store" in storage
    assert "/responsible-ai/openai/data-privacy" in storage


def test_the_runbook_records_the_azure_deployment_that_the_text_relies_on() -> None:
    section = _read("docs/DEPLOYMENT.md").split("### LLM failover chain", 1)[1].split("\n### ", 1)[0]
    assert all(fact in section for fact in ("France Central", "`DataZoneStandard`", "`2026-04-23`"))


def test_the_go_live_checklist_asks_for_the_live_chain_and_its_keys() -> None:
    (item,) = re.findall(r"- \[ \] .*`TWILIO_AUTH_TOKEN`.* set on the web service.*", _read("docs/DEPLOYMENT.md"))
    assert all(name in item for name in ("`LLM_CHAIN`", "`AZURE_API_KEY`", "`NEBIUS_API_KEY`"))


def test_the_draft_cites_its_source_for_what_each_provider_keeps() -> None:
    section = _read(DRAFT).split("**Which AI providers", 1)[1].split("\n## ", 1)[0]
    azure, nebius = section.split("- **Nebius is only a reserve", 1)
    assert "https://learn.microsoft.com/" in azure
    assert "https://docs.tokenfactory.nebius.com/" in nebius
