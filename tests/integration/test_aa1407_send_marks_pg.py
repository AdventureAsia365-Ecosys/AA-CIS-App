"""AA-1407 PR 3 (S313) — Send for approval on a hotel or service's supply copy draft and on an AA content draft, on
real Postgres (the mark is the audit trail, services/content_generation/send_marks.py).

Supply copy: a draft written against older facts is not sent (409 checks_not_passed); a current draft is sent once
(one audit row), counts for the approver and not for the sender, a newer draft takes it back, Withdraw writes one row
and the count drops; the publish of a sent draft writes ``supply_content.sent_draft_published`` with ``matches_sent``.
AA content: an empty body is not sent; a sent draft counts, a save after it takes it back ("changed since sent"), a
publish of the changed text records ``matches_sent`` false. S313 live fix: the list route GET
/admin/my-work/content-to-publish answers both kinds (no tour: ``tour_id`` null, each row links its own page) for the
approver and for the writer's own list; before, ToPublishItem required a tour_id and the route answered 500. Each test
runs in one transaction that is rolled back.
Invented names and places only.
"""
import json
import os
import sys
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import asyncpg
import pytest
import pytest_asyncio
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from api.routers import admin_supply_content as supply_routes  # noqa: E402
from services.aa_content import store  # noqa: E402
from services.content_generation import send_marks, to_publish  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
WRITER = "00000000-0000-4000-8000-0000000014b1"
APPROVER = "00000000-0000-4000-8000-0000000014b2"
W_ACTOR, A_ACTOR = f"admin:{WRITER}", f"admin:{APPROVER}"


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn

    async def fetchrow(self, *a):
        return await self.conn.fetchrow(*a)

    async def fetch(self, *a):
        return await self.conn.fetch(*a)


def _request(conn, *, user=WRITER, role="custom_content_writer"):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))), scope={},
                           state=SimpleNamespace(), headers={"x-admin-role": role, "x-admin-user-id": user},
                           json=AsyncMock(return_value={}))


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


async def _ids(conn, actor=A_ACTOR, mine=False) -> set:
    return {r["id"] for r in await to_publish.list_items(conn, actor=actor, mine=mine, limit=500)}


_VERSION_SQL = (
    "INSERT INTO shared.supply_content_version (entity_id, content_version, supply_version, origin, description, "
    "highlights, good_to_know, photos, status, created_by) VALUES ($1, $2, $3, 'human', $4, ARRAY[]::text[], "
    "ARRAY[]::text[], '[]'::jsonb, 'draft', 'staff:zz-writer') RETURNING id::text")


async def _entity(conn, applied: int = 2) -> str:
    return str(await conn.fetchval(
        "INSERT INTO shared.supply_entity (source_system, source_id, entity_type, title, facts, "
        "applied_supply_version, active, content_status) VALUES ('booking', $1, 'hotel', 'Lantern River Lodge', "
        "'{}'::jsonb, $2, true, 'in_review') RETURNING id", str(uuid.uuid4()), applied))


@pytest.mark.asyncio
async def test_a_supply_copy_draft_is_sent_counted_superseded_and_withdrawn(conn):
    entity = await _entity(conn)
    old = await conn.fetchval(_VERSION_SQL, uuid.UUID(entity), 1, 1, "A quiet lodge on an invented river.")
    with pytest.raises(HTTPException) as e:   # written against older facts (supply version 1, applied 2)
        await supply_routes.send_supply_content(uuid.UUID(entity), uuid.UUID(old), _request(conn))
    assert e.value.status_code == 409 and e.value.detail["code"] == "checks_not_passed"

    v2 = await conn.fetchval(_VERSION_SQL, uuid.UUID(entity), 2, 2, "A quiet lodge by the Lantern river.")
    out = await supply_routes.send_supply_content(uuid.UUID(entity), uuid.UUID(v2), _request(conn))
    assert out["already_sent"] is False and out["sent_for_approval"]["current"] is True
    key = f"supply:{v2}"
    assert key in await _ids(conn) and key not in await _ids(conn, actor=W_ACTOR)
    assert key in await _ids(conn, actor=W_ACTOR, mine=True)
    item = next(r for r in await to_publish.list_items(conn, actor=A_ACTOR, mine=False, limit=500) if r["id"] == key)
    assert item["href"] == f"/admin/supply-content/{entity}" and item["label"] == "Lantern River Lodge"
    assert item["type"] == "Hotel or service copy" and item["tour_id"] is None
    again = await supply_routes.send_supply_content(uuid.UUID(entity), uuid.UUID(v2), _request(conn))
    assert again["already_sent"] is True

    detail = await supply_routes.get_supply_content(uuid.UUID(entity), _request(conn, user=APPROVER, role="admin"))
    assert detail["current_draft"]["sent_for_approval"]["current"] is True
    assert detail["current_draft"]["send_problem"] is None

    v3 = await conn.fetchval(_VERSION_SQL, uuid.UUID(entity), 3, 2, "A quiet lodge by the Lantern river, revised.")
    assert key not in await _ids(conn), "a newer draft takes the send back"
    out = await supply_routes.send_supply_content(uuid.UUID(entity), uuid.UUID(v3), _request(conn))
    assert f"supply:{v3}" in await _ids(conn)
    await supply_routes.withdraw_supply_content(uuid.UUID(entity), uuid.UUID(v3), _request(conn))
    assert f"supply:{v3}" not in await _ids(conn)
    with pytest.raises(HTTPException) as e:
        await supply_routes.withdraw_supply_content(uuid.UUID(entity), uuid.UUID(v3), _request(conn))
    assert e.value.status_code == 409 and e.value.detail["code"] == "not_sent"


@pytest.mark.asyncio
async def test_the_publish_of_a_sent_supply_draft_says_whether_it_is_the_sent_text(conn):
    entity = await _entity(conn)
    v2 = await conn.fetchval(_VERSION_SQL, uuid.UUID(entity), 1, 2, "A quiet lodge by the Lantern river.")
    await supply_routes.send_supply_content(uuid.UUID(entity), uuid.UUID(v2), _request(conn))
    await supply_routes.publish_supply_content(uuid.UUID(entity), uuid.UUID(v2), _request(conn, user=APPROVER,
                                                                                         role="admin"),
                                               body=None, x_admin_user_id=APPROVER, x_admin_role="admin")
    row = await conn.fetchrow("SELECT actor, details FROM acp_shared.audit_log WHERE action = "
                              "'supply_content.sent_draft_published' AND resource_id = $1", f"supply:{v2}")
    details = row["details"] if isinstance(row["details"], dict) else json.loads(row["details"])
    assert details["matches_sent"] is True and details["sent_by"] == W_ACTOR
    assert f"supply:{v2}" not in await _ids(conn), "a published draft leaves the count"


async def _aa_item(conn) -> uuid.UUID:
    item = await store.create_item(conn, kind="starter_template", locale="en",
                                   group_key=f"aa1407-{uuid.uuid4().hex[:10]}", title="Walk the Brannoch trail",
                                   body_markdown="", applies_to={}, actor="test:AA-1407")
    return uuid.UUID(str(item["content_id"]))


async def _aa_save(conn, cid: uuid.UUID, body: str) -> dict:
    row = await conn.fetchrow(store.ITEM_SQL, cid)
    return await store.save_draft(conn, cid, title="Walk the Brannoch trail", body_markdown=body, applies_to={},
                                  expected_updated_at=row["updated_at"], actor=W_ACTOR)


@pytest.mark.asyncio
async def test_an_aa_content_draft_is_sent_changed_and_published(conn):
    cid = await _aa_item(conn)
    with pytest.raises(store.SendRefused) as e:   # an empty body is not publishable
        await store.send(conn, cid, actor=W_ACTOR)
    assert e.value.body["code"] == "checks_not_passed"
    await _aa_save(conn, cid, "A short walk along an invented river.")
    out = await store.send(conn, cid, actor=W_ACTOR)
    assert out["already_sent"] is False and out["item"]["sent_for_approval"]["current"] is True
    key = f"aa_content:{cid}"
    assert key in await _ids(conn) and key not in await _ids(conn, actor=W_ACTOR)
    saved = await _aa_save(conn, cid, "A short walk along an invented river, with tea.")
    assert saved["sent_for_approval"]["current"] is False and key not in await _ids(conn)
    row = await conn.fetchrow(store.ITEM_SQL, cid)
    await store.publish(conn, cid, expected_updated_at=row["updated_at"], actor=A_ACTOR)
    note = await conn.fetchrow("SELECT details FROM acp_shared.audit_log WHERE action = "
                               "'aa_content.sent_draft_published' AND resource_id = $1", key)
    details = note["details"] if isinstance(note["details"], dict) else json.loads(note["details"])
    assert details["matches_sent"] is False, "the approver published another text than the sent one"


@pytest.mark.asyncio
async def test_a_withdrawn_aa_content_draft_leaves_the_count(conn):
    cid = await _aa_item(conn)
    await _aa_save(conn, cid, "A short walk along an invented river.")
    await store.send(conn, cid, actor=W_ACTOR)
    out = await store.withdraw(conn, cid, actor=W_ACTOR)
    assert out["withdrawn"] is True and out["item"]["sent_for_approval"] is None
    assert f"aa_content:{cid}" not in await _ids(conn)
    with pytest.raises(store.ContentConflict):
        await store.withdraw(conn, cid, actor=W_ACTOR)
    assert send_marks.NOT_SENT == "not_sent"


def _staff_request(conn, user: str):
    """A request of the Today list route with a verified company sign-in of ``user`` (admin_my_work._actor)."""
    identity = SimpleNamespace(auth="cognito", admin_id=user)
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))),
                           scope={"state": {"staff_identity": identity}}, state=SimpleNamespace(), headers={})


@pytest.mark.asyncio
async def test_the_list_route_answers_a_sent_aa_content_and_supply_copy_draft(conn):
    """S313 live 500 (Sentry AA-CIS-API-1X): ToPublishItem(tour_id=None) failed validation for every non-tour row."""
    from api.routers import admin_my_work

    entity = await _entity(conn)
    v2 = await conn.fetchval(_VERSION_SQL, uuid.UUID(entity), 1, 2, "A quiet lodge by the Lantern river.")
    await supply_routes.send_supply_content(uuid.UUID(entity), uuid.UUID(v2), _request(conn))
    cid = await _aa_item(conn)
    await _aa_save(conn, cid, "A short walk along an invented river.")
    await store.send(conn, cid, actor=W_ACTOR)
    group = await conn.fetchval("SELECT group_key FROM gold_aa_internal.aa_content_item WHERE content_id = $1", cid)

    out = await admin_my_work.content_to_publish(_staff_request(conn, APPROVER), principal=None, mine=False, limit=200)
    assert out.count == len(out.items)
    rows = {i.id: i for i in out.items}
    supply, aa = rows[f"supply:{v2}"], rows[f"aa_content:{cid}"]
    assert supply.tour_id is None and supply.kind == "supply" and supply.mine is False
    assert supply.href == f"/admin/supply-content/{entity}" and supply.label == "Lantern River Lodge"
    assert aa.tour_id is None and aa.kind == "aa_content" and aa.type == "AA content" and aa.mine is False
    assert aa.href == f"/admin/aa-content?status=draft&group={group}" and aa.label == "Walk the Brannoch trail"
    assert aa.entered_at is not None and supply.entered_at is not None
    # the JSON the page reads: tour_id null, never left out
    assert out.model_dump(mode="json")["items"][0].keys() >= {"tour_id", "href", "kind"}

    mine = await admin_my_work.content_to_publish(_staff_request(conn, WRITER), principal=None, mine=True, limit=200)
    own = {i.id: i for i in mine.items}
    assert own[f"supply:{v2}"].mine is True and own[f"aa_content:{cid}"].mine is True
    assert mine.count == len(mine.items)
    theirs = await admin_my_work.content_to_publish(_staff_request(conn, WRITER), principal=None, mine=False,
                                                    limit=200)
    assert not {f"supply:{v2}", f"aa_content:{cid}"} & {i.id for i in theirs.items}, "never the sender's own"
