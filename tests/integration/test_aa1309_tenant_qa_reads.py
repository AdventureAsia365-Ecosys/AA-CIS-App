"""AA-1309 — the reads of Tenant content QA against real Postgres: the slate answers one page with the counts of an
aggregate and stays small on long rows; one tenant / channel / day range means the same in the pieces list, the content
log, the statistics and the gate telemetry. All names here are invented."""
import json
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from conftest import BATCH_ID, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER, TENANT_ID  # noqa: E402
from api.routers import admin_a4, admin_content_quality, admin_dashboard  # noqa: E402
from services.acp_shared import seed_audit  # noqa: E402
from services.acp_shared.seed_audit import Member  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
SECRET = "aa1309-test-secret"
LONG = "a very long description of one place that a writer kept adding words to " * 3   # 216 characters
MAX_RESPONSE_BYTES = 100 * 1024


@pytest.fixture(autouse=True)
def _admin(monkeypatch):
    monkeypatch.setattr("api.routers.admin.ADMIN_SECRET", SECRET)
    monkeypatch.setattr(admin_content_quality, "tenant_scope_filter", AsyncMock(return_value=None))


@pytest_asyncio.fixture
async def ctx():
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=3)
    # The two columns of migration 124 (pgvector) that does not apply in the test DB (as test_aa1006 does).
    await pool.execute("ALTER TABLE acp_shared.content_piece ADD COLUMN IF NOT EXISTS angle_gate_option_id UUID")
    await pool.execute("ALTER TABLE acp_shared.content_piece ADD COLUMN IF NOT EXISTS channel TEXT")
    tag, tenants = uuid.uuid4().hex[:8], [uuid.uuid4(), uuid.uuid4()]
    for i, tid in enumerate(tenants):
        await pool.execute("INSERT INTO shared.tenants (tenant_id, name, slug, posts_per_week) VALUES ($1, $2, $3, 3)",
                           tid, f"Lantern Trails {i}", f"aa1309-{i}-{tag}")
    yield pool, tenants, tag
    for table in ("publish_log", "subject", "angle_gate_request"):
        await pool.execute(f"DELETE FROM acp_shared.{table} WHERE tenant_id = ANY($1::uuid[])", tenants)
    await pool.execute("DELETE FROM acp_contract.atom_segment_member WHERE segment_id LIKE $1", f"aa1309-{tag}-%")
    await pool.execute("DELETE FROM acp_contract.atom_segment WHERE segment_id LIKE $1", f"aa1309-{tag}-%")
    tours = await pool.fetch("DELETE FROM acp_contract.tour_atoms WHERE atom_id LIKE $1 RETURNING tour_id", f"aa1309-{tag}-%")
    await pool.execute("DELETE FROM silver_aa_internal.raw_tours WHERE tour_id = ANY($1::uuid[])",
                       [t["tour_id"] for t in tours])
    await pool.execute("DELETE FROM shared.tenants WHERE tenant_id = ANY($1::uuid[])", tenants)
    await pool.close()


def _request(pool):
    req = MagicMock()
    req.app.state.pool = pool
    return req


async def _subjects(pool, tenant, tag, state, count, *, place="Amber Ford", channel="blog"):
    for i in range(count):
        segment = f"aa1309-{tag}-{state}-{channel}-{i}"
        await pool.execute(
            "INSERT INTO acp_contract.atom_segment (segment_id, canonical_place, canonical_action) VALUES ($1, $2, $3)",
            segment, f"{place} {i:03d}", f"walk {LONG}")
        await pool.execute(
            "INSERT INTO acp_shared.subject (tenant_id, segment_id, channel, state, score, cleared_bar_reason) "
            "VALUES ($1, $2, $3, $4, $5, $6::jsonb)", tenant, segment, channel, state, i, json.dumps({"why": LONG * 5}))


async def _long_named_tours(pool, tag):
    """Two tours with long names behind every Segment of the test, as a Segment is usually built from several tours."""
    for n in range(2):
        tour, atom = uuid.uuid4(), f"aa1309-{tag}-atom-{n}"
        await pool.execute(
            "INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, source_group_id, "
            "source_status) VALUES ($1, $2, $3, $4, 'Laos', $5, 'active')",
            tour, uuid.UUID(TENANT_ID), uuid.UUID(BATCH_ID), f"{n} {LONG}", uuid.uuid4())
        await pool.execute(
            "INSERT INTO acp_contract.tour_atoms (atom_id, tour_id, text, itinerary_day, place, activity_type) "
            "VALUES ($1, $2, 'atom text', 2, 'Amber Ford', 'sightseeing')", atom, tour)
        await pool.execute(
            "INSERT INTO acp_contract.atom_segment_member (segment_id, atom_id) "
            "SELECT segment_id, $1 FROM acp_contract.atom_segment WHERE segment_id LIKE $2", atom, f"aa1309-{tag}-%")


async def _slate(pool, tenant, **kw):
    return await admin_dashboard.list_slate(_request(pool), tenant_id=str(tenant), channel=kw.pop("channel", None),
                                            x_admin_secret=SECRET, **kw)


@pytest.mark.asyncio
async def test_slate_pages_filters_and_counts_in_the_database(ctx):
    pool, (tenant, other), tag = ctx
    await _subjects(pool, tenant, tag, "proposed", 60, place="Birch Landing")
    await _subjects(pool, tenant, tag, "picked", 4)
    await _subjects(pool, tenant, tag, "used", 3)
    await _subjects(pool, other, tag, "cut", 2, channel="ads")

    first = await _slate(pool, tenant, state="picked,used", limit=5)
    rest = await _slate(pool, tenant, state="picked,used", limit=5, offset=5)
    assert first["total"] == rest["total"] == 7
    assert first["by_state"] == {"proposed": 60, "picked": 4, "used": 3, "cut": 0}
    ids = [r["subject_id"] for r in first["data"] + rest["data"]]
    assert len(ids) == len(set(ids)) == 7
    assert {r["state"] for r in first["data"] + rest["data"]} == {"picked", "used"}

    found = await _slate(pool, tenant, q="birch landing 007")
    assert (found["total"], found["by_state"]["proposed"], found["by_state"]["picked"]) == (1, 1, 0)
    scores = [r["score"] for r in (await _slate(pool, tenant, sort="score", sort_dir="desc", limit=3))["data"]]
    assert scores == [59, 58, 57]
    assert (await _slate(pool, tenant, kind="route"))["total"] == 0
    assert (await _slate(pool, tenant, channel="ads"))["total"] == 0


@pytest.mark.asyncio
async def test_a_full_page_of_long_rows_stays_under_100_kb(ctx, monkeypatch):
    pool, (tenant, _), tag = ctx

    async def long_seeds(conn, tenant_id, subjects):   # the replayed test schema has no tour versions to pick one from
        return {str(x["subject_id"]): seed_audit._seed_object(
            seed=Member(atom_id="a" * 64, tour_id=str(uuid.uuid4()), place=LONG, country="Freedonia"),
            source="computed", skip_reason=None, kind="segment", segment_id=x["segment_id"],
            label=seed_audit._label(x["canonical_place"], x["canonical_action"]),
            subject_place=x["canonical_place"], countries=["Freedonia", "Sylvania"], alias_cards={}) for x in subjects}

    monkeypatch.setattr(admin_dashboard.seed_audit, "load_subject_seeds", long_seeds)
    await _subjects(pool, tenant, tag, "proposed", 55, place=LONG)
    await _long_named_tours(pool, tag)
    page = await _slate(pool, tenant)
    assert len(page["data"]) == 50 and page["total"] == 55
    assert all(set(r["seed"]) == {"place", "country", "mismatch"} for r in page["data"])
    assert all(LONG.strip() in r["tour_name"] and r["tour_count"] == 2 for r in page["data"])
    size = len(json.dumps(page, ensure_ascii=False).encode())
    assert size < MAX_RESPONSE_BYTES, size
    one = await _slate(pool, tenant, subject_id=uuid.UUID(page["data"][0]["subject_id"]))
    assert one["total"] == 1 and "cleared_bar_reason" in one["data"][0]
    assert len(one["data"][0]["tour_names"]) == 2 and one["data"][0]["seed"]["segment_countries"]


async def _piece(pool, tenant, channel, status, days_ago, *, published=False):
    request = await pool.fetchval(
        "INSERT INTO acp_shared.angle_gate_request (tenant_id, atom_id, channel, status) "
        "VALUES ($1, 'a1309', $2, 'approved') RETURNING request_id", tenant, channel)
    piece = await pool.fetchval(
        "INSERT INTO acp_shared.content_piece (tenant_id, angle_gate_request_id, attempt_number, content_text, status, "
        "gate_ledger, repair_log, channel, created_at) VALUES ($1, $2, 1, 'Mist over the ford', $3, "
        "'[{\"gate\": \"F2_lexicon\", \"passed\": false, \"blocking\": true}]'::jsonb, '[]'::jsonb, $4, "
        "now() - make_interval(days => $5)) RETURNING piece_id", tenant, request, status, channel, days_ago)
    if published:
        await pool.execute(
            "INSERT INTO acp_shared.publish_log (tenant_id, piece_id, channel, status, published_at) "
            "VALUES ($1, $2, $3, 'published', now() - make_interval(days => $4))", tenant, piece, channel, days_ago)
    return str(piece)


async def _pieces(pool, tenant, **kw):
    args = {"limit": 50, "offset": 0, "tenant_id": str(tenant), "channel": None, "status": None, "gate": None,
            "q": None, "label": None, "sort": "created_at", "sort_dir": "desc", "x_admin_secret": SECRET, **kw}
    return await admin_content_quality.list_pieces(_request(pool), **args)


@pytest.mark.asyncio
async def test_one_filter_bar_means_the_same_in_every_read(ctx):
    pool, (tenant, other), _ = ctx
    live = await _piece(pool, tenant, "blog", "approved", 2, published=True)
    waiting = await _piece(pool, tenant, "blog", "approved", 1)
    old = await _piece(pool, tenant, "email", "held", 40)
    await _piece(pool, other, "blog", "approved", 1)
    days = {"date_from": date.today() - timedelta(days=7), "date_to": date.today() + timedelta(days=1)}

    everything = await _pieces(pool, tenant)
    assert everything["total"] == 3 and everything["by_channel"] == {"blog": 2, "email": 1}
    assert [p["piece_id"] for p in (await _pieces(pool, tenant, published="yes"))["data"]] == [live]
    assert [p["piece_id"] for p in (await _pieces(pool, tenant, published="no", status="approved"))["data"]] == [waiting]
    assert {p["piece_id"] for p in (await _pieces(pool, tenant, **days))["data"]} == {live, waiting}

    log = await admin_a4.get_content_log(_request(pool), piece_id=uuid.UUID(live), x_admin_secret=SECRET, limit=200)
    assert log["total"] == 1 and log["data"][0]["publish_status"] == "published"
    ranged = await admin_a4.get_content_log(_request(pool), tenant_id=str(tenant), x_admin_secret=SECRET, limit=200,
                                            **days)
    assert old not in {p["piece_id"] for p in ranged["data"]} and ranged["total"] == 2

    scope = {"tenant_id": str(tenant), "channel": "blog", "x_admin_secret": SECRET, **days}
    stats = (await admin_a4.get_platform_stats(_request(pool), top_n=15, **scope))["data"]
    assert (stats["total_pieces"], stats["published_count"]) == (2, 1)
    assert stats["by_channel"] == [{"channel": "blog", "count": 2}]
    assert stats["top_gate_failures"] == [{"gate": "F2_lexicon", "fail_count": 2}]
    telemetry = (await admin_a4.get_gate_telemetry(_request(pool), top_n=20, **scope))["data"]
    assert [(r["tenant_id"], r["total"], r["publish_count"]) for r in telemetry["by_tenant_channel"]] == [
        (str(tenant), 2, 1)]

    window = await admin_content_quality.stats(_request(pool), days=30, tenant_id=str(tenant), x_admin_secret=SECRET)
    assert window["days"] == 30 and {g["channel"] for g in window["gates"]} == {"blog"}
    wide = await admin_content_quality.stats(
        _request(pool), days=30, tenant_id=str(tenant), x_admin_secret=SECRET, date_from=date.today() - timedelta(90))
    assert wide["days"] is None and {g["channel"] for g in wide["gates"]} == {"blog", "email"}


@pytest.mark.asyncio
async def test_a_number_of_the_gate_pivot_is_the_total_of_the_list_it_opens(ctx):
    """The page links a number with its gate, its channel and the first day /stats answers: nothing before that day, and
    no piece that is still being written, is in one and not in the other."""
    pool, (tenant, other), _ = ctx
    first_day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=30)
    at = {"start of the first day": first_day, "end of the first day": first_day + timedelta(hours=23, minutes=59),
          "the day before": first_day - timedelta(minutes=1)}
    for moment in at.values():
        piece = await _piece(pool, tenant, "blog", "held", 0)
        await pool.execute("UPDATE acp_shared.content_piece SET created_at = $2 WHERE piece_id = $1::uuid", piece, moment)
    await _piece(pool, tenant, "blog", "processing", 1)
    await _piece(pool, tenant, "email", "approved", 1)
    of_request = await _piece(pool, tenant, "email", "approved", 2)   # an old piece: only its request knows the channel
    await pool.execute("UPDATE acp_shared.content_piece SET channel = NULL WHERE piece_id = $1::uuid", of_request)
    await _piece(pool, other, "blog", "held", 1)

    stats = await admin_content_quality.stats(_request(pool), days=30, tenant_id=str(tenant), x_admin_secret=SECRET)
    assert stats["date_from"] == first_day.date()
    assert {g["channel"]: g["failed"] for g in stats["gates"]} == {"blog": 2, "email": 2}
    for g in stats["gates"]:
        opened = await _pieces(pool, tenant, gate=g["gate"], channel=g["channel"], date_from=stats["date_from"])
        assert opened["total"] == g["failed"], g["channel"]
    everything = await _pieces(pool, tenant, gate="F2_lexicon", date_from=stats["date_from"])
    assert everything["total"] == sum(g["failed"] for g in stats["gates"])
    asked = await _pieces(pool, tenant, gate="F2_lexicon", status="processing")
    assert asked["total"] == 1


def _entry(gate, passed=False, **kw):
    return {"gate": gate, "passed": passed, **kw}


@pytest.mark.asyncio
async def test_a_failed_flag_that_is_not_in_the_ledger_is_counted_and_listed(ctx):
    """One result per piece and gate from the ledger and the flags together, in the numbers and in the list alike."""
    pool, (tenant, _), _ = ctx
    outage = {"f9_policy": {"classes": {"judge_unavailable": 1}}}
    promise = {"f9_policy": {"classes": {"trip_promise": 2}}}
    warn = {"blocking": False}
    pieces = {   # name: (channel, ledger, flags)
        "flag only": ("blog", [], [_entry("F13_hygiene", **warn), _entry("F9_cta_fact", **outage)]),   # no "blocking" key
        "in both": ("blog", [_entry("F13_hygiene", blocking=True), _entry("F9_cta_fact", blocking=True, **promise)],
                    [_entry("F13_hygiene", **warn), _entry("F9_cta_fact", **warn, **promise)]),
        "ledger passed, flag failed": ("blog", [_entry("F13_hygiene", True)], [_entry("F13_hygiene", **warn)]),
        "twice in the ledger": ("blog", [_entry("F13_hygiene", **warn), _entry("F13_hygiene", blocking=True)], []),
        "passed": ("blog", [_entry("F13_hygiene", True), _entry("F9_cta_fact", True)], None),
        "ledger only": ("linkedin", [_entry("F13_hygiene", **warn), _entry("F9_cta_fact", **outage)], None),
        # the writer stores this flag without "passed"; a ledger entry without it is no failure
        "no passed key": ("facebook", [{"gate": "F2_lexicon"}],
                          [{"gate": "within_tenant_reuse", "blocking": False, "similarity": 0.95}]),
        # edit logs, the degraded marker and a flag without a name are no finding: no number, but still a list filter
        "edited": ("blog", None, [_entry("F13_autofix", **warn), _entry("F7_faq_autofix", **warn),
                                  _entry("F13_final_pass", **warn), _entry("F15_stock_cut", **warn),
                                  _entry("degraded", **warn), {"passed": False}]),
    }
    ids = {}
    for name, (channel, ledger, flags) in pieces.items():
        ids[name] = await _piece(pool, tenant, channel, "approved", 1)
        await pool.execute(
            "UPDATE acp_shared.content_piece SET gate_ledger = $2::jsonb, flags = $3::jsonb WHERE piece_id = $1::uuid",
            ids[name], json.dumps(ledger or []), None if flags is None else json.dumps(flags))

    stats = await admin_content_quality.stats(_request(pool), days=30, tenant_id=str(tenant), x_admin_secret=SECRET)
    rows = {(g["gate"], g["channel"]): g for g in stats["gates"]}
    assert {k: (g["runs"], g["failed"], g["blocking_failed"]) for k, g in rows.items()} == {
        ("F13_hygiene", "blog"): (5, 4, 2), ("F13_hygiene", "linkedin"): (1, 1, 0),
        ("F9_cta_fact", "blog"): (3, 2, 1), ("F9_cta_fact", "linkedin"): (1, 1, 1),
        ("within_tenant_reuse", "facebook"): (1, 1, 0), ("F2_lexicon", "facebook"): (1, 0, 0)}
    for (gate, channel), g in rows.items():
        opened = await _pieces(pool, tenant, gate=gate, channel=channel, date_from=stats["date_from"])
        assert opened["total"] == len(opened["data"]) == g["failed"], (gate, channel)
    hygiene = await _pieces(pool, tenant, gate="F13_hygiene", date_from=stats["date_from"])
    assert {p["piece_id"] for p in hygiene["data"]} == set(ids.values()) - {ids["passed"], ids["no passed key"], ids["edited"]}
    reuse = await _pieces(pool, tenant, gate="within_tenant_reuse", date_from=stats["date_from"])
    assert [p["piece_id"] for p in reuse["data"]] == [ids["no passed key"]]
    for gate in ("F13_autofix", "degraded"):
        edited = await _pieces(pool, tenant, gate=gate, date_from=stats["date_from"])
        assert [p["piece_id"] for p in edited["data"]] == [ids["edited"]], gate
    assert hygiene["by_channel"] == {"blog": 4, "linkedin": 1}

    blog, linkedin = rows[("F9_cta_fact", "blog")], rows[("F9_cta_fact", "linkedin")]
    assert (blog["failed_content"], blog["blocking_failed_content"], blog["failed_judge_unavailable"]) == (1, 1, 1)
    assert (linkedin["failed_content"], linkedin["failed_judge_unavailable"]) == (0, 1)
    assert all(g["failed"] == g["failed_content"] + g["failed_judge_unavailable"] for g in (blog, linkedin))
    assert stats["f9_classes"] == {"blog": {"judge_unavailable": 1, "trip_promise": 2},
                                   "linkedin": {"judge_unavailable": 1}}
