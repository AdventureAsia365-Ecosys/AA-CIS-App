"""AA-1410 — the daily AI limit of S1 runs a custom staff role starts (services/content_generation/s1_daily_cap.py).

1. The pure decision: under both limits, tours that would pass the limit, USD spent reaching the limit, the plain
   message with the reset time.
2. Who is limited: a custom role only; built-in roles and the machine never read the ledger. A custom role without a
   verified person, or with an unreadable ledger, is refused (fail closed).
3. The five S1 entry points refuse an over-limit caller before anything is queued, written or paid; the sync run
   refuses a custom role even under the limit (async_only); jobs carry the verified person, never a forged header.
4. The usage query counts only the person's S1 jobs of today.

No DB, no model call: fake pools and requests; invented ids only."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from api.core.staff_authz import StaffPrincipal, principal_from_role
from api.routers import admin_pipeline
from api.routers.admin_pipeline import _publish, runs
from services.content_generation import s1_daily_cap as cap

NOW = datetime(2026, 12, 12, 9, 30, tzinfo=timezone.utc)
TOUR = "71410000-0000-4000-8000-000000000001"
WRITER_ID = "71410000-0000-4000-8000-0000000000a1"
OTHER_ID = "71410000-0000-4000-8000-0000000000b2"
WRITER = StaffPrincipal(kind="staff", role="custom_content_writer", auth="cognito",
                        perms=frozenset({"content.read", "content.write", "review.act"}))


# ── 1. The pure decision ───────────────────────────────────────────────────────────────────────────────────────────

def test_decide_allows_under_both_caps():
    d = cap.decide(cap.Usage(3, 2.5), 2, max_tours=10, cap_usd=10, now=NOW)
    assert d.allowed and d.applies and d.code is None
    assert (d.tours_used, d.tours_max, d.tours_left, d.usd_used, d.usd_max) == (3, 10, 7, 2.5, 10.0)
    assert d.resets_at == "2026-12-13T00:00:00+00:00"


def test_decide_refuses_when_tours_would_exceed():
    d = cap.decide(cap.Usage(8, 1.0), 5, max_tours=10, cap_usd=10, now=NOW)
    assert not d.allowed and d.code == cap.CODE
    assert d.message == ("Today's AI limit allows 2 more tours, and this run asks for 5. Choose fewer tours, or wait "
                         "until it resets at 00:00 UTC.")
    assert cap.decide(cap.Usage(8, 1.0), 2, max_tours=10, cap_usd=10, now=NOW).allowed


def test_decide_refuses_when_usd_spent_reaches_cap():
    d = cap.decide(cap.Usage(1, 10.0), 1, max_tours=10, cap_usd=10, now=NOW)
    assert not d.allowed and d.code == cap.CODE
    assert cap.decide(cap.Usage(1, 9.99), 1, max_tours=10, cap_usd=10, now=NOW).allowed


def test_refusal_message_names_reset_time():
    d = cap.decide(cap.Usage(10, 0.0), 1, max_tours=10, cap_usd=10, now=NOW)
    assert d.message == "Today's AI limit is reached. It resets at 00:00 UTC."
    assert cap.decide(cap.Usage(0, 0.0), 1, max_tours=0, cap_usd=10, now=NOW).message == d.message   # 0 = stopped


def test_refusal_http_is_409_with_the_numbers_and_503_when_unreadable():
    e = cap.refusal_http(cap.decide(cap.Usage(10, 0.0), 1, max_tours=10, cap_usd=10, now=NOW))
    assert e.status_code == 409 and e.headers["X-Error-Code"] == cap.CODE
    assert {"code", "message", "resets_at", "tours_used", "tours_max", "tours_left", "usd_used",
            "usd_max"} <= set(e.detail)
    down = cap.CapDecision(applies=True, allowed=False, code=cap.UNAVAILABLE, message="x")
    assert cap.refusal_http(down).status_code == 503


# ── 2. Who is limited ─────────────────────────────────────────────────────────────────────────────────────────────

class _Conn:
    def __init__(self, row=None, error=None):
        self.row, self.error, self.calls = row, error, []

    def transaction(self):
        class _Tx:
            async def __aenter__(self_inner):
                return None

            async def __aexit__(self_inner, *exc):
                return False
        return _Tx()

    async def fetchrow(self, sql, *args):
        self.calls.append((sql, args))
        if self.error:
            raise self.error
        return self.row


class _Pool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        conn = self.conn

        class _Acq:
            async def __aenter__(self_inner):
                return conn

            async def __aexit__(self_inner, *exc):
                return False
        return _Acq()


def _request(principal=None, admin_id=None, headers=None):
    identity = SimpleNamespace(admin_id=admin_id, auth="cognito") if admin_id else None
    return SimpleNamespace(headers=headers or {}, scope={"state": {"staff_identity": identity}},
                           app=SimpleNamespace(state=SimpleNamespace(pool=None)), principal=principal)


@pytest.fixture
def as_caller(monkeypatch):
    monkeypatch.setattr(_publish, "_principal", lambda r: getattr(r, "principal", None) or principal_from_role(None))
    monkeypatch.setattr(runs, "verify_admin_secret", lambda _s: None)

    async def no_lock(_request, _ids):
        return []

    monkeypatch.setattr(runs, "_refuse_locked", no_lock)

    async def limits():
        return 10, 10.0

    monkeypatch.setattr(cap, "_limits", limits)


@pytest.mark.parametrize("principal", [principal_from_role("admin"), principal_from_role("content_lead"),
                                       principal_from_role("content"), None])
def test_builtin_roles_and_machine_are_not_capped(as_caller, principal):
    conn = _Conn(error=AssertionError("no ledger read for an uncapped caller"))
    d = asyncio.run(cap.check(_Pool(conn), _request(principal, WRITER_ID), 99, now=NOW))
    assert d is cap.NOT_CAPPED and conn.calls == []


def test_custom_role_without_verified_actor_is_refused(as_caller):
    conn = _Conn(error=AssertionError("refused before the ledger"))
    # a forwarded header alone is not a verified person
    d = asyncio.run(cap.check(_Pool(conn), _request(WRITER, None, headers={"x-admin-user-id": WRITER_ID}), 1, now=NOW))
    assert not d.allowed and d.code == cap.NO_PERSON and conn.calls == []


def test_unreadable_ledger_refuses_503(as_caller):
    conn = _Conn(error=RuntimeError("ledger down"))
    d = asyncio.run(cap.check(_Pool(conn), _request(WRITER, WRITER_ID), 1, now=NOW))
    assert not d.allowed and d.code == cap.UNAVAILABLE
    assert cap.refusal_http(d).status_code == 503


def test_custom_role_reads_its_own_usage_of_today(as_caller):
    conn = _Conn(row={"tours_used": 4, "usd_used": 3.25})
    d = asyncio.run(cap.check(_Pool(conn), _request(WRITER, WRITER_ID), 1, now=NOW))
    assert d.allowed and d.tours_left == 6 and d.usd_used == 3.25
    sql, args = conn.calls[0]
    assert sql == cap.USAGE_SQL
    assert args == (f"admin:{WRITER_ID}", list(cap.KINDS), datetime(2026, 12, 12, tzinfo=timezone.utc))


# ── 3. The five entry points ──────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def over_limit(monkeypatch, as_caller):
    async def usage(_conn, _actor, _since):
        return cap.Usage(10, 0.5)

    monkeypatch.setattr(cap, "read_usage", usage)


def _writer_request():
    r = _request(WRITER, WRITER_ID)
    r.app.state.pool = _Pool(_Conn())
    return r


def _assert_limit(e):
    assert e.value.status_code == 409 and e.value.detail["code"] == cap.CODE
    assert e.value.detail["message"] == "Today's AI limit is reached. It resets at 00:00 UTC."


def test_over_cap_refused_on_run_tour_async(over_limit):
    enqueue = AsyncMock()
    req = admin_pipeline.TourRunRequest(tour_id=TOUR, batch_id="b-1410", tenant_id="aa_internal")
    with patch("shared.jobs.registry.enqueue", enqueue), pytest.raises(HTTPException) as e:
        asyncio.run(runs.run_tour_async(req, _writer_request(), x_admin_secret="s", x_admin_user_id=None))
    _assert_limit(e)
    enqueue.assert_not_called()


def test_over_cap_refused_on_regenerate_and_no_review_reason_written(over_limit, monkeypatch):
    enqueue, reason = AsyncMock(), AsyncMock()
    monkeypatch.setattr(runs, "_record_review_reason", reason)
    req = admin_pipeline.TourRunRequest(tour_id=TOUR, batch_id="b-1410", tenant_id="aa_internal",
                                        review_id="71410000-0000-4000-8000-0000000000c3", reason_code="style_only")
    with patch("shared.jobs.registry.enqueue", enqueue), pytest.raises(HTTPException) as e:
        asyncio.run(runs.run_tour_async(req, _writer_request(), x_admin_secret="s", x_admin_user_id=None))
    _assert_limit(e)
    enqueue.assert_not_called()
    reason.assert_not_called()


def test_over_cap_refused_on_s1_batch_submit_before_bedrock(over_limit):
    enqueue, submit = AsyncMock(), AsyncMock()
    body = runs.S1BatchSubmitRequest(tour_ids=[TOUR], batch_id="b-1410")
    with patch("services.content_generation.s1_batch.writer_v2_refusal", return_value=None), \
            patch("shared.llm_client.bedrock_batch.batch_submit_closed_reason", return_value=None), \
            patch("services.content_generation.s1_batch.submit_s1_batch", submit), \
            patch("shared.jobs.registry.enqueue", enqueue), pytest.raises(HTTPException) as e:
        asyncio.run(runs.submit_s1_batch_endpoint(body, _writer_request(), x_admin_secret="s"))
    _assert_limit(e)
    submit.assert_not_called()
    enqueue.assert_not_called()


def test_over_cap_refused_on_seo_prefetch(over_limit):
    enqueue = AsyncMock()
    with patch("shared.jobs.registry.enqueue", enqueue), pytest.raises(HTTPException) as e:
        asyncio.run(runs.s1_seo_prefetch(runs.S1SeoPrefetchRequest(tour_ids=[TOUR]), _writer_request(),
                                         x_admin_secret="s", x_admin_user_id=None))
    _assert_limit(e)
    enqueue.assert_not_called()


def test_over_cap_refused_on_run_tour_sync(over_limit, monkeypatch):
    execute = AsyncMock()
    monkeypatch.setattr(runs, "_execute_run_tour", execute)
    req = admin_pipeline.TourRunRequest(tour_id=TOUR, batch_id="b-1410", tenant_id="aa_internal")
    with pytest.raises(HTTPException) as e:
        asyncio.run(runs.run_tour(req, _writer_request(), x_admin_secret="s"))
    _assert_limit(e)
    execute.assert_not_called()


def test_sync_run_tour_refuses_capped_caller_async_only(as_caller, monkeypatch):
    async def usage(_conn, _actor, _since):
        return cap.Usage(0, 0.0)

    monkeypatch.setattr(cap, "read_usage", usage)
    execute = AsyncMock()
    monkeypatch.setattr(runs, "_execute_run_tour", execute)
    req = admin_pipeline.TourRunRequest(tour_id=TOUR, batch_id="b-1410", tenant_id="aa_internal")
    with pytest.raises(HTTPException) as e:
        asyncio.run(runs.run_tour(req, _writer_request(), x_admin_secret="s"))
    assert e.value.status_code == 409 and e.value.detail["code"] == cap.ASYNC_ONLY
    execute.assert_not_called()


def test_created_by_is_the_verified_actor_not_the_header(as_caller, monkeypatch):
    """Negative: a forged x-admin-user-id does not move the writer's spend to another person."""
    async def usage(_conn, actor, _since):
        assert actor == f"admin:{WRITER_ID}"
        return cap.Usage(0, 0.0)

    monkeypatch.setattr(cap, "read_usage", usage)
    enqueue = AsyncMock(return_value=("job-1410", True))
    r = _writer_request()
    r.headers = {"x-admin-user-id": OTHER_ID}
    req = admin_pipeline.TourRunRequest(tour_id=TOUR, batch_id="b-1410", tenant_id="aa_internal")
    with patch("shared.jobs.registry.enqueue", enqueue):
        asyncio.run(runs.run_tour_async(req, r, x_admin_secret="s", x_admin_user_id=OTHER_ID))
    assert enqueue.call_args.kwargs["created_by"] == f"admin:{WRITER_ID}"
    assert enqueue.call_args.args[2]["started_by"] == f"admin:{WRITER_ID}"
    with patch("shared.jobs.registry.enqueue", enqueue):
        asyncio.run(runs.s1_seo_prefetch(runs.S1SeoPrefetchRequest(tour_ids=[TOUR]), r, x_admin_secret="s",
                                         x_admin_user_id=OTHER_ID))
    assert enqueue.call_args.kwargs["created_by"] == f"admin:{WRITER_ID}"


def test_batch_submit_names_the_person_not_a_literal(as_caller, monkeypatch):
    async def usage(_conn, _actor, _since):
        return cap.Usage(0, 0.0)

    monkeypatch.setattr(cap, "read_usage", usage)
    enqueue = AsyncMock(return_value=("job-1410", True))
    submit = AsyncMock(return_value={"job_arn": "arn:zz", "output_uri": "s3://zz/out", "account": "acc3",
                                     "tour_ids": [TOUR], "record_count": 1})
    body = runs.S1BatchSubmitRequest(tour_ids=[TOUR], batch_id="b-1410")
    with patch("services.content_generation.s1_batch.writer_v2_refusal", return_value=None), \
            patch("shared.llm_client.bedrock_batch.batch_submit_closed_reason", return_value=None), \
            patch("services.content_generation.s1_batch.submit_s1_batch", submit), \
            patch("shared.jobs.registry.enqueue", enqueue):
        asyncio.run(runs.submit_s1_batch_endpoint(body, _writer_request(), x_admin_secret="s"))
    assert enqueue.call_args.kwargs["created_by"] == f"admin:{WRITER_ID}"
    assert enqueue.call_args.args[2]["started_by"] == f"admin:{WRITER_ID}"


def test_daily_limit_read_answers_the_same_decision(as_caller, monkeypatch):
    async def usage(_conn, _actor, _since):
        return cap.Usage(10, 0.0)

    monkeypatch.setattr(cap, "read_usage", usage)
    out = asyncio.run(runs.s1_daily_limit(_writer_request(), tours=1, x_admin_secret="s"))
    assert out["applies"] is True and out["allowed"] is False and out["code"] == cap.CODE
    admin = _request(principal_from_role("admin"), OTHER_ID)
    assert asyncio.run(runs.s1_daily_limit(admin, tours=5, x_admin_secret="s"))["applies"] is False


def test_the_started_by_field_is_not_in_the_openapi_schema():
    assert "started_by" not in admin_pipeline.TourRunRequest.model_json_schema().get("properties", {})


# ── 4. The usage query ─────────────────────────────────────────────────────────────────────────────────────────────

def test_usage_sql_counts_only_the_persons_s1_jobs_of_today():
    sql = " ".join(cap.USAGE_SQL.split())
    assert "j.kind = ANY($2::text[]) AND j.created_at >= $3 AND j.created_by = $1" in sql
    assert "NOT (j.status = 'cancelled' AND j.started_at IS NULL)" in sql
    assert "shared.llm_call_log l WHERE l.job_id IN (SELECT id FROM jobs)" in sql
    assert "shared.dfs_call_log d WHERE d.job_id IN (SELECT id FROM jobs)" in sql
    assert set(cap.KINDS) == {"s1_rewrite", "s1_seo_prefetch", "s1_batch_ingest"}
    assert cap.day_start(NOW) == datetime(2026, 12, 12, tzinfo=timezone.utc)
