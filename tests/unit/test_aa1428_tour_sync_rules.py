"""AA-1428 (S314) — the rules of the tour sync check without a database: what a run may claim, when one is due, when a
wave may close, and that every check is written for a person in both languages."""
import re
from datetime import datetime, timedelta, timezone

import pytest

from services.tour_sync import gate, registry, runner, schedule
from services.tour_sync.defs import DATASETS, INFO, MUST, Check, Repair
from services.tour_sync.policy import KEYS, REASON_KEY, Policy
from services.waves.report import WAVE_JOB_KINDS
from shared import settings
from shared.jobs.registry import kinds
from shared.llm_client import capacity
from shared.jobs.worker import load_kinds

NOW = datetime(2026, 12, 17, 5, 0, tzinfo=timezone.utc)
RULES = Policy(timeout_s=60, quiet_minutes=10, nightly_hour_utc=2, keep_days=90, max_gap_hours=24,
               unproven_alert_hours=48, close_reason_min_chars=20)
WRITES = re.compile(r"\b(INSERT|UPDATE|DELETE|TRUNCATE|ALTER|DROP|CREATE|GRANT|LOCK|COPY)\b")


def _ago(**kw) -> datetime:
    return NOW - timedelta(**kw)


# ── the registry ────────────────────────────────────────────────────────────────────────────────────────────────

def test_every_check_is_complete_and_read_only():
    assert len(registry.BY_ID) == len(registry.CHECKS) and len(registry.MUST_IDS) >= 25
    for c in registry.CHECKS:
        assert re.fullmatch(r"[a-z][a-z0-9_]{4,60}", c.id), c.id
        assert c.dataset in DATASETS and c.severity in (MUST, INFO), c.id
        assert not WRITES.search(c.sql) and ";" not in c.sql, c.id
        assert " AS n" in c.sql and " AS examples" in c.sql, c.id
        for text in (c.en, c.vi, c.repair.en, c.repair.vi):
            assert len(text) > 15 and text[0].isupper() and text.rstrip().endswith((".", ").")), (c.id, text)
            plain = text.replace("Atom curation", "")                                     # the name of a page
            assert not re.search(r"AA-\d+|\batoms?\b|\bsegments?\b", plain, re.I), (c.id, text)
        assert c.vi != c.en and c.repair.vi != c.repair.en and c.repair.how, c.id


def test_every_dataset_has_a_check_and_every_pipeline_kind_exists():
    assert {c.dataset for c in registry.CHECKS} == set(DATASETS)
    load_kinds()
    assert set(registry.PIPELINE_KINDS) <= set(kinds()) and set(WAVE_JOB_KINDS) <= set(registry.PIPELINE_KINDS)
    k = kinds()[schedule.KIND]
    assert k.monitor and k.deploy_gate_exempt and k.concurrency == 1 and schedule.KIND not in registry.PIPELINE_KINDS


def test_only_a_job_that_waits_for_hours_or_for_a_person_leaves_the_proof_alone():
    assert set(registry.PARKED_KINDS) == {"place_geocode", "place_relocate"}             # they call next_credit_reset
    assert set(registry.PAUSED_KINDS) == {k for k in registry.PIPELINE_KINDS if capacity.KIND_LINES[k] == capacity.BULK}
    assert {"s1_rewrite", "a3_atomize", "place_extract"} <= set(registry.PAUSED_KINDS)
    assert "recompute" not in registry.PAUSED_KINDS


def test_the_settings_are_seeded_with_a_guide():
    for key in KEYS:
        d = settings.definition(key)
        approval = "maker_checker" if key == REASON_KEY else "single"
        assert (d.app, d.area, d.value_type, d.approval, d.enforced) == ("cis", "ops", "int", approval, True), key
    defaults = [settings.definition(k).default_value for k in KEYS]
    assert Policy(*defaults) == RULES
    shortest = settings.definition(REASON_KEY)
    assert shortest.min_value >= 10 and shortest.max_value <= gate.REASON_MAX            # the CHECK of CIS 552


# ── what a run may claim ────────────────────────────────────────────────────────────────────────────────────────

def _check(cid="x", severity=MUST, needs=True):
    return Check(cid, "atoms", severity, "A.", "B.", "SELECT 1", Repair("job", "j", "C.", "D."), needs_empty_queue=needs)


def _res(cid="x", severity=MUST, state="ok", n=0):
    return {"id": cid, "severity": severity, "state": state, "n": n, "examples": [], "ms": 1}


@pytest.mark.parametrize("results,queue,status", [
    ([_res(), _res("i", INFO, "differs", 9)], 0, "passed"),
    ([_res(), _res("y", state="differs", n=2)], 0, "failed"),
    ([_res(), _res("y", state="skipped")], 3, "not_ready"),
    ([_res(), _res("y", state="error")], 0, "not_ready"),
    ([_res("y", state="differs", n=1), _res("z", state="skipped")], 3, "failed"),
    ([_res("i", INFO, "error"), _res()], 0, "passed"),
    ([_res()], 1, "not_ready"),
])
def test_a_run_claims_only_what_it_proved(results, queue, status):
    assert runner.Run(NOW, queue_open=queue, results=results).status == status


def test_work_that_started_meanwhile_takes_back_only_the_checks_that_need_a_quiet_pipeline():
    results = [_res("a", state="differs", n=1), _res("b", state="differs", n=1), _res("c")]
    runner.distrust(results, {"a": _check("a"), "b": _check("b", needs=False), "c": _check("c")})
    assert [r["state"] for r in results] == ["skipped", "differs", "ok"]


# ── when one is due ─────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("work,run,trigger", [
    (_ago(minutes=5), _ago(minutes=40), None),            # the pipeline just stopped
    (_ago(minutes=5), None, "schedule"),                  # nothing was ever checked: do not wait
    (_ago(minutes=11), None, "after_change"),             # never ran
    (_ago(minutes=11), _ago(minutes=40), "after_change"),
    (_ago(hours=9), _ago(hours=4), "schedule"),           # nothing changed, the night run is due
    (_ago(hours=9), _ago(hours=1), None),                 # it ran tonight
    (None, _ago(hours=30), "schedule"),
    (None, None, "schedule"),
])
def test_when_a_run_is_due(work, run, trigger):
    assert schedule.due(NOW, last_work=work, last_run=run, rules=RULES) == trigger


@pytest.mark.parametrize("work,run,now,trigger", [
    (_ago(minutes=1), _ago(hours=23), NOW, None),                    # working, but a run started within the day
    (_ago(minutes=1), _ago(hours=24), NOW, "schedule"),              # nothing was checked for a day: run anyway
    (_ago(hours=90), _ago(hours=90), NOW, "schedule"),               # a batch is out: no job ended for days
    (None, None, NOW, "schedule"),
    (_ago(minutes=1), _ago(hours=40), NOW.replace(hour=1), None),    # not before the nightly hour
])
def test_a_working_pipeline_puts_the_run_off_for_a_day_at_most(work, run, now, trigger):
    assert schedule.due(now, last_work=work, last_run=run, rules=RULES, working=True) == trigger


def test_jobs_that_end_all_day_do_not_put_the_run_off_either():
    assert schedule.due(NOW, last_work=_ago(minutes=2), last_run=_ago(hours=30), rules=RULES) == "schedule"


def test_before_the_hour_there_is_no_nightly_run():
    early = NOW.replace(hour=1)
    assert schedule.due(early, last_work=early - timedelta(hours=30), last_run=early - timedelta(hours=20),
                        rules=RULES) is None


# ── when a wave may close ───────────────────────────────────────────────────────────────────────────────────────

def _run(status="passed", started=_ago(minutes=1), checks=()):
    return {"run_id": "r1", "status": status, "started_at": started, "checks": list(checks)}


@pytest.mark.parametrize("run,active,ended,why", [
    (_run(), 0, _ago(minutes=20), None),
    (_run(), 0, None, None),                                             # a wave without jobs: after it was opened
    (_run(), 2, _ago(minutes=20), gate.JOBS_RUNNING),
    (None, 0, _ago(minutes=20), gate.NO_RUN),
    (_run(started=_ago(minutes=30)), 0, _ago(minutes=20), gate.NO_RUN),  # passed, but before the last job ended
    (_run(started=_ago(minutes=20)), 0, _ago(minutes=20), gate.NO_RUN),
    (_run(started=_ago(hours=3)), 0, None, gate.NO_RUN),
    (_run("failed"), 0, _ago(minutes=20), gate.RUN_FAILED),
    (_run("not_ready"), 0, _ago(minutes=20), gate.RUN_NOT_READY),
])
def test_a_wave_closes_only_on_a_run_that_passed_after_it(run, active, ended, why):
    v = gate.judge(run, active, ended, opened=_ago(hours=2))
    assert v.why == why and v.run_id == ("r1" if why is None else None)


def test_the_refusal_names_the_failing_checks_for_a_person():
    cid = registry.MUST_IDS[0]
    info = next(c.id for c in registry.CHECKS if c.severity == INFO)
    v = gate.judge(_run("failed", checks=[{**_res(cid, state="differs", n=2), "examples": ["t1"]}, _res("gone_check"),
                                          _res(info, INFO, "differs", 5)]), 0, None, _ago(hours=2))
    body = gate.refusal(v)
    assert body["error"] == "tour_sync_not_clean" and body["reason"] == "checks_failed"
    assert [f["id"] for f in body["failing"]] == [cid]
    assert body["failing"][0]["en"] == registry.BY_ID[cid].en and body["failing"][0]["repair_vi"]
