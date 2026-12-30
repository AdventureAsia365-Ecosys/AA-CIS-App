"""AA-1427 step 2 (S315) — the tour SKU as staff set it (services/content_workspace/sku.py), without a database:

  * the SKU is stored as it is compared (spaces collapsed, upper case) and its format is checked;
  * the bulk plan refuses a SKU another tour has (``sku_taken``, the tour named), a SKU or a tour repeated in one list,
    an unknown tour and a bad format; another version of the same tour is not "another tour";
  * the missing-SKU list counts every active tour and groups the SKUs two tours share (conflicts);
  * the Upload refuses a shared SKU for a new tour with the row named (preview and commit share the helper);
  * the photo match a SKU save queues writes only to sources whose folders were reviewed (``not_open``);
  * the routes: write capability content.write, the refusal's HTTP status and code.
Invented tours and SKUs only.
"""
from __future__ import annotations

from collections import Counter

import pytest

from services.content_workspace import sku as S
from services.ingestion import upload_preview as up
from services.jobs import photo_match_job as PM

A, B, C, D = ("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
              "cccccccc-cccc-4ccc-8ccc-cccccccccccc", "dddddddd-dddd-4ddd-8ddd-dddddddddddd")


def _t(tid, name, sku=None, group=None, iso2="LA", country="Laos"):
    key = S.normal(sku)
    return {"tour_id": tid, "src_name": name, "country": country, "country_iso2": iso2, "entry_origin": None,
            "sku": sku, "sku_key": key, "group_key": group or tid}


# ── format ────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("raw,key", [(" zq-01 ", "ZQ-01"), ("zq  01", "ZQ 01"), ("", ""), (None, "")])
def test_normal_trims_collapses_and_upper_cases(raw, key):
    assert S.normal(raw) == key


@pytest.mark.parametrize("key,problem", [("ZQ", "too_short"), ("ZQ-01", None), ("ZQ_LUM.07", None),
                                         ("ZQ 01", "bad_characters"), ("-ZQ01", "bad_characters"),
                                         ("ZQ01-", "bad_characters"), ("Z" * 41, "too_long")])
def test_problem_of_names_the_format_problem(key, problem):
    assert S.problem_of(key) == problem


# ── bulk plan ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_bulk_plan_sets_a_free_sku_and_names_the_tour_that_has_a_taken_one():
    tours = {A: _t(A, "Lumen Lake Walk"), B: _t(B, "Orrin Pass Ride", "ZQ-OLD")}
    holders = [_t(C, "Kavora Ridge Trek", "ZQ-TAKEN", country="Laos")]
    rows = S.plan_bulk([{"tour_id": A, "sku": "zq-free"}, {"tour_id": B, "sku": "ZQ-TAKEN"}], tours, holders)
    assert [(r.outcome, r.sku) for r in rows] == [(S.SET, "ZQ-FREE"), (S.SKU_TAKEN, "ZQ-TAKEN")]
    assert rows[1].holders == [{"tour_id": C, "name": "Kavora Ridge Trek", "country": "Laos"}]
    assert "Kavora Ridge Trek" in rows[1].message and rows[1].previous_sku == "ZQ-OLD"


def test_bulk_plan_another_version_of_the_same_tour_is_not_another_tour():
    tours = {A: _t(A, "Lumen Lake Walk", group="g1")}
    rows = S.plan_bulk([{"tour_id": A, "sku": "ZQ-1"}], tours, [_t(B, "Lumen Lake Walk", "ZQ-1", group="g1")])
    assert rows[0].outcome == S.SET


def test_bulk_plan_refuses_repeats_unknown_tours_and_bad_formats():
    tours = {A: _t(A, "Lumen Lake Walk"), B: _t(B, "Orrin Pass Ride"), C: _t(C, "Kavora Ridge Trek", "ZQ-9")}
    rows = S.plan_bulk([{"tour_id": A, "sku": "ZQ-1"}, {"tour_id": B, "sku": "zq-1"},
                        {"tour_id": C, "sku": "ZQ-9"}, {"tour_id": D, "sku": "ZQ-4"}, {"tour_id": C, "sku": "ZQ-9"},
                        {"tour_id": A, "sku": "Z"}], tours, [])
    assert [r.outcome for r in rows] == [S.SKU_REPEATED, S.SKU_REPEATED, S.UNCHANGED, S.NOT_FOUND, S.UNCHANGED,
                                         S.INVALID_SKU]
    rows = S.plan_bulk([{"tour_id": A, "sku": "ZQ-1"}, {"tour_id": A, "sku": "ZQ-2"}], tours, [])
    assert [r.outcome for r in rows] == [S.TOUR_REPEATED, S.TOUR_REPEATED]
    assert S.summary(rows) == {S.TOUR_REPEATED: 2}


def test_a_tour_sharing_its_sku_keeps_it_unchanged_and_can_move_to_a_free_one():
    """The Korea case: many tours share one SKU; each gets its own, the shared one is never given to a new tour."""
    tours = {A: _t(A, "Harbour City Day", "ZQ-ICN"), B: _t(B, "Island Loop", "ZQ-ICN"), C: _t(C, "Quiet Bay")}
    holders = [tours[A], tours[B]]
    rows = S.plan_bulk([{"tour_id": A, "sku": "ZQ-ICN"}, {"tour_id": B, "sku": "ZQ-ICN-02"},
                        {"tour_id": C, "sku": "ZQ-ICN"}], tours, holders)
    assert [r.outcome for r in rows] == [S.UNCHANGED, S.SET, S.SKU_TAKEN]


# ── report ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_report_counts_missing_and_conflicts_and_filters():
    rows = [_t(A, "Harbour City Day", "ZQ-ICN", iso2="KR", country="South Korea"),
            _t(B, "Island Loop", "zq-icn", iso2="KR", country="South Korea"),
            _t(C, "Lumen Lake Walk"), _t(D, "Orrin Pass Ride", "ZQ-7")]
    out = S.build_report(rows)
    assert (out["active"], out["with_sku"], out["missing"], out["conflict_tours"], out["conflict_skus"]) == (
        4, 3, 1, 2, 1)
    assert [i["tour_id"] for i in out["items"]] == [C] and out["total"] == 1
    conflicts = S.build_report(rows, view="conflicts")
    assert [(i["name"], i["sku"], i["shared_by"]) for i in conflicts["items"]] == [
        ("Harbour City Day", "ZQ-ICN", 2), ("Island Loop", "ZQ-ICN", 2)]
    assert S.build_report(rows, view="all", country="kr")["total"] == 2
    assert [i["tour_id"] for i in S.build_report(rows, view="all", q="zq-7")["items"]] == [D]
    assert S.build_report(rows, view="all", limit=1, offset=1)["items"][0]["tour_id"] != \
        S.build_report(rows, view="all", limit=1)["items"][0]["tour_id"]


def test_report_versions_of_one_tour_are_not_a_conflict():
    rows = [_t(A, "Lumen Lake Walk", "ZQ-1", group="g"), _t(B, "Lumen Lake Walk", "ZQ-1", group="g")]
    assert S.build_report(rows)["conflict_skus"] == 0


# ── upload ────────────────────────────────────────────────────────────────────────────────────────────────────────
class _Conn:
    def __init__(self, holders=()):
        self.holders, self.asked = list(holders), []

    async def fetch(self, sql, keys):
        self.asked.append(keys)
        return [h for h in self.holders if h["sku_key"] in keys]

    async def fetchval(self, sql, *args):
        self.locked = getattr(self, "locked", []) + list(args)
        return True


@pytest.mark.asyncio
async def test_upload_refuses_a_sku_another_tour_has_and_names_the_row():
    conn = _Conn([_t(C, "Kavora Ridge Trek", "ZQ-5")])
    row = {"src_name": "Lumen Lake Walk", "sku": "zq-5", "source_tab": "Tour Data", "source_row_from": 7}
    out = await S.upload_refusal(conn, row, {})
    assert out["sku"] == "ZQ-5" and out["reason"] == "sku_shared"
    assert out["message"].startswith("Row 7 of Tour Data (\u201cLumen Lake Walk\u201d): SKU ZQ-5 is already on "
                                     "\u201cKavora Ridge Trek\u201d (Laos)")
    assert await S.upload_refusal(conn, {"src_name": "Quiet Bay", "sku": "ZQ-6"}, {}) is None
    assert await S.upload_refusal(conn, {"src_name": "Quiet Bay", "sku": " "}, {}) is None


@pytest.mark.asyncio
async def test_upload_refuses_a_sku_an_earlier_row_of_the_file_took():
    conn = _Conn()
    out = await S.upload_refusal(conn, {"src_name": "Quiet Bay", "sku": "ZQ-6"}, {"ZQ-6": "another row"})
    assert out["holder"] == "another row" and conn.asked == []


@pytest.mark.asyncio
async def test_a_new_version_keeps_the_tour_sku_when_the_sheet_has_none_or_the_same():
    conn = _Conn([_t(C, "Kavora Ridge Trek", "ZQ-5")])
    assert await S.version_sku(conn, {"src_name": "Kavora Ridge Trek", "sku": ""}, live_key="zq-5",
                               group_key=C) == ("ZQ-5", None)
    assert await S.version_sku(conn, {"src_name": "Kavora Ridge Trek", "sku": "zq-5 "}, live_key="ZQ-5",
                               group_key=C) == ("ZQ-5", None)
    assert conn.asked == []


@pytest.mark.asyncio
async def test_a_new_version_takes_a_free_sheet_sku_and_refuses_another_tours_one():
    conn = _Conn([_t(C, "Kavora Ridge Trek", "ZQ-5"), _t(D, "Lumen Lake Walk", "ZQ-7")])
    row = {"src_name": "Lumen Lake Walk", "sku": "zq-8", "source_tab": "Tour Data", "source_row_from": 4}
    assert await S.version_sku(conn, row, live_key="ZQ-7", group_key=D) == ("ZQ-8", None)
    key, refused = await S.version_sku(conn, {**row, "sku": "ZQ-5"}, live_key="ZQ-7", group_key=D)
    assert key == "ZQ-7" and refused["kept"] == "ZQ-7"
    assert refused["message"].endswith("is already on \u201cKavora Ridge Trek\u201d (Laos). The tour keeps its "
                                       "SKU ZQ-7.")
    key, refused = await S.version_sku(conn, {**row, "sku": "ZQ-5"}, live_key=None, group_key=None)
    assert key is None and refused["kept"] is None and "saved without a SKU" in refused["message"]
    # the tour's own versions are not another tour
    assert await S.version_sku(conn, {**row, "sku": "ZQ-7"}, live_key=None, group_key=D) == ("ZQ-7", None)


@pytest.mark.asyncio
async def test_preview_writes_the_tour_without_the_shared_sku_and_warns_with_the_row(monkeypatch):
    async def no_match(*_a):
        return None

    monkeypatch.setattr(up, "match_existing", no_match)

    class _Near:
        async def check(self, row):
            from services.ingestion.near_duplicate import NearDup
            return NearDup()

        def in_file(self, row):
            from services.ingestion.near_duplicate import NearDup
            return NearDup()

        def accept(self, row):
            pass

    base = {"provider": "Kavora Trails Co", "country": "Laos", "duration": "3 days", "price_raw": "From $410",
            "src_itineraries": "Day 1: Kavora.", "source_tab": "Tour Data"}
    rows = [{**base, "src_name": "Lumen Lake Walk", "sku": "ZQ-8", "source_row_from": 2},
            {**base, "src_name": "Orrin Pass Ride", "sku": "zq-8", "source_row_from": 3},
            {**base, "src_name": "Quiet Bay", "sku": "ZQ-5", "source_row_from": 4}]
    out = (await up.preview_rows(_Conn([_t(C, "Kavora Ridge Trek", "ZQ-5")]), "t", rows, {}, _Near())).as_dict()
    assert [t["sku"] for t in out["tours"]] == ["ZQ-8", None, None]
    shared = [w for w in out["warning_tours"] if w["reason"] == "sku_shared"]
    assert [(w["src_name"], w["sku"]) for w in shared] == [("Orrin Pass Ride", "ZQ-8"), ("Quiet Bay", "ZQ-5")]
    assert "Row 3 of Tour Data" in shared[0]["message"] and "Row 2 of Tour Data" in shared[0]["holder"]


# ── the photo match a SKU save queues ─────────────────────────────────────────────────────────────────────────────
def test_sku_run_marks_sources_without_link_rows_not_open():
    links = {"f1": {"drive_source_id": "s1"}}
    assert PM.unopened_sources(["s1", "s2"], links) == {"s2"}
    out = PM.summarise([], {"s1": "One", "s2": "Two", "s3": "Three"}, Counter(), {"s3"}, {"s2"})
    assert [s["stopped"] for s in out] == [None, PM.NOT_OPEN, PM.FOLDERS_MISSING]


@pytest.mark.asyncio
async def test_enqueue_rematch_queues_one_run_per_country_with_a_source(monkeypatch):
    calls = []

    async def fake_enqueue(db, kind, payload, *, match, created_by):
        calls.append((kind, payload, match, created_by))
        return "job-1", True

    import shared.jobs.coalesce as co
    monkeypatch.setattr(co, "enqueue_coalesced", fake_enqueue)

    class _Db:
        async def fetchval(self, sql, iso2):
            return {"LA": "Laos"}.get(iso2)

    out = await S.enqueue_rematch(_Db(), ["la", "LA", "TH", None])
    assert out == {"LA": "job-1", "TH": None}
    assert calls == [(PM.KIND, {"parts": ["folders"], "dry_run": False, "trigger": "sku_edit", "country": "Laos",
                                "reason": "tour SKU changed"}, {"trigger": "sku_edit", "country": "Laos"},
                      "system:sku_edit")]


@pytest.mark.asyncio
async def test_enqueue_rematch_never_fails_the_save(monkeypatch):
    class _Db:
        async def fetchval(self, sql, iso2):
            raise RuntimeError("down")

    assert await S.enqueue_rematch(_Db(), ["LA"]) == {"LA": None}


# ── routes ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_sku_write_routes_need_content_write():
    from api.core.staff_authz import CONTENT_WRITE, POLICY

    assert POLICY[("PUT", "/admin/content-workspace/tours/{tour_id}/sku")] == CONTENT_WRITE
    assert POLICY[("POST", "/admin/content-workspace/skus")] == CONTENT_WRITE


@pytest.mark.asyncio
async def test_save_route_turns_a_refusal_into_its_status_and_code(monkeypatch):
    from fastapi import HTTPException

    from api.routers import admin_content_workspace as R

    async def refuse(*_a, **_k):
        raise S.SkuError(409, S.SKU_TAKEN, "SKU ZQ-5 is already on \u201cKavora Ridge Trek\u201d",
                         {"holders": [{"tour_id": C}]})

    monkeypatch.setattr(S, "set_one", refuse)
    monkeypatch.setattr(R, "request_actor", lambda _r: "admin")

    class _Req:
        class app:
            class state:
                pool = None

    with pytest.raises(HTTPException) as e:
        await R.save_sku(A, _Req(), R.SkuSave(sku="ZQ-5"))
    assert e.value.status_code == 409 and e.value.detail["code"] == "sku_taken"
    assert e.value.headers["X-Error-Code"] == "sku_taken" and e.value.detail["holders"] == [{"tour_id": C}]


@pytest.fixture(autouse=True)
def _short_itineraries_are_enough(monkeypatch):
    """The rows here have one-line itineraries; the least number of words is tested in test_aa1490_row_checks.py."""
    monkeypatch.setattr("services.ingestion.policy.itinerary_min_words", lambda: 0)
