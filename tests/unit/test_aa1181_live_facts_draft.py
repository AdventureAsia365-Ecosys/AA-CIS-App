"""AA-1181 slice (d) (S299): the facts draft of a published hand-made tour, the parts that need no database — how a
workspace draft is told from a sheet draft, the overlay the editor reads, the stale check, the diff (served columns,
then the image picks), the save rules (a new draft, an update, an unchanged save, a save back to the live values), the
order of the publish checks (the two-person gate with every writer before anything else is read), the routes that
branch between a sheet and a workspace draft, and that the frontend diff list matches the module's. The database side
is tests/integration/test_aa1181_live_facts_draft_pg.py. Invented names only."""
import asyncio
import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from api.routers.admin_pipeline import fact_drafts as fdr
from services.content_workspace import facts_draft as FD
from services.content_workspace import store

TOUR = "00000000-0000-4000-8000-00000000d1d1"
ROOT = Path(__file__).resolve().parents[2]
LIVE_FACTS = {"v": 1, "name": "Zz Delta", "days": [{"title": "A", "photos": ["p-1"]}], "exclusions": ["Drinks"],
              "saved_at": "2026-11-30T00:00:00+00:00"}


def _run(coro):
    return asyncio.run(coro)


def _row(**over):
    row = {"tour_id": TOUR, "entry_origin": "manual", "source_status": "active", "deleted_at": None,
           "master_status": "active", "master_deleted_at": None, "src_name": "Zz Delta", "exclusions": "Drinks",
           "country": "Vietnam", "country_iso2": "VN", "provider": "Zz Journeys", "supplier_id": "s-1",
           "manual_facts": json.dumps(LIVE_FACTS)}
    row.update(over)
    return row


def _draft(*, after_facts=None, fields=("exclusions", "manual_facts"), before=None, **after_over):
    facts = after_facts or {**LIVE_FACTS, "exclusions": ["Drinks", "Tips"], "cover_photo": "p-9",
                            "saved_at": "2026-11-30T01:00:00+00:00"}
    after = {"src_name": "Zz Delta", "exclusions": "Drinks\nTips", "country": "Laos", "provider": "Zz Journeys",
             "supplier_id": "s-1", "manual_facts": facts, **after_over}
    b = before if before is not None else {"exclusions": "Drinks",
                                          "manual_facts": {k: v for k, v in LIVE_FACTS.items() if k != "saved_at"}}
    return {"id": 4, "tour_id": TOUR, "staging_id": None, "fields": list(fields), "before": json.dumps(b),
            "after": json.dumps(after), "author": "admin:a", "reason": "zz the supplier changed", "created_at": None}


def test_a_workspace_draft_is_told_from_a_sheet_draft_by_its_form():
    assert FD.is_workspace(_draft())
    sheet = {**_draft(), "after": json.dumps({"exclusions": "Drinks, tips"})}
    assert not FD.is_workspace(sheet) and not FD.is_workspace(None)


def test_the_overlay_is_the_tour_once_the_draft_is_published():
    row = FD.overlay(_row(), _draft(fields=("exclusions", "country", "manual_facts")))
    assert row["exclusions"] == "Drinks\nTips" and row["country"] == "Laos" and row["country_iso2"] == "LA"
    assert json.loads(row["manual_facts"])["cover_photo"] == "p-9"
    assert row["master_status"] == "active"           # the state stays the live tour's


def test_the_overlay_takes_only_the_drafts_own_columns_so_a_supplier_link_made_since_is_kept():
    """A supplier linked (supplier-links report) while a draft that does not change the supplier waits: the editor
    shows the new link, a save keeps it and the publish never writes the draft's old copy back."""
    d = _draft(supplier_id="s-old", provider="Zz Old Co")          # the target copies the supplier of its save time
    row = FD.overlay(_row(supplier_id="s-new", provider="Zz New Co"), d)
    assert (row["supplier_id"], row["provider"], row["country"], row["country_iso2"]) == (
        "s-new", "Zz New Co", "Vietnam", "VN")
    assert row["exclusions"] == "Drinks\nTips"
    assert FD._own(d) == {"exclusions": "Drinks\nTips"}


def test_the_stale_check_compares_the_live_values_with_the_drafts_base():
    assert FD.stale(_row(), _draft()) == []
    # the save stamp of the live form is not a change; another writer's change is
    assert FD.stale(_row(manual_facts=json.dumps({**LIVE_FACTS, "saved_at": "later"})), _draft()) == []
    assert FD.stale(_row(exclusions="Drinks\nPorter"), _draft()) == ["exclusions"]


def test_the_diff_lists_the_changed_columns_then_the_image_picks():
    diff = FD.diff(_row(), _draft())
    assert [(d["field"], d.get("day")) for d in diff] == [("exclusions", None), ("cover_photo", None)]
    assert diff[0]["before"] == "Drinks" and diff[0]["after"] == "Drinks\nTips" and not diff[0]["stale"]
    assert diff[1]["before"] is None and diff[1]["after"] == "p-9"
    more = {**LIVE_FACTS, "days": [{"title": "A", "photos": ["p-1", "p-2"]}, {"title": "B", "photos": ["p-3"]}]}
    days = [d for d in FD.diff(_row(), _draft(after_facts=more)) if d["field"] == "day_photos"]
    assert [(d["day"], d["before"], d["after"]) for d in days] == [(1, ["p-1"], ["p-1", "p-2"]), (2, [], ["p-3"])]


class _SaveConn:
    def __init__(self, sheet_open=False):
        self.calls, self.sheet_open = [], sheet_open

    async def fetchval(self, sql, *args):
        if "SELECT 1 AS open" in sql:
            return 1 if self.sheet_open else None
        self.calls.append(("fetchval", sql, args))
        return 11

    async def execute(self, sql, *args):
        self.calls.append(("execute", sql, args))


def _plan(changed=("exclusions", "manual_facts")):
    cols = {"src_name": "Zz Delta", "exclusions": "Drinks\nTips", "country": "Vietnam", "provider": "Zz Journeys"}
    return cols, "s-1", list(changed), {"exclusions": "Drinks"}, {"exclusions": "Drinks\nTips"}


def _save(conn, d, *, stored, plan):
    with patch.object(FD, "write_audit_log", AsyncMock()) as audit:
        out = _run(FD.save(conn, _row(), d, stored=stored, plan=plan, reason="zz why", actor="admin:b",
                           now="2026-11-30T02:00:00+00:00"))
    return out, audit


def test_a_first_save_opens_the_draft_and_writes_nothing_served():
    conn = _SaveConn()
    stored = {**LIVE_FACTS, "exclusions": ["Drinks", "Tips"]}
    out, audit = _save(conn, None, stored=stored, plan=_plan())
    assert out == {"tour_id": TOUR, "saved": True, "saved_at": "2026-11-30T02:00:00+00:00",
                   "fields": ["exclusions", "manual_facts"], "draft": True, "fact_draft_id": 11}
    (kind, sql, args), = conn.calls
    assert kind == "fetchval" and "INSERT INTO silver_aa_internal.raw_tour_fact_draft" in sql
    assert not any("raw_tours" in c[1] and "UPDATE" in c[1] for c in conn.calls)
    after = json.loads(args[3])
    assert after["manual_facts"]["saved_at"] == "2026-11-30T02:00:00+00:00" and after["supplier_id"] == "s-1"
    assert audit.await_args.kwargs["action"] == FD.SAVED and audit.await_args.kwargs["actor"] == "admin:b"
    changes = audit.await_args.kwargs["details"]["changes"]          # what this save changed, with the new values
    assert changes["exclusions"] == "Drinks\nTips" and changes["manual_facts"]["exclusions"] == ["Drinks", "Tips"]


def test_a_legacy_sheet_draft_on_the_tour_is_a_clear_409_not_a_500():
    with pytest.raises(store.WorkspaceError) as e:
        _save(_SaveConn(sheet_open=True), None, stored={**LIVE_FACTS, "exclusions": ["Drinks", "Tips"]}, plan=_plan())
    assert (e.value.status, e.value.code) == (409, "fact_draft_open") and "tour drawer" in e.value.message


def test_a_later_save_updates_the_draft_and_keeps_its_base():
    conn = _SaveConn()
    d = _draft(before={"exclusions": "Drinks (old base)"})
    cols, sup, changed, live, new = _plan()
    plan = ({**cols, "exclusions": "Drinks\nVisa"}, sup, changed, live, new)
    out, audit = _save(conn, d, stored={**LIVE_FACTS, "exclusions": ["Drinks", "Visa"]}, plan=plan)
    (kind, sql, args), = conn.calls
    # against the draft before this save: the exclusions changed again, the supplier did not
    assert set(audit.await_args.kwargs["details"]["changes"]) == {"exclusions", "manual_facts"}
    assert kind == "execute" and "UPDATE silver_aa_internal.raw_tour_fact_draft" in sql and args[0] == 4
    assert json.loads(args[2]) == {"exclusions": "Drinks (old base)"}       # the base the draft was made from
    assert out["fact_draft_id"] == 4


def test_the_same_form_again_changes_nothing_and_a_save_back_to_live_closes_the_draft():
    d = _draft()
    conn = _SaveConn()
    out, audit = _save(conn, d, stored=FD.facts_of(d), plan=_plan())
    assert out["saved"] is False and conn.calls == [] and not audit.await_count
    conn = _SaveConn()
    out, audit = _save(conn, d, stored=dict(LIVE_FACTS), plan=_plan(changed=()))
    assert out["saved"] and out["draft"] is False and out["saved_at"] == LIVE_FACTS["saved_at"]
    assert "status = $2" in conn.calls[0][1] and conn.calls[0][2][1] == "discarded"
    assert audit.await_args.kwargs["action"] == FD.DISCARDED
    conn = _SaveConn()
    out, _ = _save(conn, None, stored=dict(LIVE_FACTS), plan=_plan(changed=()))
    assert out["saved"] is False and conn.calls == []


class _CheckConn:
    async def fetch(self, sql, *args):
        assert args == (FD.SAVED, TOUR, "4")
        return [{"actor": "admin:c"}]


def test_the_publish_gate_counts_every_writer_before_anything_else():
    seen = []

    async def gate(conn, editors):
        seen.append(editors)
        raise HTTPException(status_code=403, detail={"code": "same_person"})
    with patch.object(store, "_refuse_incomplete_live", AsyncMock()) as req:
        with pytest.raises(HTTPException):
            _run(FD._publish_checks(None, _CheckConn(), _row(exclusions="stale"), _draft(), gate, None))
    assert seen == [["admin:a", "admin:c"]] and not req.await_count


V1 = "2026-11-30T01:00:00+00:00"     # the default draft's version (its form's save stamp)


@pytest.mark.parametrize("row, version, code", [
    (None, V1, "not_hand_made"), (_row(entry_origin="sheet"), V1, "not_hand_made"),
    (_row(), None, "expected_version_required"), (_row(), "2026-11-30T00:30:00+00:00", "fact_draft_changed"),
    (_row(deleted_at="x"), V1, "tour_retired"), (_row(exclusions="Drinks\nPorter"), V1, "fact_draft_stale")])
def test_the_publish_refusals(row, version, code):
    with patch.object(store, "_refuse_incomplete_live", AsyncMock()), \
            patch.object(store.policy, "limits", AsyncMock()):
        with pytest.raises(store.WorkspaceError) as e:
            _run(FD._publish_checks(None, _CheckConn(), row, _draft(), AsyncMock(), version))
    assert e.value.code == code
    if code == "fact_draft_changed":
        assert e.value.extra == {"version": V1}


def test_a_complete_fresh_draft_passes_to_the_required_list_of_its_own_facts():
    with patch.object(store, "_refuse_incomplete_live", AsyncMock()) as req, \
            patch.object(store.policy, "limits", AsyncMock(return_value="lim")):
        wrote = _run(FD._publish_checks("pool", _CheckConn(), _row(), _draft(), AsyncMock(), V1))
    assert wrote == ["admin:a", "admin:c"]
    args = req.await_args.args
    # the draft's facts; the country and supplier are the live ones (the draft does not change them)
    assert args[3]["exclusions"] == ["Drinks", "Tips"] and args[4:] == ("Vietnam", "s-1", "lim")


def test_the_routes_send_a_workspace_draft_to_the_workspace_and_a_sheet_draft_to_the_sheet_path():
    d = _draft()
    # AA-1407 PR 3: the draft also carries its send mark and send problem (read on their own, not the subject here)
    with patch.object(fdr.cw_draft, "describe", AsyncMock(return_value={"kind": "workspace"})) as desc, \
            patch.object(fdr.send_marks, "view", AsyncMock(return_value=None)), \
            patch.object(fdr, "key_is_hand_made", AsyncMock(return_value=False)):
        conn = SimpleNamespace(fetchrow=AsyncMock(return_value=_row()))
        assert _run(fdr._fd_draft_out(conn, TOUR, d, {})) == {"kind": "workspace", "sent_for_approval": None,
                                                             "send_problem": None}
        assert desc.await_count == 1
        sheet = {**d, "after": json.dumps({"exclusions": "Drinks, tips"}),
                 "before": json.dumps({"exclusions": "Drinks"}), "fields": ["exclusions"], "resolutions": "{}",
                 "staging_id": "st-1"}
        out = _run(fdr._fd_draft_out(None, TOUR, sheet, {"exclusions": "Drinks"}))
        assert out["kind"] == "sheet" and out["fields"][0]["after"] == "Drinks, tips"
        assert _run(fdr._fd_draft_out(None, TOUR, None, {})) is None


def test_a_workspace_refusal_keeps_its_code_on_the_http_answer():
    async def _refuse(*_a, **_k):
        raise store.WorkspaceError(409, "fact_draft_stale", "zz", {"fields": ["exclusions"]})
    req = SimpleNamespace(headers={}, scope={})
    with patch.object(fdr.cw_draft, "publish", _refuse), \
            patch.object(fdr.send_marks, "publish_note", AsyncMock(return_value=None)):
        with pytest.raises(HTTPException) as e:
            _run(fdr._publish_workspace(None, None, req, TOUR, _draft()))
    assert e.value.status_code == 409 and e.value.headers["X-Error-Code"] == "fact_draft_stale"
    assert e.value.detail == {"code": "fact_draft_stale", "message": "zz", "fields": ["exclusions"]}


def test_the_frontend_diff_list_matches_the_module():
    text = (ROOT / "frontend" / "lib" / "contentWorkspace.ts").read_text()
    block = re.search(r"DRAFT_TEXT_FIELDS = \[(.*?)\] as const", text, re.S).group(1)
    assert tuple(re.findall(r'"([a-z_]+)"', block)) == FD.DIFF_COLS


def test_reviewed_draft_rows_do_not_count_as_unreviewed_facts_writers():
    """A history row of a publish is reviewed only when the publisher was not one of the draft's editors (the publish
    audit row names both); a draft one of its editors published counts every editor."""
    sql = store._FACTS_EDITORS_SQL
    assert FD.REVIEWED_SQL in sql and "a.details ->> 'revision_num' = r.revision_num::text" in sql
    assert "NOT (COALESCE(a.details -> 'editors', '[]'::jsonb) ? a.actor)" in sql
    assert "a.details -> 'editors' ? a.actor" in FD._SELF_PUBLISHED_SQL


def test_the_country_route_refuses_a_hand_made_tour():
    from api.routers.admin_pipeline import tour_detail as td

    with pytest.raises(HTTPException) as e:
        td._refuse_hand_made({"entry_origin_probe": "manual"}, ["country"])
    assert e.value.detail["code"] == "manual_tour_use_workspace"
    td._refuse_hand_made({"entry_origin_probe": None}, ["country"])         # a sheet tour passes
