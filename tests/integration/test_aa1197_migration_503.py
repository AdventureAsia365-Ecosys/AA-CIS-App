"""AA-1197 slice 3 (S299) — CIS 503: the insert-only seal of a closed month's AWS bill PDF and the fixed plans setting
of the monthly cost statement (conftest replays every migration). Each test runs in a transaction that is rolled back;
invented account keys ('zz_*'), hashes and amounts only.

  * registered; the setting row equals the compiled default the reader serves; a value that is not an object is refused
    (the plan shape is checked by the API, cost_statement_settings.value_problem);
  * a seal is inserted only for a closed bill (estimated / final refused), never updated or deleted, never truncated,
    for the test superuser AND for cis_app; one seal per bill and renderer version, a second renderer gets its own;
  * cis_app holds SELECT and INSERT only;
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
from api.services import cost_statement_settings as keys  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M503 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations", "503_aa1197_aws_bill_pdf.sql")
Refused = asyncpg.exceptions.CheckViolationError
SHA = "a" * 64

INSERT_BILL = """INSERT INTO shared.aws_bill_month (account_key, month, revision, status, unblended_total,
                     net_unblended_total, estimated, final_at)
                 VALUES ($1, $2::text::date, 1, 'estimated', 213.8718927776, 213.8718927776, true, NULL)
                 RETURNING bill_id"""
FINAL = "UPDATE shared.aws_bill_month SET status = 'final', final_at = now(), estimated = false WHERE bill_id = $1"
CLOSE = """UPDATE shared.aws_bill_month SET status = 'closed', closed_at = now(), closed_by = 'admin:zz-close'
            WHERE bill_id = $1"""
ACCOUNT_ID = "123456789012"   # the AWS documentation example account, never a real one
SEAL = """INSERT INTO shared.aws_bill_pdf (bill_id, renderer, sha256, byte_size, account_label, account_id,
                                           generated_by)
          VALUES ($1, $2, $3, 4321, 'Zz infrastructure', '123456789012', 'admin:zz-seal')"""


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


async def _refused(c, sql, *args, error=Refused):
    with pytest.raises(error):
        async with c.transaction():
            await c.execute(sql, *args)


async def _as_cis_app(c):
    """The replay leaves cis_app without USAGE on shared (conftest undoes CIS 244's grants); rolled back."""
    await c.execute("GRANT USAGE ON SCHEMA shared TO cis_app")
    await c.execute("SET LOCAL ROLE cis_app")


async def _bill(c, account="zz_infra", month="2026-10-01", status="closed"):
    bill = await c.fetchval(INSERT_BILL, account, month)
    if status in ("final", "closed"):
        await c.execute(FINAL, bill)
    if status == "closed":
        await c.execute(CLOSE, bill)
    return bill


@pytest.mark.asyncio
async def test_503_registered_and_the_setting_is_the_compiled_default(conn):
    assert await conn.fetchval("SELECT version FROM shared.schema_versions WHERE version = '503'") == "503"
    row = await conn.fetchrow(
        "SELECT default_value::text AS d, value_type, min_value::float AS lo, max_value::float AS hi, unit, area, "
        "scope_kind, impact, approval, evidence_required, env_override, enforced, label, "
        "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1",
        keys.FIXED_PLANS)
    assert row is not None
    d = settings.definition(keys.FIXED_PLANS)
    assert json.loads(row["d"]) == {} == d.default_value
    assert (row["value_type"], row["lo"], row["hi"], row["unit"]) == ("json", None, None, "USD/month")
    assert (row["area"], row["scope_kind"], row["impact"], row["approval"]) == ("spend", "platform", "low", "single")
    assert row["evidence_required"] is False and row["env_override"] is None and row["enforced"] is True
    assert row["guided"] is True and row["label"] == d.label


@pytest.mark.asyncio
async def test_the_setting_value_must_be_an_object(conn):
    ins = ("INSERT INTO shared.setting_value (key, value, version, proposed_by, reason, evidence_ref) "
           "VALUES ($1, $2::jsonb, 1, 'admin:zz-a', 'zz test: a reason of at least twenty characters', NULL) "
           "RETURNING id")
    for value in ('"Zz plan"', '20'):
        with pytest.raises(Refused):
            async with conn.transaction():
                await conn.fetchval(ins, keys.FIXED_PLANS, value)
    assert await conn.fetchval(ins, keys.FIXED_PLANS, '{"Zz hosting": {"usd": 20, "from": "2026-10"}}') is not None


@pytest.mark.asyncio
async def test_only_a_closed_bill_is_sealed(conn):
    estimated = await _bill(conn, month="2026-08-01", status="estimated")
    final = await _bill(conn, month="2026-09-01", status="final")
    await _refused(conn, SEAL, estimated, "aws-bill-pdf/1", SHA)
    await _refused(conn, SEAL, final, "aws-bill-pdf/1", SHA)
    closed = await _bill(conn)
    await conn.execute(SEAL, closed, "aws-bill-pdf/1", SHA)
    row = await conn.fetchrow("SELECT sha256, byte_size, account_label, account_id, generated_by "
                              "FROM shared.aws_bill_pdf WHERE bill_id = $1", closed)
    assert (row["sha256"], row["byte_size"], row["generated_by"]) == (SHA, 4321, "admin:zz-seal")
    assert (row["account_label"], row["account_id"]) == ("Zz infrastructure", ACCOUNT_ID)


@pytest.mark.asyncio
async def test_a_seal_is_never_changed_and_a_new_renderer_gets_its_own(conn):
    bill = await _bill(conn)
    await conn.execute(SEAL, bill, "aws-bill-pdf/1", SHA)
    await _refused(conn, SEAL, bill, "aws-bill-pdf/1", "b" * 64, error=asyncpg.exceptions.UniqueViolationError)
    await _refused(conn, "UPDATE shared.aws_bill_pdf SET sha256 = $2 WHERE bill_id = $1", bill, "c" * 64)
    await _refused(conn, "DELETE FROM shared.aws_bill_pdf WHERE bill_id = $1", bill)
    await _refused(conn, "TRUNCATE shared.aws_bill_pdf")
    await conn.execute(SEAL, bill, "aws-bill-pdf/2", "d" * 64)
    rows = await conn.fetch("SELECT renderer, sha256 FROM shared.aws_bill_pdf WHERE bill_id = $1 ORDER BY renderer",
                            bill)
    assert [(r["renderer"], r["sha256"]) for r in rows] == [("aws-bill-pdf/1", SHA), ("aws-bill-pdf/2", "d" * 64)]


@pytest.mark.asyncio
async def test_bad_values_are_refused(conn):
    bill = await _bill(conn)
    await _refused(conn, SEAL, bill, "aws-bill-pdf/1", "A" * 64)          # upper-case hex
    await _refused(conn, SEAL, bill, "aws-bill-pdf/1", "a" * 63)
    await _refused(conn, SEAL, bill, "Bill PDF", SHA)
    ins = ("INSERT INTO shared.aws_bill_pdf (bill_id, renderer, sha256, byte_size, account_label, account_id, "
           "generated_by) VALUES ($1, 'aws-bill-pdf/1', $2, $3, $4, $5, 'admin:zz')")
    await _refused(conn, ins, bill, SHA, 0, "Zz", ACCOUNT_ID)                  # empty file
    await _refused(conn, ins, bill, SHA, 10, "", ACCOUNT_ID)                   # no label
    await _refused(conn, ins, bill, SHA, 10, "Zz", "<not-resolved>")           # an unresolved account ID
    await _refused(conn, ins, bill, SHA, 10, "Zz", "12345678901")              # 11 digits


@pytest.mark.asyncio
async def test_cis_app_seals_but_never_updates_or_deletes(conn):
    bill = await _bill(conn, account="zz_fallback")
    await _as_cis_app(conn)
    await conn.execute(SEAL, bill, "aws-bill-pdf/1", SHA)
    assert await conn.fetchval("SELECT count(*) FROM shared.aws_bill_pdf WHERE bill_id = $1", bill) == 1
    denied = asyncpg.exceptions.InsufficientPrivilegeError
    await _refused(conn, "UPDATE shared.aws_bill_pdf SET byte_size = 1 WHERE bill_id = $1", bill, error=denied)
    await _refused(conn, "DELETE FROM shared.aws_bill_pdf WHERE bill_id = $1", bill, error=denied)
    for priv, held in (("SELECT", True), ("INSERT", True), ("UPDATE", False), ("DELETE", False), ("TRUNCATE", False)):
        assert await conn.fetchval("SELECT has_table_privilege('cis_app', 'shared.aws_bill_pdf', $1)", priv) is held


@pytest.mark.asyncio
async def test_rerun_changes_nothing(conn):
    body = open(M503, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    bill = await _bill(conn, account="zz_rerun")
    await conn.execute(SEAL, bill, "aws-bill-pdf/1", SHA)
    before = await conn.fetchval("SELECT count(*) FROM shared.setting_definition")
    await conn.execute(body)
    assert await conn.fetchval("SELECT count(*) FROM shared.setting_definition") == before
    assert await conn.fetchval("SELECT sha256 FROM shared.aws_bill_pdf WHERE bill_id = $1", bill) == SHA
