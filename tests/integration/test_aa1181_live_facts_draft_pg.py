"""AA-1181 slice (d) (S299) — the facts draft of a published hand-made tour on real Postgres.

A content workspace save of a published hand-made tour becomes the tour's open draft in
silver_aa_internal.raw_tour_fact_draft (CIS 457) and the served columns keep the published facts until a person
publishes it through POST /admin/tours/{id}/fact-draft/publish (the route the Excel sheet drafts use):

- the draft holds the whole change (text, places, the image picks of slice f); the editor reads the draft's form and
  its diff against the live tour; the list says "changes waiting"; GET /fact-draft answers kind ``workspace``;
- with cis.content.publish_two_person on, nobody who saved the draft publishes it (author and co-editor: 403
  same_person), a content user cannot (403 two_person_required), another content lead can; the publish writes the
  served columns once, one history row (staff_edit, the author, the reason), the draft's status and the audit rows,
  then the source fan-out; the reviewed history row no longer counts as an unreviewed facts writer;
- discard (DELETE /fact-draft) drops it with an audit row and the served facts never moved; a save back to the live
  values closes the draft by itself;
- a draft whose base changed under it (another writer) is refused at publish (409 fact_draft_stale), a save from an
  older load of the draft is 409 facts_changed;
- with the switch off the author may publish the own draft and still counts as a facts writer afterwards.

Each test runs in one transaction that is rolled back; process_export and the lifecycle side effects are stand-ins, a
stand-in booking.v_supply_suppliers lists invented suppliers (the AA-1148 module's fixture). Invented names only."""
import json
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
from services.content_workspace import facts_draft as FD  # noqa: E402
from services.content_workspace import policy  # noqa: E402
from services.content_workspace import store  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
EDITOR = "00000000-0000-4000-8000-0000000d11e1"
LEAD_B = "00000000-0000-4000-8000-0000000d11e2"
LEAD_C = "00000000-0000-4000-8000-0000000d11e3"
LEAD_D = "00000000-0000-4000-8000-0000000d11e4"
DMC = "aa118100-0000-4000-8000-00000000d001"
COVER = "aa118100-0000-4000-8000-00000000d0c1"
LIMITS = policy.Limits(max_days=21, min_inclusions=3, min_exclusions=1, bulk_max=2)
OPTIONS = policy.FormOptions(tour_types=(), quick_inclusions=(), quick_exclusions=())
ACTOR = f"admin:{EDITOR}"
SWITCH = "api.services.content_publish_gate.switch_on"


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


def _request(conn, *, role="content_lead", user=LEAD_D):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))), scope={},
                           headers={"x-admin-role": role, "x-admin-user-id": user}, json=AsyncMock(return_value={}))


@pytest_asyncio.fixture
async def conn():
    c = await asyncpg.connect(DSN)
    ready = await c.fetchval("SELECT count(*) AS n FROM information_schema.columns WHERE table_schema = "
                             "'silver_aa_internal' AND table_name = 'raw_tours' AND column_name = 'entry_origin'")
    if not ready:
        await c.close()
        pytest.skip("CIS 478 is not applied on this database")
    tr = c.transaction()
    await tr.start()
    try:
        await c.execute("ALTER TABLE shared.pipeline_runs ADD COLUMN IF NOT EXISTS step_name text")
        await c.execute("CREATE SCHEMA IF NOT EXISTS booking")
        await c.execute("DROP VIEW IF EXISTS booking.v_supply_suppliers")
        await c.execute(f"""
            CREATE VIEW booking.v_supply_suppliers AS
            SELECT v.id::uuid AS id, v.code, v.company_name, v.categories::text[] AS categories,
                   v.country_code, v.status, now() AS updated_at
              FROM (VALUES ('{DMC}', 'SUP-ZD1', 'Zephyr Delta Journeys', '{{dmc}}', 'VN', 'active'))
                   AS v (id, code, company_name, categories, country_code, status)""")
        with patch.object(ap, "verify_admin_secret", MagicMock()), \
                patch.object(policy, "limits", AsyncMock(return_value=LIMITS)), \
                patch.object(policy, "form_options", AsyncMock(return_value=OPTIONS)), \
                patch("services.content_workspace.images.check_picks", AsyncMock()), \
                patch("services.tour_lifecycle.run_after_commit", AsyncMock()), \
                patch.object(ap.tour_detail, "_source_fanout_raw", AsyncMock()):
            yield c
    finally:
        await tr.rollback()
        await c.close()


def _days(first_places=("Quillmoor",)):
    return [{"title": "Arrive in Quillmoor", "places": list(first_places), "meals": ["dinner"], "overnight": "Lodge",
             "description": "Boat to the old mill."},
            {"title": "Ombre market", "places": ["Ombre Market"], "meals": ["breakfast"], "overnight": "Homestay",
             "description": "Early market."},
            {"title": "Home", "places": ["Fennel City"], "meals": [], "description": "Transfer back."}]


def _form(**over):
    base = dict(name="Zephyr Delta Three Days", country="VN", supplier_id=DMC, summary="Three slow days on the delta.",
                nights=2, days=_days(), inclusions=["Transport", "Guide", "Entrance fees"], exclusions=["Drinks"])
    base.update(over)
    return F.FactsIn(**base)


def _change():
    """A change of a live tour: one more exclusion, a second place on day 1 (a catalog pick, slice c) and a cover photo
    (slice f) — all in one draft."""
    return _form(exclusions=["Drinks", "Tips"], days=_days(("Quillmoor", "Ombre Bridge")), cover_photo=COVER)


async def _live_tour(conn) -> str:
    """A complete hand-made tour, published (its first wording version goes live through a stand-in export). The
    publish time is an hour back: every now() of the test transaction is the same instant, and "since the last
    publish" (facts_editors) compares the history rows with it."""
    pool = _OneConnPool(conn)
    created = await store.create_tour(pool, _form(), actor=ACTOR)
    await conn.execute(
        "INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, "
        "master_status, updated_at) SELECT tour_id, id, tenant_id, aa_name, 'active', now() - interval '1 hour' "
        "FROM silver_aa_internal.generated_content WHERE id = $1::uuid", created["wording_version_id"])
    await conn.execute("UPDATE silver_aa_internal.generated_content SET status = 'approved' WHERE id = $1::uuid",
                       created["wording_version_id"])          # the wording went live: no wording draft is open
    return created["tour_id"]


async def _served(conn, tour_id):
    return await conn.fetchrow(
        "SELECT exclusions, src_itineraries, manual_facts::text AS manual_facts FROM silver_aa_internal.raw_tours "
        "WHERE tour_id = $1::uuid", tour_id)


async def _draft_row(conn, tour_id):
    return await conn.fetchrow("SELECT id, status, author, decided_by, revision_num, fields, staging_id "
                               "FROM silver_aa_internal.raw_tour_fact_draft WHERE tour_id = $1::uuid "
                               "ORDER BY id DESC LIMIT 1", tour_id)


async def _audit(conn, tour_id, action):
    return await conn.fetch("SELECT actor, details::text AS details FROM acp_shared.audit_log WHERE action = $1 "
                            "AND resource_id = $2 ORDER BY created_at", action, tour_id)


async def _save(conn, tour_id, form, *, actor, reason="zz the supplier changed its offer"):
    pool = _OneConnPool(conn)
    at = (await store.read_tour(pool, tour_id))["facts"]["saved_at"]
    return await store.save_facts(pool, tour_id, form, expected_saved_at=at, reason=reason, actor=actor)


async def _revisions(conn, tour_id) -> int:
    return await conn.fetchval("SELECT count(*) AS n FROM silver_aa_internal.raw_tour_revision WHERE tour_id = "
                               "$1::uuid", tour_id)


@pytest.mark.asyncio
async def test_a_live_edit_waits_as_a_draft_until_a_second_person_publishes_it(conn):
    pool = _OneConnPool(conn)
    tour_id = await _live_tour(conn)
    served = await _served(conn, tour_id)
    revisions = await _revisions(conn, tour_id)
    with patch(SWITCH, AsyncMock(return_value=True)):
        out = await _save(conn, tour_id, _change(), actor=f"admin:{LEAD_B}")
        assert out["saved"] and out["draft"] and {"exclusions", "src_itineraries", "manual_facts"} <= set(out["fields"])
        # nothing served moved: same columns, no history row, no fan-out
        assert await _served(conn, tour_id) == served
        assert await _revisions(conn, tour_id) == revisions
        ap.tour_detail._source_fanout_raw.assert_not_awaited()
        d = await _draft_row(conn, tour_id)
        assert (d["status"], d["author"], d["staging_id"]) == ("draft", f"admin:{LEAD_B}", None)

        view = await store.read_tour(pool, tour_id)
        assert view["state"] == "live_changes" and view["editable"] and view["facts_two_person"]
        assert view["facts"]["exclusions"] == ["Drinks", "Tips"] and view["facts"]["cover_photo"] == COVER
        assert view["facts"]["days"][0]["places"] == ["Quillmoor", "Ombre Bridge"]
        diff = {f["field"]: f for f in view["facts_draft"]["fields"]}
        assert diff["exclusions"]["before"] == "Drinks" and diff["exclusions"]["after"] == "Drinks\nTips"
        assert "Ombre Bridge" in diff["src_itineraries"]["after"] and diff["cover_photo"]["after"] == COVER
        assert view["facts_draft"]["kind"] == "workspace" and view["facts_draft"]["stale"] == []
        assert (await store.list_manual(pool))["items"][0]["state"] == "live_changes"
        got = await ap.get_fact_draft(tour_id, _request(conn), x_admin_secret="s")
        assert got["draft"]["kind"] == "workspace" and got["draft"]["id"] == d["id"] and got["hand_made"]

        # a co-editor changes the draft (the save carries the draft's saved_at): one draft, two writers
        out2 = await _save(conn, tour_id, _form(exclusions=["Drinks", "Tips", "Visa"],
                                                days=_days(("Quillmoor", "Ombre Bridge")), cover_photo=COVER),
                           actor=f"admin:{LEAD_C}", reason="zz the visa is not included either")
        assert out2["fact_draft_id"] == d["id"]
        assert await conn.fetchval("SELECT count(*) AS n FROM silver_aa_internal.raw_tour_fact_draft "
                                   "WHERE tour_id = $1::uuid", tour_id) == 1
        assert (await store.read_tour(pool, tour_id))["facts_draft"]["editors"] == sorted(
            [f"admin:{LEAD_B}", f"admin:{LEAD_C}"])

        # nobody who wrote it publishes it; a content user cannot publish; another lead can
        for who in (LEAD_B, LEAD_C):
            with pytest.raises(HTTPException) as e:
                await ap.publish_fact_draft(tour_id, _request(conn, user=who), x_admin_secret="s")
            assert (e.value.status_code, e.value.detail["code"]) == (403, "same_person")
        with pytest.raises(HTTPException) as e:
            await ap.publish_fact_draft(tour_id, _request(conn, role="content", user=EDITOR), x_admin_secret="s")
        assert (e.value.status_code, e.value.detail["code"]) == (403, "two_person_required")
        assert await _served(conn, tour_id) == served
        res = await ap.publish_fact_draft(tour_id, _request(conn, user=LEAD_D), x_admin_secret="s")

    assert res["published"] and res["fact_draft_id"] == d["id"] and "changed_at" not in res
    now = await _served(conn, tour_id)
    assert now["exclusions"] == "Drinks\nTips\nVisa" and "Places: Quillmoor, Ombre Bridge" in now["src_itineraries"]
    assert json.loads(now["manual_facts"])["cover_photo"] == COVER
    rev = await conn.fetchrow("SELECT source, actor, reason, fields FROM silver_aa_internal.raw_tour_revision "
                              "WHERE tour_id = $1::uuid AND revision_num = $2", tour_id, res["revision_num"])
    assert (rev["source"], rev["actor"], rev["reason"]) == ("staff_edit", f"admin:{LEAD_B}",
                                                            "zz the visa is not included either")
    d = await _draft_row(conn, tour_id)
    assert (d["status"], d["decided_by"], d["revision_num"]) == ("published", f"admin:{LEAD_D}", res["revision_num"])
    assert sorted(r["actor"] for r in await _audit(conn, tour_id, FD.SAVED)) == [f"admin:{LEAD_B}", f"admin:{LEAD_C}"]
    pub = await _audit(conn, tour_id, FD.PUBLISHED)
    assert len(pub) == 1 and pub[0]["actor"] == f"admin:{LEAD_D}"
    assert json.loads(pub[0]["details"])["editors"] == sorted([f"admin:{LEAD_B}", f"admin:{LEAD_C}"])
    ap.tour_detail._source_fanout_raw.assert_awaited_once()
    assert "manual_facts" not in ap.tour_detail._source_fanout_raw.await_args.args[3]
    view = await store.read_tour(pool, tour_id)
    assert view["facts_draft"] is None and view["state"] == "live"
    # the reviewed facts no longer hold the two-person rule of the wording or the automatic exits
    assert await store.facts_editors(conn, tour_id) == []


@pytest.mark.asyncio
async def test_discard_drops_the_draft_and_a_save_back_to_live_closes_it(conn):
    pool = _OneConnPool(conn)
    tour_id = await _live_tour(conn)
    served = await _served(conn, tour_id)
    await _save(conn, tour_id, _change(), actor=ACTOR)
    out = await ap.discard_fact_draft(tour_id, _request(conn, role="content", user=EDITOR), x_admin_secret="s")
    d = await _draft_row(conn, tour_id)
    assert out["discarded"] == d["id"] and (d["status"], d["decided_by"]) == ("discarded", ACTOR)
    assert len(await _audit(conn, tour_id, FD.DISCARDED)) == 1
    assert await _served(conn, tour_id) == served
    view = await store.read_tour(pool, tour_id)
    assert view["facts_draft"] is None and view["facts"]["exclusions"] == ["Drinks"] and view["state"] == "live"
    with pytest.raises(HTTPException) as e:
        await ap.publish_fact_draft(tour_id, _request(conn), x_admin_secret="s")
    assert e.value.status_code == 404

    # a new draft, then the person puts every field back: the draft closes by itself
    await _save(conn, tour_id, _change(), actor=ACTOR)
    back = await _save(conn, tour_id, _form(), actor=ACTOR)
    assert back["saved"] and back["draft"] is False
    assert (await _draft_row(conn, tour_id))["status"] == "discarded"
    assert await _served(conn, tour_id) == served


@pytest.mark.asyncio
async def test_a_stale_draft_and_a_save_from_an_older_load_are_refused(conn):
    pool = _OneConnPool(conn)
    tour_id = await _live_tour(conn)
    live_at = (await store.read_tour(pool, tour_id))["facts"]["saved_at"]
    await _save(conn, tour_id, _change(), actor=ACTOR)
    with pytest.raises(store.WorkspaceError) as e:     # the page still holds the live form's stamp
        await store.save_facts(pool, tour_id, _form(), expected_saved_at=live_at, reason="zz an older tab",
                               actor=f"admin:{LEAD_B}")
    assert e.value.code == "facts_changed"
    # another writer changed a served field the draft changes since it was saved
    await conn.execute("UPDATE silver_aa_internal.raw_tours SET exclusions = 'Drinks\nZz porter' "
                       "WHERE tour_id = $1::uuid", tour_id)
    assert (await store.read_tour(pool, tour_id))["facts_draft"]["stale"] == ["exclusions"]
    with patch(SWITCH, AsyncMock(return_value=False)):
        with pytest.raises(HTTPException) as e:
            await ap.publish_fact_draft(tour_id, _request(conn), x_admin_secret="s")
    assert (e.value.status_code, e.value.detail["code"]) == (409, "fact_draft_stale")
    assert e.value.detail["fields"] == ["exclusions"]
    assert (await _draft_row(conn, tour_id))["status"] == "draft"


@pytest.mark.asyncio
async def test_with_the_switch_off_the_author_publishes_and_still_counts_as_a_facts_writer(conn):
    tour_id = await _live_tour(conn)
    with patch(SWITCH, AsyncMock(return_value=False)):
        await _save(conn, tour_id, _change(), actor=f"admin:{LEAD_B}")
        # another writer sets a column the draft leaves alone: the publish keeps it (only the changed columns move)
        await conn.execute("UPDATE silver_aa_internal.raw_tours SET best_time_to_go = 'Zz dry season' "
                           "WHERE tour_id = $1::uuid", tour_id)
        res = await ap.publish_fact_draft(tour_id, _request(conn, user=LEAD_B), x_admin_secret="s")
    assert res["published"]
    assert (await _served(conn, tour_id))["exclusions"] == "Drinks\nTips"
    assert await conn.fetchval("SELECT best_time_to_go AS b FROM silver_aa_internal.raw_tours WHERE tour_id = "
                               "$1::uuid", tour_id) == "Zz dry season"
    # nobody else saw these facts: if the switch is turned on, the next publish still needs a second person
    assert await store.facts_editors(conn, tour_id) == [f"admin:{LEAD_B}"]


@pytest.mark.asyncio
async def test_a_sheet_draft_still_answers_as_a_sheet_draft(conn):
    """The Excel path is unchanged: a sheet tour's open draft is kind sheet and the workspace module ignores it."""
    sheet = uuid.uuid4()
    await conn.execute("INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, exclusions) "
                       "VALUES ($1, '00000000-0000-0000-0000-000000000001', $2, 'Ombre Lake Walk', 'Drinks')", sheet,
                       uuid.uuid4())
    await conn.execute(
        "INSERT INTO silver_aa_internal.raw_tour_fact_draft (tour_id, staging_id, fields, before, after, author, "
        "reason) VALUES ($1, $2, '{exclusions}', '{\"exclusions\": \"Drinks\"}', '{\"exclusions\": \"Drinks, tips\"}',"
        " $3, 'zz the sheet changed')", sheet, uuid.uuid4(), ACTOR)
    got = await ap.get_fact_draft(str(sheet), _request(conn), x_admin_secret="s")
    assert got["draft"]["kind"] == "sheet" and not got["hand_made"]
    assert await FD.open_draft(conn, str(sheet)) is None
