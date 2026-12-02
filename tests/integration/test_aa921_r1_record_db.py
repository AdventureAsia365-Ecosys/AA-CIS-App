"""AA-921 S302 (root ADR 0020 Note S302) — the writing-memory R1 record against real Postgres (conftest replays every
migration, so CIS 518 and the CIS 284 / 287 triggers are in place), logged in as cis_app, with the INVENTED golden
fixture of tests/unit/aa919_fake_golden.py and a fake judge (no model call). Each test rolls back.

Covers: CIS 518 is registered, its three rows equal the compiled defaults the reader serves (floors = defaults, guides
complete) and a re-run changes nothing; an r1 run of the R2 runner writes a finished writing_memory r1 row whose CHECKs
and result rows the triggers accept; a passing one is what `r1_gate.records` (the Releases drawer, mining and the
summary's `mine_trigger.r1`) reads, a failing one is not.
"""
import asyncio  # noqa: F401 — pytest-asyncio
import json
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from _rls_fixture_helpers import migration_body  # noqa: E402
from test_aa919_r2_shadow_store import OneConnPool, _flush, _golden, conn  # noqa: E402,F401,F811 — the conn fixture
from services.writing_memory import config as cfg  # noqa: E402
from services.writing_memory import mining, r1_gate, r2  # noqa: E402
from shared import settings  # noqa: E402

KEYS = {cfg.JUDGE_MIN_KAPPA_SETTING: 0.6, cfg.JUDGE_MIN_KAPPA_PAIRS_SETTING: 10,
        cfg.JUDGE_MIN_KAPPA_PER_LABEL_SETTING: 3}
PIN = {"judge_model": "gpt-zz", "judge_connection": "zz-direct"}


def _small_bar(monkeypatch):
    """The invented fixture holds 8 labelled a1 items (2 pass): serve a bar it can meet (an approved value would have
    to respect the definition's floors; the reader is bypassed here, the runner logic is what is under test)."""
    values = {cfg.JUDGE_MIN_KAPPA_PAIRS_SETTING: 6, cfg.JUDGE_MIN_KAPPA_PER_LABEL_SETTING: 2}
    real = settings.get
    monkeypatch.setattr(settings, "get", lambda key, tenant_id=None: values.get(key, real(key, tenant_id)))


def _label_judge(labels: dict[str, str], flip: frozenset = frozenset()):
    """Answers the item's golden label (or its opposite for `flip` items): a judge that agrees with the people."""
    async def j(pool, *, writer, source_text, output_text, run_id, item_id, arm):
        v = labels[item_id]
        if item_id in flip:
            v = "fail" if v == "pass" else "pass"
        return SimpleNamespace(verdict=v, score=8.0 if v == "pass" else 3.0, failure_codes=[], model="fake",
                               judge_version="v-test", cost_usd=0.0)
    return j


async def _labels(conn, set_id) -> dict[str, str]:
    rows = await conn.fetch("SELECT item_id::text AS item_id, label_verdict AS label FROM shared.eval_golden_item "
                            "WHERE set_id = $1::uuid AND writer = 'a1'", set_id)
    return {r["item_id"]: r["label"] for r in rows}


async def _no_writer(*a, **k):
    raise AssertionError("an r1 run never calls the writer")


@pytest.mark.asyncio
async def test_518_registered_rows_equal_the_compiled_defaults_and_rerun_is_a_noop(conn):
    assert await conn.fetchval("SELECT version AS ok FROM shared.schema_versions WHERE version = '518'") == "518"
    rows = {r["key"]: r for r in await conn.fetch(
        "SELECT key, default_value::text AS d, min_value::float AS lo, max_value::float AS hi, approval, impact, "
        "enforced, guide::text AS g, shared.setting_guide_complete(guide) AS guided "
        "FROM shared.setting_definition WHERE key = ANY($1::text[])", list(KEYS))}
    assert sorted(rows) == sorted(KEYS)
    for key, floor in KEYS.items():
        r, d = rows[key], settings.definition(key)
        assert json.loads(r["d"]) == floor == d.default_value and r["lo"] == floor == d.min_value, key
        assert r["hi"] == d.max_value and (r["approval"], r["impact"], r["enforced"]) == ("maker_checker", "high",
                                                                                           True), key
        assert json.loads(r["g"]) == settings.guide(key) and r["guided"] is True, key
    before = await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition WHERE key = ANY($1::text[])",
                                 list(KEYS))
    await conn.execute(migration_body(518))
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.setting_definition WHERE key = ANY($1::text[])",
                               list(KEYS)) == before == 3


@pytest.mark.asyncio
async def test_a_passing_r1_run_is_the_record_the_gate_reads(conn, monkeypatch):
    monkeypatch.delenv(r1_gate.R1_GATE_ENV, raising=False)
    _small_bar(monkeypatch)
    set_id = await _golden(conn)
    labels = await _labels(conn, set_id)
    await conn.execute("SET LOCAL ROLE cis_app")
    assert "a1" not in (await r1_gate.records(conn) or {})
    out = await r2.run_r2(r2.PgStore(OneConnPool(conn)), r2.R2Config(writer="a1", run_kind="r1", calibrate_only=True,
                                                                     cap_usd=0.5, **PIN),
                          writer_fn=_no_writer, judge_fn=_label_judge(labels), flush=_flush)
    assert (out.verdict, out.stop_reason, out.stopped_phase) == ("pass", "completed", "calibrate")
    run = await conn.fetchrow("SELECT run_kind, writer, release_id, verdict, judge_counts, judge_kappa::float AS k, "
                              "regression_detected, finished_at, details::text AS d "
                              "FROM shared.prompt_eval_runs WHERE id = $1::uuid", out.run_id)
    assert (run["run_kind"], run["writer"], run["release_id"], run["verdict"]) == ("r1", "a1", None, "pass")
    assert run["judge_counts"] is True and run["k"] == 1.0 and run["regression_detected"] is False
    assert run["finished_at"] is not None
    d = json.loads(run["d"])
    assert d["r1"]["verdict"] == "pass" and d["r1"]["pairs"] == 8 and d["calibration_bar"]["min_pairs"] == 6
    n = await conn.fetchval("SELECT count(*) AS n FROM shared.eval_item_result WHERE run_id = $1::uuid "
                            "AND arm = 'control' AND mode = 'rejudge'", out.run_id)
    assert n == 8
    recs = await r1_gate.records(conn)
    assert recs["a1"]["run_id"] == out.run_id
    assert r1_gate.problem("a1", recs) is None and r1_gate.problem("t2", recs)[0] == "r1_missing"
    assert mining.decide_run("manual", new_pass=0, runs_this_month=0, auto_runs_this_month=0, open_waves=0,
                             r1_writers=len(recs)) is None


@pytest.mark.asyncio
async def test_a_failing_r1_run_is_stored_and_unlocks_nothing(conn, monkeypatch):
    monkeypatch.delenv(r1_gate.R1_GATE_ENV, raising=False)
    _small_bar(monkeypatch)
    set_id = await _golden(conn)
    labels = await _labels(conn, set_id)
    passing = frozenset(i for i, v in labels.items() if v == "pass")       # the judge fails every text people passed
    await conn.execute("SET LOCAL ROLE cis_app")
    out = await r2.run_r2(r2.PgStore(OneConnPool(conn)), r2.R2Config(writer="a1", run_kind="r1", calibrate_only=True,
                                                                     cap_usd=0.5, **PIN),
                          writer_fn=_no_writer, judge_fn=_label_judge(labels, passing), flush=_flush)
    assert out.verdict == "fail" and not out.judge_counts
    run = await conn.fetchrow("SELECT verdict, judge_counts, regression_detected, details::text AS d "
                              "FROM shared.prompt_eval_runs WHERE id = $1::uuid", out.run_id)
    assert (run["verdict"], run["judge_counts"], run["regression_detected"]) == ("fail", False, False)
    assert json.loads(run["d"])["r1"]["reason"] == "kappa_below"
    assert "a1" not in (await r1_gate.records(conn) or {})
