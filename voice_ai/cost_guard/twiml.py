"""Bilingual unavailable TwiML for an active kill switch.

The document is a Captain line in English and in French, then a hangup.
The builder refuses every verb other than Say and Hangup.
"""

from __future__ import annotations

import os
import re
from xml.etree import ElementTree

from voice_ai.cost_guard.errors import TwiMLError
from voice_ai.cost_guard.store import KillSwitchState

_XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8"?>'
FORBIDDEN_TWIML_TAGS = frozenset({"Pay", "Gather", "Dial"})
_ALLOWED_TAGS = frozenset({"Response", "Say", "Hangup"})
CREW_DIAL_NUMBER_ENV = "CREW_DIAL_NUMBER"
_E164 = re.compile(r"\+[1-9][0-9]{7,14}")

UNAVAILABLE_EN = (
    "Captain speaking. I have closed the ship's telephone for the moment. Please call again later."
)
UNAVAILABLE_FR = (
    "Ici le capitaine. J'ai fermé le téléphone du bord pour le moment. Rappelez un peu plus tard."
)


def unavailable_twiml() -> str:
    """Return the bilingual unavailable document."""
    response = ElementTree.Element("Response")
    say_en = ElementTree.SubElement(response, "Say", {"language": "en-US"})
    say_en.text = UNAVAILABLE_EN
    say_fr = ElementTree.SubElement(response, "Say", {"language": "fr-FR"})
    say_fr.text = UNAVAILABLE_FR
    ElementTree.SubElement(response, "Hangup")
    body = ElementTree.tostring(response, encoding="unicode", short_empty_elements=True)
    xml = _XML_DECLARATION + body.replace(" />", "/>")
    assert_unavailable_twiml(xml)
    return xml


def render_active_twiml(state: KillSwitchState) -> str:
    """Return unavailable TwiML when ``state`` is latched. Otherwise raise."""
    if not state.active:
        raise TwiMLError("kill switch is not active")
    return unavailable_twiml()


def assert_unavailable_twiml(xml: str) -> None:
    """Raise when ``xml`` is not the bilingual Say/Hangup document."""
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise TwiMLError("unavailable TwiML is not well-formed") from exc
    tags = [child.tag for child in list(root)]
    if root.tag != "Response" or tags != ["Say", "Say", "Hangup"]:
        raise TwiMLError("unavailable TwiML has the wrong shape")
    languages = [child.attrib.get("language") for child in list(root)[:2]]
    texts = [child.text for child in list(root)[:2]]
    if languages != ["en-US", "fr-FR"] or texts != [UNAVAILABLE_EN, UNAVAILABLE_FR]:
        raise TwiMLError("unavailable TwiML is not bilingual")
    for element in root.iter():
        if element.tag not in _ALLOWED_TAGS or element.tag in FORBIDDEN_TWIML_TAGS:
            raise TwiMLError("unavailable TwiML contains a forbidden verb")
        if any(attribute.startswith("{") for attribute in element.attrib):
            raise TwiMLError("unavailable TwiML contains a forbidden verb")
    lowered = xml.lower()
    for tag in FORBIDDEN_TWIML_TAGS:
        if ("<" + tag.lower()) in lowered:
            raise TwiMLError("unavailable TwiML contains a forbidden verb")


def is_e164(value: object) -> bool:
    return isinstance(value, str) and _E164.fullmatch(value) is not None


def configured_crew_dial_number() -> str | None:
    number = os.environ.get(CREW_DIAL_NUMBER_ENV, "")
    return number if is_e164(number) else None


def assert_crew_dial_twiml(xml: str) -> None:
    """Allow only one Dial containing the configured Number as its sole noun."""
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise TwiMLError("crew transfer TwiML is not well-formed") from exc
    if root.tag != "Response" or [child.tag for child in root] != ["Dial"]:
        raise TwiMLError("crew transfer TwiML has the wrong shape")
    dial = root[0]
    if (dial.text or "").strip() or [child.tag for child in dial] != ["Number"]:
        raise TwiMLError("crew transfer TwiML requires a single Number")
    noun = dial[0]
    configured = configured_crew_dial_number()
    if not configured or noun.text != configured or len(noun) or noun.attrib:
        raise TwiMLError("crew transfer TwiML requires the configured destination")
    if (noun.tail or "").strip():
        raise TwiMLError("crew transfer TwiML contains extra dial text")
