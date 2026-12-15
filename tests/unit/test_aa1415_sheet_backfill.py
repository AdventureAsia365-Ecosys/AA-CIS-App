"""AA-1415 item 10 (S313) — the sheet backfill fills only EMPTY source fields of matched tours from the reconciled
supplier sheet rows; a field both hold with different text is reported, never overwritten (services/ingestion/
sheet_backfill.py, POST /admin/raw-tours/sheet-backfill). Invented tours and values; no DB (fake connection), no AWS,
no model call."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.core.staff_authz import POLICY, ROLE_PERMS, MASTER_ADMIN, policy_capabilities
from api.routers.admin_pipeline import sheet_backfill as route
from api.routers.admin_pipeline import tour_detail
from services.ingestion import sheet_backfill as sb

T1 = "11111111-1111-4111-8111-111111111111"
T2 = "22222222-2222-4222-8222-222222222222"
T3 = "33333333-3333-4333-8333-333333333333"
EMPTY_ROW = {f: None for f in sb.BACKFILL_FIELDS}


def test_only_empty_fields_are_filled_and_differences_are_reported():
    current = {**EMPTY_ROW, "src_summary": "A ridge walk above Kavora.", "src_highlights": "[]", "inclusions": "",
               "country": "Laos"}
    sheet = {"src_summary": "Another summary of Kavora.", "src_highlights": "- Lumen lake\n- Kavora market",
             "inclusions": "Guide", "group_size": "2-12", "links": "https://kavora.invalid/a https://kavora.invalid/b",
             "activities": "hiking, kayak", "sku": "KV-01", "duration": "3 days", "country": "Vietnam"}
    plan = sb.plan_tour(T1, current, sheet, may_edit_price=True)
    assert plan.fills == {"src_highlights": ["Lumen lake", "Kavora market"], "inclusions": "Guide",
                          "group_size": "2-12", "links": ["https://kavora.invalid/a", "https://kavora.invalid/b"],
                          "activities": ["hiking", "kayak"], "sku": "KV-01", "duration": "3 days"}
    assert plan.differs == [{"field": "src_summary", "cis": "A ridge walk above Kavora.",
                             "sheet": "Another summary of Kavora."}]
    # the country is never a backfill field
    assert {"field": "country", "reason": "unknown"} in plan.skipped and "country" not in plan.fills


def test_same_text_is_neither_filled_nor_a_difference():
    plan = sb.plan_tour(T1, {**EMPTY_ROW, "src_highlights": json.dumps(["Lumen lake"])},
                        {"src_highlights": "• Lumen lake"})
    assert plan.same == ["src_highlights"] and not plan.fills and not plan.differs


def test_hand_edited_and_price_and_too_long_are_skipped():
    plan = sb.plan_tour(T1, EMPTY_ROW, {"exclusions": "Flights", "price_raw": "From $90",
                                        "best_time_to_go": "x" * 501}, hand_edited={"exclusions"})
    assert plan.fills == {}
    assert {s["reason"] for s in plan.skipped} == {"hand_edited", "price_withheld", "too_long"}
    assert sb.plan_tour(T1, EMPTY_ROW, {"price_raw": "From $90"}, may_edit_price=True).fills == {
        "price_raw": "From $90"}


def test_empty_sheet_values_do_nothing():
    plan = sb.plan_tour(T1, EMPTY_ROW, {"inclusions": "  ", "src_highlights": [], "sku": None, "activities": {}})
    assert not plan.fills and not plan.differs and not plan.skipped


def test_reason_fits_the_history_row():
    r = sb.reason_of({"file": "KAVORA (template)", "tab": "Tour Data", "row": 7}, 0.98765, "KV-01")
    assert r.startswith("Sheet backfill: empty fields filled from KAVORA (template) / Tour Data row 7 (KV-01)")
    assert 3 <= len(r) <= 500 and len(sb.reason_of({"file": "f" * 900}, 1.0, None)) == 500


def test_route_is_master_admin_only():
    """Role x route: the backfill writes source facts of many tours: admin and content_lead (master.admin) only."""
    assert policy_capabilities(POLICY[("POST", "/admin/raw-tours/sheet-backfill")]) == (MASTER_ADMIN,)
    allowed = {role for role, perms in ROLE_PERMS.items() if MASTER_ADMIN in perms}
    assert allowed == {"admin", "content_lead"}


class _Conn:
    """A fake connection: three raw tours, no revisions, no drafts."""

    def __init__(self, rows):
        self.rows = rows
        self.updates: list = []

    def transaction(self):
        conn = self

        class _Tr:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *a):
                return False
        return _Tr()

    async def fetchrow(self, sql, tour_id):
        row = self.rows.get(tour_id)
        return dict(row) if row else None

    async def fetch(self, sql, *a):
        return []

    async def fetchval(self, sql, *a):
        return "2026-12-15T00:00:00Z" if "now()" in sql else None

    async def execute(self, sql, *args):
        self.updates.append((sql, args))


class _Pool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        conn = self.conn

        class _Acq:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *a):
                return False
        return _Acq()


def _request(pool):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool)), headers={}, scope={"state": {}})


def _run(conn, body, refusals=None, max_items=200):
    refusals = refusals or {}

    async def refusal(_c, tid):
        return refusals.get(tid)
    revision = AsyncMock(return_value=4)
    audit = AsyncMock()
    fanout = AsyncMock()
    with patch.object(route, "verify_admin_secret", lambda _s: None), \
            patch.object(route, "_sb_refusal", refusal), \
            patch.object(route, "write_audit_log", audit), \
            patch.object(tour_detail, "record_raw_revision", revision), \
            patch.object(tour_detail, "_source_fanout_raw", fanout), \
            patch.object(route.sb_policy, "backfill_min_score", return_value=0.95), \
            patch.object(route.sb_policy, "backfill_max_items", return_value=max_items):
        req = route.SheetBackfillRequest(**body)
        out = asyncio.run(route.raw_tours_sheet_backfill(req, _request(_Pool(conn)), "s"))
    return out, revision, audit, fanout


ROWS = {
    T1: {"tour_id": T1, "country": "Laos", "src_name": "Zephyr Ridge Trek", **EMPTY_ROW,
         "src_summary": "A ridge walk."},
    T2: {"tour_id": T2, "country": "Bhutan", "src_name": "Orrin Valley Walk", **EMPTY_ROW},
    T3: {"tour_id": T3, "country": "Laos", "src_name": "Lumen Lake Loop", **EMPTY_ROW},
}
ITEMS = [
    {"tour_id": T1, "score": 1.0, "sheet_key": "KV-01", "source": {"file": "KAVORA", "tab": "Tour Data", "row": 2},
     "fields": {"src_summary": "Other text.", "inclusions": "Guide", "best_time_to_go": "Oct - Apr"}},
    {"tour_id": T2, "score": 0.8, "sheet_key": "KV-02", "fields": {"inclusions": "Boat"}},
    {"tour_id": T3, "score": 0.97, "sheet_key": "KV-03", "fields": {"inclusions": "Bikes"}},
]


def test_route_dry_run_writes_nothing_and_counts_per_country_and_field():
    conn = _Conn(ROWS)
    out, revision, audit, fanout = _run(conn, {"items": ITEMS}, refusals={T3: "hand_made"})
    assert out["dry_run"] is True and not conn.updates and not revision.await_count and not audit.await_count
    assert not fanout.await_count
    assert out["totals"] == {"tours_filled": 1, "fields_filled": 2, "differs": 1, "low_confidence": 1, "skipped": 1}
    assert out["per_country"] == {"Laos": {"tours": 1, "fields": {"inclusions": 1, "best_time_to_go": 1},
                                           "differs": 1}}
    assert out["low_confidence"] == [{"tour_id": T2, "sheet_key": "KV-02", "score": 0.8}]
    assert out["skipped"] == [{"tour_id": T3, "sheet_key": "KV-03", "reason": "hand_made"}]
    assert out["differs"][0]["field"] == "src_summary" and out["written"] == []


def test_route_apply_writes_empty_fields_with_history_audit_and_fanout():
    conn = _Conn(ROWS)
    out, revision, audit, fanout = _run(conn, {"items": ITEMS, "apply": True}, refusals={T3: "open_draft"})
    assert out["dry_run"] is False
    assert len(conn.updates) == 1
    sql, args = conn.updates[0]
    assert sql.startswith("UPDATE silver_aa_internal.raw_tours SET inclusions = $1, best_time_to_go = $2 ")
    assert "src_summary" not in sql and args == ("Guide", "Oct - Apr", T1)
    kw = revision.await_args.kwargs
    assert kw["source"] == "excel_merge" and kw["resolutions"] == {"inclusions": "incoming",
                                                                   "best_time_to_go": "incoming"}
    assert kw["before"] == {"inclusions": None, "best_time_to_go": None}
    assert audit.await_args.kwargs["action"] == "raw_tour.sheet_backfill"
    # the score is the caller's (advisory): the audit row keeps it next to the threshold in force
    details = audit.await_args.kwargs["details"]
    assert (details["score"], details["score_from"], details["min_score"]) == (1.0, "request", 0.95)
    assert fanout.await_count == 1 and out["written"] == [{"tour_id": T1, "fields": ["best_time_to_go", "inclusions"],
                                                          "revision_num": 4}]


@pytest.mark.parametrize("score", [-0.1, 1.5])
def test_a_score_outside_zero_to_one_is_refused(score):
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        route.SheetBackfillItem(tour_id=T1, score=score)


def test_route_refuses_a_bad_tour_id():
    with pytest.raises(Exception) as e:
        _run(_Conn(ROWS), {"items": [{"tour_id": "not-a-uuid", "score": 1.0, "fields": {}}]})
    assert getattr(e.value, "status_code", None) == 422


class _NoReadConn(_Conn):
    """A connection the route must not touch."""

    async def fetchrow(self, sql, tour_id):
        raise AssertionError("read before the size check")


def test_a_body_over_the_item_cap_is_refused_before_any_read():
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        _run(_NoReadConn(ROWS), {"items": ITEMS, "apply": True}, max_items=2)
    assert e.value.status_code == 422
    assert e.value.detail == {"code": "too_many_items", "items": 3, "max_items": 2}


def test_a_body_at_the_item_cap_is_accepted():
    out, *_ = _run(_Conn(ROWS), {"items": ITEMS}, max_items=3)
    assert out["dry_run"] is True and out["totals"]["tours_filled"] == 2
