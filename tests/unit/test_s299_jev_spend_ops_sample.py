"""S299 (AA-838, C4.3 W49 findings 3 and 7) — the Jev spend read and the ops_sample retention kind (no DB).

The DB behaviour (old vs new spend SQL parity, the index-only plan, the DRY RUN / live delete of status samples) is in
tests/integration/test_s299_jev_spend_ops_sample.py.
"""
import pytest

from services.jobs import retention_job
from services.retention import policy, runner
from shared import jev_credit, ops_status_thresholds as th, settings
from shared.jobs.registry import get_kind
from shared.llm_client import capacity

KIND = "retention_ops_sample"
KEY = "cis.retention.ops_sample_days"


# ── finding 3: JEV_SPEND_SQL ────────────────────────────────────────────────────────────────────

def _flat(sql: str) -> str:
    return " ".join(sql.split())


def test_jev_spend_reads_rolled_days_from_the_rollup_and_the_other_days_from_the_raw_ledger():
    sql = _flat(jev_credit.JEV_SPEND_SQL)
    assert sql.startswith("SELECT coalesce(sum(cost_usd), 0)::float AS spent")   # the unit fakes key on this text
    assert "FROM shared.llm_call_daily d WHERE d.provider = 'typesafe'" in sql
    assert "d.day >= $1::date" in sql
    # AA-1209 (S307): the raw part walks the UTC days from the first top-up, skips a rolled day once (not per row) and
    # range-scans the typesafe partial index on the other days only
    assert "FROM generate_series($1::date::timestamp AT TIME ZONE 'UTC'," in sql
    assert "(SELECT max(m.created_at) FROM shared.llm_call_log m WHERE m.provider = 'typesafe')" in sql
    assert ("CROSS JOIN LATERAL ( SELECT sum(l.cost_usd) AS cost_usd FROM shared.llm_call_log l WHERE "
            "l.provider = 'typesafe' AND l.created_at >= g.d AND l.created_at < g.d + interval '24 hours') s") in sql
    assert "NOT EXISTS (SELECT 1 FROM shared.llm_call_daily r WHERE r.day = (g.d AT TIME ZONE 'UTC')::date)" in sql
    assert "l.created_at AT TIME ZONE" not in sql                                 # no per-row day test any more
    assert sql.count("$1::date IS NOT NULL") == 2                                 # no top-up → 0 from both parts


def test_the_settings_card_and_the_check_share_one_spend_statement():
    from api.routers import admin_decisions
    assert admin_decisions._JEV_SPEND_SQL is jev_credit.JEV_SPEND_SQL


# ── finding 7: retention_ops_sample ─────────────────────────────────────────────────────────────

def test_the_kind_is_a_registered_background_retention_kind():
    spec = policy.SPECS[KIND]
    assert (spec.table, spec.ts_col, spec.id_col, spec.id_type) == ("acp_shared.ops_sample", "sampled_at",
                                                                      "sample_id", "bigint")
    assert spec.rollup is None and spec.windows() == {"raw": 30}
    assert all(not p.archive and p.where == "" for p in spec.parts)       # no archive, no pilot guard (no tenant)
    assert KIND in retention_job.KINDS and get_kind(KIND).background
    assert KIND in capacity.KIND_LINES and capacity.KIND_LINES[KIND] is None
    assert KIND not in retention_job.OVERRIDE_KINDS
    assert policy.WINDOW_SETTINGS[(KIND, "raw")] == KEY
    assert settings.definition(KEY).default_value == 30


def test_the_sql_uses_sample_id_for_the_keyset_and_the_delete():
    spec = policy.SPECS[KIND]
    part = spec.parts[0]
    first = runner.delete_batch_sql(spec, part, [], after=False)
    nxt = runner.delete_batch_sql(spec, part, [], after=True)
    assert first.startswith("DELETE FROM acp_shared.ops_sample d WHERE d.sample_id IN "
                            "(SELECT t.sample_id FROM acp_shared.ops_sample t WHERE t.sampled_at < $1 ")
    assert "ORDER BY t.sampled_at, t.sample_id LIMIT $2) RETURNING d.sampled_at AS ts, d.sample_id AS id" in first
    assert "(t.sampled_at, t.sample_id) > ($3, $4::bigint)" in nxt
    assert "FOR UPDATE" not in first + nxt and " t.id" not in first + nxt
    assert runner.delete_sql(spec) == "DELETE FROM acp_shared.ops_sample WHERE sample_id = ANY($1::bigint[])"
    guarded = runner.predicate(spec, part, [("acp_shared.x", "sample_ref")])
    assert 'r0."sample_ref" = t.sample_id' in guarded


class _FkConn:
    def __init__(self, rows):
        self.rows = rows

    async def fetch(self, sql, *args):
        return self.rows


@pytest.mark.asyncio
async def test_fk_refs_checks_the_specs_own_id_column():
    ok = [{"ref_table": "acp_shared.x", "ref_col": "sample_ref", "ncols": 1, "target_col": "sample_id",
           "conname": "x_fk"}]
    assert await runner.fk_refs(_FkConn(ok), "acp_shared.ops_sample", "sample_id") == [("acp_shared.x", "sample_ref")]
    with pytest.raises(runner.UnsupportedForeignKey):
        await runner.fk_refs(_FkConn(ok), "acp_shared.ops_sample")      # onto sample_id, but the spec says id


@pytest.fixture
def served(monkeypatch):
    values = {}
    real = settings.get

    def fake(key, *a, **kw):
        return values[key] if key in values else real(key, *a, **kw)
    monkeypatch.setattr(settings, "get", fake)
    return values


def test_the_window_in_force_follows_the_setting(served):
    served[KEY] = 45
    assert policy.spec_for(KIND).windows() == {"raw": 45}


@pytest.mark.parametrize("slo, history, setting, expected", [
    (30, 14, 30, 30),        # the defaults
    (60, 14, 30, 60),        # a longer error budget window keeps its samples
    (7, 21, 14, 21),         # the longest custom range keeps its samples
    (7, 14, 14, 14),         # the setting when it is the largest
])
def test_the_window_never_goes_below_the_status_pages_own_windows(served, slo, history, setting, expected):
    served.update({th.SLO_WINDOW_DAYS: slo, th.HISTORY_DAYS: history, KEY: setting})
    assert policy.current(policy.SPECS[KIND]).windows() == {"raw": expected}
    assert policy.current_specs()[KIND].windows() == {"raw": expected}


def test_floors_do_not_touch_the_other_kinds(served):
    served.update({th.SLO_WINDOW_DAYS: 90, th.HISTORY_DAYS: 30})
    assert policy.current(policy.SPECS["retention_llm_cassette"]).windows() == {"raw": 30}
    assert policy.current(policy.SPECS["retention_job"]).windows() == {"succeeded": 30, "failed": 90}
