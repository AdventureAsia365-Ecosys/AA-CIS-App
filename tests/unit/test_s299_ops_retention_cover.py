"""S299 (AA-838, AA-1197) — the retention kinds of the status page's events and external check results, and the cost
statement's bill coverage tolerance as settings (no DB).

The DB behaviour (CIS 507 rows, grants and index, DRY RUN / live deletes AS cis_app, open events and an incident's
timeline kept) is in tests/integration/test_s299_ops_retention_cover.py.
"""
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from api.services import cost_statement, cost_statement_settings as cs
from services.jobs import retention_job
from services.retention import policy, runner
from shared import ops_status_thresholds as th, settings
from shared.jobs.registry import get_kind
from shared.llm_client import capacity

EVENT, CHECK = "retention_ops_event", "retention_ops_external_check"
EVENT_KEY, CHECK_KEY = "cis.retention.ops_event_days", "cis.retention.ops_external_check_days"
NOW = datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)


@pytest.fixture
def served(monkeypatch):
    values = {}
    real = settings.get

    def fake(key, *a, **kw):
        if key in values:
            if isinstance(values[key], Exception):
                raise values[key]
            return values[key]
        return real(key, *a, **kw)
    monkeypatch.setattr(settings, "get", fake)
    return values


# ── A. retention_ops_event / retention_ops_external_check ───────────────────────────────────────────────────────

@pytest.mark.parametrize("kind, table, ts_col, id_col, part, key, days", [
    (EVENT, "acp_shared.ops_event", "ended_at", "event_id", "closed", EVENT_KEY, 30),
    (CHECK, "acp_shared.ops_external_check", "checked_at", "check_id", "raw", CHECK_KEY, 14),
])
def test_the_kinds_are_registered_background_retention_kinds(kind, table, ts_col, id_col, part, key, days):
    spec = policy.SPECS[kind]
    assert (spec.table, spec.ts_col, spec.id_col, spec.id_type) == (table, ts_col, id_col, "bigint")
    assert spec.rollup is None and spec.windows() == {part: days}
    assert all(not p.archive and "is_pilot" not in p.where for p in spec.parts)    # no archive, no tenant rows
    assert kind in retention_job.KINDS and get_kind(kind).background
    assert kind in capacity.KIND_LINES and capacity.KIND_LINES[kind] is None
    assert kind not in retention_job.OVERRIDE_KINDS
    assert policy.WINDOW_SETTINGS[(kind, part)] == key
    assert settings.definition(key).default_value == days
    assert policy.WINDOW_FLOORS[(kind, part)] == (th.HISTORY_DAYS,)


def test_the_compliance_and_report_lists_take_every_spec():
    from api.services import compliance_db
    assert {EVENT, CHECK} <= set(compliance_db.KINDS)


def test_the_bounds_of_the_window_settings():
    ev, ch = settings.definition(EVENT_KEY), settings.definition(CHECK_KEY)
    assert (ev.value_type, ev.unit, ev.min_value, ev.max_value) == ("int", "days", 14, 365)
    assert (ch.value_type, ch.unit, ch.min_value, ch.max_value) == ("int", "days", 7, 90)
    assert ev.approval == ch.approval == "maker_checker" and ev.enforced and ch.enforced


def test_an_event_is_a_candidate_only_once_it_ended_and_outside_every_incident_timeline():
    spec = policy.SPECS[EVENT]
    part = spec.parts[0]
    pred = runner.predicate(spec, part, [])
    assert pred.startswith("t.ended_at < $1 AND (NOT EXISTS (SELECT 1 FROM acp_shared.ops_incident i ")
    bound = int(settings.definition(th.INCIDENT_LOOKBACK_MIN).max_value)
    assert policy.INCIDENT_LOOKBACK_BOUND_MIN == bound == 1440         # the setting's bound, not the value in force
    assert f"t.occurred_at >= i.declared_at - make_interval(mins => {bound})" in pred
    assert "t.occurred_at <= coalesce(i.resolved_at, now())" in pred
    sql = runner.delete_batch_sql(spec, part, [], after=True)
    assert sql.startswith("DELETE FROM acp_shared.ops_event d WHERE d.event_id IN (SELECT t.event_id FROM "
                          "acp_shared.ops_event t WHERE t.ended_at < $1 ")
    assert "(t.ended_at, t.event_id) > ($3, $4::bigint)" in sql
    assert "ORDER BY t.ended_at, t.event_id LIMIT $2) RETURNING d.ended_at AS ts, d.event_id AS id" in sql
    assert "FOR UPDATE" not in sql
    assert runner.delete_sql(spec) == "DELETE FROM acp_shared.ops_event WHERE event_id = ANY($1::bigint[])"


def test_the_external_check_sql_uses_check_id():
    spec = policy.SPECS[CHECK]
    sql = runner.delete_batch_sql(spec, spec.parts[0], [], after=False)
    assert sql.startswith("DELETE FROM acp_shared.ops_external_check d WHERE d.check_id IN (SELECT t.check_id FROM "
                          "acp_shared.ops_external_check t WHERE t.checked_at < $1 ORDER BY t.checked_at, t.check_id ")
    assert " t.id" not in sql and "FOR UPDATE" not in sql
    count = runner.count_sql(spec, spec.parts[0], [])
    assert "min(t.checked_at) AS oldest" in count


@pytest.mark.parametrize("history, setting, expected", [
    (14, 30, 30),        # the defaults
    (30, 14, 30),        # the longest custom range keeps its rows
    (14, 90, 90),        # the setting when it is the largest
])
def test_the_event_window_never_goes_below_the_longest_range(served, history, setting, expected):
    served.update({th.HISTORY_DAYS: history, EVENT_KEY: setting})
    assert policy.current(policy.SPECS[EVENT]).windows() == {"closed": expected}


@pytest.mark.parametrize("history, setting, expected", [
    (14, 14, 14), (30, 7, 30), (7, 7, 7), (1, 60, 60),
])
def test_the_external_window_never_goes_below_the_longest_range(served, history, setting, expected):
    served.update({th.HISTORY_DAYS: history, CHECK_KEY: setting, th.SLO_WINDOW_DAYS: 90})   # the SLO is not a floor
    assert policy.current_specs()[CHECK].windows() == {"raw": expected}
    assert policy.spec_for(CHECK).windows() == {"raw": expected}


def test_the_new_floors_leave_the_other_kinds_alone(served):
    served.update({th.HISTORY_DAYS: 30})
    assert policy.current(policy.SPECS["retention_llm_cassette"]).windows() == {"raw": 30}
    assert policy.current(policy.SPECS["retention_job"]).windows() == {"succeeded": 30, "failed": 90}


def test_a_window_change_makes_the_next_scheduled_run_a_dry_run_again(served):
    before = policy.current(policy.SPECS[EVENT]).windows()
    served[EVENT_KEY] = 60
    assert policy.current(policy.SPECS[EVENT]).windows() != before


# ── B. the cost statement's coverage tolerance ──────────────────────────────────────────────────────────────────

def test_the_tolerance_defaults_equal_the_old_constants():
    assert cs.cover_tolerance() == (Decimal("1"), Decimal("0.2"))
    assert settings.definition(cs.COVER_USD).default_value == 1
    assert settings.definition(cs.COVER_SHARE).default_value == 0.2
    usd, share = settings.definition(cs.COVER_USD), settings.definition(cs.COVER_SHARE)
    assert (usd.value_type, usd.min_value, usd.max_value) == ("usd", 0, 100)
    assert (share.value_type, share.min_value, share.max_value) == ("numeric", 0, 1)
    assert cost_statement.COVER_TOLERANCE_USD is cs.COVER_TOLERANCE_USD     # the constants are only the fallback
    assert cost_statement.NO_DOUBLE_COUNT_RULE == cost_statement.rule_text()


def test_the_reader_serves_the_values_in_force(served):
    served.update({cs.COVER_USD: 5.0, cs.COVER_SHARE: 0.05})
    assert cs.cover_tolerance() == (Decimal("5.0"), Decimal("0.05"))


@pytest.mark.parametrize("usd, share", [
    (RuntimeError("registry down"), RuntimeError("registry down")),
    (None, "0.3"), (True, False), (101, 1.5), (-1, -0.1), (float("nan"), float("inf")),
])
def test_the_reader_falls_back_to_the_constants(served, usd, share):
    served.update({cs.COVER_USD: usd, cs.COVER_SHARE: share})
    assert cs.cover_tolerance() == (cs.COVER_TOLERANCE_USD, cs.COVER_TOLERANCE_SHARE)


@pytest.mark.parametrize("ledger, bill, usd, share, covered", [
    ("5.9", "1", "5", "0.2", True), ("6.1", "1", "5", "0.2", False),       # a 5 USD floor
    ("104.9", "100", "1", "0.05", True), ("105.1", "100", "1", "0.05", False),   # 5 % of the bill
    ("0.2", "0.2", "0", "0", True), ("0.21", "0.2", "0", "0", False),    # no tolerance at all
])
def test_covered_by_bill_takes_the_tolerance(ledger, bill, usd, share, covered):
    assert cost_statement.covered_by_bill(Decimal(ledger), Decimal(bill), Decimal(usd), Decimal(share)) is covered


def _aws(key, total):
    z = Decimal(0)
    return {"account_key": key, "revision": 1, "status": "final", "unblended_total": Decimal(total),
            "net_unblended_total": Decimal(total), "tax_total": z, "credit_total": z, "refund_total": z,
            "marketplace_total": z, "fetched_at": NOW, "closed_at": None}


def _meta(key):
    return {"label": f"Zz {key}", "account_id": None, "configured": True}


def _src(**over):
    s = {"aws": [_aws("llm_fallback", "100")], "expected": ["llm_fallback"],
         "llm": [{"provider": "bedrock", "account": "acc3", "calls": 50, "cost_usd": Decimal("115")}],
         "connections": {}, "fixed": [], "errors": []}
    s.update(over)
    return s


def test_the_statement_follows_the_tolerance_it_is_given():
    # 115 against a bill of 100: inside the default 20 %, outside a 10 % share
    default = cost_statement.build(date(2026, 10, 1), _src(), NOW, meta=_meta)
    assert default["left_out"][0]["covered"] is True
    assert not any(r["key"].startswith("bedrock_uncovered:") for r in default["rows"])
    assert "max(1 USD, 20 % of the bill)" in default["rule"]
    assert default["cover_tolerance"] == {"usd": 1.0, "share": 0.2}

    strict = cost_statement.build(date(2026, 10, 1), _src(cover_tolerance=(Decimal("2.5"), Decimal("0.1"))), NOW,
                                  meta=_meta)
    assert strict["left_out"][0]["covered"] is False and strict["left_out"][0]["uncovered_usd"] == 15.0
    assert [r["amount_usd"] for r in strict["rows"] if r["key"] == "bedrock_uncovered:llm_fallback"] == [15.0]
    assert "max(2.5 USD, 10 % of the bill)" in strict["rule"]
    assert strict["cover_tolerance"] == {"usd": 2.5, "share": 0.1}


def test_the_read_puts_the_tolerance_in_force_into_the_sources(monkeypatch):
    seen = {}
    real = cost_statement.build

    def spy(month, sources, generated_at, **kw):
        seen.update(sources)
        return real(month, sources, generated_at, meta=_meta)

    class Pool:
        async def fetch(self, sql, *args):
            return []

        async def fetchrow(self, sql, *args):
            return {"calls": 0, "cost_usd": Decimal(0)}

    import asyncio
    monkeypatch.setattr(cost_statement, "cover_tolerance", lambda: (Decimal("3"), Decimal("0.5")))
    monkeypatch.setattr(cost_statement, "fixed_plans", lambda month: ([], []))
    monkeypatch.setattr(cost_statement, "build", spy)
    st = asyncio.run(cost_statement.statement(Pool(), date(2026, 10, 1), now=NOW))
    assert seen["cover_tolerance"] == (Decimal("3"), Decimal("0.5"))
    assert "max(3 USD, 50 % of the bill)" in st["rule"]


def test_the_keys_are_named_by_the_reader_module():
    assert cs.ALL == (cs.FIXED_PLANS, cs.COVER_USD, cs.COVER_SHARE)
    assert cs.COVER_USD == "cis.spend.statement_cover_tolerance_usd"
    assert cs.COVER_SHARE == "cis.spend.statement_cover_tolerance_share"
