"""Spoken-reply guard: invented figures dropped, grounded figures spoken."""
from voice_ai.naviguide.spoken_guard import NO_NUMBER_FILTER as VENDOR_SENTINEL
from voice_ai.naviguide_ext import NO_NUMBER_FILTER, SpokenGuardResult, guard_spoken_reply

_FALLBACK_EN = "I don't have that figure in my current logbook."
_FALLBACK_FR = "Je n'ai pas ce chiffre dans mon journal de bord actuel."


def test_package_reexports_the_vendor_sentinel():
    assert NO_NUMBER_FILTER is VENDOR_SENTINEL


def test_invented_numeric_en_dropped_grounded_kept_units_expanded():
    facts = {"leg": "Ajaccio -> Fort-de-France", "distanceNm": 5153}
    text = "We have 5153 nm to Fort-de-France. I counted 42 dolphins."
    result = guard_spoken_reply(text, facts, lang="en")
    assert result == SpokenGuardResult(
        text="We have 5153 nautical miles to Fort-de-France.",
        dropped_count=1,
        used_fallback=False,
    )


def test_invented_numeric_fr_dropped_grounded_kept_units_expanded():
    facts = {"to": "Pointe-à-Pitre", "distanceNm": 192}
    text = "Il reste 192 nm. Nous avons vu 7 dauphins."
    result = guard_spoken_reply(text, facts, lang="fr")
    assert result.text == "Il reste 192 milles nautiques."
    assert result.dropped_count == 1
    assert result.used_fallback is False


def test_invented_spelled_en_dropped_grounded_spelled_kept():
    facts = {"distanceNm": 177}
    text = "We sailed one hundred seventy-seven nm. I counted forty-two dolphins."
    result = guard_spoken_reply(text, facts)
    assert result.text == "We sailed one hundred seventy-seven nautical miles."
    assert result.dropped_count == 1
    assert result.used_fallback is False


def test_invented_spelled_fr_dropped_grounded_spelled_kept():
    facts = {"distanceNm": 177}
    kept = guard_spoken_reply(
        "Nous avons parcouru cent soixante-dix-sept nm. Et quarante-deux dauphins.",
        facts,
        lang="fr-FR",
    )
    assert kept.text == "Nous avons parcouru cent soixante-dix-sept milles nautiques."
    assert kept.dropped_count == 1
    assert kept.used_fallback is False


def test_expand_units_false_leaves_nm():
    facts = {"distanceNm": 12}
    result = guard_spoken_reply("12 nm left. Then 3 birds.", facts, expand_units=False)
    assert result.text == "12 nm left."
    assert result.dropped_count == 1
    assert result.used_fallback is False


def test_no_number_filter_bypasses_filter_and_still_expands_units():
    text = "We saw 42 dolphins and sailed 999 nm."
    result = guard_spoken_reply(text, NO_NUMBER_FILTER, lang="en")
    assert result.dropped_count == 0
    assert result.used_fallback is False
    assert result.text == "We saw 42 dolphins and sailed 999 nautical miles."
    untouched = guard_spoken_reply(text, NO_NUMBER_FILTER, lang="fr", expand_units=False)
    assert untouched.text == text
    assert untouched.dropped_count == 0
    assert untouched.used_fallback is False


def test_plain_facts_do_not_bypass_the_filter():
    result = guard_spoken_reply("We saw 9 birds.", {"note": "no figures"}, lang="en")
    assert result.used_fallback is True
    assert result.dropped_count == 1
    assert result.text == _FALLBACK_EN


def test_all_dropped_en_fallback_is_non_empty():
    result = guard_spoken_reply(
        "I saw 3 birds. Then 4 whales.",
        {"distanceNm": 12},
        lang="en-GB",
    )
    assert result.used_fallback is True
    assert result.dropped_count > 0
    assert result.dropped_count == 2
    assert result.text == _FALLBACK_EN
    assert result.text.strip()


def test_all_dropped_fr_fallback_is_non_empty():
    result = guard_spoken_reply(
        "Nous avons fait cent soixante-dix-sept milles.",
        {"nm": 120},
        lang="fr",
    )
    assert result.used_fallback is True
    assert result.dropped_count > 0
    assert result.text == _FALLBACK_FR
    assert result.text.strip()


def test_empty_reply_without_dropped_figures_stays_empty():
    result = guard_spoken_reply("", {"distanceNm": 12}, lang="en")
    assert result.text == ""
    assert result.dropped_count == 0
    assert result.used_fallback is False


def test_sentences_without_figures_are_kept():
    result = guard_spoken_reply(
        "The sea is calm. I counted 42 dolphins.",
        {"distanceNm": 12},
        lang="en",
    )
    assert result.text == "The sea is calm."
    assert result.dropped_count == 1
    assert result.used_fallback is False
