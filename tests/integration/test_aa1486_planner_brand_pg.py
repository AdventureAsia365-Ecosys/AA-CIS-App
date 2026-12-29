"""AA-1486: the agency's planner introduction and logo on real Postgres (services/tenant_account/tripplanner_site.py)
and the migration of its settings and of the unique logo key.

Builds on test_aa1486_migration_site_brand_columns' chain (357 ... 565, 580), then applies the settings migration twice
the DB Migrate way. S3 and the CDN are recorded, never called. Each test runs inside a transaction that is rolled back.

  * the migration: four rows equal to the compiled defaults, bounds refused, one object key per agency;
  * the module view and TripPlanner's view show the same picture; an audit row names no key and holds no picture;
  * a second upload keeps the key and changes the version; a removal keeps the key, twice is one audit row;
  * an S3 failure changes no row; two agencies never touch each other; the look keeps the logo and the introduction;
  * the file of a removed logo is closed, never the file of one uploaded meanwhile;
  * the tenant erasure DRY RUN lists the key, also of a removed logo.
Invented names only.
"""
import glob
import json
import os
import sys
import uuid
from contextlib import asynccontextmanager

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import test_aa642_migration_323 as t323  # noqa: E402
import test_aa860_migration_245 as t245  # noqa: E402
from test_aa1139_tripplanner_module_pg import ACTOR, DSN, _tenant, _valid  # noqa: E402
from test_aa1160_migration_474 import applied_474  # noqa: E402,F401
from test_aa1443_migration_tp_synthetic_marker import applied as applied_565  # noqa: E402,F401
from test_aa1486_migration_site_brand_columns import applied as applied_580  # noqa: E402,F401
from test_aa860_migration_245 import rds_like_245  # noqa: E402,F401
from test_aa860_migration_246 import db_migrator_login  # noqa: E402,F401
from services.jobs import erasure_job  # noqa: E402
from services.tenant_account import planner_logo  # noqa: E402
from services.tenant_account import tripplanner_site as tp  # noqa: E402
from shared import settings  # noqa: E402

MFILE = glob.glob(os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                               "*_aa1486_planner_brand_settings.sql"))[0]
VERSION = "NEXT_cis"
INDEX = "shared.tenant_tripplanner_site_logo_key_uq"
BOUNDS = {"cis.tenant.planner_logo_max_kb": (512, 64, 700), "cis.tenant.planner_logo_max_side_px": (2000, 500, 4000),
          "cis.tenant.planner_logo_render_px": (480, 96, 960), "cis.tenant.planner_intro_max_chars": (300, 50, 600)}
ONE = planner_logo.Logo(b"webp-one", "1a" * 32, 480, 160)
TWO = planner_logo.Logo(b"webp-two", "2b" * 32, 200, 200)
ROW = "SELECT * FROM shared.tenant_tripplanner_site WHERE tenant_id = $1::uuid"


@pytest.fixture(scope="module", autouse=True)
def applied(applied_580):  # noqa: F811
    admin = t245._connect()
    admin.autocommit = True
    a = admin.cursor()

    def undo():
        a.execute(f"DROP INDEX IF EXISTS {INDEX}")
        a.execute("DELETE FROM shared.schema_versions WHERE version = %s", (VERSION,))

    try:
        undo()
        for path in (MFILE, MFILE):
            t323._apply(path)
        yield
    finally:
        undo()
        admin.close()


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


@pytest.fixture
def store(monkeypatch):
    """What reaches S3 and the CDN: (operation, key)."""
    seen: list[tuple] = []

    async def forget(key):
        seen.append(("forget", key))

    monkeypatch.setattr(planner_logo, "put", lambda key, logo: seen.append(("put", key, logo.body)))
    monkeypatch.setattr(planner_logo, "close", lambda key: seen.append(("close", key)))
    monkeypatch.setattr(planner_logo, "forget_edge_copies", forget)
    return seen


class OneConn:
    """A pool of the test's own connection, so its transaction is seen."""

    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


async def _audits(conn, tid) -> list[dict]:
    rows = await conn.fetch("SELECT action, actor, details::text AS details FROM acp_shared.audit_log "
                            "WHERE tenant_id = $1 ORDER BY chain_seq NULLS LAST, created_at", tid)
    assert {(r["action"], r["actor"]) for r in rows} <= {(tp.APPEARANCE_CHANGED, ACTOR)}
    return [json.loads(r["details"]) for r in rows]


@pytest.mark.asyncio
async def test_the_settings_are_the_compiled_defaults_with_their_bounds(conn):
    rows = {r["key"]: r for r in await conn.fetch(
        "SELECT key, default_value::text AS d, min_value::int AS lo, max_value::int AS hi, app, area, scope_kind, "
        "approval, enforced, shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition "
        "WHERE key = ANY($1::text[])", list(BOUNDS))}
    assert set(rows) == set(BOUNDS)
    for key, bounds in BOUNDS.items():
        r = rows[key]
        assert (json.loads(r["d"]), r["lo"], r["hi"]) == bounds
        assert settings.definition(key).default_value == bounds[0]
        assert (r["app"], r["area"], r["scope_kind"], r["approval"]) == ("cis", "tenant", "platform", "single")
        assert r["enforced"] is True and r["guided"] is True
        with pytest.raises(asyncpg.CheckViolationError):
            async with conn.transaction():
                await conn.execute("INSERT INTO shared.setting_value (key, value, version, proposed_by, reason) "
                                   "VALUES ($1, $2::jsonb, 1, 'admin:zz-a', 'zz test: a reason of twenty characters')",
                                   key, str(bounds[2] + 1))
    assert await conn.fetchval("SELECT count(*) AS n FROM shared.schema_versions WHERE version = $1", VERSION) == 1


@pytest.mark.asyncio
async def test_two_agencies_cannot_hold_one_object(conn, store):
    a, b = await _tenant(conn), await _tenant(conn)
    await tp.set_logo(conn, a, logo=ONE, actor=ACTOR)
    await tp.set_intro(conn, b, intro_text="Slow roads.", actor=ACTOR)
    with pytest.raises(asyncpg.UniqueViolationError):
        async with conn.transaction():
            await conn.execute("UPDATE shared.tenant_tripplanner_site SET logo_key = $2 WHERE tenant_id = $1::uuid",
                               b, store[0][1])


@pytest.mark.asyncio
async def test_a_logo_is_stored_replaced_and_removed(conn, store):
    tid = await _tenant(conn)
    await tp.set_logo(conn, tid, logo=ONE, actor=ACTOR)
    first = await conn.fetchrow(ROW, tid)
    key = first["logo_key"]
    assert key.startswith("photos/agency-logos/") and tid not in key
    view = await tp.module_view(conn, tid)
    _valid(view)
    path = f"{key[len('photos/'):]}?v={ONE.sha256[:12]}"
    assert view["logo"]["url"].endswith("/" + path) and (view["logo"]["width"], view["logo"]["height"]) == (480, 160)
    served = await conn.fetchrow("SELECT logo_path, logo_width FROM catalog.v_tenant_tripplanner_v1 "
                                 "WHERE tenant_id = $1::uuid", tid)
    assert (served["logo_path"], served["logo_width"]) == (path, 480)            # what TripPlanner reads

    await tp.set_logo(conn, tid, logo=TWO, actor=ACTOR)
    second = await conn.fetchrow(ROW, tid)
    assert (second["logo_key"], second["logo_sha256"], second["logo_width"]) == (key, TWO.sha256, 200)
    assert store == [("put", key, b"webp-one"), ("put", key, b"webp-two")]

    await tp.remove_logo(conn, tid, actor=ACTOR)
    await tp.remove_logo(conn, tid, actor=ACTOR)                                 # none left: nothing to do, no audit
    gone = await conn.fetchrow(ROW, tid)
    assert (gone["logo_key"], gone["logo_sha256"]) == (key, None)
    view = await tp.module_view(conn, tid)
    _valid(view)
    assert view["logo"] is None

    audits = await _audits(conn, tid)
    assert [(a["before"]["logo_sha256"], a["after"]["logo_sha256"]) for a in audits] == [
        (None, ONE.sha256), (ONE.sha256, TWO.sha256), (TWO.sha256, None)]
    assert audits[0]["after"] == {"intro_text": None, "logo_sha256": ONE.sha256, "logo_width": 480,
                                  "logo_height": 160}                            # no key, no picture


@pytest.mark.asyncio
async def test_a_store_failure_changes_nothing(conn, store, monkeypatch):
    fresh, tid = await _tenant(conn), await _tenant(conn)
    await tp.set_logo(conn, tid, logo=ONE, actor=ACTOR)
    before = await conn.fetchrow(ROW, tid)

    def down(key, logo):
        raise OSError("store down")

    monkeypatch.setattr(planner_logo, "put", down)
    for tenant in (fresh, tid):
        with pytest.raises(tp.LeadRouteError) as e:
            await tp.set_logo(conn, tenant, logo=TWO, actor=ACTOR)
        assert (e.value.status, e.value.code) == (503, tp.LOGO_STORE_UNAVAILABLE)
    assert await conn.fetchrow(ROW, fresh) is None and await conn.fetchrow(ROW, tid) == before
    assert len(await _audits(conn, tid)) == 1 and await _audits(conn, fresh) == []


@pytest.mark.asyncio
async def test_the_introduction_is_stored_trimmed_and_cleared(conn):
    tid = await _tenant(conn)
    await tp.set_intro(conn, tid, intro_text="  Small groups,\n slow roads. ", actor=ACTOR)
    view = await tp.module_view(conn, tid)
    _valid(view)
    assert view["intro_text"] == "Small groups, slow roads." and view["logo"] is None
    assert view["limits"] == {"logo_max_kb": 512, "logo_max_side_px": 2000, "intro_max_chars": 300}
    await tp.set_intro(conn, tid, intro_text="   ", actor=ACTOR)
    assert (await conn.fetchrow(ROW, tid))["intro_text"] is None
    with pytest.raises(tp.LeadRouteError):
        await tp.set_intro(conn, tid, intro_text="x" * 301, actor=ACTOR)
    assert [(a["before"]["intro_text"], a["after"]["intro_text"]) for a in await _audits(conn, tid)] == [
        (None, "Small groups, slow roads."), ("Small groups, slow roads.", None)]


@pytest.mark.asyncio
async def test_agencies_and_the_look_stay_apart(conn, store):
    a, b = await _tenant(conn), await _tenant(conn)
    for tid, logo, text in ((a, ONE, "Fernhollow text."), (b, TWO, "Quillbrook text.")):
        await tp.set_logo(conn, tid, logo=logo, actor=ACTOR)
        await tp.set_intro(conn, tid, intro_text=text, actor=ACTOR)
    other = await conn.fetchrow(ROW, b)
    await tp.set_appearance(conn, a, theme={"accent": "#2a6f97"}, locale="vi", actor=ACTOR)   # an older client
    kept = await conn.fetchrow(ROW, a)
    assert (kept["intro_text"], kept["logo_sha256"], kept["locale"]) == ("Fernhollow text.", ONE.sha256, "vi")
    await tp.remove_logo(conn, a, actor=ACTOR)
    await tp.set_intro(conn, a, intro_text=None, actor=ACTOR)
    assert await conn.fetchrow(ROW, b) == other
    assert kept["logo_key"] != other["logo_key"]


@pytest.mark.asyncio
async def test_no_planner_or_a_closing_account_writes_nothing(conn, store):
    for tid, code in ((await _tenant(conn, tripplanner=False), "tripplanner_not_active"),
                      (await _tenant(conn, status="offboarding"), "tenant_offboarded"),
                      (await _tenant(conn, status="closed"), "tenant_offboarded")):
        for write in (tp.set_intro(conn, tid, intro_text="x", actor=ACTOR),
                      tp.set_logo(conn, tid, logo=ONE, actor=ACTOR), tp.remove_logo(conn, tid, actor=ACTOR)):
            with pytest.raises(tp.LeadRouteError) as e:
                await write
            assert (e.value.status, e.value.code) == (409, code)
        assert await conn.fetchrow(ROW, tid) is None
    with pytest.raises(tp.LeadRouteError) as e:
        await tp.set_logo(conn, str(uuid.uuid4()), logo=ONE, actor=ACTOR)
    assert e.value.status == 404 and store == []


@pytest.mark.asyncio
async def test_only_the_file_of_a_removed_logo_is_closed(conn, store, monkeypatch):
    tid, pool = await _tenant(conn), OneConn(conn)
    await tp.settle_logo_file(pool, tid)                                         # no row at all
    await tp.set_logo(conn, tid, logo=ONE, actor=ACTOR)
    key = store.pop()[1]
    await tp.remove_logo(conn, tid, actor=ACTOR)
    await tp.settle_logo_file(pool, tid)
    assert store == [("close", key), ("forget", key)]
    store.clear()
    await tp.set_logo(conn, tid, logo=TWO, actor=ACTOR)                          # uploaded before a removal settled
    await tp.settle_logo_file(pool, tid)
    assert store == [("put", key, b"webp-two"), ("forget", key)]

    def down(key):
        raise OSError("store down")

    monkeypatch.setattr(planner_logo, "close", down)
    await tp.remove_logo(conn, tid, actor=ACTOR)
    await tp.settle_logo_file(pool, tid)                                         # never raises


@pytest.mark.asyncio
async def test_the_erasure_dry_run_lists_the_logo(conn, store):
    tid = await _tenant(conn)
    await tp.set_logo(conn, tid, logo=ONE, actor=ACTOR)
    await tp.remove_logo(conn, tid, actor=ACTOR)
    refs, blockers = await erasure_job._s3_refs(conn, tid, {"shared.tenant_tripplanner_site"})
    assert blockers == [] and [(r["column"], r["outside_keys"]) for r in refs] == [
        ("shared.tenant_tripplanner_site.logo_key", [store[0][1]])]
