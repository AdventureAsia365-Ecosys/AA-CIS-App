"""AA-1198 — CIS 509 on a real Postgres (conftest replays every migration): the new ops_event kinds (status_push, drill)
and ops_sample kind (actions_cache) are accepted and an unknown kind is still refused; the five settings equal the
compiled defaults with a complete guide; a re-run changes nothing. Then the SEV1/2 push end to end on the database: a
SEV2 item notifies exactly once (one admin bell, one SNS publish on a fake client), nothing while it is set aside, and
its episode ends after the clear minutes. Rolled back or removed by the test's own subjects; invented values only."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from api.services.ops_status import push  # noqa: E402
from shared import ops_status_thresholds as th  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
M509 = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                    "509_aa1198_status_push_and_actions_cache.sql")
ROW = ("SELECT default_value::text AS d, value_type, unit, min_value::float8 AS lo, max_value::float8 AS hi, "
       "allowed_values::text AS av, area, scope_kind, impact, approval, enforced, label, description, "
       "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = $1")
EXPECTED = {
    th.PUSH_ENABLED: (True, "bool", None, (None, None)),
    th.PUSH_FLOOR: ("sev2", "enum", None, (None, None)),
    th.PUSH_CLEAR_MINUTES: (15, "int", "minutes", (5, 240)),
    th.ACTIONS_CACHE_LIMIT_GB: (10, "numeric", "GB", (1, 1000)),
    th.ACTIONS_CACHE_EVERY_MINUTES: (60, "int", "minutes", (15, 1440)),
}
EV = ("INSERT INTO acp_shared.ops_event (occurred_at, kind, severity, app, subject, title, details, dedupe_key) "
      "VALUES (now(), $1, 'sev2', 'shared', $2, 'zz1198 invented', '{}'::jsonb, $3) RETURNING event_id")
SAMPLE = ("INSERT INTO acp_shared.ops_sample (sampled_at, kind, subject, app, state, value) "
          "VALUES (now(), $1, 'zz1198-repo', 'shared', 'ok', '{\"bytes\": 1}'::jsonb)")
ITEM = "zz1198-health"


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


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DSN, min_size=1, max_size=3)
    try:
        yield p
    finally:
        await p.execute("DELETE FROM acp_shared.ops_event WHERE kind = 'status_push' AND subject LIKE 'zz1198%'")
        await p.execute("DELETE FROM shared.notifications WHERE event_type = $1 AND entity_id LIKE 'zz1198%'",
                        push.EVENT_TYPE)
        await p.close()


@pytest.mark.asyncio
async def test_509_registered_and_the_new_kinds_are_accepted(conn):
    assert await conn.fetchval("SELECT 1 FROM shared.schema_versions WHERE version = '509'") == 1
    for kind in ("status_push", "deploy"):
        assert await conn.fetchval(EV, kind, f"zz1198-{kind}", f"zz1198:{kind}") is not None
    assert await conn.fetchval(EV.replace("'zz1198 invented'", "'SYNTHETIC zz1198 drill'"), "drill", "zz1198-drill",
                               "zz1198:drill") is not None
    with pytest.raises(asyncpg.exceptions.CheckViolationError):   # a drill must say SYNTHETIC
        async with conn.transaction():
            await conn.fetchval(EV, "drill", "zz1198-drill2", "zz1198:drill2")
    await conn.execute(SAMPLE, "actions_cache")
    for sql, args in ((EV, ("nonsense", "zz1198-x", "zz1198:x")), (SAMPLE, ("nonsense",))):
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            async with conn.transaction():
                await conn.execute(sql, *args)


@pytest.mark.asyncio
async def test_509_keys_are_the_compiled_defaults(conn):
    for key, (default, vtype, unit, bounds) in EXPECTED.items():
        row = await conn.fetchrow(ROW, key)
        assert row is not None, key
        d = settings.definition(key)
        assert json.loads(row["d"]) == default == d.default_value, key
        assert (row["value_type"], row["unit"], (row["lo"], row["hi"])) == (vtype, unit, bounds), key
        assert (row["area"], row["scope_kind"], row["impact"], row["approval"], row["enforced"]) == (
            "ops", "platform", "low", "maker_checker", True), key
        assert row["guided"] is True and row["label"] == d.label and row["description"] == d.description
    assert json.loads((await conn.fetchrow(ROW, th.PUSH_FLOOR))["av"]) == ["sev1", "sev2"]


@pytest.mark.asyncio
async def test_rerun_509_changes_nothing(conn):
    body = open(M509, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    q = "SELECT key, label, description, guide::text AS g FROM shared.setting_definition ORDER BY key"
    before = await conn.fetch(q)
    await conn.execute(body)
    assert [tuple(r) for r in await conn.fetch(q)] == [tuple(r) for r in before]


class _Sns:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def publish(self, **kw) -> dict:
        self.sent.append(kw)
        return {"MessageId": "zz"}


def _item(status: str = "open", sev: str = "sev2") -> dict:
    return {"id": ITEM, "severity": sev, "status": status, "app": "shared", "title": "zz1198 invented SEV2 item",
            "source": "test", "detail": ""}


def _view(items: list[dict], *, unseen: frozenset = frozenset(), missed: bool = False) -> dict:
    return {"items": items, "status": "attention", "acks_ok": True, "unseen": set(unseen), "cache_missed": missed}


async def _bells(pool) -> int:
    return await pool.fetchval("SELECT count(*) FROM shared.notifications WHERE event_type = $1 AND entity_id = $2",
                               push.EVENT_TYPE, ITEM)


@pytest.mark.asyncio
async def test_a_sev2_item_notifies_exactly_once_and_never_while_set_aside(pool, monkeypatch):
    monkeypatch.setenv("ALERTS_TOPIC_ARN", "arn:aws:sns:us-west-1:<account>:zz1198-invented")
    sns = _Sns()
    t0 = datetime.now(timezone.utc)
    # set aside first: watched, nothing sent
    r = await push.run(pool, view=_view([_item("snoozed")]), now=t0, sns_client=sns)
    assert (r["created"], r["notified"], await _bells(pool), len(sns.sent)) == (1, 0, 0, 0)
    # the snooze ends with the item still there: one bell, one e-mail
    r = await push.run(pool, view=_view([_item()]), now=t0 + timedelta(minutes=5), sns_client=sns)
    assert (r["notified"], await _bells(pool), len(sns.sent)) == (1, 1, 1)
    # the next ticks of the same episode, acked again or open: nothing more
    for k, state in enumerate(("open", "acked", "open")):
        r = await push.run(pool, view=_view([_item(state)]), now=t0 + timedelta(minutes=10 + 5 * k), sns_client=sns)
        assert r["notified"] == 0
    assert (await _bells(pool), len(sns.sent)) == (1, 1)
    assert sns.sent[0]["Subject"].startswith("[AA-CIS") and "SEV2" in sns.sent[0]["Subject"]
    ep = await pool.fetchrow("SELECT details, title, ended_at FROM acp_shared.ops_event WHERE kind = 'status_push' "
                             "AND subject = $1", ITEM)
    d = json.loads(ep["details"])
    assert d["email"] == "sent" and d["notified_severity"] == "sev2" and ep["title"].startswith("Notified: SEV2")
    # gone for less than the clear minutes: still the same episode; then it ends
    r = await push.run(pool, view=_view([]), now=t0 + timedelta(minutes=30), sns_client=sns)
    assert r["closed"] == 0
    r = await push.run(pool, view=_view([]), now=t0 + timedelta(minutes=50), sns_client=sns)
    assert r["closed"] == 1
    # it comes back: a new episode, one more notification
    r = await push.run(pool, view=_view([_item()]), now=t0 + timedelta(minutes=55), sns_client=sns)
    assert (r["created"], r["notified"], await _bells(pool), len(sns.sent)) == (1, 1, 2, 2)


@pytest.mark.asyncio
async def test_an_episode_is_kept_while_its_cloudwatch_source_is_not_cached(pool, monkeypatch):
    """Review fix: a SEV2 errors item seen on a warm read, then cold ticks (the cache-only read missed): the episode
    stays open, and the next warm read does not notify again."""
    monkeypatch.setenv("ALERTS_TOPIC_ARN", "arn:aws:sns:us-west-1:<account>:zz1198-invented")
    sns = _Sns()
    item = {**_item(), "id": "zz1198-errors"}
    t0 = datetime.now(timezone.utc)
    blind_view = _view([], unseen=frozenset({"signals"}), missed=True)
    monkeypatch.setattr(push, "SECTION_OF", (("zz1198-errors", "signals"),) + push.SECTION_OF)
    monkeypatch.setattr(push, "CW_PREFIXES", ("zz1198-errors",) + push.CW_PREFIXES)
    assert (await push.run(pool, view=_view([item]), now=t0, sns_client=sns))["notified"] == 1
    for k in range(1, 7):   # 30 minutes of cold ticks, well past the clear minutes
        assert (await push.run(pool, view=blind_view, now=t0 + timedelta(minutes=5 * k), sns_client=sns))["closed"] == 0
    r = await push.run(pool, view=_view([item]), now=t0 + timedelta(minutes=35), sns_client=sns)
    assert (r["created"], r["notified"], len(sns.sent)) == (0, 0, 1)
