"""AA-1302 (S315) — the Review Queue's three tabs and its sync line on real Postgres.

Pending rows of one country fall in the tab the page's Approve rule puts them in (an unedited clean version at
the pass line: ready; a failure code, a low score or a brand manual check: fix; an edited version: its re-validation;
the policy review: policy; only the newest evaluation counts); each tab lists exactly its rows and ``facets.tabs``
counts them under the country filter, so the three add up to the queue's total. The sync line counts the rows approved
after the newest passing run of the tour sync check, says ``not_in_step`` after a failing run and goes away after a
passing one.
Runs in one transaction that is rolled back; invented names and places only.
"""
import os
import sys
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.routers import admin_pipeline  # noqa: E402
from services.quality import policy_review, review_tabs  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
BATCH_ID = "00000000-0000-0000-0000-000000000002"
COUNTRY = "Mongolia"   # a real country (CHECK chk_raw_tours_country); the throwaway database holds no other row of it


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


@pytest_asyncio.fixture
async def conn(monkeypatch):
    monkeypatch.setattr(admin_pipeline, "verify_admin_secret", lambda _s: None)
    monkeypatch.setattr(review_tabs, "_approve_floor", lambda: 7.0)
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


def _req(conn):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))), headers={},
                           state=SimpleNamespace())


async def _row(conn, *, score=9.0, codes="[]", brand="pass", edited=False, revalidated=None, policy=False,
               older_codes=None, status="pending") -> str:
    tour = uuid.uuid4()
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, duration, "
        "src_itineraries) VALUES ($1, $2, $3, 'Selk Dunes 2D', $4, '2 days', 'Day 1: Arrive in Selk. Day 2: Walk "
        "the Orrow dunes.')", tour, MASTER, BATCH_ID, COUNTRY)
    gc = await conn.fetchval(
        "INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, aa_name, aa_summary, "
        "aa_highlights, status, human_edited, revalidate_passed) VALUES ($1, $2, 1, 'Selk Dunes', 'Two days of sand', "
        "'[]'::jsonb, 'hitl'::content_status_enum, $3, $4) RETURNING id", tour, MASTER, edited, revalidated)
    qs = ("INSERT INTO silver_aa_internal.quality_scores (generated_content_id, tour_id, tenant_id, score_overall, "
          "failure_codes, brand_audit_status, brand_audit_codes, evaluated_at) "
          "VALUES ($1, $2, $3, $4, $5::jsonb, $6, '[]', now() - make_interval(mins => $7))")
    if older_codes is not None:
        await conn.execute(qs, gc, tour, MASTER, score, older_codes, "pass", 60)
    await conn.execute(qs, gc, tour, MASTER, score, codes, brand, 1)
    detail = policy_review.MARKER_JSON if policy else None
    return str(await conn.fetchval(
        "INSERT INTO silver_aa_internal.review_queue (tour_id, generated_content_id, tenant_id, score_overall, "
        "review_status, escalate_detail, reviewed_at) VALUES ($1, $2, $3, $4, $5::review_status_enum, $6::jsonb, "
        "CASE WHEN $5 = 'approved' THEN now() END) RETURNING id", tour, gc, MASTER, score, status, detail))


async def _page(conn, tab="all"):
    return await admin_pipeline.admin_review_queue(_req(conn), x_admin_secret="x", page_size=200, country=COUNTRY,
                                                   tab=tab)


@pytest.mark.asyncio
async def test_each_row_sits_in_one_tab_and_the_counts_match_the_lists(conn):
    ids = {
        "clean": await _row(conn),
        "newest_clean": await _row(conn, older_codes='["SEO_META_TOO_LONG"]'),
        "code": await _row(conn, codes='["SEO_META_TOO_LONG"]'),
        "low": await _row(conn, score=6.0),
        "manual": await _row(conn, brand="manual_check"),
        "edited_ok": await _row(conn, score=5.0, edited=True, revalidated=True),
        "edited_open": await _row(conn, edited=True, revalidated=None),
        "policy": await _row(conn, policy=True),
    }
    want = {"ready": {"clean", "newest_clean", "edited_ok"}, "fix": {"code", "low", "manual", "edited_open"},
            "policy": {"policy"}}
    every = await _page(conn)
    assert every["pagination"]["total"] == len(ids)
    assert every["facets"]["tabs"] == {t: len(v) for t, v in want.items()}
    for tab, names in want.items():
        page = await _page(conn, tab)
        assert {r["id"] for r in page["data"]} == {ids[n] for n in names}, tab
        assert page["pagination"]["total"] == len(names)
        assert page["facets"]["tabs"] == every["facets"]["tabs"]   # the counts never depend on the open tab


async def _run(conn, status, minutes):
    failing = 1 if status == "failed" else 0
    await conn.execute(
        "INSERT INTO shared.tour_sync_run (trigger, started_at, finished_at, status, queue_open, failing, checks) "
        "VALUES ('manual', now() + make_interval(mins => $1), now() + make_interval(mins => $1), $2, 0, $3, '[]')",
        minutes, status, failing)


@pytest.mark.asyncio
async def test_the_sync_line_shows_until_a_run_passes_after_the_publish(conn):
    await _run(conn, "passed", -60)
    await _row(conn, status="approved")
    await _row(conn, status="approved")
    out = await admin_pipeline.admin_review_queue_sync(_req(conn), x_admin_secret="x")
    assert out["state"] == "updating" and out["published"] == 2 and out["run"]["status"] == "passed"
    await _run(conn, "not_ready", 1)
    assert (await review_tabs.sync(conn, MASTER))["state"] == "updating"
    await _run(conn, "failed", 2)
    out = await review_tabs.sync(conn, MASTER)
    assert out["state"] == "not_in_step" and out["run"]["status"] == "failed"
    await _run(conn, "passed", 3)
    out = await review_tabs.sync(conn, MASTER)
    assert out == {"state": "in_step", "published": 0, "since": None, "run": out["run"]}
    assert out["run"]["status"] == "passed"
