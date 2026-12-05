"""AA-1279 (S305; root audit S300 section 7.1, risk 8, D6) — the reconciliation re-run over a November from the stored
tables, on real Postgres with the seeded connection registry (conftest replays every migration: the LLM serving,
main, fallback, vendor and the two switched-off Bedrock connections), the code's own SQL and invented figures only.

What the S300 capacity review found, and what the run must now say:
- the main account's small day about 20 times its Cost Explorer figure (1,924 %, a gap under one cent: the ratio
  rule) is a mismatch, and a December fetch
  that lost the November days (billing moved on 01/12) is never used;
- the LLM serving account is compared (it had no stored figure: ``no_data`` 20 days);
- the fallback account's 09/11 is compared with a fetch from after its payer change settled, not the 12/11 fetch at
  about $0;
- the switched-off connections write nothing;
- with the two vendor admin keys named (recorded cost reports), at least 90 % of the month's logged spend is compared.

Runs in a transaction that is rolled back; the secret read and the vendor HTTP are faked (no network, no key)."""
import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import asyncpg
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from services.llm_cost import reconcile, vendor_status  # noqa: E402
from shared.llm_client import connections  # noqa: E402

MAIN, FALLBACK, SERVING = "111122223333", "444455556666", "777788889999"
FIX = Path(__file__).resolve().parents[1] / "unit" / "fixtures" / "aa1279"
NOV = [date(2026, 11, 1) + timedelta(days=i) for i in range(30)]
TODAY = date(2026, 12, 5)
# The main account's day 1,924 % off, in its probe-only shape (S300 ledger: six probe calls, about 0.001 USD; the
# Cost Explorer figure about 0.000049 USD): a gap under the noise floor that only the ratio rule flags.
ODD_DAY = date(2026, 11, 22)
POLICY = reconcile.Policy(tolerance_pct=5.0, noise_floor_usd=0.01, ratio_limit=2.0, ratio_floor_usd=0.0005,
                          nightly_days=7,
                          view_changes={"acc3": (date(2026, 11, 11), 7), "acc2": (date(2026, 12, 1), None)})


def _ts(d, hour=12):
    return datetime(d.year, d.month, d.day, hour, tzinfo=timezone.utc)


def _fixture(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def _anthropic_days():
    out = {}
    for page in ("anthropic_cost_report_p1.json", "anthropic_cost_report_p2.json"):
        for b in _fixture(page)["data"]:
            out[date.fromisoformat(b["starting_at"][:10])] = sum(float(r["amount"]) for r in b["results"]) / 100
    return out


def _openai_days():
    return {datetime.fromtimestamp(b["start_time"], tz=timezone.utc).date():
            sum(r["amount"]["value"] for r in b["results"]) for b in _fixture("openai_costs.json")["data"]}


class Http:
    def __init__(self, pages):
        self.pages = list(pages)

    def get(self, url, params=None, headers=None):
        resp = MagicMock(status_code=200, text="")
        resp.json.return_value = self.pages.pop(0)
        return resp


FETCHERS = {
    "anthropic": lambda key, s, e, scope=None: reconcile.fetch_anthropic_costs(key, s, e, scope, http=Http(
        [_fixture("anthropic_cost_report_p1.json"), _fixture("anthropic_cost_report_p2.json")])),
    "openai": lambda key, s, e, scope=None: reconcile.fetch_openai_costs(key, s, e, scope, http=Http(
        [_fixture("openai_costs.json")])),
}


class Pool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def _acq(self):
        yield self.conn

    def acquire(self):
        return self._acq()


_LOG = ("INSERT INTO shared.llm_call_log (stage, role, model, tokens_in, tokens_out, cost_usd, quality_signal, "
        "created_at, account, connection_key, provider, status) "
        "VALUES ('zz_aa1279', 'writer', 'zz-model', 10, 10, $1, '{}'::jsonb, $2, $3, $3, 'zz', 'ok')")
_CE = ("INSERT INTO shared.cost_explorer_snapshot (account_id, service, period_start, period_end, amount_usd, unit, "
       "raw, fetched_at) VALUES ($1, $2, $3, $4, $5, 'USD', $6::jsonb, $7)")


async def _ce(conn, account, service, day, usage, fetched_at, usage_types=True):
    raw = {"Keys": [service], "record_types": {"Usage": usage}}
    if usage_types is not False and service == "Amazon Bedrock":
        raw["usage_types"] = usage_types if isinstance(usage_types, dict) else {"USW1-zz-model-input-tokens": usage}
    await conn.execute(_CE, account, service, day, day + timedelta(days=1), round(usage, 4), json.dumps(raw),
                       fetched_at)


async def _seed(conn):
    keys = {r["connection_key"] for r in await conn.fetch("SELECT connection_key FROM shared.llm_provider_connection")}
    if "acc2-usw2" not in keys and "acc2" in keys:      # the second main-account connection of Dev (migration 329)
        await conn.execute("CREATE TEMP TABLE zz_conn ON COMMIT DROP AS "
                           "SELECT * FROM shared.llm_provider_connection WHERE connection_key = 'acc2'")
        await conn.execute("UPDATE zz_conn SET connection_key = 'acc2-usw2', region = 'us-west-2', enabled = false")
        await conn.execute("INSERT INTO shared.llm_provider_connection SELECT * FROM zz_conn")
        keys.add("acc2-usw2")
    needed = {"acc1", "acc2", "acc2-usw2", "acc3", "anthropic-direct", "openai-direct", "bedrock-llm-org"}
    if not needed <= keys:
        pytest.skip(f"seeded registry lacks {sorted(needed - keys)}")
    await conn.execute("UPDATE shared.llm_provider_connection SET enabled = true "
                       "WHERE connection_key IN ('acc1', 'acc2', 'acc3', 'anthropic-direct', 'openai-direct')")
    await conn.execute("UPDATE shared.llm_provider_connection SET enabled = false "
                       "WHERE connection_key IN ('acc2-usw2', 'bedrock-llm-org')")
    await conn.execute("DELETE FROM shared.llm_cost_reconcile")
    for key in ("acc2-usw2", "bedrock-llm-org"):     # rows an earlier run wrote for the switched-off connections
        await conn.execute("INSERT INTO shared.llm_cost_reconcile (connection_key, day, source, status, logged_usd, "
                           "logged_calls, details) VALUES ($1, '2026-11-05', 'aws_cost_explorer', 'error', 0, 0, "
                           "'{}'::jsonb)", key)
    await conn.execute("UPDATE shared.llm_connection_cost_policy SET usage_secret_name = NULL")
    anthropic, openai = _anthropic_days(), _openai_days()
    lost_view = _ts(date(2026, 12, 4), 1)
    for d in NOV:
        # LLM serving account: matches its December fetch (filtered on itself, usage types split)
        await conn.execute(_LOG, 0.010, _ts(d), "acc1")
        await _ce(conn, SERVING, "Amazon Bedrock", d, 0.0101, _ts(date(2026, 12, 3), 1))
        # main account: a fetch of 30/11 from before the usage-type split (Guardrail inside), and the lost December view
        main_logged = 0.000592 if d == ODD_DAY else 0.0016      # with the switched-off peer's 0.0004: 0.000992
        await conn.execute(_LOG, main_logged, _ts(d), "acc2")
        await conn.execute(_LOG, 0.0004, _ts(d, 13), "acc2-usw2")
        gross = 0.000049 if d == ODD_DAY else 0.0276
        await _ce(conn, MAIN, "Amazon Bedrock", d, gross, _ts(date(2026, 11, 30), 3), usage_types=False)
        await _ce(conn, MAIN, "Amazon Bedrock", d, 0.0, lost_view, usage_types={})
        # fallback account: 09/11 carries the real use; the 12/11 fetch (right after the payer change) showed ~$0
        fb = 0.928 if d == date(2026, 11, 9) else 0.003
        await conn.execute(_LOG, fb, _ts(d), "acc3")
        await _ce(conn, FALLBACK, "Claude Zz (Amazon Bedrock Edition)", d, fb, _ts(date(2026, 11, 30), 2))
        await conn.execute(_LOG, anthropic[d], _ts(d), "anthropic-direct")
        await conn.execute(_LOG, openai[d], _ts(d), "openai-direct")
    await _ce(conn, FALLBACK, "Claude Zz (Amazon Bedrock Edition)", date(2026, 11, 9), 0.0004,
              _ts(date(2026, 11, 12), 2))


async def _run(conn):
    return await reconcile.reconcile(Pool(conn), days=30, end_day=date(2026, 11, 30), today=TODAY, fetchers=FETCHERS,
                                     own_account=lambda: MAIN, policy=POLICY)


async def _rows(conn):
    rows = await conn.fetch("SELECT connection_key, day, status, provider_usd::float AS provider_usd, "
                            "diff_pct::float AS diff_pct, details "
                            "FROM shared.llm_cost_reconcile WHERE day >= '2026-11-01' AND day < '2026-12-01'")
    return {(r["connection_key"], r["day"]): r for r in rows}


def _adb(fn):
    async def go():
        conn = await asyncpg.connect(host=DB_HOST, port=DB_PORT, database=DB_NAME, user=DB_USER, password=DB_PASS)
        tr = conn.transaction()
        await tr.start()
        try:
            return await fn(conn)
        finally:
            await tr.rollback()
            await conn.close()
    return asyncio.run(go())


@pytest.fixture
def accounts(monkeypatch):
    monkeypatch.setenv("BEDROCK_ACCT_PRIMARY", FALLBACK)
    monkeypatch.setenv("BEDROCK_ACCT_PAYER", SERVING)
    monkeypatch.setattr(connections, "_fetch_secret", MagicMock(return_value=json.dumps({"admin_key": "adm-zz"})))


def test_november_without_the_vendor_keys(accounts):
    async def body(conn):
        await _seed(conn)
        out = await _run(conn)
        return out, await _rows(conn)

    out, rows = _adb(body)
    # the 1,924 % day is flagged; the other main-account days cannot be judged without the Guardrail split
    assert rows[("acc2", ODD_DAY)]["status"] == "mismatch"
    assert rows[("acc2", ODD_DAY)]["diff_pct"] == pytest.approx(1924.49, abs=0.01)
    assert {rows[("acc2", d)]["status"] for d in NOV if d != ODD_DAY} == {"no_data"}
    assert all(r["provider_usd"] != 0 for k, r in rows.items() if k[0] == "acc2")       # the lost view never used
    # the LLM serving account and the fallback account are compared, 09/11 included
    assert {rows[("acc1", d)]["status"] for d in NOV} == {"ok"}
    assert rows[("acc3", date(2026, 11, 9))]["status"] == "ok"
    assert rows[("acc3", date(2026, 11, 9))]["provider_usd"] == pytest.approx(0.928)
    assert json.loads(rows[("acc3", date(2026, 11, 9))]["details"])["payer_changed_on"] == "2026-11-11"
    # switched off: no rows, and listed
    assert not any(k[0] in ("acc2-usw2", "bedrock-llm-org") for k in rows)
    assert {"acc2-usw2", "bedrock-llm-org"} <= set(out["skipped_disabled"])
    assert {rows[("anthropic-direct", d)]["status"] for d in NOV} == {"not_configured"}
    assert out["coverage"]["compared_pct"] < 10                                      # the vendors are ~92 %
    assert ODD_DAY.isoformat() in [m["day"] for m in out["mismatches"] if m["connection_key"] == "acc2"]


def test_november_with_the_vendor_keys_reaches_ninety_percent(accounts):
    async def body(conn):
        await _seed(conn)
        await conn.execute(
            "UPDATE shared.llm_connection_cost_policy SET usage_secret_name = 'aa-llm/dev/' || connection_key || "
            "'-admin-usage' WHERE connection_key IN ('anthropic-direct', 'openai-direct')")
        missing = await conn.fetch(
            "SELECT k FROM unnest(ARRAY['anthropic-direct', 'openai-direct']) k WHERE NOT EXISTS ("
            "SELECT 1 FROM shared.llm_connection_cost_policy p WHERE p.connection_key = k)")
        for r in missing:
            await conn.execute(
                "INSERT INTO shared.llm_connection_cost_policy (connection_key, alert_pct, hard_stop, "
                "usage_secret_name, updated_by) VALUES ($1, 80, true, $2, 'admin:zz')",
                r["k"], f"aa-llm/dev/{r['k']}-admin-usage")
        out = await _run(conn)
        status = await vendor_status.read(conn, datetime(2026, 12, 1, 3, tzinfo=timezone.utc))
        return out, await _rows(conn), status

    out, rows, status = _adb(body)
    assert {rows[("anthropic-direct", d)]["status"] for d in NOV} == {"ok"}
    assert {rows[("openai-direct", d)]["status"] for d in NOV} == {"ok"}
    assert out["coverage"]["compared_pct"] >= 90
    assert rows[("acc2", ODD_DAY)]["status"] == "mismatch"
    assert status["anthropic-direct"]["usage_secret_name"] == "aa-llm/dev/anthropic-direct-admin-usage"
    assert status["anthropic-direct"]["state"] == "pending"           # December has no stored vendor day yet
    assert "adm-zz" not in json.dumps(out, default=str)


def test_the_vendor_status_reads_the_stored_rows_and_the_credit_ledger(accounts):
    async def body(conn):
        await _seed(conn)
        await conn.execute("UPDATE shared.llm_connection_cost_policy SET usage_secret_name = "
                           "'aa-llm/dev/anthropic-direct-admin-usage' WHERE connection_key = 'anthropic-direct'")
        if not await conn.fetchval("SELECT count(*) AS n FROM shared.llm_connection_cost_policy "
                                   "WHERE connection_key = 'anthropic-direct'"):
            pytest.skip("no cost policy row for anthropic-direct in this DB")
        await _run(conn)
        await conn.execute("DELETE FROM shared.provider_credit_topup WHERE connection_key = 'anthropic-direct'")
        await conn.execute("INSERT INTO shared.provider_credit_topup (connection_key, kind, effective_at, amount_usd, "
                           "created_by) VALUES ('anthropic-direct', 'opening_balance', $1, 500, 'admin:zz')",
                           _ts(date(2026, 11, 20), 0))
        return await vendor_status.read(conn, datetime(2026, 11, 30, 23, tzinfo=timezone.utc))

    v = _adb(body)["anthropic-direct"]
    days = _anthropic_days()
    assert v["state"] == "connected" and v["month_to_date"]["days_compared"] == 30
    expected_vendor = sum(days[d] for d in NOV if d > date(2026, 11, 20))
    assert v["credit"]["vendor_spent_usd"] == pytest.approx(expected_vendor, abs=1e-4)
    assert v["credit"]["logged_unreported_usd"] == pytest.approx(days[date(2026, 11, 20)], abs=1e-4)
    assert v["credit"]["estimated_left_usd"] == pytest.approx(500 - expected_vendor - days[date(2026, 11, 20)],
                                                              abs=1e-3)
