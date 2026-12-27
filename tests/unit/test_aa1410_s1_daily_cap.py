"""AA-1410 — the daily AI limit of S1 runs a custom staff role starts (services/content_generation/s1_daily_cap.py).

1. The pure decision: under both limits, tours that would pass the limit, USD spent reaching the limit, the plain
   message with the reset time.
2. Who is limited: a custom role, and (AA-1429) every role without content.publish; administrators, content leads and
   the machine never read the ledger. A custom role without a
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
from services.content_generation import s1_daily_cap as cap, s1_rewrite_run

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

    async def execute(self, sql, *args):
        self.calls.append((sql, args))

    async def fetch(self, sql, *args):      # AA-1305: no other job is rewriting the tour
        return []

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


# AA-1429: the built-in content role (no content.publish) is capped now (tests/unit/test_aa1429_*.py)
@pytest.mark.parametrize("principal", [principal_from_role("admin"), principal_from_role("content_lead"), None])
def test_publishing_roles_and_machine_are_not_capped(as_caller, principal):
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


# ── 3b. One person at a time (check-then-act) ─────────────────────────────────────────────────────────────────────

class _Ledger:
    """A fake of the DB for the race: one advisory lock per key (held until the transaction ends) and job rows that
    become visible to other connections only when their transaction commits."""

    def __init__(self, tours_used=0):
        self.committed, self.locks, self.lock_calls = tours_used, {}, []

    def pool(self):
        ledger = self

        class _LConn:
            def __init__(self):
                self.pending, self.held, self.depth = 0, None, 0

            def transaction(self):
                conn = self

                class _Tx:
                    async def __aenter__(self_inner):
                        conn.depth += 1
                        return None

                    async def __aexit__(self_inner, exc_type, *exc):
                        conn.depth -= 1
                        if conn.depth:          # a savepoint: the transaction and its lock go on
                            return False
                        if exc_type is None:
                            ledger.committed += conn.pending
                        conn.pending = 0
                        if conn.held is not None:
                            ledger.locks[conn.held].release()
                            conn.held = None
                        return False
                return _Tx()

            async def execute(self, sql, *args):
                if sql == s1_rewrite_run._LOCK_SQL:     # AA-1305: taken inside the person's lock
                    assert self.held is not None
                    return
                assert sql == cap.LOCK_SQL
                ledger.lock_calls.append(args)
                lock = ledger.locks.setdefault(args[0], asyncio.Lock())
                await lock.acquire()
                self.held = args[0]

            async def fetchrow(self, sql, *args):
                assert sql == cap.USAGE_SQL
                seen = ledger.committed         # the snapshot of this statement
                await asyncio.sleep(0.01)       # let the other request run between the read and the insert
                return {"tours_used": seen, "usd_used": 0.0}

            async def fetch(self, sql, *args):
                return []

        class _LPool:
            def acquire(self_inner):
                class _Acq:
                    async def __aenter__(self_a):
                        return _LConn()

                    async def __aexit__(self_a, *exc):
                        return False
                return _Acq()
        return _LPool()

    def enqueue(self):
        async def _enqueue(db, kind, payload, **kw):
            await asyncio.sleep(0.01)
            db.pending += 1
            return f"job-{kind}", True
        return AsyncMock(side_effect=_enqueue)


def test_two_parallel_starts_of_one_person_cannot_both_pass_the_last_tour(as_caller):
    """Negative: 9 of 10 used, two tabs start a run at the same moment: exactly one is queued, the other gets 409."""
    ledger = _Ledger(tours_used=9)
    enqueue = ledger.enqueue()

    async def both():
        reqs = []
        for _ in range(2):
            r = _request(WRITER, WRITER_ID)
            r.app.state.pool = ledger.pool()
            reqs.append(r)
        body = admin_pipeline.TourRunRequest(tour_id=TOUR, batch_id="b-1410", tenant_id="aa_internal")
        return await asyncio.gather(*(runs.run_tour_async(body, r, x_admin_secret="s", x_admin_user_id=None)
                                      for r in reqs), return_exceptions=True)

    with patch("shared.jobs.registry.enqueue", enqueue):
        out = asyncio.run(both())
    refused = [o for o in out if isinstance(o, HTTPException)]
    assert len(refused) == 1 and refused[0].status_code == 409 and refused[0].detail["code"] == cap.CODE
    assert enqueue.await_count == 1 and ledger.committed == 10
    assert ledger.lock_calls == [(f"admin:{WRITER_ID}",), (f"admin:{WRITER_ID}",)]


def test_two_parallel_batches_of_one_person_cannot_both_pass(as_caller):
    """Negative: 0 of 10 used, two batch submits of 10 tours each at the same moment: one passes, one is refused
    before Bedrock."""
    ledger = _Ledger(tours_used=0)

    async def _enqueue(db, kind, payload, **kw):
        db.pending += len(payload["tour_ids"])
        return "job-batch", True

    enqueue = AsyncMock(side_effect=_enqueue)
    ten = [f"71410000-0000-4000-8000-0000000001{i:02d}" for i in range(10)]
    submit = AsyncMock(return_value={"job_arn": "arn:zz", "output_uri": "s3://zz/out", "account": "acc3",
                                     "tour_ids": ten, "record_count": 10})

    async def both():
        reqs = []
        for _ in range(2):
            r = _request(WRITER, WRITER_ID)
            r.app.state.pool = ledger.pool()
            reqs.append(r)
        body = runs.S1BatchSubmitRequest(tour_ids=ten, batch_id="b-1410")
        return await asyncio.gather(*(runs.submit_s1_batch_endpoint(body, r, x_admin_secret="s") for r in reqs),
                                    return_exceptions=True)

    with patch("services.content_generation.s1_batch.writer_v2_refusal", return_value=None), \
            patch("shared.llm_client.bedrock_batch.batch_submit_closed_reason", return_value=None), \
            patch("services.content_generation.s1_batch.submit_s1_batch", submit), \
            patch("shared.jobs.registry.enqueue", enqueue):
        out = asyncio.run(both())
    refused = [o for o in out if isinstance(o, HTTPException)]
    assert len(refused) == 1 and refused[0].status_code == 409 and refused[0].detail["code"] == cap.CODE
    assert submit.await_count == 1 and enqueue.await_count == 1 and ledger.committed == 10


def test_failed_batch_submit_reserves_nothing(as_caller):
    """A Bedrock submit that fails inside the reservation rolls back: no job row, the lock released."""
    from shared.llm_client.bedrock_batch import BatchUnavailable

    ledger = _Ledger(tours_used=0)
    enqueue = ledger.enqueue()
    submit = AsyncMock(side_effect=BatchUnavailable("no capacity"))
    r = _request(WRITER, WRITER_ID)
    r.app.state.pool = ledger.pool()
    body = runs.S1BatchSubmitRequest(tour_ids=[TOUR], batch_id="b-1410")
    with patch("services.content_generation.s1_batch.writer_v2_refusal", return_value=None), \
            patch("shared.llm_client.bedrock_batch.batch_submit_closed_reason", return_value=None), \
            patch("services.content_generation.s1_batch.submit_s1_batch", submit), \
            patch("shared.jobs.registry.enqueue", enqueue), pytest.raises(HTTPException) as e:
        asyncio.run(runs.submit_s1_batch_endpoint(body, r, x_admin_secret="s"))
    assert e.value.status_code == 400
    enqueue.assert_not_called()
    assert ledger.committed == 0 and not any(lock.locked() for lock in ledger.locks.values())


def test_reserve_queues_on_the_locked_connection_and_uncapped_on_the_pool(as_caller):
    conn = _Conn(row={"tours_used": 0, "usd_used": 0.0})
    pool = _Pool(conn)

    async def run(req):
        async with cap.reserve(pool, req, 1, now=NOW) as (decision, db):
            return decision, db

    decision, db = asyncio.run(run(_request(WRITER, WRITER_ID)))
    assert decision.allowed and decision.applies and db is conn
    assert [c[0] for c in conn.calls] == [cap.LOCK_SQL, cap.USAGE_SQL]
    assert conn.calls[0][1] == (f"admin:{WRITER_ID}",)
    other = _Conn(error=AssertionError("no lock for an uncapped caller"))
    other_pool = _Pool(other)

    async def uncapped():
        async with cap.reserve(other_pool, _request(principal_from_role("admin"), OTHER_ID), 99, now=NOW) as out:
            return out

    decision, db = asyncio.run(uncapped())
    assert decision is cap.NOT_CAPPED and db is other_pool and other.calls == []


def test_reserve_fails_closed_without_a_person_or_with_a_lock_error(as_caller):
    async def run(pool, req):
        async with cap.reserve(pool, req, 1, now=NOW):
            raise AssertionError("must not get here")

    with pytest.raises(HTTPException) as e:
        asyncio.run(run(_Pool(_Conn()), _request(WRITER, None, headers={"x-admin-user-id": WRITER_ID})))
    assert e.value.status_code == 409 and e.value.detail["code"] == cap.NO_PERSON

    class _LockDown(_Conn):
        async def execute(self, sql, *args):
            raise RuntimeError("lock timeout")

    with pytest.raises(HTTPException) as e:
        asyncio.run(run(_Pool(_LockDown()), _request(WRITER, WRITER_ID)))
    assert e.value.status_code == 503 and e.value.detail["code"] == cap.UNAVAILABLE


def test_lock_key_is_per_person():
    assert "pg_advisory_xact_lock" in cap.LOCK_SQL and "'s1_daily_cap:' || $1::text" in cap.LOCK_SQL


# ── 4. The usage query ─────────────────────────────────────────────────────────────────────────────────────────────

def test_usage_sql_counts_only_the_persons_s1_jobs_of_today():
    sql = " ".join(cap.USAGE_SQL.split())
    assert "j.kind = ANY($2::text[]) AND j.created_at >= $3 AND j.created_by = $1" in sql
    assert "NOT (j.status = 'cancelled' AND j.started_at IS NULL)" in sql
    assert "shared.llm_call_log l WHERE l.job_id IN (SELECT id FROM jobs)" in sql
    assert "shared.dfs_call_log d WHERE d.job_id IN (SELECT id FROM jobs)" in sql
    assert set(cap.KINDS) == {"s1_rewrite", "s1_seo_prefetch", "s1_batch_ingest"}
    assert cap.day_start(NOW) == datetime(2026, 12, 12, tzinfo=timezone.utc)
