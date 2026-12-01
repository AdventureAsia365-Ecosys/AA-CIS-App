"""AA-1169 (S300) — the two F17 trip-fact findings the agent panel on w5-t9-r2 asked for, as regression cases built
from its samples' patterns (invented seed, invented brands named SYNTHETIC ...; no agency text):

1. A background-only place written as part of the trip (t9b-029, both reviewers 'clear'): the seed's place background
   says a park CONTAINS an old monastic site; the blog makes the safari day "a look at two kinds of heritage" with the
   monastic site as one of them (trip_claims.background_visits, background_in_seo).
2. Brand framing written as a property of the trip (t9b-013 'clear' / borderline, t9b-008 / 020 / 014 borderline):
   "... Family Trip" in a title, "our ... family journey", a brand line tied to "this stretch"
   (trip_claims.framing_claims).

Both stay quiet on what SOURCE FIDELITY allows: background said as background, a relative clause on a trip stop, the
brand's own line, a host family, a group form the seed states. Each is behind its setting (CIS 512,
trip_claim_settings.py) and the threshold is a setting too.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from services.acp_content_writing import prompts as t9
from services.acp_content_writing import trip_claim_settings as tcs
from services.acp_content_writing import trip_claims as tc
from services.acp_content_writing import trip_facts as tf

SEED = """Lagoon village — visit
Location: Lagoon Village, Western Province, Sri Lanka (do not place it in any other town, region or country)
Day 1 of the trip
Source itinerary: The tour visits the lagoon village, then continues to Colombo for a brief city tour.
Place background (checked facts about the place itself — you may use these; they say nothing about what this trip does):
- It is a coastal fishing community beside a brackish lagoon.

Galle Fort — visit
Location: Galle Fort, Galle, Southern Province, Sri Lanka (do not place it in any other town, region or country)
Day 2 of the trip
Source itinerary: In Galle, the tour visits the Old Dutch Fort, a UNESCO World Heritage site.
Place background (checked facts about the place itself — you may use these; they say nothing about what this trip does):
- Portuguese forces built the fort's earliest European fortifications.
- The Dutch rebuilt and expanded its walls.
- Governor Petrus Vuyst ruled the Dutch garrison from the fort.

Yala National Park — go on a jeep safari
Location: Yala National Park, Southern and Uva, Sri Lanka (do not place it in any other town, region or country)
Day 4 of the trip
Source itinerary: The day starts with a jeep safari in Yala National Park, which is home to leopards and elephants.
Place background (checked facts about the place itself — you may use these; they say nothing about what this trip does):
- Yala National Park is a protected area in southeastern Sri Lanka.
- The park contains the ancient Buddhist monastic site of Sithulpawwa.
"""
BRAND = "SYNTHETIC Hearth Family Journeys"


def _ctx(seed: str = SEED, *, visit="enforce", framing="enforce", k=None, brand=BRAND) -> tf.TripFactContext:
    return tf.TripFactContext(seed=seed, cta="Talk to our travel team to plan this trip.", channel="blog",
                              brand_name=brand, claims={"background_visit": visit, "trip_framing": framing,
                                                        "descriptor_min": k})


def _visit_findings(text: str, **kw) -> list[str]:
    return [f for f in tf.find_trip_fact_issues(text, _ctx(**kw))["trip_fact"] if "only as place background" in f]


def _framing(text: str, title=None, meta=None, seed: str = SEED, **kw) -> list[str]:
    found = tf.find_trip_fact_issues(text, _ctx(seed, **kw), seo_title=title, meta_description=meta)["trip_fact"]
    return [f for f in found if "frames this trip" in f]


# ---------------------------------------------------------------- 1. background made part of the day

# The panel case's shape in invented words (the real blog text stays out of this public repo, AA-919 guard).
PANEL_CASE = ("Rangers have guarded these plains for many decades. The park contains the ancient Buddhist monastic "
              "site of Sithulpawwa.\n\nSo the morning covers two kinds of heritage together. One is open scrub full "
              "of wildlife, and the other is a monastic site of ancient monks.")


def test_the_panel_case_is_found_on_the_sentence_that_counts_the_site_into_the_day():
    found = _visit_findings(PANEL_CASE)
    assert len(found) == 1
    assert "Sithulpawwa" in found[0] and "the other is a monastic site" in found[0]


def test_background_said_as_background_is_allowed():
    for text in ("The park contains the ancient Buddhist monastic site of Sithulpawwa.",
                 "Day 4 is a jeep safari in Yala National Park, which contains the monastic site of Sithulpawwa.",
                 "On Day 2 you visit Galle Fort, built first by Portuguese forces.",
                 "A: Yala National Park is a protected area, and it contains the monastic site of Sithulpawwa."):
        assert _visit_findings(text) == [], text


def test_a_background_name_beside_the_trip_without_an_engagement_word_is_allowed():
    # tuning false positive: a background name next to "the safari ... both" (no visit, see, explore ...)
    assert _visit_findings("The Portuguese and the Dutch shaped the coast, so the safari sits in a landscape with a "
                           "past on both sides.") == []


def test_the_place_as_the_object_of_a_trip_verb_is_found():
    assert len(_visit_findings("On Day 4 the safari also visits Sithulpawwa inside Yala National Park.")) == 1
    assert len(_visit_findings("You can explore Sithulpawwa after the drive.")) == 1


def test_descriptors_without_the_name_need_the_threshold():
    text = "The safari day also takes in a monastic site."
    # the strict descriptors of the place are the bullet words no trip line and no other bullet uses ('monastic')
    assert _visit_findings(text, k=1) and not _visit_findings(text, k=2)


def test_a_title_or_meta_naming_a_background_place_is_a_warning_finding():
    found = tf.find_trip_fact_issues("Day 4 is a jeep safari in Yala National Park.", _ctx(),
                                     seo_title="Yala and Sithulpawwa: a Sri Lanka safari")["trip_fact"]
    assert [f for f in found if f.startswith("title names Sithulpawwa")]


def test_the_wording_the_prompt_asks_for_is_background():
    # S300 review (verified false positive): the t9_write v11 line's own example form after a trip sentence
    text = "You spend the morning exploring the reserve by jeep. The park also contains the ruins of Sithulpawwa."
    assert _visit_findings(text) == []
    assert _visit_findings("On Day 4 you explore Yala National Park. The park is home to the monastic site of "
                           "Sithulpawwa.") == []


def test_only_real_places_count_and_a_trip_stop_keeps_its_own_sentence():
    # S300 review: demonyms and people named only in a bullet are no places; a sentence about the trip's Galle Fort
    # stop is that stop's, unless the engagement verb's object is the background place itself
    places = [p.display for p in tc.background_only_places(SEED)]
    assert "Sithulpawwa" in places
    assert not [p for p in places if p in ("Portuguese", "European", "Dutch", "Petrus Vuyst", "Governor Petrus Vuyst")]
    for text in ("On Day 2 you visit Galle Fort and see where Portuguese forces built the first walls.",
                 "You explore Galle Fort, where Governor Petrus Vuyst ruled the Dutch garrison.",
                 "On Day 2 the tour visits Galle Fort, which European forces first fortified."):
        assert _visit_findings(text) == [], text


def test_a_negated_visit_is_not_a_promise():
    assert _visit_findings("You will not visit Sithulpawwa on this trip.") == []
    assert _visit_findings("The safari does not stop at Sithulpawwa.") == []


def test_the_visit_mode_off_adds_nothing():
    assert _visit_findings(PANEL_CASE, visit="off") == []


def test_shadow_is_recorded_and_never_an_f17_finding():
    ctx = _ctx(visit="shadow", framing="shadow")
    found = tf.find_trip_fact_issues(PANEL_CASE, ctx, seo_title="Sri Lanka Family Trip")["trip_fact"]
    assert not [f for f in found if "only as place background" in f or "frames this trip" in f]
    shadow = ctx.claims[tc.SHADOW_KEY]
    assert any("only as place background" in f for f in shadow) and any(f.startswith("title frames") for f in shadow)


def test_the_seeded_mode_is_shadow():
    ctx = tf.TripFactContext(seed=SEED, channel="blog", brand_name=BRAND)
    with patch("shared.settings.get", side_effect=RuntimeError("no db")):
        found = tf.find_trip_fact_issues(PANEL_CASE, ctx)["trip_fact"]
    assert not [f for f in found if "only as place background" in f] and ctx.claims[tc.SHADOW_KEY]


# ---------------------------------------------------------------- 2. brand framing as a property of the trip

def test_family_label_on_the_trip_is_found_in_title_meta_and_body():
    found = _framing("This guide follows days 1 to 4 of our Sri Lanka family journey.",
                     title="Sri Lanka Family Trip: Galle and Yala", meta="See how this family route unfolds.")
    assert len(found) == 3
    assert any(f.startswith("title ") for f in found) and any(f.startswith("meta ") for f in found)


def test_a_brand_line_is_the_brands_own_unless_tied_to_this_trip():
    plain = "SYNTHETIC Atlas Lanterns builds private cultural journeys around depth and heritage."
    tied = ("SYNTHETIC Atlas Lanterns designs private cultural journeys, and this stretch of Sri Lanka suits that "
            "approach.")
    assert _framing(plain, brand="SYNTHETIC Atlas Lanterns") == []
    assert len(_framing(tied, brand="SYNTHETIC Atlas Lanterns")) == 1


def test_the_brand_name_a_host_family_and_the_travellers_are_not_framing():
    for text in (f"{BRAND} plans each departure with care.",
                 "Breakfast with the same family begins the second day.",
                 "You and the children walk along the fort walls."):
        assert _framing(text) == [], text


def test_a_group_form_the_seed_states_is_supported():
    seed = SEED.replace("for a brief city tour.", "for a brief city tour with a private guide.")
    assert _framing("The private guide leads this trip's city tour.") != []
    assert _framing("The private guide leads this trip's city tour.", seed=seed) == []


def test_suitability_words_are_framing():
    assert len(_framing("The safari day is ideal for families with young children.")) == 1
    assert len(_framing("This is a family-friendly route.")) == 1


def test_the_framing_mode_off_adds_nothing():
    assert _framing("Our Sri Lanka family journey.", title="Sri Lanka Family Trip", framing="off") == []


def test_owner_and_host_senses_of_family_are_not_framing():
    # S300 review: 'family' + a trip noun only, never a host / owner / member sense
    for text in ("Day 1 ends at a family-run guesthouse in the village.",
                 "Host families welcome the group for lunch on this tour.",
                 "Family members on the tour can share a jeep.",
                 "Private rooms on the trip have a lagoon view."):
        assert _framing(text) == [], text


def test_the_brand_speaking_of_itself_is_its_own_line():
    assert _framing("We design private cultural journeys around depth and heritage.") == []
    assert _framing("At SYNTHETIC Atlas Lanterns, we plan small group journeys.") == []
    assert len(_framing("We designed this private journey around the coast.")) == 1


def test_a_label_the_seed_states_word_for_word_is_the_sources_own_wording():
    # S300 review: the support rules name a few forms ('family trip', 'children'); a phrase the seed carries word for
    # word ('a family journey' in a trip line, 'a family holiday spot' in place background) is the source's own wording
    text = "The lagoon village visit opens this family journey on Day 1."
    seed = SEED.replace("The tour visits the lagoon village,", "The family journey visits the lagoon village,")
    assert _framing(text) != [] and _framing(text, seed=seed) == []
    seed = SEED.replace("- It is a coastal fishing community beside a brackish lagoon.",
                        "- It is a coastal fishing community and a family holiday spot beside a brackish lagoon.")
    copied = "The lagoon village is a family holiday spot."
    assert _framing(copied) != [] and _framing(copied, seed=seed) == []


def test_other_channels_are_not_checked():
    ctx = _ctx()
    ctx.channel = "linkedin"
    found = tf.find_trip_fact_issues(PANEL_CASE + " Our Sri Lanka family journey.", ctx)["trip_fact"]
    assert not [f for f in found if "only as place background" in f or "frames this trip" in f]


# ---------------------------------------------------------------- settings and prompt

def test_settings_readers_default_to_shadow_and_clamp_the_threshold():
    with patch("shared.settings.get", side_effect=RuntimeError("no db")):
        assert tcs.background_visit_mode() == tcs.trip_framing_mode() == tcs.SHADOW and tcs.descriptor_min() == 2
    assert tcs.descriptor_min(0) == 1 and tcs.descriptor_min(9) == 5 and tcs.descriptor_min(3) == 3
    assert tcs.background_visit_mode("off") == tcs.OFF and tcs.trip_framing_mode("bogus") == tcs.SHADOW


@pytest.mark.parametrize("key", [tcs.BACKGROUND_VISIT_KEY, tcs.TRIP_FRAMING_KEY, tcs.DESCRIPTOR_MIN_KEY])
def test_each_key_has_a_compiled_default_equal_to_the_reader_default(key):
    from shared import settings
    from services.quality import settings_keys
    d = settings.definition(key)
    assert d.default_value == tcs.DEFAULTS[key]
    # S300 review: they switch off or tune parts of the blocking F17 gate, so they are evidence-gated quality keys
    assert key in settings_keys.ALL_KEYS and d.evidence_required is True and d.approval == "maker_checker"


def test_the_claim_block_names_both_patterns():
    text = t9._BLOG_CLAIM_RULE
    assert "Place background stays background" in text and "two kinds of heritage" in text
    assert "The brand describes the brand, not this trip" in text and "a family trip" in text
