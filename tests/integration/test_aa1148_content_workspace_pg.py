"""AA-1148 (S290) — the content workspace on real Postgres: a content user creates a 3-day tour from a blank form tied
to an AA supplier, autosaves its facts (with the stale-save refusal), sees its required list, and publishes it through
the AA-1146 draft gate, which refuses an incomplete hand-made tour (409 required_missing); process_export refuses it on
every other exit too (S1 auto publish, Review Queue approve). The two-person rule counts the people who saved the facts;
a published hand-made tour's facts save is a facts draft (AA-1181 d, tests/integration/test_aa1181_live_facts_draft_pg.py).
Also: the unlinked tours report with
the suggested supplier, the bulk link and the apply of the suggestions (DRY RUN first), each with its history row.

Needs CIS 478: the module is skipped on a database without it, so the code PR's own CI (before the migration PR is
merged) skips it and the merge queue (main + this PR) runs it. Booking's view booking.v_supply_suppliers (bk-073) is not
in the CIS test database: a stand-in view with invented suppliers is created inside the test transaction (and
pipeline_runs.step_name, a Dev column of CIS 281, which the replay skips). Each test
runs in one transaction that is rolled back; process_export and the lifecycle side effects are replaced by stand-ins.
Invented names and places only."""
import os
import sys
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import asyncpg
import pytest
import pytest_asyncio
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.routers import admin_pipeline as ap  # noqa: E402
from services.content_workspace import facts as F  # noqa: E402
from services.content_workspace import policy  # noqa: E402
from services.content_workspace import store  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MASTER = "00000000-0000-0000-0000-000000000001"
EDITOR = "00000000-0000-4000-8000-0000000011e1"
LEAD_B = "00000000-0000-4000-8000-0000000011e2"
LEAD_C = "00000000-0000-4000-8000-0000000011e3"
DMC = "aa114800-0000-4000-8000-000000000001"
HOTEL = "aa114800-0000-4000-8000-000000000002"
GONE = "aa114800-0000-4000-8000-000000000003"
LIMITS = policy.Limits(max_days=21, min_inclusions=3, min_exclusions=1, bulk_max=2)
OPTIONS = policy.FormOptions(tour_types=({"code": "private", "label": "Private tour", "label_vi": "Tour riêng"},),
                             quick_inclusions=("Zz boat",), quick_exclusions=("Zz tips",))
ACTOR = f"admin:{EDITOR}"


class _NoClose:
    """process_export opens its own connection: hand it the test's (uncommitted rows visible), never closed there."""

    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    async def close(self):
        return None


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


# AA-1429: the person who publishes here holds content.publish (the built-in content role sends for approval)
def _request(conn, *, role="content_lead", user=EDITOR):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))), scope={},
                           headers={"x-admin-role": role, "x-admin-user-id": user}, json=AsyncMock(return_value={}))


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    ready = await c.fetchval("SELECT count(*) AS n FROM information_schema.columns WHERE table_schema = "
                             "'silver_aa_internal' AND table_name = 'raw_tours' AND column_name = 'entry_origin'")
    if not ready:
        await c.close()
        pytest.skip("CIS 478 is not applied on this database (the migration PR ships first)")
    tr = c.transaction()
    await tr.start()
    try:
        # Dev's shared.pipeline_runs.step_name (CIS 281, which the replay skips): a hand-made tour's batch row sets it
        await c.execute("ALTER TABLE shared.pipeline_runs ADD COLUMN IF NOT EXISTS step_name text")
        await c.execute("CREATE SCHEMA IF NOT EXISTS booking")
        await c.execute("DROP VIEW IF EXISTS booking.v_supply_suppliers")
        await c.execute(f"""
            CREATE VIEW booking.v_supply_suppliers AS
            SELECT v.id::uuid AS id, v.code, v.company_name, v.categories::text[] AS categories,
                   v.country_code, v.status, now() AS updated_at
              FROM (VALUES ('{DMC}', 'SUP-ZZ1', 'Zephyr Delta Journeys', '{{dmc}}', 'VN', 'active'),
                           ('{HOTEL}', 'SUP-ZZ2', 'Quillmoor Riverside Hotels', '{{hotel}}', 'VN', 'active'),
                           ('{GONE}', 'SUP-ZZ3', 'Ombre Old Travel', '{{dmc}}', 'VN', 'inactive'))
                   AS v (id, code, company_name, categories, country_code, status)""")
        with patch.object(ap, "verify_admin_secret", MagicMock()), \
                patch.object(policy, "limits", AsyncMock(return_value=LIMITS)), \
                patch.object(policy, "form_options", AsyncMock(return_value=OPTIONS)), \
                patch("services.tour_lifecycle.run_after_commit", AsyncMock()), \
                patch.object(ap.tour_detail, "_source_fanout_raw", AsyncMock()):
            yield c
    finally:
        await tr.rollback()
        await c.close()


def _form(**over):
    base = dict(
        name="Zephyr Delta Three Days", country="VN", supplier_id=DMC, summary="Three slow days on the delta.",
        nights=2,
        days=[{"title": "Arrive in Quillmoor", "places": ["Quillmoor"], "meals": ["dinner"], "overnight": "Lodge",
               "description": "Boat to the old mill."},
              {"title": "Ombre market", "places": ["Ombre Market"], "meals": ["breakfast"], "overnight": "Homestay",
               "description": "Early market."},
              {"title": "Home", "places": ["Fennel City"], "meals": [], "description": "Transfer back."}],
        inclusions=["Transport", "Guide", "Entrance fees"], exclusions=["Drinks"])
    base.update(over)
    return F.FactsIn(**base)


async def _at(pool, tour_id):
    """The saved_at a facts save carries (the page sends the one it loaded)."""
    return (await store.read_tour(pool, tour_id))["facts"]["saved_at"]


async def _publish(conn, tour_id):
    async def _export(version_id, **kw):     # process_export's own connection would not see the uncommitted rows
        assert kw["contract_exit"] == "human_publish"
        await conn.execute(
            "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, "
            "master_status) SELECT tour_id, id, tenant_id, aa_name, 'active' FROM silver_aa_internal.generated_content "
            "WHERE id = $1::uuid", version_id)
        return {"catalog_id": "pt-zz", "atomize_job_id": None}
    with patch("services.export.handler.process_export", _export):
        return await ap.publish_tour_draft(tour_id, _request(conn), x_admin_secret="s")


@pytest.mark.asyncio
async def test_a_content_user_creates_a_3_day_tour_tied_to_a_supplier_and_publishes_it(conn):
    pool = _OneConnPool(conn)
    created = await store.create_tour(pool, _form(), actor=ACTOR)
    tour_id = created["tour_id"]
    row = await conn.fetchrow(
        "SELECT entry_origin, supplier_id::text AS supplier_id, provider, country, country_iso2::text AS iso2, "
        "duration, src_itineraries, inclusions, source_status::text AS s FROM silver_aa_internal.raw_tours "
        "WHERE tour_id = $1::uuid", tour_id)
    assert (row["entry_origin"], row["supplier_id"], row["provider"]) == ("manual", DMC, "Zephyr Delta Journeys")
    assert (row["country"], row["iso2"], row["duration"], row["s"]) == ("Vietnam", "VN", "3 days 2 nights", "active")
    assert row["src_itineraries"].startswith("Day 1 — Arrive in Quillmoor\nPlaces: Quillmoor")
    assert row["inclusions"] == "Transport\nGuide\nEntrance fees"
    draft = await conn.fetchrow("SELECT version_num, status::text AS s, origin, author_id, aa_itineraries FROM "
                                "silver_aa_internal.generated_content WHERE tour_id = $1::uuid", tour_id)
    assert (draft["version_num"], draft["s"], draft["origin"], draft["author_id"]) == (1, "draft", "human", ACTOR)
    assert F.wording_days(draft["aa_itineraries"]) == 3

    view = await store.read_tour(pool, tour_id)
    assert view["state"] == "draft" and view["editable"] and not view["reason_required"]
    assert view["supplier"]["company_name"] == "Zephyr Delta Journeys" and view["completeness"] == 100
    assert view["from_price"] is None                       # no Booking price view here: none shown, no error

    # the wording goes through the AA-1146 draft: checks, then the one gate
    with pytest.raises(HTTPException) as e:
        await ap.publish_tour_draft(tour_id, _request(conn), x_admin_secret="s")
    assert e.value.status_code == 409 and e.value.detail["code"] == "revalidate_required"
    await conn.execute("UPDATE silver_aa_internal.generated_content SET revalidate_passed = true "
                       "WHERE tour_id = $1::uuid AND status = 'draft'", tour_id)
    res = await _publish(conn, tour_id)
    assert res["published"] and res["version_num"] == 1
    after = await store.read_tour(pool, tour_id)
    assert after["state"] == "live" and after["reason_required"]
    assert [x["tour_id"] for x in (await store.list_manual(pool))["items"]][:1] == [tour_id]


@pytest.mark.asyncio
async def test_an_incomplete_hand_made_tour_is_refused_at_publish(conn):
    pool = _OneConnPool(conn)
    tour_id = (await store.create_tour(pool, _form(exclusions=[], supplier_id=None), actor=ACTOR))["tour_id"]
    await conn.execute("UPDATE silver_aa_internal.generated_content SET revalidate_passed = true "
                       "WHERE tour_id = $1::uuid", tour_id)
    with pytest.raises(HTTPException) as e:
        await _publish(conn, tour_id)
    assert e.value.status_code == 409 and e.value.detail["code"] == "required_missing"
    assert {i["key"] for i in e.value.detail["items"]} == {"supplier", "exclusions"}
    assert await conn.fetchval("SELECT count(*) AS n FROM gold_aa_internal.published_tours WHERE tour_id = $1::uuid",
                               tour_id) == 0


@pytest.mark.asyncio
async def test_facts_autosave_history_and_the_stale_save(conn):
    pool = _OneConnPool(conn)
    tour_id = (await store.create_tour(pool, _form(), actor=ACTOR))["tour_id"]
    first = (await store.read_tour(pool, tour_id))["facts"]["saved_at"]
    out = await store.save_facts(pool, tour_id, _form(inclusions=["Transport", "Guide", "Entrance fees", "Water"]),
                                 expected_saved_at=first, reason=None, actor=ACTOR)
    assert out["saved"] and set(out["fields"]) == {"inclusions", "manual_facts"} and out["revision_num"] == 1
    hist = await conn.fetchrow("SELECT source, fields, actor FROM silver_aa_internal.raw_tour_revision "
                               "WHERE tour_id = $1::uuid", tour_id)
    assert (hist["source"], list(hist["fields"]), hist["actor"]) == ("staff_edit", ["inclusions", "manual_facts"],
                                                                       ACTOR)
    # the same form again changes nothing; a save from an older load is refused
    assert not (await store.save_facts(pool, tour_id, _form(inclusions=["Transport", "Guide", "Entrance fees",
                                                                           "Water"]),
                                       expected_saved_at=out["saved_at"], reason=None, actor=ACTOR))["saved"]
    with pytest.raises(store.WorkspaceError) as e:
        await store.save_facts(pool, tour_id, _form(), expected_saved_at=first, reason=None, actor=ACTOR)
    assert e.value.code == "facts_changed"
    with pytest.raises(store.WorkspaceError) as e:
        await store.save_facts(pool, tour_id, _form(supplier_id=GONE), expected_saved_at=out["saved_at"], reason=None,
                               actor=ACTOR)
    assert e.value.code == "supplier_inactive"
    with pytest.raises(store.WorkspaceError) as e:     # the save must say which save it changes
        await store.save_facts(pool, tour_id, _form(), expected_saved_at=None, reason=None, actor=ACTOR)
    assert (e.value.status, e.value.code) == (422, "expected_saved_at_required")
    with pytest.raises(store.WorkspaceError) as e:     # a reason, when given, has 3..500 characters (not a 500)
        await store.save_facts(pool, tour_id, _form(), expected_saved_at=out["saved_at"], reason=" ab ", actor=ACTOR)
    assert (e.value.status, e.value.code) == (422, "reason_length")
    with pytest.raises(store.WorkspaceError) as e:
        await store.create_tour(pool, _form(days=[{"title": "x"}] * 22), actor=ACTOR)
    assert e.value.code == "too_many_days"


@pytest.mark.asyncio
async def test_a_published_tour_needs_a_reason_and_a_sheet_tour_is_not_edited_here(conn):
    pool = _OneConnPool(conn)
    tour_id = (await store.create_tour(pool, _form(), actor=ACTOR))["tour_id"]
    await conn.execute("UPDATE silver_aa_internal.generated_content SET revalidate_passed = true "
                       "WHERE tour_id = $1::uuid", tour_id)
    await _publish(conn, tour_id)
    with pytest.raises(store.WorkspaceError) as e:
        await store.save_facts(pool, tour_id, _form(exclusions=["Drinks", "Tips"]),
                               expected_saved_at=await _at(pool, tour_id), reason="   ", actor=ACTOR)
    assert e.value.code == "reason_required"
    out = await store.save_facts(pool, tour_id, _form(exclusions=["Drinks", "Tips"]),
                                 expected_saved_at=await _at(pool, tour_id),
                                 reason="zz the supplier no longer covers tips", actor=ACTOR)
    assert out["saved"] and out["draft"] and "exclusions" in out["fields"]       # AA-1181 d: a facts draft
    assert await conn.fetchval("SELECT exclusions AS x FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid",
                               tour_id) == "Drinks"
    ap.tour_detail._source_fanout_raw.assert_not_awaited()
    sheet = uuid.uuid4()
    await conn.execute("INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, provider) "
                       "VALUES ($1, $2, $3, 'Ombre Lake Walk', 'Zephyr Delta Journeys Co., Ltd')", sheet, MASTER,
                       uuid.uuid4())
    with pytest.raises(store.WorkspaceError) as e:
        await store.save_facts(pool, str(sheet), _form(), expected_saved_at=None, reason="zz why", actor=ACTOR)
    assert e.value.code == "not_hand_made"


@pytest.mark.asyncio
async def test_unlinked_report_bulk_link_and_suggestions(conn):
    pool = _OneConnPool(conn)
    ids = [uuid.uuid4() for _ in range(4)]
    for tid, provider in zip(ids, ["Zephyr Delta Journeys Co., Ltd", "ZEPHYR DELTA JOURNEYS", "Zz Unknown Trips",
                                   "Quillmoor Riverside Hotels"]):
        await conn.execute("INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, "
                           "provider, country) VALUES ($1, $2, $3, 'Zz Fennel Loop', $4, 'Vietnam')", tid, MASTER,
                           uuid.uuid4(), provider)
    rep = await store.unlinked_report(pool, q="Zz Fennel Loop")
    mine = {x["tour_id"]: x for x in rep["items"]}
    assert set(mine) == {str(t) for t in ids} and rep["suppliers_available"]
    assert mine[str(ids[0])]["suggestion"]["id"] == DMC and mine[str(ids[2])]["suggestion"] is None
    # the bulk link: at most bulk_max tours, history + audit per tour
    with pytest.raises(store.WorkspaceError) as e:
        await store.link_tours(pool, [str(t) for t in ids[:3]], HOTEL, reason="zz bulk", actor=ACTOR)
    assert e.value.code == "too_many_tours"
    out = await store.link_tours(pool, [str(ids[2])], HOTEL, reason="zz chosen by hand", actor=ACTOR)
    assert out["linked"] == [str(ids[2])]
    assert await conn.fetchval("SELECT count(*) AS n FROM acp_shared.audit_log WHERE action = "
                               "'raw_tour.supplier_linked' AND resource_id = $1", str(ids[2])) == 1
    # suggestions: DRY RUN writes nothing, the apply links at most bulk_max
    dry = await store.apply_suggestions(pool, dry_run=True, reason="zz match", actor=ACTOR)
    assert dry["dry_run"] and dry["matches"] >= 3 and dry["would_link"] == 2
    assert await conn.fetchval("SELECT count(*) AS n FROM silver_aa_internal.raw_tours WHERE tour_id = ANY($1::uuid[]) "
                               "AND supplier_id IS NOT NULL", ids) == 1
    done = await store.apply_suggestions(pool, dry_run=False, reason="zz match", actor=ACTOR)
    assert done["linked"] == 2 and done["remaining"] == done["matches"] - 2


@pytest.mark.asyncio
@pytest.mark.parametrize("contract_exit", ["auto_publish", "approve", "promote"])
async def test_process_export_refuses_an_incomplete_hand_made_tour_on_every_exit(conn, contract_exit):
    from services.export import handler

    pool = _OneConnPool(conn)
    created = await store.create_tour(pool, _form(exclusions=[], supplier_id=None), actor=ACTOR)
    tour_id, version_id = created["tour_id"], created["wording_version_id"]
    # an S1 run (or a reviewer) approved this version: the wording is complete, the facts are not
    await conn.execute("UPDATE silver_aa_internal.generated_content SET status = 'approved' WHERE id = $1::uuid",
                       version_id)

    async def _connect(*_a, **_k):
        return _NoClose(conn)
    with patch.object(handler.asyncpg, "connect", _connect), patch.object(handler, "get_database_url",
                                                                          MagicMock(return_value="x")):
        with pytest.raises(store.RequiredMissingError) as e:
            await handler.process_export(version_id, contract_exit=contract_exit)
    assert {g["key"] for g in e.value.gaps} == {"supplier", "exclusions"}
    assert await conn.fetchval("SELECT status::text AS s FROM silver_aa_internal.generated_content "
                               "WHERE id = $1::uuid", version_id) == "hitl"
    assert await conn.fetchval("SELECT count(*) AS n FROM gold_aa_internal.published_tours WHERE tour_id = $1::uuid",
                               tour_id) == 0
    # a sheet tour (or a complete hand-made one) is not stopped by the guard
    assert await store.required_gaps(conn, str(uuid.uuid4())) is None


@pytest.mark.asyncio
async def test_the_person_who_saved_the_facts_cannot_publish_alone(conn):
    pool = _OneConnPool(conn)
    tour_id = (await store.create_tour(pool, _form(exclusions=[]), actor=ACTOR))["tour_id"]
    with patch("api.services.content_publish_gate.switch_on", AsyncMock(return_value=True)):
        # B (a content lead) completes the facts of a tour A created: B wrote what goes live
        out = await store.save_facts(pool, tour_id, _form(), expected_saved_at=await _at(pool, tour_id), reason=None,
                                     actor=f"admin:{LEAD_B}")
        assert out["saved"]
        assert await store.facts_editors(conn, tour_id) == sorted([ACTOR, f"admin:{LEAD_B}"])
        await conn.execute("UPDATE silver_aa_internal.generated_content SET revalidate_passed = true "
                           "WHERE tour_id = $1::uuid", tour_id)

        async def _export(version_id, **kw):
            await conn.execute(
                "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, "
                "master_status) SELECT tour_id, id, tenant_id, aa_name, 'active' FROM "
                "silver_aa_internal.generated_content WHERE id = $1::uuid", version_id)
            return {"catalog_id": "pt-zz", "atomize_job_id": None}
        with patch("services.export.handler.process_export", _export):
            with pytest.raises(HTTPException) as e:
                await ap.publish_tour_draft(tour_id, _request(conn, role="content_lead", user=LEAD_B),
                                            x_admin_secret="s")
            assert e.value.status_code == 403 and e.value.detail["code"] == "same_person"
            res = await ap.publish_tour_draft(tour_id, _request(conn, role="content_lead", user=LEAD_C),
                                              x_admin_secret="s")
        assert res["published"]
        # published, switch on: a facts save is a draft a second person publishes (AA-1181 d)
        view = await store.read_tour(pool, tour_id)
        assert view["facts_two_person"] and view["editable"] and view["facts_draft"] is None
        out = await store.save_facts(pool, tour_id, _form(exclusions=["Drinks", "Tips"]),
                                     expected_saved_at=await _at(pool, tour_id), reason="zz the supplier changed",
                                     actor=f"admin:{LEAD_C}")
        assert out["draft"] and (await store.read_tour(pool, tour_id))["facts_draft"]["author"] == f"admin:{LEAD_C}"
    assert await store.facts_editors(conn, str(uuid.uuid4())) == []


@pytest.mark.asyncio
async def test_a_tour_type_from_the_options_and_its_label_in_the_source_text(conn):
    pool = _OneConnPool(conn)
    opts = policy.FormOptions(tour_types=({"code": "zz_small", "label": "Zz small group", "label_vi": "Zz nhỏ"},),
                              quick_inclusions=(), quick_exclusions=())
    with patch.object(policy, "form_options", AsyncMock(return_value=opts)):
        tour_id = (await store.create_tour(pool, _form(tour_type="zz_small"), actor=ACTOR))["tour_id"]
        with pytest.raises(store.WorkspaceError) as e:
            await store.create_tour(pool, _form(tour_type="zz_other"), actor=ACTOR)
        assert e.value.code == "tour_type_unknown"
    desc = await conn.fetchval("SELECT src_description AS d FROM silver_aa_internal.raw_tours WHERE tour_id = $1::uuid",
                               tour_id)
    assert desc.startswith("Tour type: Zz small group")
    # the administrator removes the type: the tour keeps it and still saves
    gone = policy.FormOptions(tour_types=(), quick_inclusions=(), quick_exclusions=())
    with patch.object(policy, "form_options", AsyncMock(return_value=gone)):
        out = await store.save_facts(pool, tour_id, _form(tour_type="zz_small", summary="Zz changed."),
                                     expected_saved_at=await _at(pool, tour_id), reason=None, actor=ACTOR)
    assert out["saved"] and (await store.read_tour(pool, tour_id))["facts"]["tour_type_label"] == "Zz small group"


# ── review fix pass 2 ────────────────────────────────────────────────────────────────────────────────────────────

def _patch_export_conn(conn):
    from services.export import handler

    async def _connect(*_a, **_k):
        return _NoClose(conn)
    return patch.object(handler.asyncpg, "connect", _connect), patch.object(handler, "get_database_url",
                                                                             MagicMock(return_value="x"))


@pytest.mark.asyncio
async def test_a_content_users_rewrite_of_a_complete_hand_made_tour_does_not_publish_it(conn):
    """The two-person bypass through S1: a content user creates a complete hand-made tour and runs Rewrite; the judge
    passes and S1 auto-publishes. While cis.content.publish_two_person is on nothing goes live: the version is filed in
    the Review Queue (pending), where a second person approves it."""
    from api.routers.admin_pipeline import _engine

    pool = _OneConnPool(conn)
    created = await store.create_tour(pool, _form(), actor=ACTOR)     # complete: supplier, days, lists, wording
    tour_id, version_id = created["tour_id"], created["wording_version_id"]
    await conn.execute("UPDATE silver_aa_internal.generated_content SET status = 'approved' WHERE id = $1::uuid",
                       version_id)                                      # the S1 judge approved it
    row = await conn.fetchrow("SELECT aa_name, aa_summary, aa_itineraries FROM silver_aa_internal.generated_content "
                              "WHERE id = $1::uuid", version_id)
    assert await store.required_gaps(conn, tour_id, wording=dict(row)) == []
    req = SimpleNamespace(tour_id=tour_id)
    c1, c2 = _patch_export_conn(conn)
    with c1, c2, patch("api.services.content_publish_gate.switch_on", AsyncMock(return_value=True)):
        await _engine._auto_publish(conn, req, version_id, {})
    assert await conn.fetchval("SELECT count(*) AS n FROM gold_aa_internal.published_tours WHERE tour_id = $1::uuid",
                               tour_id) == 0
    assert await conn.fetchval("SELECT status::text AS s FROM silver_aa_internal.generated_content "
                               "WHERE id = $1::uuid", version_id) == "hitl"
    review = await conn.fetchrow("SELECT review_status::text AS s, failure_summary FROM silver_aa_internal.review_queue"
                                 " WHERE generated_content_id = $1::uuid", version_id)
    assert review["s"] == "pending" and "second person" in review["failure_summary"]
    # with the switch off the guard lets the automatic exit through (no extra rule)
    await conn.execute("UPDATE silver_aa_internal.generated_content SET status = 'approved' WHERE id = $1::uuid",
                       version_id)
    with patch("api.services.content_publish_gate.switch_on", AsyncMock(return_value=False)):
        await store.export_guard(conn, "silver_aa_internal", version_id, tour_id, dict(row), "auto_publish")


def _raw_request(conn, body, *, role="content"):
    req = _request(conn, role=role)
    req.json = AsyncMock(return_value=body)
    return req


@pytest.mark.asyncio
async def test_the_drawer_does_not_edit_a_hand_made_tours_facts(conn):
    pool = _OneConnPool(conn)
    tour_id = (await store.create_tour(pool, _form(), actor=ACTOR))["tour_id"]
    before = await conn.fetchval("SELECT src_itineraries AS s FROM silver_aa_internal.raw_tours WHERE tour_id = "
                                 "$1::uuid", tour_id)
    with pytest.raises(HTTPException) as e:
        await ap.tour_detail.update_raw_tour_fields(
            tour_id, _raw_request(conn, {"src_itineraries": "Day 1 — Zz edited in the drawer"}), x_admin_secret="s")
    assert e.value.status_code == 409 and e.value.detail["code"] == "manual_tour_use_workspace"
    assert await conn.fetchval("SELECT src_itineraries AS s FROM silver_aa_internal.raw_tours WHERE tour_id = "
                               "$1::uuid", tour_id) == before
    # the price text (not in the workspace form) still changes here, for a role that may change it
    out = await ap.tour_detail.update_raw_tour_fields(
        tour_id, _raw_request(conn, {"price_raw": "Zz 100 USD"}, role="admin"), x_admin_secret="s")
    assert out["updated"] == ["price_raw"]
    detail = await ap.tour_detail.get_tour_detail(tour_id, _request(conn), x_admin_secret="s")
    assert detail["raw"]["entry_origin"] == "manual"
    # a sheet tour is edited in the drawer as before
    sheet = uuid.uuid4()
    await conn.execute("INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name) "
                       "VALUES ($1, $2, $3, 'Ombre Lake Walk')", sheet, MASTER, uuid.uuid4())
    out = await ap.tour_detail.update_raw_tour_fields(str(sheet), _raw_request(conn, {"src_summary": "Zz lake."}),
                                                      x_admin_secret="s")
    assert out["updated"] == ["src_summary"]


@pytest.mark.asyncio
async def test_a_live_facts_save_cannot_make_the_tour_incomplete(conn):
    """AA-1181 d: the incomplete change waits as a facts draft (served facts untouched) and its publish is refused
    with the missing items."""
    pool = _OneConnPool(conn)
    tour_id = (await store.create_tour(pool, _form(), actor=ACTOR))["tour_id"]
    await conn.execute("UPDATE silver_aa_internal.generated_content SET revalidate_passed = true "
                       "WHERE tour_id = $1::uuid", tour_id)
    await _publish(conn, tour_id)
    with patch("api.services.content_publish_gate.switch_on", AsyncMock(return_value=False)):
        out = await store.save_facts(pool, tour_id, _form(exclusions=[], supplier_id=None),
                                     expected_saved_at=await _at(pool, tour_id), reason="zz the supplier left",
                                     actor=ACTOR)
        assert out["draft"]
        with pytest.raises(HTTPException) as e:
            await ap.publish_fact_draft(tour_id, _request(conn), x_admin_secret="s",
                                        expected_version=(await store.read_tour(pool, tour_id))["facts_draft"]["version"])
        assert (e.value.status_code, e.value.detail["code"]) == (409, "required_missing")
        assert {i["key"] for i in e.value.detail["items"]} == {"supplier", "exclusions"}
        assert await conn.fetchval("SELECT exclusions AS x FROM silver_aa_internal.raw_tours WHERE tour_id = "
                                   "$1::uuid", tour_id) == "Drinks"
        ap.tour_detail._source_fanout_raw.assert_not_awaited()
        # a never-published tour still saves an incomplete draft
        other = (await store.create_tour(pool, _form(), actor=ACTOR))["tour_id"]
        out = await store.save_facts(pool, other, _form(exclusions=[]), expected_saved_at=await _at(pool, other),
                                     reason=None, actor=ACTOR)
        assert out["saved"]


@pytest.mark.asyncio
async def test_the_open_draft_stays_editable_when_the_publish_loses_the_race(conn):
    """The required list became incomplete between the publish check and process_export: the 409 leaves the person's
    draft open (status draft), not in hitl."""
    pool = _OneConnPool(conn)
    created = await store.create_tour(pool, _form(), actor=ACTOR)
    tour_id, version_id = created["tour_id"], created["wording_version_id"]
    await conn.execute("UPDATE silver_aa_internal.generated_content SET revalidate_passed = true "
                       "WHERE tour_id = $1::uuid", tour_id)

    async def _export(vid, **_kw):   # process_export's guard: approved -> hitl, then the refusal
        await conn.execute("UPDATE silver_aa_internal.generated_content SET status = 'hitl' WHERE id = $1::uuid "
                           "AND status = 'approved'", vid)
        raise store.RequiredMissingError(tour_id, vid, [{"key": "supplier", "message": "Zz", "params": {}}])
    with patch("services.export.handler.process_export", _export):
        with pytest.raises(HTTPException) as e:
            await ap.publish_tour_draft(tour_id, _request(conn), x_admin_secret="s")
    assert e.value.status_code == 409 and e.value.detail["code"] == "required_missing"
    assert await conn.fetchval("SELECT status::text AS s FROM silver_aa_internal.generated_content "
                               "WHERE id = $1::uuid", version_id) == "draft"


# ── live fix (S290): the batch foreign key ────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_create_route_writes_the_tours_own_batch_row_under_the_batch_foreign_key(conn):
    """Live 500 on Dev: POST /admin/content-workspace/tours gave a new batch id to supersede(create_new) with no
    shared.pipeline_runs row, and raw_tours_batch_id_fkey refused the insert. conftest drops that foreign key for the
    whole test database (cross-table seeding), which is why the tests above never saw it: it is put back here (NOT
    VALID: checks the new rows only; rolled back with the test) and the tour is made through the real route."""
    from api.routers import admin_content_workspace as cw

    await conn.execute("ALTER TABLE silver_aa_internal.raw_tours ADD CONSTRAINT raw_tours_batch_id_fkey "
                       "FOREIGN KEY (batch_id) REFERENCES shared.pipeline_runs (batch_id) NOT VALID")
    with pytest.raises(asyncpg.ForeignKeyViolationError):        # the constraint is really in force in this test
        async with conn.transaction():
            await conn.execute("INSERT INTO silver_aa_internal.raw_tours (tenant_id, batch_id, src_name) "
                               "VALUES ($1::uuid, $2::uuid, 'Zz orphan')", MASTER, str(uuid.uuid4()))
    created = await cw.create_tour(_request(conn), _form())
    run = await conn.fetchrow(
        "SELECT pr.tenant_id::text AS tenant_id, pr.batch_name, pr.s3_source_path, pr.status, pr.tours_total, "
        "pr.step_name, pr.completed_at FROM silver_aa_internal.raw_tours rt "
        "JOIN shared.pipeline_runs pr ON pr.batch_id = rt.batch_id WHERE rt.tour_id = $1::uuid", created["tour_id"])
    assert run is not None
    assert (run["tenant_id"], run["batch_name"], run["s3_source_path"], run["status"], run["tours_total"],
            run["step_name"]) == (MASTER, "Content workspace", None, "completed", 1, "content_workspace")
    assert run["completed_at"] is not None
    # a second tour gets its own batch, not the first one's
    other = await cw.create_tour(_request(conn), _form(name="Zephyr Delta Second Trip"))
    batches = await conn.fetch("SELECT DISTINCT batch_id FROM silver_aa_internal.raw_tours "
                               "WHERE tour_id = ANY($1::uuid[])", [created["tour_id"], other["tour_id"]])
    assert len(batches) == 2
