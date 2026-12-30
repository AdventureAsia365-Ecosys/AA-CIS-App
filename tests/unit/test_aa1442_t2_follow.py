"""AA-1442 — agency copies (T2) follow the published version when its facts change (services/quality/t2_follow.py).

Per copy: inactive agency / a rewrite in flight / the agency's own hand edit (locked, kept, notice) / the same facts
(unchanged) / over the monthly cap (marked, notice) / queued (a pending re_rewrite version + its t2_rewrite job with
trigger fact_change). The cap and the alert share are settings read at call time. No database (a scripted
connection), no model call: nothing here calls a model, the queued job is the normal T2 path. Invented names only.
"""
import asyncio
import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

from services.quality import t2_follow as tf

NOW = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
TOUR = "0b7f2a10-1111-4222-8333-444455556666"
PT = "1c8e3b21-2222-4333-8444-555566667777"
TENANTS = ["aaaaaaaa-0000-4000-8000-00000000000%d" % i for i in range(1, 7)]


def _copy(i, **kw):
    base = {"version_id": f"bbbbbbbb-0000-4000-8000-00000000000{i}", "tenant_id": TENANTS[i - 1],
            "published_tour_id": PT, "version_number": 2, "status": "ai_generated", "edit_source": "ai_generated",
            "rewrite_language": "EN-US", "seo_mode": "auto", "created_at": NOW, "fs_render": "OLD FACTS",
            "fs_builder": "2",
            "tenant_active": True}
    base.update(kw)
    return base


def _budget(cap=10.0, spent=0.0, open_jobs=0, per_copy=0.2, alert=80.0):
    return tf.Budget(cap_usd=cap, alert_pct=alert, spent_usd=spent, open_jobs=open_jobs, per_copy_usd=per_copy)


# ── pure ────────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kw,expected", [
    ({"tenant_active": False}, tf.INACTIVE),
    ({"status": "pending"}, tf.IN_FLIGHT),
    ({"edit_source": "tenant_edit"}, tf.LOCKED),
    ({"edit_source": "tenant_edit", "status": "approved"}, tf.LOCKED),
    ({"edit_source": "tenant_edit", "status": "pending"}, tf.LOCKED),   # an agency edit awaiting its approval
    ({"edit_source": "re_rewrite", "status": "pending"}, tf.IN_FLIGHT),
    ({"fs_render": "NEW FACTS"}, tf.UNCHANGED),
    ({"fs_render": "OLD FACTS"}, None),
    ({"fs_render": None}, None),            # no stored sheet: cannot prove it read the new facts
    ({"edit_source": "re_rewrite"}, None),  # an earlier follow rewrite is a model's text: it follows again
])
def test_classify_before_the_cap(kw, expected):
    assert tf.classify(_copy(1, **kw), "NEW FACTS") == expected


def test_a_hand_edit_wins_over_unchanged_facts_and_over_its_own_pending_status():
    # the agency's hand edit is saved as ``pending`` until the agency approves it: no rewrite runs for it, so it is
    # locked (kept + notice), never in flight
    assert tf.classify(_copy(1, edit_source="tenant_edit", fs_render="NEW FACTS"), "NEW FACTS") == tf.LOCKED
    assert tf.classify(_copy(1, edit_source="tenant_edit", status="pending"), "NEW FACTS") == tf.LOCKED


def test_the_copies_query_binds_the_shared_in_service_statuses():
    from services.tenant_account.reader import IN_SERVICE

    assert {"trial", "active", "past_due"} <= set(IN_SERVICE)
    assert "ANY($3::text[])" in tf.COPIES_SQL and "cancelled_at IS NULL" in tf.COPIES_SQL
    assert "account_status = 'active'" not in tf.COPIES_SQL


def test_no_current_sheet_means_changed():
    assert tf.classify(_copy(1, fs_render="X"), None) is None


def test_the_cap_queues_the_oldest_copies_first_and_leaves_the_rest_waiting():
    copies = [_copy(i) for i in range(1, 6)]
    # 10 USD cap, 9.3 spent, one open job at 0.2: room for 0.5 -> two copies at 0.2 each
    out = tf.plan(copies, {"2": "NEW FACTS"}, _budget(spent=9.3, open_jobs=1))
    assert [d.decision for d in out] == [tf.QUEUED, tf.QUEUED, tf.OVER_CAP, tf.OVER_CAP, tf.OVER_CAP]


def test_a_zero_cap_queues_nothing():
    out = tf.plan([_copy(1)], {"2": "NEW FACTS"}, _budget(cap=0.0))
    assert [d.decision for d in out] == [tf.OVER_CAP]


def test_without_a_measured_cost_it_queues_while_spent_is_below_the_cap():
    b = _budget(spent=9.99, per_copy=None, open_jobs=3)
    assert b.reserve_usd == 0.0
    assert [d.decision for d in tf.plan([_copy(1), _copy(2)], {"2": "N"}, b)] == [tf.QUEUED, tf.QUEUED]
    assert [d.decision for d in tf.plan([_copy(1)], {"2": "N"}, _budget(spent=10.0, per_copy=None))] == [tf.OVER_CAP]


def test_budget_numbers():
    b = _budget(spent=4.0, open_jobs=2, per_copy=0.5)
    assert b.reserve_usd == 1.0
    assert b.committed_usd(2) == 6.0 and b.used_pct(2) == 60.0
    assert _budget(cap=0.0).used_pct(0) == 100.0


def test_month_starts_cross_the_year():
    this, prev = tf.month_starts(datetime(2027, 1, 15, 3, tzinfo=timezone.utc))
    assert (this.year, this.month, this.day, prev.year, prev.month) == (2027, 1, 1, 2026, 12)
    this, prev = tf.month_starts(NOW)
    assert (this.month, prev.month, prev.year) == (12, 11, 2026)


def test_summary_lists_every_decided_copy_by_id_and_no_text():
    decisions = tf.plan([_copy(1), _copy(2, edit_source="tenant_edit"), _copy(3, fs_render="NEW FACTS")],
                        {"2": "NEW FACTS"}, _budget())
    out = tf.summary(decisions, _budget(), tour_id=TOUR, now=NOW)
    assert out["decided"] == [c["version_id"] for c in (_copy(1), _copy(2), _copy(3))]
    assert out["counts"] == {"inactive": 0, "in_flight": 0, "locked": 1, "unchanged": 1, "over_cap": 0, "queued": 1}
    assert out["month"] == "2026-12" and out["llm_calls"] == 0
    assert "OLD FACTS" not in json.dumps(out) and "NEW FACTS" not in json.dumps(out)


@pytest.mark.parametrize("source_kind,reason,dry_run,flag,expected", [
    ("master", "master_published", False, False, True),
    ("master", "master_published", True, False, False),
    ("master", "manual_recheck", False, False, False),     # the $0 re-check route stays $0
    ("master", "manual_recheck", False, True, True),       # the repair script asks for the follow
    ("raw_tour", "raw_tour_edited", False, True, False),   # copies read the Master, not the raw tour
])
def test_which_fan_outs_follow(source_kind, reason, dry_run, flag, expected):
    assert tf.follows(source_kind, reason, dry_run, flag) is expected


# ── follow() on a scripted connection ───────────────────────────────────────────────────────────────────────────────

class _Txn:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *a):
        return False


class FakeConn:
    def __init__(self, world):
        self.w = world
        self.calls = []

    def transaction(self):
        return _Txn()

    async def fetch(self, sql, *args):
        self.calls.append((sql, args))
        assert sql == tf.COPIES_SQL
        assert args[2] == sorted(tf.IN_SERVICE)     # the shared in-service statuses, bound, never a literal
        return list(self.w["copies"])

    async def fetchrow(self, sql, *args):
        self.calls.append((sql, args))
        if sql == tf.SERVED_SQL:
            return self.w["served"]
        if sql == tf.BUDGET_SQL:
            return self.w["budget_row"]
        return {"tour_id": TOUR}        # the raw row (RAW_ROW_SQL)

    async def fetchval(self, sql, *args):
        self.calls.append((sql, args))
        if sql == tf.PENDING_SQL:
            return self.w.get("pending")
        if sql == tf.NEXT_VERSION_SQL:
            return 3
        if sql == tf.INSERT_VERSION_SQL:
            self.w.setdefault("inserted", []).append(args)
            return f"cccccccc-0000-4000-8000-00000000000{len(self.w['inserted'])}"
        if sql == tf.NOTICE_SQL:
            self.w.setdefault("notices", []).append(args)
            return 1
        if sql == tf.ALERT_SQL:
            self.w.setdefault("alerts", []).append(args)
            return 1
        raise AssertionError(sql)

    async def execute(self, sql, *args):
        self.calls.append((sql, args))
        return "OK"


class FakePool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        conn = self.conn

        class _A:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *a):
                return False
        return _A()


def _run_follow(world, *, cap=10.0, alert=80.0):
    conn = FakeConn(world)
    pool = FakePool(conn)
    values = {tf.CAP_KEY: cap, tf.ALERT_KEY: alert}
    enq = AsyncMock(side_effect=lambda pool, kind, payload, **kw: (f"job-{payload['version_id'][-1]}", True))
    with patch("shared.settings.aget", AsyncMock(side_effect=lambda key, tenant_id=None: values[key])), \
            patch("shared.jobs.registry.enqueue", enq), \
            patch("services.acp_shared.audit_log.write_audit_log", AsyncMock()) as audit, \
            patch("services.quality.source_fanout.current_tour_render", return_value="NEW FACTS"), \
            patch("shared.t2_rerun_alerts.enqueue_t2_rerun_cap_email", AsyncMock(return_value="mail")) as mail:
        out = asyncio.run(tf.follow(pool, TOUR, NOW, source_job_id="job-src", now=NOW))
    return out, enq, audit, mail, world


def _world(copies, *, spent=0.0, open_jobs=0, per_copy=0.2, served=True):
    return {"copies": copies, "budget_row": {"spent": spent, "open_jobs": open_jobs, "per_copy": per_copy},
            "served": {"published_tour_id": PT, "aa_name": "Invented Ridge Walk", "aa_summary": "A walk."}
            if served else None}


def test_follow_queues_a_rewrite_keeps_a_hand_edit_and_leaves_unchanged_facts():
    world = _world([_copy(1), _copy(2, edit_source="tenant_edit"), _copy(3, fs_render="NEW FACTS"),
                    _copy(4, status="pending")])
    out, enq, audit, mail, world = _run_follow(world)
    assert out["counts"] == {"inactive": 0, "in_flight": 1, "locked": 1, "unchanged": 1, "over_cap": 0, "queued": 1}
    # the queued copy: a pending re_rewrite version (parent = the old copy) and its t2_rewrite job
    (args,) = world["inserted"]
    assert args[0] == TENANTS[0] and args[1] == PT and args[2] == 3 and args[3] == _copy(1)["version_id"]
    assert "re_rewrite" in tf.INSERT_VERSION_SQL and "'pending'" in tf.INSERT_VERSION_SQL
    (call,) = enq.call_args_list
    kind, payload = call.args[1], call.args[2]
    assert kind == "t2_rewrite" and payload["trigger"] == "fact_change" and payload["tour_id"] == TOUR
    assert payload["replaces_version_id"] == _copy(1)["version_id"] and payload["source_job_id"] == "job-src"
    assert call.kwargs["idempotency_key"] == f"t2_rewrite:{payload['version_id']}"
    assert out["queued"][0]["new_version_id"] == payload["version_id"] and out["queued"][0]["job_id"] == "job-1"
    audit.assert_awaited_once()
    # the hand edit: one tenant notice, nothing written to the copy
    (notice,) = world["notices"]
    assert notice[0] == TENANTS[1] and notice[1] == tf.NOTICE_LOCKED and notice[4] == _copy(2)["version_id"]
    assert out["locked"][0]["notified"] is True
    assert "alerts" not in world and mail.await_count == 0


def test_follow_past_the_cap_notifies_the_agency_and_alerts_once():
    world = _world([_copy(1), _copy(2)], spent=9.9, per_copy=0.2)
    out, enq, audit, mail, world = _run_follow(world)
    assert out["counts"]["over_cap"] == 2 and out["counts"]["queued"] == 0
    assert enq.await_count == 0
    assert [n[1] for n in world["notices"]] == [tf.NOTICE_OVER_CAP, tf.NOTICE_OVER_CAP]
    entities = [a[2] for a in world["alerts"]]
    assert entities == ["t2_rerun:2026-12:cap", "t2_rerun:2026-12:alert"]
    assert mail.await_count == 2
    details = json.loads(world["alerts"][0][3])
    assert details["threshold"] == "cap" and details["over_cap"] == 2 and details["cap_usd"] == 10.0


def test_follow_alerts_at_the_alert_share_without_reaching_the_cap():
    world = _world([_copy(1)], spent=7.9, per_copy=0.2)
    out, enq, _audit, mail, world = _run_follow(world)
    assert out["counts"]["queued"] == 1
    assert [a[2] for a in world["alerts"]] == ["t2_rerun:2026-12:alert"]
    assert out["budget"]["used_pct"] == 81.0


def test_the_alert_share_is_a_setting():
    world = _world([_copy(1)], spent=7.9, per_copy=0.2)
    _out, _enq, _audit, _mail, world = _run_follow(world, alert=95.0)
    assert "alerts" not in world


def test_a_rewrite_started_meanwhile_is_in_flight_not_queued():
    world = _world([_copy(1)])
    world["pending"] = "dddddddd-0000-4000-8000-000000000001"
    out, enq, _audit, _mail, world = _run_follow(world)
    assert out["counts"]["in_flight"] == 1 and out["counts"]["queued"] == 0
    assert enq.await_count == 0 and "inserted" not in world


def test_a_tour_no_longer_served_rewrites_nothing():
    world = _world([_copy(1)], served=False)
    out, enq, _audit, _mail, world = _run_follow(world)
    assert out["counts"]["inactive"] == 1 and out["inactive"][0]["reason"] == "tour_not_served"
    assert enq.await_count == 0


def test_the_source_fanout_job_stores_the_follow_of_a_master_publish():
    from services.jobs import source_fanout_job as job

    class Ctx:
        payload = {"source_kind": "master", "reason": "master_published", "changed_at": NOW.isoformat(),
                   "tour_id": TOUR}
        job_id = "job-src"
        result = None

        def set_result(self, r):
            self.result = r

    ctx = Ctx()
    ctx.pool = FakePool(None)
    fanned = {"dependents": 0, "marked": [], "bumped": [], "unchanged": []}
    with patch.object(job.source_fanout, "fan_out", AsyncMock(return_value=dict(fanned))), \
            patch.object(job.t2_follow, "follow", AsyncMock(return_value={"counts": {}})) as follow:
        out = asyncio.run(job.run(ctx))
    follow.assert_awaited_once()
    assert out["t2_follow"] == {"counts": {}}

    ctx.payload = {**ctx.payload, "reason": "manual_recheck"}     # the $0 re-check: no follow
    with patch.object(job.source_fanout, "fan_out", AsyncMock(return_value=dict(fanned))), \
            patch.object(job.t2_follow, "follow", AsyncMock()) as follow:
        out = asyncio.run(job.run(ctx))
    follow.assert_not_awaited()
    assert "t2_follow" not in out


def test_a_failed_follow_never_fails_the_fan_out():
    from services.jobs import source_fanout_job as job

    class Ctx:
        payload = {"source_kind": "master", "reason": "master_published", "changed_at": NOW.isoformat(),
                   "tour_id": TOUR}
        job_id = "job-src"
        pool = FakePool(None)

        def set_result(self, r):
            self.result = r

    with patch.object(job.source_fanout, "fan_out", AsyncMock(return_value={"marked": [], "bumped": [],
                                                                             "unchanged": [], "dependents": 0})), \
            patch.object(job.t2_follow, "follow", AsyncMock(side_effect=RuntimeError("boom"))):
        out = asyncio.run(job.run(Ctx()))
    assert out["t2_follow_error"].startswith("RuntimeError")


# ── the wave report layer, the notices and the operator e-mail ──────────────────────────────────────────────────────

def test_the_wave_report_layer_lists_locked_and_waiting_copies_and_counts_each_copy_once():
    from services.waves import report

    first = tf.summary(tf.plan([_copy(1), _copy(2, edit_source="tenant_edit")], {"2": "N"}, _budget()),
                       _budget(), tour_id=TOUR, now=NOW)
    first["locked"][0]["notified"] = True
    later = tf.summary(tf.plan([_copy(1, status="pending")], {"2": "N"}, _budget()), _budget(), tour_id=TOUR, now=NOW)
    rows = [{"what": "follow", "tour_id": TOUR, "follow": json.dumps(first), "status": None, "cost_usd": 0},
            {"what": "follow", "tour_id": TOUR, "follow": later, "status": None, "cost_usd": 0},
            {"what": "job", "tour_id": TOUR, "follow": None, "status": "succeeded", "cost_usd": 0.21},
            {"what": "job", "tour_id": TOUR, "follow": None, "status": "running", "cost_usd": 0.05}]
    layer = report.agency_copies(rows, {TOUR: "Invented Ridge Walk"})
    assert layer["follows"] == 2 and layer["copies"] == 2
    assert layer["counts"]["in_flight"] == 1 and layer["counts"]["locked"] == 1 and layer["counts"]["queued"] == 0
    assert layer["locked"] == [{"tour_id": TOUR, "name": "Invented Ridge Walk", "version_id": _copy(2)["version_id"],
                                "tenant_id": TENANTS[1], "notified": True}]
    assert layer["jobs"] == {"running": 1, "succeeded": 1} and layer["cost_usd"] == 0.26
    assert report.agency_copies([], {}) == {"follows": 0, "copies": 0, "counts": dict.fromkeys(
        report.AGENCY_DECISIONS, 0), "jobs": {}, "cost_usd": 0.0, "locked": [], "over_cap": []}
    assert report.AGENCY_DECISIONS == tf.DECISIONS


@pytest.mark.parametrize("event,needle", [(tf.NOTICE_LOCKED, "kept as it is"),
                                          (tf.NOTICE_OVER_CAP, "marked out of date")])
def test_the_agency_reads_a_plain_notice(event, needle):
    from api.routers import v1_notifications as vn
    from services.notifications import EventType, _DEFAULT_ROLES

    assert vn._TITLES[event].startswith("Tour facts changed")
    msg = vn._message(event, {"tour_name": "Invented Ridge Walk"})
    assert needle in msg and "Invented Ridge Walk" in msg and "AA-" not in msg
    assert _DEFAULT_ROLES[EventType(event)] == ["tenant"]


def test_the_operator_email_of_the_cap():
    from services.jobs import ops_alert_email_job
    from shared import t2_rerun_alerts as ops_alerts

    assert ops_alert_email_job._RENDERERS[ops_alerts.TEMPLATE_T2_RERUN_CAP] is ops_alerts.render_t2_rerun_cap
    payload = {"template": "t2_rerun_cap", "period": "2026-12", "threshold": "cap", "cap_usd": 10.0, "alert_pct": 80,
               "spent_usd": 9.9, "committed_usd": 10.1, "used_pct": 101.0, "over_cap": 2}
    msg = ops_alerts.render_t2_rerun_cap(payload, to="ops@example.invalid", base_url="https://admin.example.invalid",
                                         environment="test")
    assert "monthly cap used" in msg.subject and "Copies waiting: 2" in msg.text
    assert "https://admin.example.invalid/admin/platform/settings" in msg.html
    alert = ops_alerts.render_t2_rerun_cap({**payload, "threshold": "alert", "used_pct": 81.0},
                                           to="ops@example.invalid", environment="test")
    assert "81% of the monthly cap" in alert.subject
    assert ops_alerts.t2_rerun_cap_key("2026-12", "cap") == "ops_alert_email:t2_rerun_cap:2026-12:cap"


def test_no_email_without_a_sender():
    from shared import t2_rerun_alerts as ops_alerts

    with patch.object(ops_alerts, "sender_config", return_value=None):
        assert asyncio.run(ops_alerts.enqueue_t2_rerun_cap_email(None, details={"month": "2026-12"})) is None


def test_the_repair_script_lists_first_then_queues_the_follow_with_the_pin():
    from scripts.aa1428.pins import pin_of
    from scripts.aa1442 import follow_copies as script

    rows = [{"tour_id": TOUR, "copies": 1, "version_ids": [_copy(1)["version_id"]]}]

    class Conn:
        async def fetch(self, sql, *a):
            assert sql == script.ROWS_SQL
            return rows

        async def fetchval(self, sql, *a):
            return NOW

    pool = FakePool(Conn())
    lines = []
    assert asyncio.run(script.run(pool, {}, out=lines.append)) == 0
    pin = pin_of(f"{TOUR} {_copy(1)['version_id']}" for _ in rows)
    assert lines[-1] == f"DRY RUN: nothing queued. PIN={pin}"
    assert asyncio.run(script.run(pool, {"APPLY": "1"}, out=lines.append)) == 2
    assert asyncio.run(script.run(pool, {"APPLY": "1", "PIN": "other"}, out=lines.append)) == 3
    enq = AsyncMock(return_value=("job-1", True))
    with patch("shared.jobs.queue.enqueue", enq):
        assert asyncio.run(script.run(pool, {"APPLY": "1", "PIN": pin}, out=lines.append)) == 0
    (call,) = enq.call_args_list
    payload = call.args[2]
    assert call.args[1] == "source_fanout" and payload["follow_copies"] is True and payload["dry_run"] is False
    assert payload["source_kind"] == "master" and payload["reason"] == "manual_recheck" and payload["tour_id"] == TOUR
    assert tf.follows(payload["source_kind"], payload["reason"], payload["dry_run"], payload["follow_copies"])
