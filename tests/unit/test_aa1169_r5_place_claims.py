"""AA-1169 r5 (S301) — the changes the agent panel on w5-t9-r4 asked for, as regression cases built from its samples'
patterns (invented seed and sentences, brands named SYNTHETIC ...; no agency text, AA-919 guard):

1. Wildlife a place is home to written as a sighting the trip delivers (t9b-029, both reviewers 'clear'):
   trip_place_claims.sighting_claims, mode cis.t9.wildlife_sighting_mode (CIS 515, default shadow).
2. Place geography (t9b-029 keyword 'safari near <city>', borderline 'lunch at' a town the seed has lunch 'near'):
   trip_place_claims.geography_claims, mode cis.t9.place_geography_mode (CIS 515, default shadow).
3. The writer prompt t9_write v13: three CLAIM CHECK lines and a KEYWORD PLACE line, only with the claim block on.
4. A day-orientation line ("This guide follows days 3 to 5 of the … journey") is no writer-instruction leak
   (day_orientation.py, hygiene.instruction_leaks; the older F13_leak rule blocked 6 of 12 r4 drafts on it).
"""
from __future__ import annotations

import pytest

from services.acp_content_writing import hygiene
from services.acp_content_writing import prompts as t9
from services.acp_content_writing import trip_claim_settings as tcs
from services.acp_content_writing import trip_claims as tc
from services.acp_content_writing import trip_facts as tf
from services.acp_content_writing import trip_place_claims as tpc
from services.writer_proof import first_pass

_BG = "Place background (checked facts about the place itself — you may use these; they say nothing about what this "\
      "trip does):"
_KUMANA = ("The day starts with a jeep safari in Kumana National Park, which is home to leopards, elephants and many "
           "wading birds.")
SEED = f"""Harbour village — visit
Location: Harbour Village, Western Province, Sri Lanka (do not place it in any other town, region or country)
Day 1 of the trip
Source itinerary: On the way, the tour visits the harbour village, then continues to Kotte for a short city walk.
{_BG}
- It is a fishing community beside a shallow lagoon.

Kotte — take a short city walk
Location: Kotte, Western Province, Sri Lanka (do not place it in any other town, region or country)
Day 1 of the trip
Source itinerary: On the way, the tour visits the harbour village, then continues to Kotte for a short city walk.
{_BG}
- Kotte was a royal capital in the fifteenth century.

Lunugamvehera — stop for lunch
Location: Lunugamvehera, Southern Province, Sri Lanka (do not place it in any other town, region or country)
Day 3 of the trip
Source itinerary: Stop for lunch near Lunugamvehera before continuing to the park.
{_BG}
- Lunugamvehera lies beside a large irrigation reservoir.

Kumana National Park — go on a jeep safari
Location: Kumana National Park, Eastern and Uva, Sri Lanka (do not place it in any other town, region or country)
Day 4 of the trip
Source itinerary: {_KUMANA}
{_BG}
- Kumana National Park is a protected area on the dry east coast.
"""
CTA = "Talk to our travel team to plan this trip."


def _ctx(seed: str = SEED, **modes) -> tf.TripFactContext:
    claims = {"wildlife_sighting": modes.get("sighting", "enforce"), "place_geography": modes.get("geo", "enforce"),
              "background_visit": "off", "trip_framing": "off"}
    return tf.TripFactContext(seed=seed, cta=CTA, channel=modes.get("channel", "blog"),
                              brand_name="SYNTHETIC Coast Journeys", claims=claims)


def _sightings(text: str, title=None, meta=None, seed: str = SEED) -> list[str]:
    return tpc.sighting_claims(text, _ctx(seed), seo_title=title, meta_description=meta)


def _geo(text: str, title=None, meta=None, seed: str = SEED) -> list[str]:
    return tpc.geography_claims(text, _ctx(seed), seo_title=title, meta_description=meta)


# ---------------------------------------------------------------- 1. wildlife sightings

def test_home_animals_reads_the_home_to_clause_only():
    assert tpc.home_animals(SEED) == {"leopard", "elephant", "bird"}
    assert tpc.home_animals("Old town — visit\nSource itinerary: The town is home to a monastery and many people.") \
        == set()


def test_the_panel_shape_them_after_a_home_to_sentence_is_flagged():
    text = ("Kumana National Park is home to leopards and elephants. On Day 4 the jeep safari is how the route "
            "meets them.")
    found = _sightings(text)
    assert len(found) == 1 and "promises a wildlife sighting" in found[0] and "meets them" in found[0]


def test_a_direct_sighting_promise_is_flagged():
    assert len(_sightings("On the safari you will spot leopards along the tracks.")) == 1
    assert len(_sightings("The jeep safari gives the group a good chance of elephant sightings.")) == 1


def test_what_lives_there_and_negations_are_quiet():
    assert _sightings("Kumana National Park is home to leopards, elephants and many wading birds.") == []
    assert _sightings("You will not see leopards on every drive.") == []
    assert _sightings("On Day 1 you see the harbour village and its boats.") == []
    seed = SEED.replace("leopards, elephants", "leopards, reindeer, elephants")
    assert _sightings("On Day 2 you meet the reindeer herders at their camp.", seed=seed) == []


def test_a_sighting_the_seed_itself_states_is_quiet():
    seed = SEED.replace("a jeep safari in Kumana", "a jeep safari to spot leopards in Kumana")
    assert _sightings("On the safari you will spot leopards along the tracks.", seed=seed) == []



def test_a_sighting_set_at_another_stop_is_quiet():
    # review S301: the park is home to the birds; a watch for birds at the lunch stop is no promise about the park
    assert _sightings("On Day 3 you will watch for birds near Lunugamvehera and its reservoir.") == []
    assert len(_sightings("On Day 4 you will watch for birds in Kumana National Park.")) == 1
    assert len(_sightings("On the safari you will spot leopards along the tracks.")) == 1   # no stop named

def test_title_and_meta_sightings_are_warnings():
    found = _sightings("Kumana National Park is a protected area.", title="Spot Leopards on a Kumana Safari",
                       meta="Plan a safari where you meet elephants in Kumana.")
    assert [f.split(" ", 1)[0] for f in found] == ["title", "meta"]


# ---------------------------------------------------------------- 2. place geography

def test_the_keyword_carrying_a_safari_near_another_city_is_flagged():
    found = _geo("A Sri Lanka safari near Kotte is the heart of this route, with the park reached on Day 4.")
    assert len(found) == 1 and "places the safari near Kotte" in found[0]


def test_the_reader_search_and_a_true_near_are_quiet():
    assert _geo("Travellers searching for a safari near Kotte can follow this route from the coast.") == []
    assert _geo("The route starts on the coast near Kotte and reaches Kumana National Park on Day 4.") == []
    assert _geo("Kotte lies near the harbour village on the west coast.") == []


def test_a_route_start_at_a_later_stop_is_flagged_and_the_first_stop_is_quiet():
    found = _geo("The route starts in Kotte and heads south.")
    assert len(found) == 1 and "starts at Kotte" in found[0]
    assert _geo("The route starts at the harbour village on Day 1.") == []


def test_a_day_start_needs_the_first_moment_of_that_day_or_its_own_start_line():
    assert _geo("Day 4 begins with Kumana National Park and its jeep safari.") == []   # its line says 'starts'
    found = _geo("Day 1 begins in Kotte with a short city walk.")
    assert len(found) == 1 and "the day starts at Kotte" in found[0]



def test_a_named_day_start_needs_that_day():
    # review S301: 'Day 3 begins at X' checks X on Day 3, not the first stop of X's own day
    found = _geo("Day 3 begins at the harbour village before the drive south.")
    assert len(found) == 1 and "the day starts at Harbour village" in found[0]
    assert _geo("Day 1 begins at the harbour village on the coast.") == []
    assert _geo("Day 4 begins with Kumana National Park and its jeep safari.") == []

def test_a_seed_near_written_as_at_is_flagged():
    found = _geo("On Day 3 you stop for lunch at Lunugamvehera before the park.")
    assert len(found) == 1 and "puts the lunch at Lunugamvehera" in found[0]
    assert _geo("On Day 3 there is a lunch stop near Lunugamvehera before the park.") == []
    assert _geo("Lunugamvehera lies beside a large irrigation reservoir.") == []


def test_geography_title_and_meta_are_warnings():
    found = _geo("Kumana National Park is a protected area.", title="Sri Lanka Safari Near Kotte: Kumana",
                 meta="Plan a route that starts in Kotte and reaches Kumana National Park.")
    assert [f.split(" ", 1)[0] for f in found] == ["title", "meta"]


# ---------------------------------------------------------------- modes (trip_claims.findings)

def test_modes_shadow_records_enforce_returns_off_runs_nothing():
    text = "On the safari you will spot leopards along the tracks. The route starts in Kotte and heads south."
    ctx = _ctx(sighting="shadow", geo="enforce")
    out = tc.findings(text, ctx)
    assert len(out) == 1 and "starts at Kotte" in out[0]
    assert len(ctx.claims[tc.SHADOW_KEY]) == 1 and "wildlife sighting" in ctx.claims[tc.SHADOW_KEY][0]
    ctx = _ctx(sighting="off", geo="off")
    assert tc.findings(text, ctx) == [] and ctx.claims[tc.SHADOW_KEY] == []
    assert tc.findings(text, _ctx(channel="linkedin")) == []



def test_a_shadow_kind_that_raises_is_logged_never_blocking(monkeypatch):
    def boom(*_a, **_k):
        raise ValueError("synthetic")
    monkeypatch.setitem(tc._KINDS, "wildlife_sighting", (tcs.wildlife_sighting_mode, boom))
    text = "The route starts in Kotte and heads south."
    ctx = _ctx(sighting="shadow", geo="enforce")
    out = tc.findings(text, ctx)
    assert len(out) == 1 and "starts at Kotte" in out[0] and ctx.claims[tc.SHADOW_KEY] == []
    with pytest.raises(ValueError):
        tc.findings(text, _ctx(sighting="enforce", geo="off"))

def test_the_seed_defaults_are_shadow_and_unknown_values_fall_back():
    assert tcs.DEFAULTS[tcs.WILDLIFE_SIGHTING_KEY] == tcs.DEFAULTS[tcs.PLACE_GEOGRAPHY_KEY] == tcs.SHADOW
    assert tcs.wildlife_sighting_mode("loud") == tcs.SHADOW and tcs.place_geography_mode("ENFORCE") == tcs.ENFORCE
    assert set(tc.PIN_KEYS) >= {"wildlife_sighting", "place_geography"}


def test_the_gate_replay_counts_each_new_kind():
    assert first_pass._shadow_kind(tpc.WILDLIFE_SIGHTING_PROBLEM.format(phrase="x") + ": 'y'") == "wildlife_sighting"
    for problem in (tpc.GEO_KEYWORD_PROBLEM.format(action="a", near="near", place="p"),
                    tpc.GEO_START_PROBLEM.format(what="route", place="p"),
                    tpc.GEO_PREPOSITION_PROBLEM.format(action="a", place="p")):
        assert first_pass._shadow_kind(problem) == "place_geography"
    assert first_pass._shadow_kind("frames this trip as private: 'x'") == "trip_framing"


# ---------------------------------------------------------------- 3. the writer prompt (t9_write v13)

def test_the_claim_block_carries_the_r5_lines_without_digits():
    block = t9._BLOG_CLAIM_RULE
    assert 'is home to" tells what lives there' in block
    assert "Keep each moment's own place words" in block
    assert "The route starts at the first moment of the CONTENT SEED" in block
    assert not any(c.isdigit() for c in block)


def test_keyword_place_reads_the_keyword_against_the_seed():
    assert tpc.keyword_place("Sri Lanka safari near Kotte", SEED) == {
        "prep": "near", "place": "Kotte", "moment": "Kotte", "day": 1, "first": False, "located": 0,
        "located_day": None}
    assert tpc.keyword_place("safari near Colombo", SEED)["moment"] is None
    assert tpc.keyword_place("safari from Colombo", SEED) is None   # 'from' a place off the trip: a source market
    assert tpc.keyword_place("Sri Lanka jeep safari", SEED) is None


def test_the_keyword_place_note_only_with_the_claim_block_and_without_seed_text():
    assert t9._keyword_place_note("Sri Lanka safari near Kotte", SEED, False) == ""
    note = t9._keyword_place_note("Sri Lanka safari near Kotte", SEED, True)
    assert note.startswith("\nKEYWORD PLACE: the keyword says 'near Kotte'") and "a Day 1 stop" in note
    assert "Lunugamvehera" not in note and "royal capital" not in note   # no seed text outside its fence
    assert "is not a moment of the CONTENT SEED" in t9._keyword_place_note("safari near Colombo", SEED, True)
    assert t9._keyword_place_note("Sri Lanka jeep safari", SEED, True) == ""



def test_keyword_place_skips_source_markets_prices_and_vague_words():
    # review S301: 'from' / 'around' only for a seed moment; a price, a source market or 'me' is no place
    for kw in ("Sri Lanka tours from Australia", "family holidays from London", "Sri Lanka tours from 1000 USD",
               "Sri Lanka from $900", "tours near me", "holidays around Europe", "trips from 7 days"):
        assert tpc.keyword_place(kw, SEED) is None, kw
        assert t9._keyword_place_note(kw, SEED, True) == "", kw


def test_keyword_place_cuts_the_place_at_a_connector():
    kp = tpc.keyword_place("trips from Kotte to Kumana", SEED)
    assert kp["prep"] == "from" and kp["place"] == "Kotte" and kp["moment"] == "Kotte" and kp["first"] is False
    assert tpc.keyword_place("safari near Kumana in May", SEED)["place"] == "Kumana"
    assert tpc.keyword_place("safari near Kotte and Galle", SEED)["place"] == "Kotte"
    note = t9._keyword_place_note("trips from Kotte to Kumana", SEED, True)
    assert "'from Kotte' is about that place only, never the route's start" in note
    assert "never say the route starts at Kotte" in note and "Kumana" not in note


def test_the_note_never_points_a_non_moment_place_at_the_route_start():
    note = t9._keyword_place_note("safari near Colombo", SEED, True)
    assert "never says where a moment is or where the route starts" in note
    assert "about the route's start" not in note
    first = t9._keyword_place_note("Sri Lanka safari near Harbour Village", SEED, True)
    assert "about the route's start or that place only" in first and "so the route may start there" in first


def test_a_place_only_a_seed_location_names_follows_that_line():
    # review S301: a seed Location that names the keyword's place ('… Southern Province') is the seed's truth
    kp = tpc.keyword_place("safari near Southern Province", SEED)
    assert kp["moment"] is None and kp["located"] == 1 and kp["located_day"] == 3
    note = t9._keyword_place_note("safari near Southern Province", SEED, True)
    assert "one stop's own Location line names it (Day 3)" in note
    assert "only when its own Location line names it" in note and "never write that a moment is" not in note
    assert "Lunugamvehera" not in note   # no seed text outside its fence
    assert tpc.keyword_place("safari near Western Province", SEED)["located"] == 2

# ---------------------------------------------------------------- 4. day-orientation lines

SCOPE = "SCOPE: this piece covers days 3–5 of the trip."


def test_a_day_orientation_line_is_no_leak():
    for sentence in ("This guide follows days 3 to 5 of the SYNTHETIC lake journey, from the crater to the shore.",
                     "This article covers days three to five of a journey through the north.",
                     "Days 3 to 5 of this journey are arranged around the lake.",
                     "This guide covers the first three days of a cycling journey.",
                     "Where does the group sleep on days 3 to 5?"):
        assert hygiene.instruction_leaks(sentence, SCOPE) == [], sentence


def test_other_instruction_wording_still_leaks():
    assert hygiene.instruction_leaks("This guide follows that sequence so you know how the days connect.", SCOPE)
    assert hygiene.instruction_leaks("This guide follows the same path from the fort into the lanes.", SCOPE)
    assert "In this guide" in hygiene.instruction_leaks("In this guide, days 3 to 5 come first.", SCOPE)
    assert hygiene.instruction_leaks("A Single Sentence on What Time Has Taken", SCOPE)
    assert hygiene.instruction_leaks("This guide follows days 9 to 11 of the trip.", SCOPE)   # not this piece's days
    assert hygiene.instruction_leaks("The pacing across days 3 to 5 is designed well.", SCOPE) == ["days 3 to 5"]
