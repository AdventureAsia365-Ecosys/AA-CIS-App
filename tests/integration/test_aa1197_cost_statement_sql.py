"""AA-1197 slice 3 (S299) — the cost statement's SQL and the PDF seal against the real schema (conftest replays every
migration). Each test runs in a transaction that is rolled back; invented connection keys ('zz-*'), amounts and a month
no seed touches (2025-03).

  * the statement reads the stored bill (latest revision), the LLM ledger (raw rows and rolled-up days, never both for
    one day; a row with no provider gets it from its model), DataForSEO and the geocoder; Bedrock rows are left out
    per serving account, the totals add each basis once;
  * a closed bill's PDF is sealed once with its frozen label and account ID and matches on the next download, even
    after the runtime label changes; an unresolved account ID and an open bill are never sealed.
"""
import os
import sys
import uuid
from datetime import date, datetime, timezone

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.services import bill_pdf, cost_statement  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
NOW = datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)
MONTH = date(2025, 3, 1)


ACCOUNT_ID = "123456789012"   # the AWS documentation example account, never a real one


def _meta(key):
    return {"account_key": key, "label": key, "account_id": ACCOUNT_ID, "configured": True}


@pytest_asyncio.fixture
async def conn(monkeypatch):
    monkeypatch.setattr(cost_statement.aws_bills, "account_meta", _meta)
    monkeypatch.setattr(cost_statement.aws_bills, "bill_accounts", lambda: ("infra", "llm_fallback"))
    monkeypatch.setattr(cost_statement, "fixed_plans", lambda month: ([], []))
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _bill(c, account, total, status="final"):
    bill = await c.fetchval(
        "INSERT INTO shared.aws_bill_month (account_key, month, status, unblended_total, net_unblended_total, "
        "estimated, final_at) VALUES ($1, $2, 'estimated', $3, $3, true, NULL) RETURNING bill_id",
        account, MONTH, total)
    if status in ("final", "closed"):
        await c.execute("UPDATE shared.aws_bill_month SET status = 'final', final_at = now(), estimated = false "
                        "WHERE bill_id = $1", bill)
    if status == "closed":
        await c.execute("UPDATE shared.aws_bill_month SET status = 'closed', closed_at = now(), closed_by = 'admin:zz' "
                        "WHERE bill_id = $1", bill)
    return bill


async def _call(c, provider, account, cost, day, model="invented-model"):
    await c.execute(
        "INSERT INTO shared.llm_call_log (id, stage, role, model, quality_signal, created_at, cost_usd, provider, "
        "account) VALUES ($1, 'adhoc_zz', 'writer', $6, '{}'::jsonb, $2, $3, $4, $5)",
        uuid.uuid4(), datetime(2025, 3, day, 12, tzinfo=timezone.utc), cost, provider, account, model)


@pytest.mark.asyncio
async def test_the_statement_reads_every_source_once(conn):
    await _bill(conn, "infra", "213.8718927776", "closed")
    await _call(conn, "anthropic", "zz-anthropic", 1.25, 3)
    await _call(conn, "anthropic", "zz-anthropic", 0.75, 4)
    await _call(conn, "bedrock", "acc3", 9.0, 4)                 # the fallback account: its bill is not stored
    await _call(conn, None, None, 2.0, 4, model="sonnet-4-6")    # before the provider column: Bedrock, main account
    await _call(conn, None, None, 0.25, 4, model="gpt-4.1")      # before the provider column: OpenAI
    await _call(conn, "typesafe", "typesafe", 0.5, 5)
    await _call(conn, "openai", "zz-openai", 100.0, 6)        # day 6 is rolled up: its raw row must not count again
    await conn.execute(
        "INSERT INTO shared.llm_call_daily (day, app, stage, role, model, provider, account, is_shadow, calls, "
        "fallback_calls, tokens_in, tokens_out, cost_usd, cache_read_tokens, cache_write_tokens, estimate_calls, "
        "refused_calls, error_calls, latency_ms_sum, latency_ms_count) VALUES ('2025-03-06', 'cis', 'adhoc_zz', "
        "'writer', 'invented-model', 'openai', 'zz-openai', false, 2, 0, 0, 0, 3.5, 0, 0, 0, 0, 0, 0, 0)")
    await conn.execute(
        "INSERT INTO shared.dfs_call_log (endpoint, cost_usd, cache_hit, fetched_live, created_at) "
        "VALUES ('zz/endpoint', 0.6, false, true, '2025-03-10 08:00+00')")
    await conn.execute(
        "INSERT INTO geo.geocode_call (provider, requests, cost_usd, endpoint, called_at) "
        "VALUES ('geoapify', 3, 0.03, 'search', '2025-03-11 08:00+00')")
    st = await cost_statement.statement(conn, MONTH, now=NOW)
    assert st["errors"] == []
    by_key = {r["key"]: r for r in st["rows"]}
    assert by_key["aws:infra"]["amount_exact"] == "213.8718927776" and by_key["aws:infra"]["status"] == "closed"
    anthropic = by_key["llm:anthropic:unattributed"]
    assert anthropic["amount_usd"] == 2.0 and anthropic["calls"] == 2
    assert by_key["llm:openai:unattributed"]["amount_usd"] == 3.75       # the rollup (not the raw 100) + the old row
    assert by_key["jev"]["amount_usd"] == 0.5
    assert by_key["dataforseo"]["amount_usd"] == 0.6 and by_key["geo:geoapify"]["amount_usd"] == 0.03
    left = {x["key"]: x for x in st["left_out"]}
    assert left["bedrock:infra"]["amount_usd"] == 2.0 and "inside the AWS bill" in left["bedrock:infra"]["reason"]
    assert left["bedrock:llm_fallback"]["amount_usd"] == 9.0
    assert left["bedrock:llm_fallback"]["reason"] == "Its AWS bill is not stored: not in the totals"
    assert st["totals"]["by_basis"] == {"aws_bill": 213.87, "ledger": 6.88, "fixed_plan": 0.0}
    assert [m["account_key"] for m in st["missing_accounts"]] == ["llm_fallback"]
    assert cost_statement.statement_csv(st).splitlines()[-1].endswith("220.75,")


@pytest.mark.asyncio
async def test_a_closed_bill_pdf_is_sealed_once_and_matches_again(conn):
    from api.services import aws_bills
    closed = await _bill(conn, "zz_infra", "213.8718927776", "closed")
    bill = await aws_bills.get_bill(conn, "zz_infra", MONTH)
    assert bill["bill_id"] == closed
    _, pdf, first = await bill_pdf.document(conn, bill, seal_as="admin:zz")
    renamed = {**await aws_bills.get_bill(conn, "zz_infra", MONTH), "label": "Renamed", "account_id": None}
    _, again_pdf, again = await bill_pdf.document(conn, renamed)
    assert first["state"] == "sealed" and again["state"] == "match" and again_pdf == pdf
    row = await conn.fetchrow("SELECT sha256, byte_size, account_label, account_id, generated_by "
                              "FROM shared.aws_bill_pdf WHERE bill_id = $1", closed)
    assert (row["sha256"], row["byte_size"], row["generated_by"]) == (first["sha256"], len(pdf), "admin:zz")
    assert (row["account_label"], row["account_id"]) == ("zz_infra", ACCOUNT_ID)
    unresolved = await _bill(conn, "zz_unresolved", "2", "closed")
    gone = {**await aws_bills.get_bill(conn, "zz_unresolved", MONTH), "account_id": None}
    assert (await bill_pdf.document(conn, gone, seal_as="admin:zz"))[2]["state"] == "unresolved"
    open_bill = await _bill(conn, "zz_fallback", "1.5", "final")
    out = await bill_pdf.document(conn, await aws_bills.get_bill(conn, "zz_fallback", MONTH), seal_as="admin:zz")
    assert out[2]["state"] == "not_closed"
    assert await conn.fetchval("SELECT count(*) FROM shared.aws_bill_pdf WHERE bill_id = ANY($1::bigint[])",
                               [open_bill, unresolved]) == 0
