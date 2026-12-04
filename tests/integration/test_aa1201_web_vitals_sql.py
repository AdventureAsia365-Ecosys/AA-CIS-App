"""AA-1201 (S304, the Web Vitals slice; CIS 522) — the ingest INSERT, the admin summary SQL and the retention kind on a
real Postgres (conftest replays every migration).

- store() writes one row per metric of a report, as cis_app (the api's runtime role);
- summary() reads the 75th percentile per app, per app and day and per route, filtered by app and route, rated with the
  default thresholds and the minimum sample count;
- retention_web_vital_sample: a DRY RUN deletes nothing, a manual live run deletes only samples older than the window
  (cis.retention.web_vital_days, 30), the first scheduled run is a DRY RUN.
Invented routes only (prefix /zz-aa1201)."""
import json
import os
import sys
from datetime import datetime, timezone

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.services import web_vitals as wv  # noqa: E402
from services.jobs import retention_job  # noqa: E402
from services.retention.policy import SPECS  # noqa: E402
from shared.jobs import queue  # noqa: E402
from shared.jobs.registry import JobContext  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
KIND = "retention_web_vital_sample"
MARK = "/zz-aa1201"


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=4, server_settings={"timezone": "UTC"})
    await p.execute("DELETE FROM acp_shared.web_vital_sample WHERE route LIKE $1", MARK + "%")
    await p.execute("DELETE FROM shared.job WHERE kind = $1", KIND)
    yield p
    await p.execute("DELETE FROM acp_shared.web_vital_sample WHERE route LIKE $1", MARK + "%")
    await p.execute("DELETE FROM shared.job WHERE kind = $1", KIND)
    await p.close()


def report(app="cis", route=MARK + "/page", metrics=(("LCP", 1000.0),), device="desktop"):
    return wv.Report(app=app, origin_host="zz.test", nav_id="zzpageview0001", route=route, device=device,
                     nav_type="navigate", build_sha="0123abcd", metrics=tuple(metrics))


async def _old(p, age_days: float, route=MARK + "/old") -> int:
    return int(await p.fetchval(
        "INSERT INTO acp_shared.web_vital_sample (received_at, app, metric, value, route, device) "
        "VALUES (now() - make_interval(secs => $1 * 86400), 'crm', 'LCP', 900, $2, 'mobile') RETURNING sample_id",
        age_days, route))


@pytest.mark.asyncio
async def test_store_writes_one_row_per_metric_as_cis_app(pool):
    await pool.execute("GRANT USAGE ON SCHEMA acp_shared TO cis_app")   # Dev has it; the replay does not
    async with pool.acquire() as conn:
        await conn.execute("SET ROLE cis_app")
        try:
            n = await wv.store(conn, report(metrics=(("LCP", 1800.5), ("CLS", 0.02), ("TTFB", 300.0))))
        finally:
            await conn.execute("RESET ROLE")
    assert n == 3
    rows = await pool.fetch("SELECT app AS a, metric AS m, value AS v, route AS r, device AS d, nav_type AS t, "
                            "build_sha AS s FROM acp_shared.web_vital_sample WHERE route = $1 ORDER BY metric",
                            MARK + "/page")
    assert [(r["a"], r["m"], r["v"], r["r"], r["d"], r["t"], r["s"]) for r in rows] == [
        ("cis", "CLS", 0.02, MARK + "/page", "desktop", "navigate", "0123abcd"),
        ("cis", "LCP", 1800.5, MARK + "/page", "desktop", "navigate", "0123abcd"),
        ("cis", "TTFB", 300.0, MARK + "/page", "desktop", "navigate", "0123abcd"),
    ]


@pytest.mark.asyncio
async def test_summary_reads_p75_per_app_day_and_route(pool):
    async with pool.acquire() as conn:
        for v in (1000.0, 2000.0, 3000.0, 4000.0, 5000.0):
            await wv.store(conn, report(metrics=(("LCP", v),)))
        for v in (100.0, 150.0):
            await wv.store(conn, report(app="crm", route=MARK + "/bff", metrics=(("INP", v),)))
        out = await wv.summary(conn, days=1)
        mine = [r for r in out["routes"] if r["route"].startswith(MARK)]
        assert [(r["app"], r["route"], r["samples"]) for r in mine] == [("cis", MARK + "/page", 5),
                                                                       ("crm", MARK + "/bff", 2)]
        lcp = mine[0]["metrics"]["LCP"]
        assert lcp == {"p75": 4000.0, "n": 5, "rating": "needs_improvement"}
        assert mine[1]["metrics"]["INP"] == {"p75": 137.5, "n": 2, "rating": "few"}
        today = datetime.now(timezone.utc).date().isoformat()
        assert any(d["day"] == today and d["app"] == "cis" for d in out["daily"])
        only = await wv.summary(conn, days=1, app="crm", route=MARK + "/bff")
        assert [a["app"] for a in only["apps"]] == ["crm"] and only["apps"][0]["metrics"]["INP"]["n"] == 2
        assert {r["route"] for r in only["routes"]} == {MARK + "/bff"}


async def _run(p, payload):
    job_id, _ = await queue.enqueue(p, KIND, payload)
    row = await p.fetchrow("SELECT * FROM shared.job WHERE id = $1::uuid", job_id)
    result = await retention_job.run_spec(JobContext(p, queue._to_job(row)), SPECS[KIND])
    await p.execute("UPDATE shared.job SET status = 'succeeded', finished_at = now(), "
                    "result = $2::jsonb WHERE id = $1::uuid", job_id, json.dumps(result, default=str))
    return result


async def _left(p, ids) -> set:
    rows = await p.fetch("SELECT sample_id FROM acp_shared.web_vital_sample WHERE sample_id = ANY($1::bigint[])",
                         list(ids))
    return {r["sample_id"] for r in rows}


@pytest.mark.asyncio
async def test_retention_dry_run_then_live_deletes_only_expired_samples(pool):
    old = {await _old(pool, 45), await _old(pool, 31)}
    young = {await _old(pool, 2), await _old(pool, 29)}
    first = await _run(pool, {"trigger": "schedule"})
    assert first["mode"] == "dry_run" and await _left(pool, old | young) == old | young
    dry = await _run(pool, {"trigger": "manual"})
    assert dry["mode"] == "dry_run" and dry["windows"] == {"raw": 30} and dry["candidates_total"] == 2
    assert dry["table"] == "acp_shared.web_vital_sample" and dry["rollup"] is None
    live = await _run(pool, {"trigger": "manual", "dry_run": False, "max_rows": dry["candidates_total"]})
    assert live["mode"] == "live" and live["archived_total"] == 0 and live["deleted_total"] == 2
    assert await _left(pool, old | young) == young
