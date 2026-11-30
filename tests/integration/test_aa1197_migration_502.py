"""AA-1197 slice 1 (S299) — CIS 502: the monthly AWS bill tables, the guard that freezes a closed month, the grants and
the three settings (conftest replays every migration). Each test runs in a transaction that is rolled back; invented
account keys ('zz_*') and amounts only.

  * registered; each of the four settings rows equals the compiled default the reader serves; a value outside its
    bounds is refused;
  * an open bill (estimated, final) can be updated and its lines replaced; a closed bill refuses UPDATE and DELETE,
    and its lines refuse INSERT, UPDATE and DELETE, for the test superuser AND for cis_app;
  * closed only from final; never inserted as closed; account / month / revision never change;
  * a correction is a new revision, allowed only after the previous one is closed; TRUNCATE refused;
  * cis_app holds SELECT, INSERT, UPDATE on the bill (no DELETE) and SELECT, INSERT, UPDATE, DELETE on the lines;
  * a re-run of the file changes nothing.
"""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.services import aws_bill_settings as keys  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M502 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations", "502_aa1197_aws_bill_month.sql")
Refused = asyncpg.exceptions.CheckViolationError

INSERT_BILL = """INSERT INTO shared.aws_bill_month (account_key, month, revision, status, unblended_total,
                     net_unblended_total, estimated, final_at)
                 VALUES ($1, $2::text::date, $3, $4::text, 213.8718927776, 213.8718927776, $5,
                         CASE WHEN $4::text = 'estimated' THEN NULL ELSE now() END)
                 RETURNING bill_id"""
INSERT_LINE = """INSERT INTO shared.aws_bill_line (bill_id, dimension, service, billing_entity, record_type, unblended,
                     net_unblended, estimated)
                 VALUES ($1, $2, $3, $4, $5, $6, $6, false) RETURNING line_id"""
CLOSE = """UPDATE shared.aws_bill_month SET status = 'closed', closed_at = now(), closed_by = 'admin:zz-close'
            WHERE bill_id = $1"""
EXPECTED = {
    keys.REFRESH_ENABLED: (True, None, None, None, "medium"),
    keys.CLOSE_DAY: (5, 1, 28, "day of month", "low"),
    keys.ACCOUNTS: (["infra", "llm_fallback", "llm_serving", "management"], None, None, None, "low"),
    keys.WEAK_DROP_SHARE: (0.5, 0.1, 0.9, "share of stored usage", "medium"),
}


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


async def _refused(c, sql, *args):
    with pytest.raises(Refused):
        async with c.transaction():
            await c.execute(sql, *args)


async def _as_cis_app(c):
    """Run the rest of the test as cis_app. The replay leaves cis_app without USAGE on shared (conftest undoes CIS
    244's grants); the grant is part of the rolled-back transaction."""
    await c.execute("GRANT USAGE ON SCHEMA shared TO cis_app")
    await c.execute("SET LOCAL ROLE cis_app")


async def _closed_bill(c, account="zz_infra"):
    """A bill with one service line and one billing-entity line, made final, then closed."""
    bill = await c.fetchval(INSERT_BILL, account, "2026-10-01", 1, "estimated", True)
    await c.fetchval(INSERT_LINE, bill, "service", "Amazon Zz Compute", None, "Usage", 200.5)
    await c.fetchval(INSERT_LINE, bill, "billing_entity", None, "AWS", "Usage", 200.5)
    await c.execute("UPDATE shared.aws_bill_month SET status = 'final', final_at = now(), estimated = false "
                    "WHERE bill_id = $1", bill)
    await c.execute(CLOSE, bill)
    return bill


@pytest.mark.asyncio
async def test_502_registered_and_each_setting_is_the_compiled_default(conn):
    assert await conn.fetchval("SELECT version FROM shared.schema_versions WHERE version = '502'") == "502"
    for key, (default, lo, hi, unit, impact) in EXPECTED.items():
        row = await conn.fetchrow(
            "SELECT default_value::text AS d, min_value::float AS lo, max_value::float AS hi, unit, area, scope_kind, "
            "impact, approval, evidence_required, env_override, enforced, label, "
            "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1", key)
        assert row is not None, key
        d = settings.definition(key)
        assert json.loads(row["d"]) == default == d.default_value
        assert (row["lo"], row["hi"], row["unit"]) == (lo, hi, unit)
        assert (row["area"], row["scope_kind"], row["impact"], row["approval"]) == ("spend", "platform", impact,
                                                                                    "single")
        assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True
        assert row["guided"] is True and row["label"] == d.label


@pytest.mark.asyncio
async def test_an_open_bill_is_updated_and_its_lines_replaced(conn):
    bill = await conn.fetchval(INSERT_BILL, "zz_infra", "2026-11-01", 1, "estimated", True)
    line = await conn.fetchval(INSERT_LINE, bill, "service", "Amazon Zz Compute", None, "Usage", 12.25)
    await conn.execute("UPDATE shared.aws_bill_month SET unblended_total = 13, fetched_at = now() WHERE bill_id = $1",
                       bill)
    await conn.execute("UPDATE shared.aws_bill_line SET unblended = 13 WHERE line_id = $1", line)
    await conn.execute("DELETE FROM shared.aws_bill_line WHERE bill_id = $1", bill)
    await conn.fetchval(INSERT_LINE, bill, "service", "Amazon Zz Compute", None, "Usage", 13)
    await conn.execute("UPDATE shared.aws_bill_month SET status = 'final', final_at = now() WHERE bill_id = $1", bill)
    await conn.execute("UPDATE shared.aws_bill_month SET unblended_total = 13.5 WHERE bill_id = $1", bill)
    assert await conn.fetchval("SELECT unblended_total::text FROM shared.aws_bill_month WHERE bill_id = $1",
                               bill) == "13.5000000000"
    # an open month may also be removed (a never-closed figure); cis_app holds no DELETE for it, see the grant test
    await conn.execute("DELETE FROM shared.aws_bill_line WHERE bill_id = $1", bill)
    await conn.execute("DELETE FROM shared.aws_bill_month WHERE bill_id = $1", bill)


@pytest.mark.asyncio
async def test_a_closed_month_refuses_update_and_delete(conn):
    bill = await _closed_bill(conn)
    await _refused(conn, "UPDATE shared.aws_bill_month SET unblended_total = 1 WHERE bill_id = $1", bill)
    await _refused(conn, "UPDATE shared.aws_bill_month SET status = 'final', closed_at = NULL, closed_by = NULL "
                         "WHERE bill_id = $1", bill)
    await _refused(conn, "DELETE FROM shared.aws_bill_month WHERE bill_id = $1", bill)
    await _refused(conn, "UPDATE shared.aws_bill_line SET unblended = 1 WHERE bill_id = $1", bill)
    await _refused(conn, "DELETE FROM shared.aws_bill_line WHERE bill_id = $1", bill)
    with pytest.raises(Refused):
        async with conn.transaction():
            await conn.fetchval(INSERT_LINE, bill, "service", "Amazon Zz Storage", None, "Usage", 1)
    await _refused(conn, "TRUNCATE shared.aws_bill_line")
    await _refused(conn, "TRUNCATE shared.aws_bill_month CASCADE")
    row = await conn.fetchrow("SELECT status, unblended_total::text AS t, closed_by FROM shared.aws_bill_month "
                              "WHERE bill_id = $1", bill)
    assert (row["status"], row["t"], row["closed_by"]) == ("closed", "213.8718927776", "admin:zz-close")
    assert await conn.fetchval("SELECT count(*) FROM shared.aws_bill_line WHERE bill_id = $1", bill) == 2


@pytest.mark.asyncio
async def test_a_closed_month_refuses_cis_app_too(conn):
    bill = await _closed_bill(conn)
    await _as_cis_app(conn)
    await _refused(conn, "UPDATE shared.aws_bill_month SET unblended_total = 1 WHERE bill_id = $1", bill)
    await _refused(conn, "DELETE FROM shared.aws_bill_line WHERE bill_id = $1", bill)
    with pytest.raises(asyncpg.exceptions.InsufficientPrivilegeError):
        async with conn.transaction():
            await conn.execute("DELETE FROM shared.aws_bill_month WHERE bill_id = $1", bill)


@pytest.mark.asyncio
async def test_cis_app_runs_the_whole_lifecycle_but_never_deletes_a_bill(conn):
    await _as_cis_app(conn)
    bill = await conn.fetchval(INSERT_BILL, "zz_fallback", "2026-10-01", 1, "estimated", True)
    await conn.fetchval(INSERT_LINE, bill, "service", "Amazon Zz Compute", None, "Usage", 3)
    await conn.execute("DELETE FROM shared.aws_bill_line WHERE bill_id = $1", bill)
    await conn.execute("UPDATE shared.aws_bill_month SET status = 'final', final_at = now() WHERE bill_id = $1", bill)
    await conn.execute(CLOSE, bill)
    assert await conn.fetchval("SELECT status FROM shared.aws_bill_month WHERE bill_id = $1", bill) == "closed"
    for table, priv, held in (("aws_bill_month", "SELECT", True), ("aws_bill_month", "INSERT", True),
                              ("aws_bill_month", "UPDATE", True), ("aws_bill_month", "DELETE", False),
                              ("aws_bill_month", "TRUNCATE", False), ("aws_bill_line", "DELETE", True),
                              ("aws_bill_line", "TRUNCATE", False)):
        assert await conn.fetchval("SELECT has_table_privilege('cis_app', $1, $2)", f"shared.{table}", priv) is held


@pytest.mark.asyncio
async def test_closed_only_from_final_and_never_inserted_closed(conn):
    bill = await conn.fetchval(INSERT_BILL, "zz_infra", "2026-09-01", 1, "estimated", True)
    await _refused(conn, CLOSE, bill)
    with pytest.raises(Refused):
        async with conn.transaction():
            await conn.execute("INSERT INTO shared.aws_bill_month (account_key, month, status, final_at, closed_at, "
                               "closed_by, estimated) VALUES ('zz_infra', '2026-08-01', 'closed', now(), now(), "
                               "'admin:zz', false)")
    await _refused(conn, "UPDATE shared.aws_bill_month SET month = '2026-07-01' WHERE bill_id = $1", bill)
    await _refused(conn, "UPDATE shared.aws_bill_month SET revision = 2 WHERE bill_id = $1", bill)
    await _refused(conn, "UPDATE shared.aws_bill_month SET account_key = 'zz_other' WHERE bill_id = $1", bill)
    # the CHECKs: a first-of-month date, a known status, closed with its actor and time
    await _refused(conn, "INSERT INTO shared.aws_bill_month (account_key, month, estimated) "
                         "VALUES ('zz_infra', '2026-09-15', true)")
    await _refused(conn, "INSERT INTO shared.aws_bill_month (account_key, month, estimated) "
                         "VALUES ('Zz Infra', '2026-06-01', true)")
    await conn.execute("UPDATE shared.aws_bill_month SET status = 'final', final_at = now() WHERE bill_id = $1", bill)
    await _refused(conn, "UPDATE shared.aws_bill_month SET status = 'closed' WHERE bill_id = $1", bill)


@pytest.mark.asyncio
async def test_a_correction_is_a_new_revision_after_the_close(conn):
    open_bill = await conn.fetchval(INSERT_BILL, "zz_infra", "2026-05-01", 1, "estimated", True)
    with pytest.raises(Refused):   # revision 1 still open: no second revision
        async with conn.transaction():
            await conn.fetchval(INSERT_BILL, "zz_infra", "2026-05-01", 2, "estimated", True)
    with pytest.raises(Refused):   # no revision 1 at all for this month
        async with conn.transaction():
            await conn.fetchval(INSERT_BILL, "zz_infra", "2026-04-01", 2, "estimated", True)
    assert open_bill
    closed = await _closed_bill(conn, "zz_corr")
    rev2 = await conn.fetchval(INSERT_BILL, "zz_corr", "2026-10-01", 2, "estimated", True)
    await conn.fetchval(INSERT_LINE, rev2, "service", "Amazon Zz Compute", None, "Credit", -4)
    await conn.execute("UPDATE shared.aws_bill_month SET credit_total = -4 WHERE bill_id = $1", rev2)
    with pytest.raises(asyncpg.exceptions.UniqueViolationError):
        async with conn.transaction():
            await conn.fetchval(INSERT_BILL, "zz_corr", "2026-10-01", 2, "estimated", True)
    rows = await conn.fetch("SELECT revision, status FROM shared.aws_bill_month WHERE account_key = 'zz_corr' "
                            "ORDER BY revision")
    assert [(r["revision"], r["status"]) for r in rows] == [(1, "closed"), (2, "estimated")]
    assert closed != rev2


@pytest.mark.asyncio
async def test_a_line_names_exactly_one_dimension(conn):
    bill = await conn.fetchval(INSERT_BILL, "zz_infra", "2026-03-01", 1, "estimated", True)
    with pytest.raises(Refused):
        async with conn.transaction():
            await conn.fetchval(INSERT_LINE, bill, "service", None, "AWS", "Usage", 1)
    with pytest.raises(Refused):
        async with conn.transaction():
            await conn.fetchval(INSERT_LINE, bill, "billing_entity", "Amazon Zz", "AWS", "Usage", 1)
    await conn.fetchval(INSERT_LINE, bill, "billing_entity", None, "AWS Marketplace", "Usage", 1)
    with pytest.raises(asyncpg.exceptions.UniqueViolationError):
        async with conn.transaction():
            await conn.fetchval(INSERT_LINE, bill, "billing_entity", None, "AWS Marketplace", "Usage", 2)


@pytest.mark.asyncio
async def test_rerun_changes_nothing(conn):
    body = open(M502, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    await _closed_bill(conn, "zz_rerun")
    before = await conn.fetchval("SELECT count(*) FROM shared.setting_definition")
    await conn.execute(body)
    assert await conn.fetchval("SELECT count(*) FROM shared.setting_definition") == before
    assert await conn.fetchval("SELECT status FROM shared.aws_bill_month WHERE account_key = 'zz_rerun'") == "closed"


@pytest.mark.asyncio
async def test_setting_values_stay_within_their_bounds(conn):
    ins = ("INSERT INTO shared.setting_value (key, value, version, proposed_by, reason, evidence_ref) "
           "VALUES ($1, $2::jsonb, 1, 'admin:zz-a', 'zz test: a reason of at least twenty characters', NULL) "
           "RETURNING id")
    for key, value in ((keys.WEAK_DROP_SHARE, "0.05"), (keys.WEAK_DROP_SHARE, "0.95"), (keys.CLOSE_DAY, "29"),
                       (keys.ACCOUNTS, '["infra", "zz_unknown"]')):
        with pytest.raises(Refused):
            async with conn.transaction():
                await conn.fetchval(ins, key, value)
    assert await conn.fetchval(ins, keys.WEAK_DROP_SHARE, "0.3") is not None
    assert await conn.fetchval(ins, keys.ACCOUNTS, '["infra"]') is not None
