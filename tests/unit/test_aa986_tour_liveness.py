"""AA-986 L1 — one "tour is served" rule: live Master AND live source.

Unit level (no DB):
  * shared/tour_liveness.py fragments are the predicates CIS 271 writes into acp_contract.v_active_tour_atoms, and
    the two former hand copies (subject_seed._MEMBERS_SQL, route_guard._TRIP_MEMBER_SQL) use them;
  * migration 271 hygiene (one BEGIN/COMMIT, self-registers, explicit column list, the Infra copy when present);
  * process_export refuses a trashed / superseded source before any publish write, and moves the version
    approved → hitl; the S1 auto-export logs that as a warning and files a dismissed review;
  * approve_review returns 409 source_not_live for a pending review whose source is not live, and keeps the old
    answers (re-validation gate, already processed) otherwise;
  * _enqueue_review files a dead-source review as 'dismissed'; the admin review list hides pending dead-source rows.
The behaviour on a real database is in tests/integration/test_aa986_migration_271.py.
"""
import asyncio
import os
import re
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from shared import tour_liveness as tl


@pytest.fixture(autouse=True)
def _aa986_plain_publish(plain_publish):
    """AA-986 L2: process_export publishes through services.tour_lifecycle (tests/unit/conftest.py plain_publish)."""


ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
MIGRATION = os.path.join(ROOT, "api", "migrations", "271_v_active_tour_atoms_live_source.sql")
INFRA_COPY = os.path.join(ROOT, "..", "..", "infra", "AA-CIS-Infra", "db", "migrations", "cis",
                          "271_v_active_tour_atoms_live_source.sql")
TOUR = "33333333-3333-3333-3333-333333333333"
GCID = "22222222-2222-2222-2222-222222222222"
REVIEW_ID = "44444444-4444-4444-4444-444444444444"


def _sql():
    with open(MIGRATION) as f:
        return f.read()


def _view_body():
    body = re.search(r"CREATE OR REPLACE VIEW acp_contract\.v_active_tour_atoms AS(.*?);", _sql(), re.S).group(1)
    return " ".join(body.split())


# ── the rule, in one place ──────────────────────────────────────────────────────────────────────────────────────────

def test_view_uses_the_shared_predicates():
    body = _view_body()
    assert tl.live_master_sql("pt") in body
    assert tl.live_source_sql("rt") in body
    assert "JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id" in body
    assert "LEFT JOIN" not in body                       # inner join: a missing source row is not served
    assert "WHERE NOT ta.deleted AND NOT ta.is_empty_marker" in body


def test_view_keeps_its_24_columns_in_order():
    cols = re.search(r"SELECT (.*?) FROM acp_contract\.tour_atoms ta", _view_body()).group(1)
    names = [c.strip().removeprefix("ta.") for c in cols.split(",")]
    assert names == ["atom_id", "tour_id", "owner_scope", "text", "activity_type", "emotional_hook",
                     "visual_potential", "persona_fit", "season_note", "media", "starred", "deleted", "usage_log",
                     "cooldown_until", "human_seam_notes", "weight", "created_at", "updated_at", "source_hash",
                     "is_empty_marker", "itinerary_day", "place", "action", "evidence"]
    # guard 1 checks the same list against the live view
    assert all(n in _sql().split("expected  text :=")[1].split(";")[0] for n in names)


def test_former_hand_copies_use_the_shared_joins():
    from services.acp_shared import route_guard, subject_seed
    joins = tl.served_tour_joins_sql("ta.tour_id")
    for sql in (subject_seed._MEMBERS_SQL, route_guard._TRIP_MEMBER_SQL):
        assert joins in sql
        assert "LEFT JOIN silver_aa_internal.raw_tours" not in sql


def test_served_joins_are_the_catalog_rule():
    joins = " ".join(tl.served_tour_joins_sql("x.tour_id").split())
    assert joins == ("JOIN gold_aa_internal.published_tours pt ON pt.tour_id = x.tour_id AND "
                     "pt.master_status = 'active' AND pt.deleted_at IS NULL "
                     "JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id AND "
                     "rt.source_status = 'active' AND rt.deleted_at IS NULL")
    assert tl.live_source_exists_sql("rq.tour_id") == (
        "EXISTS (SELECT 1 FROM silver_aa_internal.raw_tours rt_live WHERE rt_live.tour_id = rq.tour_id "
        "AND rt_live.source_status = 'active' AND rt_live.deleted_at IS NULL)")


# ── migration hygiene ───────────────────────────────────────────────────────────────────────────────────────────────

def test_migration_is_one_transaction_and_self_registers():
    sql = _sql()
    code = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    assert code.count("BEGIN;") == 1 and code.rstrip().endswith("COMMIT;")
    assert "VALUES ('271'" in code and "ON CONFLICT (version) DO NOTHING" in code
    assert "SET ROLE" not in code.upper().replace("SET LOCAL LOCK_TIMEOUT", "")
    assert "DROP " not in code.upper()                   # CREATE OR REPLACE only: owner and grants stay
    assert "GRANT " not in code.upper() and "REVOKE " not in code.upper()


def test_infra_copy_is_byte_identical_when_checked_out_side_by_side():
    if not os.path.exists(INFRA_COPY):
        pytest.skip("AA-CIS-Infra copy not next to this checkout (CI checks out one repo)")
    with open(INFRA_COPY) as f:
        assert f.read() == _sql()


# ── source state + message ──────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("state, live, reason", [
    (tl.SourceState(TOUR, True, "active", None), True, "live"),
    (tl.SourceState(TOUR, True, "trashed", datetime(2026, 10, 23, tzinfo=timezone.utc)), False, "trashed"),
    (tl.SourceState(TOUR, True, "superseded", None), False, "superseded"),
    (tl.SourceState(TOUR, True, "active", datetime(2026, 10, 23, tzinfo=timezone.utc)), False, "deleted"),
    (tl.SourceState(TOUR, False), False, "missing"),
])
def test_source_state(state, live, reason):
    assert state.live is live and state.reason == reason


def test_message_starts_with_the_code_and_says_what_to_do():
    msg = tl.source_not_live_message(tl.SourceState(TOUR, True, "superseded", None), "approve this review")
    assert msg.startswith("source_not_live: cannot approve this review")
    assert "superseded" in msg and "newer version" in msg
    msg = tl.source_not_live_message(tl.SourceState(TOUR, True, "trashed", None), "approve this review")
    assert "trashed" in msg and "Restore" in msg
    err = tl.SourceNotLiveError(tl.SourceState(TOUR, True, "trashed", None))
    assert isinstance(err, ValueError) and err.code == "source_not_live" and str(err).startswith("source_not_live")


def test_source_state_reads_the_row():
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(return_value={"source_status": "trashed", "deleted_at": datetime(2026, 10, 1)})
    st = asyncio.run(tl.source_state(conn, TOUR))
    assert st.exists and not st.live and st.reason == "trashed"
    conn.fetchrow = AsyncMock(return_value=None)
    assert asyncio.run(tl.source_state(conn, TOUR)).reason == "missing"


# ── process_export ──────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def _db_url(monkeypatch):
    monkeypatch.delenv("SECRET_DB_ARN", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test/test")
    monkeypatch.delenv("TENANT_SLUG", raising=False)


def _gc_row(source_status, deleted_at=None):
    return {"id": GCID, "tour_id": TOUR, "tenant_id": GCID, "batch_id": None, "aa_name": "T",
            "aa_highlights": "[]", "seo_keywords_used": "[]", "og_tags": "{}", "quality_score_id": None,
            "quality_score": 9.0, "country": "Vietnam", "duration": "5 days",
            "src_source_status": source_status, "src_deleted_at": deleted_at}


@pytest.mark.parametrize("status, deleted_at", [("trashed", datetime(2026, 10, 23)), ("superseded", None),
                                                ("active", datetime(2026, 10, 23))])
def test_process_export_refuses_a_dead_source_before_any_write(_db_url, status, deleted_at):
    from services.export import handler
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(side_effect=[_gc_row(status, deleted_at)])
    conn.execute = AsyncMock()
    conn.close = AsyncMock()
    with patch("services.export.handler.asyncpg.connect", AsyncMock(return_value=conn)), \
         patch("services.jobs.a3_atomize_job.enqueue_a3_atomize", AsyncMock()) as atomize:
        with pytest.raises(tl.SourceNotLiveError):
            asyncio.run(handler.process_export(GCID))
    assert conn.fetchrow.await_count == 1                # no INSERT INTO published_tours
    # The one write: the version leaves 'approved' (no "approved without a Master" left behind); no
    # pipeline_status / review_queue write.
    conn.execute.assert_awaited_once()
    demote = " ".join(conn.execute.await_args.args[0].split())
    assert demote == ("UPDATE silver_aa_internal.generated_content SET status = 'hitl' "
                      "WHERE id = $1::uuid AND status = 'approved'")
    assert conn.execute.await_args.args[1] == GCID
    atomize.assert_not_called()
    conn.close.assert_awaited_once()
    sql = conn.fetchrow.await_args_list[0].args[0]
    assert "rt.source_status::text AS src_source_status" in sql and "rt.deleted_at AS src_deleted_at" in sql


def test_process_export_publishes_a_live_source(_db_url):
    from services.export import handler
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(side_effect=[_gc_row("active"), {"id": GCID}])
    conn.execute = AsyncMock()
    conn.close = AsyncMock()
    with patch("services.export.handler.asyncpg.connect", AsyncMock(return_value=conn)), \
         patch("services.jobs.a3_atomize_job.enqueue_a3_atomize", AsyncMock()):
        out = asyncio.run(handler.process_export(GCID))
    assert out["status"] == "exported"
    insert = conn.fetchrow.await_args_list[1].args
    assert "INSERT INTO gold_aa_internal.published_tours" in insert[0]


def test_process_export_treats_the_services_locked_refusal_like_its_own(_db_url, monkeypatch):
    """AA-986 L2 review: the source is retired between process_export's read and the publish. The service re-checks
    it under FOR SHARE and answers 409 source_not_live; process_export then does exactly its L1 refusal (version
    approved → hitl, SourceNotLiveError with the state read after the lock), and never reaches the atomize step."""
    from services.export import handler
    from services.tour_lifecycle import LifecycleError

    async def _refused(conn, data, *, tenant_slug="aa_internal", actor="pipeline"):
        raise LifecycleError(409, "source_not_live", "cannot publish to Master Content: the source tour was deleted")

    monkeypatch.setattr("services.tour_lifecycle.publish", _refused)
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(side_effect=[_gc_row("active"),
                                           {"source_status": "trashed", "deleted_at": datetime(2026, 10, 23)}])
    conn.execute = AsyncMock()
    conn.close = AsyncMock()
    with patch("services.export.handler.asyncpg.connect", AsyncMock(return_value=conn)), \
         patch("services.jobs.a3_atomize_job.enqueue_a3_atomize", AsyncMock()) as atomize:
        with pytest.raises(tl.SourceNotLiveError) as e:
            asyncio.run(handler.process_export(GCID))
    assert e.value.state.reason == "trashed"
    conn.execute.assert_awaited_once()
    demote = " ".join(conn.execute.await_args.args[0].split())
    assert demote == ("UPDATE silver_aa_internal.generated_content SET status = 'hitl' "
                      "WHERE id = $1::uuid AND status = 'approved'")
    atomize.assert_not_called()
    conn.close.assert_awaited_once()


def test_process_export_lets_other_lifecycle_errors_through(_db_url, monkeypatch):
    from services.export import handler
    from services.tour_lifecycle import LifecycleError

    async def _refused(conn, data, *, tenant_slug="aa_internal", actor="pipeline"):
        raise LifecycleError(409, "something_else", "x")

    monkeypatch.setattr("services.tour_lifecycle.publish", _refused)
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(side_effect=[_gc_row("active")])
    conn.execute = AsyncMock()
    conn.close = AsyncMock()
    with patch("services.export.handler.asyncpg.connect", AsyncMock(return_value=conn)):
        with pytest.raises(LifecycleError):
            asyncio.run(handler.process_export(GCID))
    conn.execute.assert_not_awaited()


# ── approve_review ──────────────────────────────────────────────────────────────────────────────────────────────────

def _request(conn):
    pool = MagicMock()
    acq = MagicMock()
    acq.__aenter__ = AsyncMock(return_value=conn)
    acq.__aexit__ = AsyncMock(return_value=False)
    pool.acquire.return_value = acq
    req = MagicMock()
    req.app.state.pool = pool
    # AA-1429: a role that publishes. A bare MagicMock header is an unknown staff role without content.publish,
    # which now sends for approval (403 approval_required) before the behaviour under test.
    req.headers = {"x-admin-role": "content_lead"}
    return req


# S271 W0: the approve gate reads the stored version first (v1_pipeline._APPROVE_GATE_SQL). None = the review is not
# pending on a live source (the claim then answers as before); _GATE_CLEAN = a version that passes the publish checks.
_GATE_CLEAN = {"generated_content_id": GCID, "human_edited": False, "fix_pass_applied": False,
               "metadata": '{"grounding": {"found": 0, "violations": []}}', "score_overall": 9.5,
               "failure_codes": "[]", "brand_audit_status": "pass", "brand_audit_codes": "[]"}


def _approve(conn):
    from api.routers import v1_pipeline
    with patch("services.export.handler.process_export", new=AsyncMock()) as export:
        try:
            return asyncio.run(v1_pipeline.approve_review(REVIEW_ID, _request(conn), None)), export
        except HTTPException as e:
            return e, export


@pytest.mark.parametrize("status", ["trashed", "superseded"])
def test_approve_on_a_dead_source_is_409_source_not_live(status):
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(side_effect=[
        None,                                            # S271 W0 gate: not pending on a live source
        None,                                            # claim: the live-source condition fails
        {"tour_id": TOUR, "blocked": False},             # still pending
        {"source_status": status, "deleted_at": None},   # source_state
    ])
    out, export = _approve(conn)
    assert isinstance(out, HTTPException) and out.status_code == 409
    assert out.detail.startswith("source_not_live: cannot approve this review")
    assert out.headers == {"X-Error-Code": "source_not_live"}
    export.assert_not_called()
    conn.execute.assert_not_called()                     # generated_content not flipped to approved
    claim = conn.fetchrow.await_args_list[1].args[0]
    assert tl.live_source_exists_sql("rq.tour_id") in claim


def test_approve_keeps_the_revalidation_answer_on_a_live_source():
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(side_effect=[
        None, None, {"tour_id": TOUR, "blocked": True}, {"source_status": "active", "deleted_at": None}])
    out, _ = _approve(conn)
    assert out.status_code == 409 and "re-validation" in out.detail


def test_approve_already_processed_is_unchanged():
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(side_effect=[None, None, None])
    out, _ = _approve(conn)
    assert out.status_code == 409 and out.detail == "Review already processed or not found"


def test_approve_on_a_live_source_exports():
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(side_effect=[_GATE_CLEAN, {"generated_content_id": GCID, "step_fn_task_token": None}])
    conn.execute = AsyncMock(return_value="UPDATE 1")
    out, export = _approve(conn)
    assert out["status"] == "approved" and out["exported"] is True
    export.assert_awaited_once_with(GCID, contract_exit="approve", lock_by="admin",
                                    atomize_created_by="admin:review_approve")


def test_approve_trash_between_claim_and_export_dismisses_and_409s():
    from api.routers import v1_pipeline
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(side_effect=[_GATE_CLEAN, {"generated_content_id": GCID, "step_fn_task_token": None}])
    conn.execute = AsyncMock(return_value="UPDATE 1")
    err = tl.SourceNotLiveError(tl.SourceState(TOUR, True, "trashed", None))
    with patch("services.export.handler.process_export", new=AsyncMock(side_effect=err)):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(v1_pipeline.approve_review(REVIEW_ID, _request(conn), None))
    assert exc.value.status_code == 409 and exc.value.detail.startswith("source_not_live: cannot approve")
    assert exc.value.headers == {"X-Error-Code": "source_not_live"}
    close = conn.execute.await_args_list[-1].args       # the claimed review is closed, not left 'approved'
    assert "SET review_status = 'dismissed'" in close[0] and "review_status = 'approved'" in close[0]
    assert close[1] == REVIEW_ID


def test_s1_auto_export_treats_a_dead_source_as_a_warning_and_files_a_dismissed_review():
    import inspect
    from api.routers import admin_pipeline
    src = inspect.getsource(admin_pipeline._auto_publish)   # AA-1146: the S1 auto publish, out of _execute_run_tour
    refused = src.index("except SourceNotLiveError as _dead:")
    generic = src.index('logger.error("export_failed"')
    assert refused < generic                             # caught before the generic error log (no Sentry noise)
    branch = src[refused:generic]
    assert 'logger.warning("s1_export_refused_source_not_live"' in branch
    assert "_enqueue_review(conn, req.tour_id, version_id, result, failure_summary=str(_dead))" in branch


def test_enqueue_review_summary_override():
    from api.routers import admin_pipeline
    conn = AsyncMock()
    asyncio.run(admin_pipeline._enqueue_review(conn, TOUR, GCID, {"quality_score": 9.0},
                                               failure_summary="source_not_live: x"))
    assert conn.execute.await_args_list[0].args[4] == "source_not_live: x"
    conn = AsyncMock()
    asyncio.run(admin_pipeline._enqueue_review(conn, TOUR, GCID, {"quality_score": 4.0}))
    assert conn.execute.await_args_list[0].args[4] == admin_pipeline._build_failure_summary({"quality_score": 4.0})


# ── review queue in and out ─────────────────────────────────────────────────────────────────────────────────────────

def test_enqueue_review_dismisses_a_dead_source():
    from api.routers import admin_pipeline
    conn = AsyncMock()
    asyncio.run(admin_pipeline._enqueue_review(conn, TOUR, GCID, {"quality_score": 4.0}))
    insert = conn.execute.await_args_list[0].args[0]
    # AA-1049: a dead source is dismissed first; a live Master dismisses every row but an elephant-riding policy review
    assert "WHEN NOT pub.source_live THEN 'dismissed'" in insert and "WHEN pub.live THEN 'dismissed'" in insert
    assert tl.live_source_exists_sql("$1::uuid") + " AS source_live" in insert


def test_admin_review_list_hides_pending_dead_sources_and_flags_closed_rows():
    import inspect
    from api.routers import admin_pipeline, v1_pipeline
    from api.routers.admin_pipeline import review
    # AA-1156: the WHERE lives in one builder that the page (and the My work tile) both call
    where = inspect.getsource(review._review_queue_where)
    assert "(rq.review_status <> 'pending' OR ({live_source_sql('rt')}))" in where
    src = inspect.getsource(admin_pipeline.admin_review_queue)
    assert "_review_queue_where(" in src
    assert '"source_live":' in src
    v1 = inspect.getsource(v1_pipeline.get_review_queue)
    assert '{live_source_sql("rt")}' in v1 and '{live_source_exists_sql("rq.tour_id")}' in v1
