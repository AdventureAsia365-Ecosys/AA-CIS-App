"""AA-1402 part B (S318) — the weekly place card sample against Postgres: the frame counts live tours through the
active atoms and lists the tours' countries; a sample run draws size_per_week labelled cards and a re-run of an earlier
sample leaves its cards out; a sampled card is found in its sample; a stratum over the threshold raises exactly one
bell (a second evaluation adds none) and no job; an identity reject raises one bell. Rolled back; invented data only."""
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from services.acp_shared import place_card_sample as pcs  # noqa: E402
from services.acp_shared import place_card_sample_settings as ps  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
TENANT = uuid.UUID("00000000-0000-0000-0000-00000a140201")
VALUES: dict = {}
FACTS = json.dumps([{"text": f"Invented fact {i} about the hill.", "kind": "history"} for i in range(3)])


@pytest_asyncio.fixture
async def conn(monkeypatch):
    VALUES.clear()
    VALUES.update({k: v[0] for k, v in ps.SEED.items()})
    monkeypatch.setattr(ps.settings, "get", lambda key, tenant_id=None: VALUES[key])
    c = await asyncpg.connect(DSN)
    tr = c.transaction()
    await tr.start()
    try:
        await c.execute("SET LOCAL session_replication_role = replica")
        for t in ("acp_shared.atom_place_card", "acp_shared.place_card", "shared.notifications"):
            await c.execute(f"DELETE FROM {t}")
        await c.execute("DELETE FROM shared.job WHERE kind = $1", pcs.KIND)
        await c.execute("DELETE FROM acp_shared.audit_log WHERE action = 'place_card.status'")
        yield c
    finally:
        await tr.rollback()
        await c.close()


class _Pool:
    def __init__(self, c):
        self.c = c

    def acquire(self):
        c = self.c

        class _Ctx:
            async def __aenter__(self):
                return c

            async def __aexit__(self, *a):
                return False
        return _Ctx()


async def _tour(conn, country, *, live=True):
    tour = uuid.uuid4()
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, src_summary, "
        "src_itineraries, country, duration, inclusions, source_status, source_group_id, source_version) "
        "VALUES ($1, $2, $3, 'Invented Ridge Walk', 'S', 'Day 1: walk', $4, '1 day', 'Guide', 'active', $5, 1)",
        tour, TENANT, uuid.uuid4(), country, uuid.uuid4())
    await conn.execute(
        "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, aa_summary, "
        "aa_highlights, master_status) VALUES ($1, $2, $3, 'Invented Ridge Walk', 'S', '[]'::jsonb, $4)",
        tour, uuid.uuid4(), TENANT, "active" if live else "inactive")
    return tour


async def _card(conn, name, *, country="Vietnam", locality="Zorvan", region="Kelda", created=None):
    card = uuid.uuid4()
    created = created or datetime(2026, 11, 20, tzinfo=timezone.utc)
    await conn.execute(
        "INSERT INTO acp_shared.place_card (card_id, place_key, display_name, locality, region, country, facts, "
        "status, cost_usd, created_at, updated_at) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, 'auto_checked', 0, $8, $8)",
        card, f"{name.lower()}|{country.lower()}", name, locality, region, country, FACTS, created)
    return str(card)


async def _link(conn, card, tour):
    atom = f"aa1402-{uuid.uuid4().hex[:10]}"
    await conn.execute("INSERT INTO acp_contract.tour_atoms (atom_id, tour_id, owner_scope, text, place, evidence) "
                       "VALUES ($1, $2, 'platform', 'Walk the invented ridge', 'Mount Quillon', 'Day 1')", atom, tour)
    await conn.execute("INSERT INTO acp_shared.atom_place_card (atom_id, card_id, resolved_at) "
                       "VALUES ($1, $2::uuid, now())", atom, card)


async def _verdict(conn, card, stratum, status, sample, error_kind=None, minutes_ago=10):
    details = {"status": status, "source": pcs.SOURCE, "sample_id": sample, "stratum": stratum}
    if error_kind:
        details["error_kind"] = error_kind
    await conn.execute("INSERT INTO acp_shared.audit_log (id, actor, action, resource_type, resource_id, details, "
                       "created_at) VALUES ($1, 'admin:zz', 'place_card.status', 'place_card', $2, $3::jsonb, "
                       "now() - make_interval(mins => $4))", uuid.uuid4(), card, json.dumps(details), minutes_ago)


@pytest.mark.asyncio
async def test_the_frame_counts_live_tours_and_their_countries(conn):
    t1, t2, t3 = await _tour(conn, "Vietnam"), await _tour(conn, "Laos"), await _tour(conn, "Vietnam",
                                                                                            live=False)
    a, b, gone = await _card(conn, "Mount Quillon"), await _card(conn, "Lake Imaginaria"), await _card(conn, "Old Fort")
    await _link(conn, a, t1)
    await _link(conn, a, t2)
    await _link(conn, b, t1)
    await _link(conn, gone, t3)           # only a retired tour uses it: out of the frame
    frame = {r["card_id"]: r for r in await pcs.load_frame(conn)}
    assert set(frame) == {a, b}
    assert frame[a]["live_tours"] == 2 and sorted(frame[a]["tour_countries"]) == ["Laos", "Vietnam"]
    assert frame[b]["live_tours"] == 1


@pytest.mark.asyncio
async def test_a_run_draws_the_size_setting_and_a_later_run_leaves_those_cards_out(conn):
    tour = await _tour(conn, "Vietnam")
    for i in range(12):
        await _link(conn, await _card(conn, f"Mount Quillon {i}"), tour)
    VALUES[ps.SIZE_PER_WEEK] = 4
    pool, first_id = _Pool(conn), str(uuid.uuid4())
    first = await pcs.run_sample(pool, job_id=first_id, mode="weekly", week="2026-W52")
    assert first["drawn"] == 4 and all(c["stratum"] and c["strata"] for c in first["cards"])
    await conn.execute("INSERT INTO shared.job (id, kind, payload, status, result, created_at) "
                       "VALUES ($1::uuid, $2, '{}'::jsonb, 'succeeded', $3::jsonb, now() - interval '1 day')",
                       first_id, pcs.KIND, json.dumps(first))
    assert (await pcs.member(conn, first_id, first["cards"][0]["card_id"]))["stratum"] == first["cards"][0]["stratum"]
    assert await pcs.member(conn, first_id, str(uuid.uuid4())) is None
    VALUES[ps.SIZE_PER_WEEK] = 6
    second = await pcs.run_sample(pool, job_id=str(uuid.uuid4()), mode="weekly", week="2026-W53")
    assert second["drawn"] == 6
    assert not {c["card_id"] for c in first["cards"]} & {c["card_id"] for c in second["cards"]}


@pytest.mark.asyncio
async def test_a_stratum_over_the_threshold_raises_exactly_one_bell_and_no_job(conn):
    sample = str(uuid.uuid4())
    for i in range(30):
        await _verdict(conn, str(uuid.uuid4()), "generic_name", "rejected" if i < 2 else "verified", sample)
    wrong = str(uuid.uuid4())
    await _verdict(conn, wrong, "era_sonnet", "verified", sample, minutes_ago=20)
    await _verdict(conn, wrong, "era_sonnet", "rejected", sample, "identity", minutes_ago=5)   # latest counts
    jobs_before = await conn.fetchval("SELECT count(*) AS n FROM shared.job")
    pool = _Pool(conn)
    now = datetime.now(timezone.utc)
    first = await pcs.evaluate(pool, now=now)
    again = await pcs.evaluate(pool, now=now + timedelta(minutes=5))
    assert first["exceptions_raised"] == 2 and again["exceptions_raised"] == 0
    rows = await conn.fetch("SELECT event_type, entity_id, target_roles FROM shared.notifications ORDER BY event_type")
    label = pcs.iso_week(now)[0]
    assert [(r["event_type"], r["entity_id"]) for r in rows] == [
        (pcs.EVENT_IDENTITY, f"identity:{wrong}"), (pcs.EVENT_STRATUM, f"generic_name:{label}")]
    assert all(r["target_roles"] == ["admin"] for r in rows)
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.job") == jobs_before
    (g,) = [r for r in first["strata"] if r["stratum"] == "generic_name"]
    assert (g["n"], g["errors"], g["over"]) == (30, 2, True)


@pytest.mark.asyncio
async def test_the_sample_read_lists_the_newest_drawn_sample_with_each_cards_verdict(conn):
    tour = await _tour(conn, "Vietnam")
    for i in range(5):
        await _link(conn, await _card(conn, f"Vessa Falls {i}"), tour)
    VALUES[ps.SIZE_PER_WEEK] = 3
    drawn_id, skipped_id = str(uuid.uuid4()), str(uuid.uuid4())
    drawn = await pcs.run_sample(_Pool(conn), job_id=drawn_id, mode="weekly", week="2026-W52")
    for jid, result, days in ((drawn_id, drawn, 2), (skipped_id, {"skipped": "disabled", "cards": []}, 1)):
        await conn.execute("INSERT INTO shared.job (id, kind, payload, status, result, created_at) VALUES ($1::uuid, "
                           "$2, '{}'::jsonb, 'succeeded', $3::jsonb, now() - make_interval(days => $4))",
                           jid, pcs.KIND, json.dumps(result), days)
    first = drawn["cards"][0]
    await _verdict(conn, first["card_id"], first["stratum"], "verified", drawn_id, minutes_ago=20)
    await _verdict(conn, first["card_id"], first["stratum"], "rejected", drawn_id, "fact", minutes_ago=5)
    out = await pcs.read_sample(conn, "latest")            # the newer, skipped week drew nothing: not "latest"
    assert (out["sample_id"], out["total"], out["checked"]) == (drawn_id, 3, 1)
    by_id = {c["card_id"]: c for c in out["cards"]}
    assert by_id[first["card_id"]]["sampled_verdict"]["status"] == "rejected"
    assert by_id[first["card_id"]]["sampled_verdict"]["error_kind"] == "fact"
    assert all(c["status"] == "auto_checked" and c["display_name"] for c in out["cards"])
    assert all(isinstance(c["facts"], list) and c["atoms"] == 1 for c in out["cards"])   # AA-1314
    assert (await pcs.read_sample(conn, skipped_id))["total"] == 0
