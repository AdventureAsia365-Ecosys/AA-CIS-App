"""AA-1442 — agency copies follow the published version when its facts change, on real Postgres (each test in one
transaction, rolled back; services/quality/t2_follow.py).

* the copy SQL, the budget SQL, the pending version, the t2_rewrite job, the notices and the admin alert run on the
  replayed schema: a copy with changed facts gets a pending ``re_rewrite`` version (parent = the old copy) and a
  ``t2_rewrite`` job with ``trigger fact_change`` stamped on it; an agency's hand edit is kept and told once; a copy
  whose stored FactSheet equals the sheet built from the raw tour now is left; an inactive agency is left;
* the month's follow spend in shared.llm_call_log counts against the cap: past it the copy waits (told), and one admin
  bell per month and threshold is written;
* the tour sync check ``agency_copy_not_followed`` is zero after a follow and finds a copy a follow left out.
Invented tours, agencies and places only; no model is called.
"""
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from services.quality import source_fanout, t2_follow  # noqa: E402
from services.tour_sync import registry  # noqa: E402
from _tour_sync_live_shape import live_shape  # noqa: E402
from test_aa1428_tour_change_follow_db import MASTER, OnePool, _tour  # noqa: E402
from test_aa1428_tour_change_follow_db import conn  # noqa: E402,F401  (the fixture)

SETTINGS = {t2_follow.CAP_KEY: 10.0, t2_follow.ALERT_KEY: 80.0}
# gold_aa_internal.tenant_tour_versions comes from migration 001, which the replay skips: the tour sync stand-in plus the
# columns the follow reads and writes (types as in root docs/architecture/db-schema-reference.md).
VERSION_COLUMNS = ("parent_version_id uuid", "rewritten_content jsonb NOT NULL DEFAULT '{}'::jsonb",
                   "edit_source text NOT NULL DEFAULT 'ai_generated'", "rewrite_language text NOT NULL DEFAULT 'EN-US'",
                   "seo_mode text NOT NULL DEFAULT 'auto'", "job_id uuid", "fs_id uuid")


async def _shape(conn) -> None:  # noqa: F811
    await live_shape(conn)
    for col in VERSION_COLUMNS:
        await conn.execute(f"ALTER TABLE gold_aa_internal.tenant_tour_versions ADD COLUMN IF NOT EXISTS {col}")


async def _agency(conn, *, active=True, status=None) -> str:  # noqa: F811
    tid = str(uuid.uuid4())
    await conn.execute(
        "INSERT INTO shared.tenants (tenant_id, name, slug, is_active, account_status, posts_per_week) "
        "VALUES ($1::uuid, $2, $3, $4, $5, 3)", tid, f"Invented Agency {tid[:6]}", f"zz1442-{tid[:8]}", active,
        status or ("active" if active else "suspended"))
    return tid


async def _sheet(conn, tour: str, tenant: str, render: str, builder: str = "1") -> str:  # noqa: F811
    return str(await conn.fetchval(
        "INSERT INTO acp_shared.fact_sheet (tenant_id, workflow, builder, schema_version, builder_version, fs_sha, "
        "tour_id, line_count, lines, render_text) VALUES ($1::uuid, 't2', 'tour', 'factsheet/1', $5, $2, $3::uuid, 0, "
        "'[]'::jsonb, $4) RETURNING fs_id", tenant, uuid.uuid4().hex * 2, tour, render, builder))


async def _copy(conn, tour: str, tenant: str, *, edit_source="ai_generated", fs=None,  # noqa: F811
                status="ai_generated") -> str:
    published = await conn.fetchval("SELECT id FROM gold_aa_internal.published_tours WHERE tour_id = $1::uuid", tour)
    return str(await conn.fetchval(
        "INSERT INTO gold_aa_internal.tenant_tour_versions (tenant_id, published_tour_id, version_number, "
        "rewritten_content, status, edit_source, rewrite_language, seo_mode, created_at, qa_status, fs_id) "
        "VALUES ($1::uuid, $2, 1, '{}'::jsonb, $5, $3, 'EN-US', 'auto', now() - interval '2 days', "
        "'passed', $4::uuid) RETURNING id", tenant, published, edit_source, fs, status))


async def _follow(conn, tour: str) -> dict:  # noqa: F811
    with patch("shared.settings.aget", AsyncMock(side_effect=lambda key, tenant_id=None: SETTINGS[key])), \
            patch("shared.t2_rerun_alerts.sender_config", return_value=None):
        changed_at = await conn.fetchval("SELECT now() AS ok")
        return await t2_follow.follow(OnePool(conn), tour, changed_at)


@pytest.mark.asyncio
async def test_a_fact_change_queues_a_rewrite_keeps_a_hand_edit_and_leaves_the_rest(conn):  # noqa: F811
    await _shape(conn)
    tour, _version = await _tour(conn)
    current = source_fanout.current_tour_render(await conn.fetchrow(source_fanout.RAW_ROW_SQL, tour))
    assert current
    a, b, c, d = (await _agency(conn), await _agency(conn), await _agency(conn), await _agency(conn, active=False))
    changed = await _copy(conn, tour, a, fs=await _sheet(conn, tour, a, "an older fact sheet"))
    edited = await _copy(conn, tour, b, edit_source="tenant_edit")
    same = await _copy(conn, tour, c, fs=await _sheet(conn, tour, c, current))
    asleep = await _copy(conn, tour, d)

    out = await _follow(conn, tour)
    assert out["counts"] == {"inactive": 1, "in_flight": 0, "locked": 1, "unchanged": 1, "over_cap": 0, "queued": 1}
    assert sorted(out["decided"]) == sorted([changed, edited, same, asleep])
    (queued,) = out["queued"]
    assert queued["version_id"] == changed
    row = await conn.fetchrow(
        "SELECT status, edit_source, parent_version_id::text AS parent, version_number, job_id::text AS job_id, "
        "rewrite_language FROM gold_aa_internal.tenant_tour_versions WHERE id = $1::uuid", queued["new_version_id"])
    assert (row["status"], row["edit_source"], row["parent"], row["version_number"]) == (
        "pending", "re_rewrite", changed, 2)
    assert row["job_id"] == queued["job_id"] and row["rewrite_language"] == "EN-US"
    job = await conn.fetchrow("SELECT kind, status, payload FROM shared.job WHERE id = $1::uuid", queued["job_id"])
    payload = json.loads(job["payload"]) if isinstance(job["payload"], str) else job["payload"]
    assert job["kind"] == "t2_rewrite" and job["status"] == "queued"
    assert payload["trigger"] == "fact_change" and payload["tour_id"] == tour
    assert payload["version_id"] == queued["new_version_id"] and payload["tenant_id"] == a
    # the hand edit is untouched and told once; a second follow does not ring again
    assert await conn.fetchval("SELECT count(*) FROM gold_aa_internal.tenant_tour_versions WHERE tenant_id = $1::uuid",
                               b) == 1
    notices = "SELECT count(*) FROM shared.notifications WHERE tenant_id = $1::uuid AND event_type = $2"
    assert await conn.fetchval(notices, b, t2_follow.NOTICE_LOCKED) == 1
    again = await _follow(conn, tour)
    assert again["counts"]["in_flight"] == 1 and again["counts"]["locked"] == 1 and again["counts"]["queued"] == 0
    assert await conn.fetchval(notices, b, t2_follow.NOTICE_LOCKED) == 1
    # nothing for the inactive agency, nothing billed to an agency's rewrite quota
    assert await conn.fetchval("SELECT count(*) FROM shared.notifications WHERE tenant_id = $1::uuid", d) == 0


@pytest.mark.asyncio
async def test_trial_and_past_due_agencies_follow_and_a_pending_hand_edit_is_locked(conn):  # noqa: F811
    await _shape(conn)
    tour, _version = await _tour(conn)
    trial, late, closed = (await _agency(conn, status="trial"), await _agency(conn, status="past_due"),
                           await _agency(conn, active=False, status="closed"))
    editor = await _agency(conn)
    on_trial = await _copy(conn, tour, trial)
    behind = await _copy(conn, tour, late)
    gone = await _copy(conn, tour, closed)
    draft = await _copy(conn, tour, editor, edit_source="tenant_edit", status="pending")

    out = await _follow(conn, tour)
    assert out["counts"] == {"inactive": 1, "in_flight": 0, "locked": 1, "unchanged": 0, "over_cap": 0, "queued": 2}
    assert sorted(out["decided"]) == sorted([on_trial, behind, gone, draft])
    assert sorted(q["version_id"] for q in out["queued"]) == sorted([on_trial, behind])
    # the agency's own edit awaiting approval is kept as it is and the agency is told once
    assert await conn.fetchval("SELECT count(*) FROM gold_aa_internal.tenant_tour_versions WHERE tenant_id = $1::uuid",
                               editor) == 1
    assert await conn.fetchval("SELECT count(*) FROM shared.notifications WHERE tenant_id = $1::uuid "
                               "AND event_type = $2", editor, t2_follow.NOTICE_LOCKED) == 1


@pytest.mark.asyncio
async def test_the_months_follow_spend_counts_against_the_cap(conn):  # noqa: F811
    await _shape(conn)
    tour, _version = await _tour(conn)
    a = await _agency(conn)
    waiting = await _copy(conn, tour, a)
    spent_job = await conn.fetchval(
        "INSERT INTO shared.job (kind, payload, status) VALUES ('t2_rewrite', $1::jsonb, 'succeeded') RETURNING id",
        json.dumps({"trigger": "fact_change", "version_id": str(uuid.uuid4())}))
    await conn.execute(
        "INSERT INTO shared.llm_call_log (stage, role, model, cost_usd, quality_signal, job_id, tenant_id) "
        "VALUES ('t2_generate', 'writer', 'fake-model', 9.95, '{}'::jsonb, $1, $2::uuid)", spent_job, a)
    out = await _follow(conn, tour)
    assert out["counts"]["over_cap"] == 1 and out["over_cap"][0]["version_id"] == waiting
    assert out["budget"]["spent_usd"] >= 9.95 and out["budget"]["per_copy_usd"] >= 9.95
    assert await conn.fetchval("SELECT count(*) FROM shared.notifications WHERE tenant_id = $1::uuid "
                               "AND event_type = $2", a, t2_follow.NOTICE_OVER_CAP) == 1
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    bells = await conn.fetch("SELECT entity_id FROM shared.notifications WHERE event_type = 'spend_budget_alert' "
                             "AND entity_id LIKE $1 ORDER BY entity_id", f"t2_rerun:{month}:%")
    assert [r["entity_id"] for r in bells] == [f"t2_rerun:{month}:alert", f"t2_rerun:{month}:cap"]
    await _follow(conn, tour)                                    # once a month per threshold
    assert await conn.fetchval("SELECT count(*) FROM shared.notifications WHERE event_type = 'spend_budget_alert' "
                               "AND entity_id LIKE $1", f"t2_rerun:{month}:%") == 2
    assert await conn.fetchval("SELECT count(*) FROM shared.job WHERE kind = 't2_rewrite' "
                               "AND payload ->> 'tour_id' = $1", tour) == 0


async def _store_follow(conn, tour: str, follow: dict) -> None:  # noqa: F811
    await conn.execute(
        "INSERT INTO shared.job (kind, payload, status, result, created_at) "
        "VALUES ('source_fanout', $1::jsonb, 'succeeded', $2::jsonb, now() + interval '1 minute')",
        json.dumps({"source_kind": "master", "reason": "master_published", "tour_id": tour}),
        json.dumps({"kind": "source_fanout", "t2_follow": follow}))


@pytest.mark.asyncio
async def test_the_tour_sync_check_finds_a_copy_a_follow_left_out(conn):  # noqa: F811
    check = registry.BY_ID["agency_copy_not_followed"]
    await _shape(conn)
    tour, _version = await _tour(conn)
    a, b = await _agency(conn), await _agency(conn)
    await _copy(conn, tour, a)
    await _copy(conn, tour, b, edit_source="tenant_edit")
    # the copies are older than the tour's text: the text is re-stamped now (a publish of a new version)
    await conn.execute("UPDATE silver_aa_internal.generated_content SET created_at = now() WHERE tour_id = $1::uuid",
                       tour)
    before = dict(await conn.fetchrow(check.sql))
    out = await _follow(conn, tour)
    await _store_follow(conn, tour, out)
    after = dict(await conn.fetchrow(check.sql))
    assert after["n"] == before["n"]                         # every copy of the tour was decided
    left_out = {**out, "decided": [x for x in out["decided"] if x != out["locked"][0]["version_id"]]}
    await conn.execute("DELETE FROM shared.job WHERE kind = 'source_fanout' AND payload ->> 'tour_id' = $1", tour)
    await _store_follow(conn, tour, left_out)
    found = dict(await conn.fetchrow(check.sql))
    assert found["n"] == before["n"] + 1 and tour in (found["examples"] or [])
    assert MASTER  # the AA tenant serves the tour (LIVE reads pt.tenant_id = MASTER)


@pytest.mark.asyncio
async def test_a_wording_republish_after_a_new_builder_rewrites_no_copy(conn):  # noqa: F811
    """AA-1492: the raw tour did not change; one copy's sheet was stored by builder 1, one by the T2 job today."""
    from services.jobs.t2_rewrite_job import _PT_SQL
    from services.quality import factsheet, factsheet_store

    await _shape(conn)
    tour, _version = await _tour(conn)
    await conn.execute("UPDATE silver_aa_internal.raw_tours SET price_raw = '$437 for 2-3 pax', provider = 'Zorvane DMC', "
                       "src_summary = 'A walk with Zorvane DMC' WHERE tour_id = $1::uuid", tour)
    raw = await conn.fetchrow(source_fanout.RAW_ROW_SQL, tour)
    old = source_fanout.current_tour_render(raw, "1")
    assert "$437" in old and old != source_fanout.current_tour_render(raw)
    a, b = await _agency(conn), await _agency(conn)
    published = await conn.fetchval("SELECT id FROM gold_aa_internal.published_tours WHERE tour_id = $1::uuid", tour)
    fs_new = await factsheet_store.save_tour_sheet(conn, await conn.fetchrow(_PT_SQL, published), tenant_id=b,
                                                   workflow="t2", tour_id=tour)
    stored = await factsheet_store.load(conn, fs_new)
    assert stored["builder_version"] == factsheet.BUILDER_VERSION
    assert "Zorvane DMC" in stored["render_text"].split("DO NOT USE")[1]
    await _copy(conn, tour, a, fs=await _sheet(conn, tour, a, old))
    await _copy(conn, tour, b, fs=fs_new)
    out = await _follow(conn, tour)
    assert out["counts"]["unchanged"] == 2 and out["counts"]["queued"] == 0
    await conn.execute("UPDATE silver_aa_internal.raw_tours SET inclusions = 'Guide and tea' WHERE tour_id = $1::uuid",
                       tour)
    assert (await _follow(conn, tour))["counts"]["queued"] == 2
