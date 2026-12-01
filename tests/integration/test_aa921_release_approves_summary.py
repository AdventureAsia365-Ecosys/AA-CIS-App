"""AA-921 WM-28 (S300) — the release approval click approves the release's rules, on real Postgres.

A preference summary (any non-lexicon rule) has no approval of its own (ADR 0010: it reaches a writer only through a
release), so `releases.approve` moves the release's `candidate` rules to `approved` with the release's approver, in
the same transaction. Before S300 nothing could, and a tenant release with a summary could never activate
(`rules_not_approved`).

  * a tenant release holding a candidate summary: approve -> the summary is `approved` by the approver, the audit row
    lists it, and the release activates (the CIS 287 trigger's "rules approved or active" check holds);
  * a summary rejected after the draft refuses the approval (409 rules_not_ready) and nothing moves;
  * a summary edited after the draft (its text no longer the evaluated text) refuses it (409 items_changed);
  * S300 review: rejecting an approved release, or rolling back an active one, moves the rules it approved back to
    `candidate` (approver cleared), except a rule another approved / active release still holds.
Each test runs in one transaction that is rolled back (helpers shared with test_aa921_exemplars).
"""
import json
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER, X287_PREDECESSORS, X287_STANDIN_MARK  # noqa: E402
from test_aa921_exemplars import ADMIN, _activate_release0, _run, _tenant  # noqa: E402

from services.writing_memory import releases as rel  # noqa: E402
from services.writing_memory import rules as rules_mod  # noqa: E402

SUMMARY = "Keep sentences short and calm. Avoid exclamation marks."
DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        for version in X287_PREDECESSORS:
            await c.execute("INSERT INTO shared.schema_versions (version, applied_at, description) "
                            "VALUES ($1, now(), $2) ON CONFLICT (version) DO NOTHING", version, X287_STANDIN_MARK)
        yield c
    finally:
        await tr.rollback()
        await c.close()


async def _summary(c, tid, writer="t9_blog"):
    return await rules_mod.insert_candidate(
        c, kind="preference_summary", scope="tenant", tenant_id=tid, writer=writer, cluster_key=f"{writer}|pref:voice",
        rule_text=SUMMARY, match_phrases=["truly breathtaking"], lint={"ok": True})


async def _evaluated_draft(c, tid, rid):
    draft = await rel.create_draft(c, writer="t9_blog", scope="tenant", tenant_id=tid, rule_ids=[rid],
                                   exemplars=False, created_by=f"admin:{ADMIN}")
    ev = await _run(c, "t9_blog", "r2", release=draft["release_id"], details={"candidate": "release"})
    sh = await _run(c, "t9_blog", "shadow", release=draft["release_id"])
    await rel.attach_evidence(c, draft["release_id"], eval_run_id=ev, shadow_run_id=sh, actor=f"admin:{ADMIN}")
    return draft


@pytest.mark.asyncio
async def test_the_release_click_approves_its_summary_and_the_release_activates(conn):
    t = await _tenant(conn)
    await _activate_release0(conn, "t9_blog", tenant=t)
    rid = await _summary(conn, t)
    draft = await _evaluated_draft(conn, t, rid)
    status = await conn.fetchval("SELECT status FROM shared.writing_rule WHERE rule_id = $1::uuid", rid)
    assert status == "candidate"
    await rel.approve(conn, draft["release_id"], approved_by=ADMIN, approval_ref="pytest")
    row = await conn.fetchrow("SELECT status, approved_by, approved_at FROM shared.writing_rule "
                              "WHERE rule_id = $1::uuid", rid)
    assert row["status"] == "approved" and row["approved_by"] == ADMIN and row["approved_at"] is not None
    rows = await conn.fetch("SELECT details FROM acp_shared.audit_log WHERE resource_id = $1 "
                            "AND action = 'writing_memory.release_approved'", draft["release_id"])
    assert len(rows) == 1      # one row per release and action: picked by key, no order needed
    audit = rows[0]["details"]
    details = audit if isinstance(audit, dict) else json.loads(audit)
    assert details["rules_approved"] == [rid]
    active = await rel.activate(conn, draft["release_id"], actor=f"admin:{ADMIN}")
    assert active["status"] == "active" and active["rule_ids"] == [rid]


@pytest.mark.asyncio
async def test_a_summary_rejected_after_the_draft_refuses_the_approval(conn):
    t = await _tenant(conn)
    await _activate_release0(conn, "t9_blog", tenant=t)
    rid = await _summary(conn, t)
    draft = await _evaluated_draft(conn, t, rid)
    await rules_mod.reject(conn, rid, reason="not this tenant's voice", actor=f"admin:{ADMIN}")
    with pytest.raises(rel.ReleaseError) as e:
        await rel.approve(conn, draft["release_id"], approved_by=ADMIN, approval_ref="pytest")
    assert (e.value.status, e.value.code) == (409, "rules_not_ready")
    assert (await rel.get_release(conn, draft["release_id"]))["status"] == "evaluated"


@pytest.mark.asyncio
async def test_a_summary_edited_after_the_draft_refuses_the_approval(conn):
    t = await _tenant(conn)
    await _activate_release0(conn, "t9_blog", tenant=t)
    rid = await _summary(conn, t)
    draft = await _evaluated_draft(conn, t, rid)
    await conn.execute("UPDATE shared.writing_rule SET rule_text = 'Keep sentences short.' WHERE rule_id = $1::uuid",
                       rid)
    with pytest.raises(rel.ReleaseError) as e:
        await rel.approve(conn, draft["release_id"], approved_by=ADMIN, approval_ref="pytest")
    assert (e.value.status, e.value.code) == (409, "items_changed")
    assert (await conn.fetchval("SELECT status FROM shared.writing_rule WHERE rule_id = $1::uuid", rid)) == "candidate"


async def _rule_state(c, rid):
    return tuple(await c.fetchrow("SELECT status, approved_by FROM shared.writing_rule WHERE rule_id = $1::uuid", rid))


@pytest.mark.asyncio
async def test_rejecting_an_approved_release_puts_its_summary_back_to_candidate(conn):
    t = await _tenant(conn)
    await _activate_release0(conn, "t9_blog", tenant=t)
    rid = await _summary(conn, t)
    draft = await _evaluated_draft(conn, t, rid)
    await rel.approve(conn, draft["release_id"], approved_by=ADMIN, approval_ref="pytest")
    assert await _rule_state(conn, rid) == ("approved", ADMIN)
    await rel.reject(conn, draft["release_id"], actor=f"admin:{ADMIN}", reason="not now")
    assert await _rule_state(conn, rid) == ("candidate", None)
    rows = await conn.fetch("SELECT details FROM acp_shared.audit_log WHERE resource_id = $1 "
                            "AND action = 'writing_memory.release_rejected'", draft["release_id"])
    assert len(rows) == 1      # one row per release and action: picked by key, no order needed
    audit = rows[0]["details"]
    assert (audit if isinstance(audit, dict) else json.loads(audit))["rules_unapproved"] == [rid]


@pytest.mark.asyncio
async def test_a_rule_another_approved_release_holds_stays_approved(conn):
    t = await _tenant(conn)
    await _activate_release0(conn, "t9_blog", tenant=t)
    rid = await _summary(conn, t)
    first = await _evaluated_draft(conn, t, rid)
    second = await _evaluated_draft(conn, t, rid)
    await rel.approve(conn, first["release_id"], approved_by=ADMIN, approval_ref="pytest")
    await rel.approve(conn, second["release_id"], approved_by=ADMIN, approval_ref="pytest")
    await rel.reject(conn, first["release_id"], actor=f"admin:{ADMIN}", reason="keep the second")
    assert await _rule_state(conn, rid) == ("approved", ADMIN)


@pytest.mark.asyncio
async def test_rolling_back_the_release_puts_its_summary_back_to_candidate(conn):
    t = await _tenant(conn)
    await _activate_release0(conn, "t9_blog", tenant=t)
    rid = await _summary(conn, t)
    draft = await _evaluated_draft(conn, t, rid)
    await rel.approve(conn, draft["release_id"], approved_by=ADMIN, approval_ref="pytest")
    await rel.activate(conn, draft["release_id"], actor=f"admin:{ADMIN}")
    back = await rel.rollback(conn, draft["release_id"], actor=f"admin:{ADMIN}", reason="drill")
    assert back["release_no"] == 0 and await _rule_state(conn, rid) == ("candidate", None)
