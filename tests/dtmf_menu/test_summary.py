"""Zero-PII post-call summaries, in JSON and Markdown."""

from __future__ import annotations

import json

import pytest

from voice_ai.dtmf_menu.redact import REDACTED, redact_text
from voice_ai.dtmf_menu.router import DtmfMenuRouter
from voice_ai.dtmf_menu.summary import CallSummaryGenerator

EMPTY_MARKDOWN = """# Post-call summary

- Topics covered: none
- Languages used: none
- Stops discussed: none
- Film chapter reached: none
- SMS sent: no
- Handoff requested: no
- Refusal count: 0

## Highlights

- none
"""


def test_redaction_keeps_official_figures_and_drops_contact_data() -> None:
    official = "Departure 2027-05-15, route 38747, crew 6, film 2026, display 38,747 and 38 747."
    assert redact_text(official) == official
    assert redact_text("2027-05-15") == "2027-05-15"
    assert redact_text("38747") == "38747"
    assert redact_text("2026") == "2026"
    assert redact_text("2027") == "2027"

    email = "ada.lovelace+crew@example.com"
    other = "sailor@example.com"
    phone = "+33612345678"
    spaced = "+33 6 12 34 56 78"
    local = "06 12 34 56 78"
    national = "415-555-0134"
    dotted = "415.555.0134"
    wrapped = "(415) 555-0199"
    card = "9" * 16
    grouped = " ".join("8" * 4 for _ in range(4))
    dashed = "-".join("7" * 4 for _ in range(4))
    text = (
        f"Mail {email} and {other}. Call {phone}, {spaced}, {local}, "
        f"{national}, {dotted}, or {wrapped}. Card {card}; {grouped}; {dashed}."
    )
    cleaned = redact_text(text)
    for secret in (
        email,
        other,
        phone,
        spaced,
        local,
        national,
        dotted,
        wrapped,
        card,
        grouped,
        dashed,
        card,
        "8" * 16,
        "7" * 16,
    ):
        assert secret not in cleaned
    assert cleaned.count(REDACTED) >= 8
    assert "Mail" in cleaned


def test_keypad_dump_pin_is_replaced_and_short_ids_stay() -> None:
    pin = "8" * 4
    assert redact_text(pin) == REDACTED
    assert redact_text("  " + "6" * 6 + " ") == REDACTED
    assert redact_text("9" * 13) == REDACTED
    assert redact_text("123456789") == "123456789"
    assert "8484" not in redact_text("8484")


def test_empty_summary_renders_json_and_markdown() -> None:
    summary = CallSummaryGenerator().generate()
    assert summary.topics_covered == ()
    assert summary.languages_used == ()
    assert summary.stops_discussed == ()
    assert summary.film_chapter_reached is None
    assert summary.sms_sent is False
    assert summary.handoff_requested is False
    assert summary.refusal_count == 0
    assert summary.highlights == ()
    assert summary.to_markdown() == EMPTY_MARKDOWN
    document = json.loads(summary.to_json())
    assert document == summary.to_dict()
    assert document["film_chapter_reached"] is None
    assert summary.to_json().endswith("\n")
    assert CallSummaryGenerator().summarize([]).to_dict() == summary.to_dict()


def test_routes_fill_the_summary_fields() -> None:
    router = DtmfMenuRouter()
    routes = [router.route(key, language="en") for key in ("1", "2", "3", "0")]
    routes.append(router.route("9" * 16, language="en"))
    summary = CallSummaryGenerator().generate(routes, sms_sent=True)
    assert summary.topics_covered == (
        "expedition_briefing",
        "film_narration",
        "stops_milestones",
        "crew_handoff",
    )
    assert summary.languages_used == ("en",)
    assert summary.stops_discussed == ("la-rochelle", "ajaccio", "fort-de-france")
    assert summary.film_chapter_reached == "leg-0"
    assert summary.sms_sent is True
    assert summary.handoff_requested is True
    assert summary.refusal_count == 1
    assert any(line.startswith("Expedition briefing.") for line in summary.highlights)
    assert any(
        "multi_digit_rejected" in line and "digit_count=16" in line for line in summary.highlights
    )
    assert "9" * 16 not in summary.to_json()
    assert "9" * 16 not in summary.to_markdown()
    markdown = summary.to_markdown()
    assert "# Post-call summary" in markdown
    assert "## Highlights" in markdown
    assert "SMS sent: yes" in markdown
    assert "Handoff requested: yes" in markdown
    assert "Refusal count: 1" in markdown
    assert "leg-0" in markdown
    again = CallSummaryGenerator().generate(routes, sms_sent=True)
    assert again.to_dict() == summary.to_dict()
    assert again.to_json() == summary.to_json()
    assert again.to_markdown() == summary.to_markdown()


def test_summary_redacts_every_field() -> None:
    email = "sailor@example.com"
    phone = "+1 202 555 0147"
    card = " ".join("9" * 4 for _ in range(4))
    pin = "8" * 4
    generator = CallSummaryGenerator()
    summary = generator.generate(
        utterances=(
            f"Reach {email}",
            f"Phone {phone}",
            f"Card {card}",
            pin,
        ),
        topics=(email, "expedition_briefing"),
        languages=("fr-FR", "9" * 16, "en-US"),
        stops=(phone, "ajaccio"),
        film_chapter=card,
        sms_sent=False,
        handoff_requested=True,
    )
    blob = summary.to_json() + summary.to_markdown() + repr(summary)
    for secret in (email, phone, card, pin, "9" * 16, "555 0147", "example.com"):
        assert secret not in blob
    assert summary.topics_covered[0] == REDACTED
    assert "expedition_briefing" in summary.topics_covered
    assert summary.languages_used == ("fr", "en")
    assert summary.stops_discussed[0] == REDACTED
    assert "ajaccio" in summary.stops_discussed
    assert summary.film_chapter_reached == REDACTED
    assert summary.handoff_requested is True
    assert summary.sms_sent is False
    assert all(
        secret not in item for item in summary.highlights for secret in (email, phone, card, pin)
    )
    assert any(item == REDACTED for item in summary.highlights)


def test_explicit_flags_override_routes() -> None:
    route = DtmfMenuRouter().route("0", language="fr")
    summary = CallSummaryGenerator().generate(
        [route],
        handoff_requested=False,
        film_chapter="leg-0",
        sms_sent=False,
    )
    assert summary.handoff_requested is False
    assert summary.film_chapter_reached == "leg-0"
    assert summary.languages_used == ("fr",)
    assert "Passage à l'équipage." in summary.highlights[0]
    cleared = CallSummaryGenerator().generate([route], film_chapter=None)
    assert cleared.film_chapter_reached is None


def test_string_source_is_an_utterance() -> None:
    summary = CallSummaryGenerator().generate("ada@example.com")
    assert summary.highlights == (REDACTED,)
    listed = CallSummaryGenerator().generate(["ada@example.com", "Hello from the quay."])
    assert listed.highlights == (REDACTED, "Hello from the quay.")


def test_bad_source_types_do_not_echo_values() -> None:
    generator = CallSummaryGenerator()
    with pytest.raises(TypeError) as caught:
        generator.generate(1234567890123456)  # type: ignore[arg-type]
    assert "1234567890123456" not in str(caught.value)
    with pytest.raises(TypeError):
        generator.generate(topics="expedition_briefing")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        generator.generate(sms_sent="yes")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        generator.generate(film_chapter=12)  # type: ignore[arg-type]


def test_duplicate_topics_and_stops_collapse_in_order() -> None:
    router = DtmfMenuRouter()
    routes = [router.route("3"), router.route("3"), router.route("1")]
    summary = CallSummaryGenerator().generate(
        routes,
        topics=("expedition_briefing", "film_narration"),
        stops=("ajaccio", "noumea"),
    )
    assert summary.topics_covered == ("stops_milestones", "expedition_briefing", "film_narration")
    assert summary.stops_discussed == (
        "la-rochelle",
        "ajaccio",
        "fort-de-france",
        "noumea",
    )
    assert summary.refusal_count == 0
    assert summary.handoff_requested is False
