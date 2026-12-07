"""Unavailable TwiML is bilingual, well-formed, and limited to Say and Hangup."""

from __future__ import annotations

from decimal import Decimal
from xml.etree import ElementTree

import pytest

from voice_ai.cost_guard.errors import TwiMLError
from voice_ai.cost_guard.store import KillSwitchState
from voice_ai.cost_guard.twiml import (
    UNAVAILABLE_EN,
    UNAVAILABLE_FR,
    assert_unavailable_twiml,
    render_active_twiml,
    unavailable_twiml,
)


def _document() -> str:
    return unavailable_twiml()


def test_document_is_well_formed_and_bilingual() -> None:
    xml = _document()
    root = ElementTree.fromstring(xml)
    assert root.tag == "Response"
    children = list(root)
    assert [child.tag for child in children] == ["Say", "Say", "Hangup"]
    assert children[0].attrib == {"language": "en-US"}
    assert children[1].attrib == {"language": "fr-FR"}
    assert children[0].text == UNAVAILABLE_EN
    assert children[1].text == UNAVAILABLE_FR
    assert children[2].attrib == {}
    assert list(children[2]) == []
    assert xml.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    assert "Captain speaking." in xml
    assert "Ici le capitaine." in xml


def test_document_has_no_forbidden_verbs() -> None:
    xml = _document()
    for tag in ("Pay", "Gather", "Dial"):
        assert ("<" + tag).lower() not in xml.lower()
        assert ("</" + tag).lower() not in xml.lower()
    root = ElementTree.fromstring(xml)
    found = {element.tag for element in root.iter()}
    assert found == {"Response", "Say", "Hangup"}


def test_inactive_state_does_not_render() -> None:
    state = KillSwitchState(
        active=False,
        cap_usd=Decimal("5.00"),
        last_triggered_at=None,
        trigger_count=0,
    )
    with pytest.raises(TwiMLError):
        render_active_twiml(state)


def test_checker_rejects_a_forbidden_verb() -> None:
    xml = "<Response><Say>" + "hello" + "</Say><" + "Dial" + "/></Response>"
    with pytest.raises(TwiMLError):
        assert_unavailable_twiml(xml)


def test_checker_rejects_broken_xml() -> None:
    with pytest.raises(TwiMLError):
        assert_unavailable_twiml("<Response>")
