"""AA-1201 (S304, the Web Vitals slice) — CIS 522 on a real Postgres (conftest replays every migration): the nineteen
Web Vitals settings rows equal the compiled defaults with a complete guide, values outside the bounds are refused,
acp_shared.web_vital_sample takes the rows the ingest writes and refuses the shapes it must never write (unknown app,
metric or device, a negative or huge value, a route without a leading slash or too long, a bad commit sha), cis_app may
read, insert and delete (the ingest, the page and the retention kind) and update only value and received_at (the upsert
of a later value on the unique metric_key), and a re-run changes nothing. Runs in a
transaction that is rolled back; invented routes only."""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from shared import settings  # noqa: E402
from shared import web_vitals_settings as w  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M522 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations", "522_aa1201_web_vital_samples.sql")
INS_VALUE = ("INSERT INTO shared.setting_value (key, value, version, proposed_by, reason, evidence_ref) "
             "VALUES ($1, $2::jsonb, 1, 'admin:zz-a', 'zz test: a reason of at least twenty characters', NULL) "
             "RETURNING id")
INS_SAMPLE = ("INSERT INTO acp_shared.web_vital_sample (app, metric, value, route, device, nav_type, build_sha, "
              "metric_key) VALUES ($1, $2, $3, $4, $5, $6, $7, $8) RETURNING sample_id")
TAKEN = "ab" * 16   # one metric_key used twice below


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _refused(c, sql, *args, error=asyncpg.exceptions.CheckViolationError):
    with pytest.raises(error):
        async with c.transaction():
            await c.fetchval(sql, *args)


@pytest.mark.asyncio
async def test_522_registered_and_each_row_is_the_compiled_default(conn):
    assert await conn.fetchval("SELECT version AS ok FROM shared.schema_versions WHERE version = '522'") == "522"
    for key in w.ALL:
        row = await conn.fetchrow(
            "SELECT default_value::text AS d, min_value::float AS lo, max_value::float AS hi, area, scope_kind, "
            "approval, evidence_required, env_override, enforced, label, "
            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", key)
        assert row is not None, key
        d = settings.definition(key)
        assert json.loads(row["d"]) == d.default_value
        assert (row["lo"], row["hi"]) == (
            None if d.min_value is None else float(d.min_value), None if d.max_value is None else float(d.max_value))
        assert (row["area"], row["scope_kind"], row["approval"]) == (d.area, "platform", d.approval)
        assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True
        assert row["guided"] is True and row["label"] == d.label


@pytest.mark.asyncio
async def test_a_value_must_stay_within_its_bounds(conn):
    await _refused(conn, INS_VALUE, w.SAMPLE_PCT, "101")
    await _refused(conn, INS_VALUE, w.RETENTION_DAYS, "6")
    await _refused(conn, INS_VALUE, w.MAX_BODY_BYTES, "100000")
    await _refused(conn, INS_VALUE, w.MAX_ROUTES_SHOWN, "5")
    await _refused(conn, INS_VALUE, w.INGEST_GLOBAL_PER_MINUTE, "50")
    assert await conn.fetchval(INS_VALUE, w.SAMPLE_PCT, "25") is not None
    assert await conn.fetchval(INS_VALUE, w.CLS_GOOD, "0.05") is not None


@pytest.mark.asyncio
async def test_sample_rows_and_their_checks(conn):
    assert await conn.fetchval(INS_SAMPLE, "cis", "LCP", 1234.5, "/admin/zz-page/:id", "desktop", "navigate",
                               "0123abc", TAKEN) is not None
    assert await conn.fetchval(INS_SAMPLE, "tripplanner", "CLS", 0.02, "/", "mobile", None, None,
                               "f" * 32) is not None
    k = "a" * 32
    await _refused(conn, INS_SAMPLE, "partner", "LCP", 1.0, "/", "desktop", None, None, k)
    await _refused(conn, INS_SAMPLE, "crm", "FID", 1.0, "/", "desktop", None, None, k)
    await _refused(conn, INS_SAMPLE, "crm", "LCP", -1.0, "/", "desktop", None, None, k)
    await _refused(conn, INS_SAMPLE, "crm", "LCP", 700000.0, "/", "desktop", None, None, k)
    await _refused(conn, INS_SAMPLE, "crm", "LCP", 1.0, "zz", "desktop", None, None, k)
    await _refused(conn, INS_SAMPLE, "crm", "LCP", 1.0, "/" + "a" * 200, "desktop", None, None, k)
    await _refused(conn, INS_SAMPLE, "crm", "LCP", 1.0, "/", "watch", None, None, k)
    await _refused(conn, INS_SAMPLE, "crm", "LCP", 1.0, "/", "desktop", "teleport", None, k)
    await _refused(conn, INS_SAMPLE, "crm", "LCP", 1.0, "/", "desktop", None, "NOT-A-SHA", k)
    await _refused(conn, INS_SAMPLE, "crm", "LCP", 1.0, "/", "desktop", None, None, "NOT-A-KEY")
    await _refused(conn, INS_SAMPLE, "crm", "LCP", 1.0, "/", "desktop", None, None, None,
                   error=asyncpg.exceptions.NotNullViolationError)
    await _refused(conn, INS_SAMPLE, "crm", "LCP", 1.0, "/", "desktop", None, None, TAKEN,
                   error=asyncpg.exceptions.UniqueViolationError)


@pytest.mark.asyncio
async def test_cis_app_reads_inserts_and_deletes(conn):
    privs = await conn.fetch(
        "SELECT privilege_type AS p FROM information_schema.role_table_grants "
        "WHERE grantee = 'cis_app' AND table_schema = 'acp_shared' AND table_name = 'web_vital_sample'")
    got = {r["p"] for r in privs}
    assert {"SELECT", "INSERT", "DELETE"} <= got and "UPDATE" not in got   # no table-wide UPDATE
    cols = await conn.fetch(
        "SELECT column_name AS c FROM information_schema.column_privileges WHERE grantee = 'cis_app' "
        "AND table_schema = 'acp_shared' AND table_name = 'web_vital_sample' AND privilege_type = 'UPDATE'")
    assert {r["c"] for r in cols} == {"value", "received_at"}


@pytest.mark.asyncio
async def test_rerun_changes_nothing(conn):
    body = open(M522, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition")
    await conn.execute(body)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition") == before
