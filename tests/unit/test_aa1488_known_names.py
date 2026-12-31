"""AA-1488 — a phrase that names a place we already know joins it; a wrong link is worse than a missing one.

The labelled set (fixtures/aa1488_known_names.json) holds public place names of eight countries: A = the same place in
other words, B = a phrase around one place, C = must stay unlinked. Wrong links must be 0.
"""
import json
from pathlib import Path

import pytest

from services.places import known_names as kn
from services.places.names import name_norm

pytestmark = pytest.mark.unit
SET = json.loads((Path(__file__).parent / "fixtures" / "aa1488_known_names.json").read_text())


def _id(p: dict) -> str:
    return p["name"] + (f"@{p['locality']}" if p.get("locality") else "")


POINT = {(p["country"], _id(p)): (p["lat"], p["lng"]) for p in SET["places"]}
INDEX = {c: kn.Index(kn.Known(_id(p), p["name"], p["lat"], p["lng"], name_norm(p.get("locality")), p["settlement"])
                     for p in SET["places"] if p["country"] == c)
         for c in sorted({p["country"] for p in SET["places"]})}


# right places the rule leaves alone on purpose: not explained word by word, just past the town's radius, or far from
# the tour's route
MISSED = {"Thien Mu Pagoda, Hue", "countryside of Battambang", "hill station town of Munnar",
          "archaeological site of Sambor Prei Kuk", "traditional village of Shirakawago"}


def _match(case: dict, routes=None):
    return kn.match(case["name"], case["country"], INDEX[case["country"]],
                    ((POINT[(case["country"], case["near"])],),) if routes is None else routes, case.get("locality"))


def _answers() -> list[tuple]:
    return [(c, m.destination_id if (m := _match(c)) else None) for c in SET["cases"]]


def test_the_set_is_large_enough():
    cases = SET["cases"]
    assert len(cases) >= 120
    assert len({(c["country"], c["near"], c["name"]) for c in cases}) == len(cases)
    assert sum(c["cls"] == "C" for c in cases) * 3 >= len(cases)
    assert len({c["country"] for c in cases}) >= 8
    assert not [c for c in cases if c["cls"] == "C" and c["expect"]]


def test_no_wrong_link_and_few_missed():
    answers = _answers()
    wrong = [(c["name"], got, c["expect"]) for c, got in answers if got and got != c["expect"]]
    missed = [c["name"] for c, got in answers if c["expect"] and not got]
    right = sum(1 for c, got in answers if got and got == c["expect"])
    print(f"links right {right}, wrong {len(wrong)}, missed {len(missed)}: {missed}")
    assert wrong == []
    assert set(missed) == MISSED


@pytest.mark.parametrize("head", ["village of", "town of", "city of", "streets of", "heart of", "ruins of"])
@pytest.mark.parametrize("word", ["pottery", "weaving", "train", "zzz", "Pottery"])
def test_a_word_outside_the_lists_ends_the_match(word, head):
    case = {"country": "Vietnam", "near": "Hoi An"}
    assert _match({**case, "name": f"{head} Hoi An"}).destination_id == "Hoi An"
    assert _match({**case, "name": f"{word} {head} Hoi An"}) is None


def test_off_the_route_or_no_route_links_nothing():
    far = (((6.9271, 79.8612),),)
    case = {"name": "streets of Jaffna", "country": "Sri Lanka", "near": "Jaffna"}
    assert _match(case).destination_id == "Jaffna"
    assert _match(case, routes=far) is None
    assert _match(case, routes=()) is None
    # one day of the name near it, one day far away: two places may hide behind one name
    assert _match(case, routes=(((9.66, 80.02),),) + far) is None


def test_the_town_in_the_phrase_stands_in_for_a_missing_route_but_never_against_one():
    case = {"name": "Temple of the Tooth in Kandy", "country": "Sri Lanka", "near": "Kandy"}
    assert _match(case, routes=()).reason == kn.IN_TOWN
    assert _match(case, routes=(((9.66, 80.02),),)) is None


def test_a_generic_name_needs_its_town():
    case = {"name": "Night Market", "country": "Sri Lanka", "near": "Negombo"}
    assert _match(case) is None                                  # on the route is not enough
    assert _match({**case, "locality": "Negombo"}).destination_id == "Night Market@negombo"
    assert _match({**case, "locality": "Colombo"}) is None


def test_two_places_that_both_fit_link_nothing():
    twins = kn.Index([kn.Known("1", "Stone Gate", 7.29, 80.63), kn.Known("2", "Stone Gate", 7.30, 80.64)])
    assert kn.match("ruins of Stone Gate", "Sri Lanka", twins, (((7.29, 80.63),),)) is None


def test_a_line_is_never_a_target():
    index = kn.Index([kn.Known("1", "Red River", 21.05, 105.85)])
    assert kn.match("waters of Red River", "Vietnam", index, (((21.03, 105.85),),)) is None


@pytest.mark.parametrize("name", ["", None, "   ", "the", "古城", "Jaffna, ", "Jaffna / Kandy", "(Jaffna) (Kandy)"])
def test_odd_names_never_raise(name):
    m = kn.match(name, "Sri Lanka", INDEX["Sri Lanka"], (((9.66, 80.02),),))
    assert m is None or m.destination_id == "Jaffna"


# ── the run over the unknown names: a confirm only follows its report ──────────────────────────────────────────────

class _Db:
    """One canned row for every read; the pool is its own connection."""

    def __init__(self, row):
        self.row = row

    def acquire(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def fetchrow(self, *_args):
        return self.row


async def _post(monkeypatch, row, **body):
    from types import SimpleNamespace

    from api.routers import admin_places
    from shared.jobs import registry
    queued = []

    async def enqueue(_conn, kind, payload, **_kw):
        queued.append((kind, payload))
        return "job-1", True
    monkeypatch.setattr(admin_places, "verify_admin_secret", lambda _s: None)
    monkeypatch.setattr(registry, "enqueue", enqueue)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_Db(row))))
    await admin_places.relocate_run(admin_places.RelocateRequest(mode="join_known", **body), request,
                                    x_admin_secret="s")
    return queued


@pytest.mark.asyncio
async def test_the_report_needs_nothing_and_a_confirm_names_its_report(monkeypatch):
    kind, payload = (await _post(monkeypatch, None, country="Sri Lanka"))[0]
    assert (kind, payload["mode"], payload["confirm"]) == ("place_relocate", "join_known", False)
    report = {"id": "r1", "age_s": 60.0, "rule_version": kn.RULE_VERSION, "country": "Sri Lanka"}
    _, payload = (await _post(monkeypatch, report, country="Sri Lanka", confirm=True))[0]
    assert (payload["confirm"], payload["dry_run_job"]) == (True, "r1")


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [None, {"country": None}, {"rule_version": "aa1488.0"}, {"age_s": 1e9}])
async def test_a_confirm_without_its_fresh_report_is_refused(monkeypatch, change):
    from fastapi import HTTPException
    row = None if change is None else {"id": "r1", "age_s": 60.0, "rule_version": kn.RULE_VERSION,
                                       "country": "Sri Lanka", **change}
    with pytest.raises(HTTPException) as e:
        await _post(monkeypatch, row, country="Sri Lanka", confirm=True)
    assert e.value.status_code == 409


@pytest.mark.asyncio
@pytest.mark.parametrize("row", [None, {"status": "failed", "result": None},
                                 {"status": "succeeded", "result": {"mode": "hide", "rows": []}},
                                 {"status": "succeeded", "result": {"mode": "join_known", "confirm": True}}])
async def test_a_confirm_run_stops_without_a_finished_report(row):
    from services.places import known_join
    out = await known_join.run(_Db(row), country=None, confirm=True, dry_run_job="r1")
    assert out["status"] == "refused_no_report"
