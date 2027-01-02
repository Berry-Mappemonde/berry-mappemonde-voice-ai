"""Offline compliance summary in text and JSON. No raw PII, no network fields."""

from __future__ import annotations

import json

from voice_ai.compliance.report import CHECK_IDS, ComplianceReportGenerator, source_is_offline

PHONE = "+1 555 555 0199"
HOSTS = ("naviguide.fr", "escales.naviguide.fr", "blueintelligence.online")


def test_report_covers_the_gate_and_passes():
    generator = ComplianceReportGenerator()
    report = generator.generate()
    assert report["passed"] is True
    assert report["suite"] == "va-27"
    assert report["network_calls"] == 0
    assert report["payment_by_voice"] is False
    assert report["ttl_seconds"] == 86_400
    assert report["expedition"]["departure_date"] == "2027-05-15"
    assert "from 15 May 2027, once the boat is financed" in report["expedition"]["departure_en"]
    assert report["expedition"]["route_nm"] == 38747
    assert report["expedition"]["crew"] == 6
    assert report["expedition"]["film_year"] == 2026
    assert report["expedition"]["film_framing"] == "virtual_simulation"
    assert [item["id"] for item in report["checks"]] == list(CHECK_IDS)
    assert all(item["passed"] is True for item in report["checks"])
    assert all(report["guarantees"].values())
    assert report["opt_out"]["dtmf"] == "9"
    phrases = {item["phrase"] for item in report["opt_out"]["phrases"]}
    assert {
        "forget me",
        "delete my data",
        "erase my history",
        "oublie-moi",
        "supprime mes données",
        "efface mes données",
    } <= phrases
    english = report["disclosures"]["en"]
    french = report["disclosures"]["fr"]
    assert english["ai_transparency"]["ai_generated"] is True
    assert french["ai_transparency"]["ai_source"] == "consent-disclosure"
    assert "AI voice assistant" in english["text"]
    assert "simulation virtuelle" in french["text"]


def test_text_and_json_renders_are_redacted_and_offline():
    generator = ComplianceReportGenerator()
    report = generator.generate()
    text = generator.render(report, "text")
    payload = json.loads(generator.render(report, "json"))
    assert text.endswith("\n")
    assert "VA-27 compliance summary" in text
    assert "Result: PASS" in text
    assert "Network calls: 0" in text
    assert "Payment by voice: refused" in text
    assert "AI transparency" in text
    assert "Consent and opt-out" in text
    assert "Data retention" in text
    assert "Hashed caller, zero PII" in text
    assert "Zero payment by voice" in text
    assert "15 May 2027" in text
    assert "2027-05-15" in text
    assert "38,747" in text
    assert "virtual simulation" in text
    assert "Crew: 6" in text
    assert "DTMF opt-out: 9" in text
    assert "oublie-moi" in text
    assert payload == report
    blob = text + json.dumps(payload)
    assert PHONE not in blob
    assert "5555550199" not in blob
    assert "http://" not in blob
    assert "https://" not in blob
    for host in HOSTS:
        assert host not in blob
    assert source_is_offline() is True


def test_render_strips_a_phone_number_that_reaches_the_summary():
    generator = ComplianceReportGenerator()
    report = generator.generate()
    report["checks"][0]["summary"] = f"{report['checks'][0]['summary']} {PHONE}"
    rendered = generator.render(report, "json")
    assert PHONE not in rendered
    assert "[redacted]" in rendered
    assert "2027-05-15" in rendered
