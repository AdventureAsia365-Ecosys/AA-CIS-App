"""AA-690 A0-2, AA-1488 — the same-itinerary rule: such a row goes to Duplicate Review, it is never skipped."""
import asyncio

from services.ingestion import near_duplicate as nd, policy

ITIN_A = ("Day 1 Pakse arrival transfer hotel. Day 2 Wat Phou temple Champasak river boat. "
          "Day 3 Bolaven plateau coffee waterfalls Tad Fane. Day 4 Four Thousand Islands Don Khone. "
          "Day 5 Khone Phapheng falls departure.")
ITIN_B = ("Day 1 Pakse arrival transfer hotel. Day 2 Wat Phou temple Champasak river boat. "
          "Day 3 Bolaven plateau coffee waterfalls Tad Fane. Day 4 Four Thousand Islands Don Khone. "
          "Day 5 Khone Phapheng falls departure airport.")
ITIN_OTHER = ("Day 1 Vientiane arrival. Day 2 Vang Vieng caves kayaking. Day 3 Luang Prabang alms giving "
              "monks. Day 4 Kuang Si falls. Day 5 Mekong cruise Pak Ou caves. Day 6 Plain of Jars.")


def _row(name, itin, duration="5 DAYS", provider="TIGER TRAILS TRAVEL", country="Laos", tour_id=None):
    return {"src_name": name, "src_itineraries": itin, "duration": duration, "provider": provider,
            "country": country, "tour_id": tour_id}


def test_same_product_reuploaded_is_a_duplicate():
    got = nd.classify(_row("SOUTHERN LAOS", ITIN_B, "5 days"), [_row("Southern Laos", ITIN_A, tour_id="t1")])
    assert got.duplicate is not None and got.duplicate.tour_id == "t1" and got.variant is None
    assert "Duplicate Review" in got.message() and got.duplicate.same_tour


def test_same_name_different_itinerary_is_a_variant_not_a_duplicate():   # Classic Laos 6 vs 10 days
    got = nd.classify(_row("SOUTHERN LAOS", ITIN_OTHER, "8 days"), [_row("SOUTHERN LAOS", ITIN_A)])
    assert got.duplicate is None and got.variant is not None and "variant" in got.note()


def test_same_itinerary_with_another_duration_is_held_too():      # AA-1488: a person decides, not a note
    got = nd.classify(_row("SOUTHERN LAOS", ITIN_B, "6 days"), [_row("SOUTHERN LAOS", ITIN_A, "5 days")])
    assert got.duplicate is not None and got.variant is None and not got.duplicate.same_tour


def test_same_itinerary_under_another_name_or_provider_is_held():
    renamed = _row("Mekong Falls Discovery", ITIN_B)
    got = nd.classify(renamed, [_row("Southern Laos", ITIN_A, tour_id="t1")])
    assert got.duplicate.tour_id == "t1" and "Same itinerary" in got.message()
    for provider in ("Tiger Trails Ltd", "", None):
        got = nd.classify({**renamed, "provider": provider}, [_row("Southern Laos", ITIN_A, tour_id="t1")])
        assert got.duplicate.tour_id == "t1"


def test_other_country_counts_only_for_a_copy_of_the_same_name_and_an_unknown_one_always():
    assert nd.classify(_row("Delta Falls", ITIN_A, country="Thailand"), [_row("Southern Laos", ITIN_A)]).duplicate is None
    assert nd.classify(_row("Southern Laos", ITIN_A, country="Thailand"), [_row("Southern Laos", ITIN_A)]) \
        .duplicate is not None                      # AA-1491: a trip that crosses a border is filed under either country
    assert nd.classify(_row("Southern Laos", ITIN_A, country="Thailand"), [_row("Southern Laos", ITIN_A)], in_file=True) \
        .duplicate is None
    assert nd.classify(_row("Southern Laos", ITIN_A, country=None), [_row("Southern Laos", ITIN_A)]) \
        .duplicate is not None


def test_provider_normalised():
    assert nd.norm_provider("Horizon Voyages") == nd.norm_provider("horizon  voyages") == "horizonvoyages"
    assert nd.duration_days("8 days`") == 8 and nd.duration_days("on request") is None


def test_a_short_trip_counts_as_one_day():
    """AA-1488: "4 Hours" was read as 4 days, so a short trip ranked beside a 4-day tour."""
    for text in ("Half day", "Half-day", "Full day", "4 Hours", "1 Hours", "1 Day", "DAY TRIP"):
        assert nd.duration_days(text) == 1, text
    longer = {"2 Days, 1 Night": 2, "6 days / 5 nights": 6, "7": 7, "": None}
    assert {text: nd.duration_days(text) for text in longer} == longer
    short, long = {"duration": "4 Hours"}, {"duration": "4 Days"}
    assert not nd.same_days(short, long) and nd.same_days(short, {"duration": "Half day"})


def test_checker_loads_the_tours_once_and_catches_in_file_duplicates():
    calls = []

    class Conn:
        async def fetch(self, sql, tenant):
            calls.append(tenant)
            return []

    async def run():
        ck = nd.Checker(Conn(), "tenant")
        first = await ck.check(_row("Southern Laos", ITIN_A))
        ck.accept(_row("Southern Laos", ITIN_A))
        again = _row("SOUTHERN LAOS", ITIN_B, "5 days")
        assert (await ck.check(again)).duplicate is None
        second = ck.in_file(again)
        return first, second

    first, second = asyncio.run(run())
    assert first.duplicate is None and second.duplicate is not None and calls == ["tenant"]
    assert second.duplicate.row["src_name"] == "Southern Laos" and "another row of this file" in second.message()


def test_the_limits_are_the_settings_read_once_per_file(monkeypatch):
    from shared import settings

    row, tours = _row("Mekong Falls Discovery", ITIN_B.replace("coffee", "tea")), [
        _row("Southern Laos", ITIN_A, tour_id="t1")]
    values = {policy.NEAR_ITINERARY_MIN_KEY: 1, policy.NEAR_NAME_MIN_KEY: 0.8, policy.VARIANT_NAME_MIN_KEY: 0.6,
              policy.REVIEW_ITINERARY_MIN_KEY: 1, policy.REVIEW_CONTAINED_MIN_KEY: 1, policy.LOW_LIKENESS_KEY: 0.5,
              policy.ITINERARY_MIN_WORDS_KEY: 25}
    before = nd.Checker(None, "tenant")
    monkeypatch.setattr(settings, "get", lambda k, *a, **kw: values[k])
    assert nd.classify(row, tours).duplicate is None                       # two words differ: below a share of 1
    assert nd.classify(row, tours, before.limits).duplicate is not None
    assert before.limits == (0.9, 0.8, 0.6, 0.8, 0.7, 0.5) and nd.Checker(None, "tenant").limits.itinerary == 1
    values[policy.VARIANT_NAME_MIN_KEY] = 0
    assert nd.classify(row, tours).variant is not None
