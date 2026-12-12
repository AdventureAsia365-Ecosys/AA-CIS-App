"""AA-1410 — the auto-publish switch's reads and its audit row on the real schema (s1_custom_role_auto).

Every SQL the shadow evaluation runs (the live Master of the key and its person approval, the person's automatic
publishes today, the policy scans, the hand-made, hand-lock and live-source reads) runs on the migrated schema without
an error: a tour with no source and no Master is held for "source_not_live" and "source_changed_since_human_approval",
never "evaluation_error". The audit row is written as the machine with the decision details, and the switch reads its
compiled default (shadow) when no value was approved. Runs in a transaction that is rolled back; invented ids only."""
import os
import sys

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from services.content_generation import s1_custom_role_auto as auto  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
TOUR = "71410000-0000-4000-8000-000000000021"
VERSION = "71410000-0000-4000-8000-0000000000d2"
WRITER = "admin:71410000-0000-4000-8000-0000000000a1"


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


@pytest.mark.asyncio
async def test_shadow_evaluation_reads_run_and_hold_an_unknown_tour(conn):
    assert await auto.read_mode(conn) == "shadow"
    d = await auto.evaluate(conn, mode="shadow", tour_id=TOUR, version_id=VERSION, started_by=WRITER,
                            result={"quality_score": 9.0, "publishable": True, "hard_block_codes": []})
    assert d.decision == auto.WOULD_HOLD
    assert "evaluation_error" not in d.reasons
    assert {"source_not_live", "source_changed_since_human_approval"} <= set(d.reasons)
    assert d.gate["auto_published_today"] == 0 and d.gate["hand_made"] is False and d.gate["elephant_hits"] == 0


@pytest.mark.asyncio
async def test_the_audit_row_is_the_machines_with_the_decision(conn):
    d = auto.Decision(mode="shadow", decision=auto.WOULD_PUBLISH, started_by=WRITER, tour_id=TOUR, version_id=VERSION,
                      gate={"source_changed": False})
    await auto.record(conn, d)
    row = await conn.fetchrow(
        "SELECT actor, actor_type::text AS actor_type, resource_type, resource_id, details->>'decision' AS decision, "
        "details->>'started_by' AS started_by, details->>'rule_version' AS rule FROM acp_shared.audit_log "
        "WHERE action = $1 AND resource_id = $2", auto.ACTION, VERSION)
    assert (row["actor"], row["actor_type"], row["resource_type"]) == (auto.ACTOR, "machine", "generated_content")
    assert (row["decision"], row["started_by"], row["rule"]) == (auto.WOULD_PUBLISH, WRITER, auto.RULE_VERSION)
