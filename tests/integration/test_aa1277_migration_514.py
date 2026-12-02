"""AA-1277 (S301) — CIS 514: the reseller invoice of a month's AWS bill (conftest replays every migration). Each test
runs in a transaction that is rolled back; invented account keys ('zz_*'), numbers and a tiny fake PDF only.

  * registered; an invoice is inserted only as an open proposal, one open proposal per account and month;
  * the CHECKs: PDF bytes start with %PDF- and their SHA-256 is the stored hash, USD only, date not before the month;
  * the moves: proposed -> approved | rejected (with a note) | withdrawn, approved -> superseded; nothing else, the
    invoice fields never change, no DELETE, no TRUNCATE;
  * a bill links only an approved invoice of its own account and month, with source 'invoice', and never loses it;
  * once the bill is closed the invoice it links is frozen (no supersede) and the bill row too (CIS 502);
  * every rule holds for cis_app, which holds SELECT, INSERT, UPDATE only;
  * a re-run of the file changes nothing.
"""
import hashlib
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M514 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations", "514_aa1277_aws_bill_invoice.sql")
Refused = asyncpg.exceptions.CheckViolationError
PDF = b"%PDF-1.4\n% SYNTHETIC zz invoice\n%%EOF\n"
SHA = hashlib.sha256(PDF).hexdigest()

INSERT_INVOICE = """INSERT INTO shared.aws_bill_invoice (account_key, month, invoice_number, invoice_date, amount_usd,
                        pdf, pdf_sha256, pdf_filename, proposed_by)
                    VALUES ($1, $2::text::date, $3, $4::text::date, $5, $6, $7, 'zz-invoice.pdf', 'admin:zz-maker')
                    RETURNING invoice_id"""
APPROVE = """UPDATE shared.aws_bill_invoice SET status = 'approved', decided_by = 'admin:zz-checker',
                    decided_at = now(), estimate_usd = 180.25 WHERE invoice_id = $1"""
INSERT_BILL = """INSERT INTO shared.aws_bill_month (account_key, month, revision, status, unblended_total,
                     net_unblended_total, estimated, final_at)
                 VALUES ($1, $2::text::date, 1, 'estimated', 180.25, 180.25, true, NULL)
                 RETURNING bill_id"""
LINK = """UPDATE shared.aws_bill_month SET invoice_id = $2, source = 'invoice', status = 'final',
                 final_at = coalesce(final_at, now()) WHERE bill_id = $1"""
CLOSE = """UPDATE shared.aws_bill_month SET status = 'closed', closed_at = now(), closed_by = 'admin:zz-close'
            WHERE bill_id = $1"""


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


async def _invoice(c, account="zz_infra", month="2026-11-01", number="ZZ-INV-0001", amount="231.40"):
    return await c.fetchval(INSERT_INVOICE, account, month, number, "2026-12-03", amount, PDF, SHA)


@pytest.mark.asyncio
async def test_514_registered_and_columns_exist(conn):
    assert await conn.fetchval("SELECT version FROM shared.schema_versions WHERE version = '514'") == "514"
    cols = {r["column_name"] for r in await conn.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'shared' "
        "AND table_name = 'aws_bill_month'")}
    assert {"invoice_id", "source"} <= cols


@pytest.mark.asyncio
@pytest.mark.parametrize("as_app", [False, True])
async def test_the_lifecycle_and_its_refusals(conn, as_app):
    if as_app:
        await _as_cis_app(conn)
    inv = await _invoice(conn)
    # one open proposal per account and month
    await _refused(conn, INSERT_INVOICE, "zz_infra", "2026-11-01", "ZZ-INV-0002", "2026-12-03", "1", PDF, SHA,
                   error=asyncpg.exceptions.UniqueViolationError)
    # the invoice fields never change, estimate_usd only at an approval
    await _refused(conn, "UPDATE shared.aws_bill_invoice SET amount_usd = 1 WHERE invoice_id = $1", inv)
    await _refused(conn, "UPDATE shared.aws_bill_invoice SET pdf = $2 WHERE invoice_id = $1", inv, PDF + b"x")
    await _refused(conn, "UPDATE shared.aws_bill_invoice SET status = 'withdrawn', decided_by = 'admin:zz-maker', "
                         "decided_at = now(), estimate_usd = 1 WHERE invoice_id = $1", inv)
    # a rejection needs a note; proposed -> superseded is not a move
    await _refused(conn, "UPDATE shared.aws_bill_invoice SET status = 'rejected', decided_by = 'admin:zz-checker', "
                         "decided_at = now() WHERE invoice_id = $1", inv)
    await _refused(conn, "UPDATE shared.aws_bill_invoice SET status = 'superseded', superseded_at = now() "
                         "WHERE invoice_id = $1", inv)
    await conn.execute(APPROVE, inv)
    # approved -> proposed / rejected is not a move; no DELETE
    await _refused(conn, "UPDATE shared.aws_bill_invoice SET status = 'proposed', decided_by = NULL, decided_at = NULL "
                         "WHERE invoice_id = $1", inv)
    await _refused(conn, "DELETE FROM shared.aws_bill_invoice WHERE invoice_id = $1", inv,
                   error=asyncpg.exceptions.InsufficientPrivilegeError if as_app else Refused)
    # a bill links an approved invoice of its own account and month only
    bill = await conn.fetchval(INSERT_BILL, "zz_infra", "2026-11-01")
    other = await conn.fetchval(INSERT_BILL, "zz_infra", "2026-10-01")
    await _refused(conn, LINK, other, inv)
    await _refused(conn, "UPDATE shared.aws_bill_month SET invoice_id = $2 WHERE bill_id = $1", bill, inv)  # source ce
    await conn.execute(LINK, bill, inv)
    row = await conn.fetchrow("SELECT status, source, invoice_id FROM shared.aws_bill_month WHERE bill_id = $1", bill)
    assert (row["status"], row["source"], row["invoice_id"]) == ("final", "invoice", inv)
    # an invoice-backed bill never loses its invoice
    await _refused(conn, "UPDATE shared.aws_bill_month SET invoice_id = NULL, source = 'ce' WHERE bill_id = $1", bill)
    # a newer approved invoice supersedes the first while the bill is open
    newer = await _invoice(conn, number="ZZ-INV-0001-R")
    await conn.execute(APPROVE, newer)
    await conn.execute("UPDATE shared.aws_bill_invoice SET status = 'superseded', superseded_at = now() "
                       "WHERE invoice_id = $1", inv)
    await conn.execute(LINK, bill, newer)
    # closed: the bill and the invoice it links are frozen
    await conn.execute(CLOSE, bill)
    await _refused(conn, "UPDATE shared.aws_bill_invoice SET status = 'superseded', superseded_at = now() "
                         "WHERE invoice_id = $1", newer)
    await _refused(conn, LINK, bill, inv)


@pytest.mark.asyncio
async def test_the_pdf_hash_currency_and_date_checks(conn):
    await _refused(conn, INSERT_INVOICE, "zz_infra", "2026-11-01", "ZZ-1", "2026-12-03", "1", b"not a pdf",
                   hashlib.sha256(b"not a pdf").hexdigest())
    await _refused(conn, INSERT_INVOICE, "zz_infra", "2026-11-01", "ZZ-1", "2026-12-03", "1", PDF, "b" * 64)
    await _refused(conn, INSERT_INVOICE, "zz_infra", "2026-11-01", "ZZ-1", "2026-10-31", "1", PDF, SHA)
    await _refused(conn, INSERT_INVOICE, "zz_infra", "2026-11-01", "ZZ-1", "2026-12-03", "-1", PDF, SHA)
    await _refused(conn, INSERT_INVOICE, "zz_infra", "2026-11-01", " ZZ-1", "2026-12-03", "1", PDF, SHA)
    await _refused(conn, INSERT_INVOICE.replace("'zz-invoice.pdf'", "'../zz.pdf'"), "zz_infra", "2026-11-01", "ZZ-1",
                   "2026-12-03", "1", PDF, SHA)
    inv = await _invoice(conn)
    await _refused(conn, "UPDATE shared.aws_bill_invoice SET currency = 'EUR' WHERE invoice_id = $1", inv)
    # an insert straight as approved is refused
    await _refused(conn, INSERT_INVOICE.replace("proposed_by)", "proposed_by, status, decided_by, decided_at)")
                   .replace("'admin:zz-maker')", "'admin:zz-maker', 'approved', 'admin:zz', now())"),
                   "zz_infra", "2026-09-01", "ZZ-2", "2026-12-03", "1", PDF, SHA)


@pytest.mark.asyncio
async def test_truncate_is_refused_and_cis_app_grants(conn):
    await _refused(conn, "TRUNCATE shared.aws_bill_invoice CASCADE")
    privs = {r["privilege_type"] for r in await conn.fetch(
        "SELECT privilege_type FROM information_schema.role_table_grants WHERE grantee = 'cis_app' "
        "AND table_schema = 'shared' AND table_name = 'aws_bill_invoice'")}
    assert privs == {"SELECT", "INSERT", "UPDATE"}


@pytest.mark.asyncio
async def test_a_rerun_changes_nothing(conn):
    inv = await _invoice(conn)
    sql = open(M514, encoding="utf-8").read().replace("BEGIN;", "").replace("COMMIT;", "")
    await conn.execute(sql)
    assert await conn.fetchval("SELECT status FROM shared.aws_bill_invoice WHERE invoice_id = $1", inv) == "proposed"
    assert await conn.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = '514'") == 1
