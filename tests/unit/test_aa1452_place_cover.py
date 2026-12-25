"""AA-1452 — choosing a place's cover photo and its undo (services/photos/place_cover.py), the refill rule for one
place (services/photos/sync.py), and the routes' wiring (api/routers/admin_place_cover.py).

A fake connection answers the module's statements; the real SQL runs in
tests/integration/test_aa1452_place_cover_choice_pg.py. Invented ids only."""
import asyncio
import datetime as dt

import pytest

from services.photos import place_cover as PC

PLACE = "11111111-1111-1111-1111-111111111111"
OLD = "22222222-2222-2222-2222-222222222222"
NEW = "33333333-3333-3333-3333-333333333333"
BASE = "https://api.example.invalid"
FOREIGN = "https://images.example.invalid/cove.jpg"


def _run(coro):
    return asyncio.run(coro)


class FakeConn:
    def __init__(self, *, current=None, stored=None, candidate="auto", place=True, merged=False, prior=None):
        self.current, self.stored, self.candidate, self.place = current, stored, candidate, place
        self.merged, self.prior = merged, prior
        self.calls: list[tuple[str, tuple]] = []

    async def execute(self, sql, *args):
        self.calls.append((sql, args))
        if sql == PC.CLEAR_SQL:
            self.stored = args[1]
        if sql == PC.STORE_SQL:
            self.stored = f"{BASE}/content/photos/{NEW}?size=large"
        return "UPDATE 1"

    async def fetchrow(self, sql, *args):
        if sql == PC.LOCK_SQL:
            return {"chosen": self.current, "cover_image_url": self.stored,
                    "duplicate_of": OLD if self.merged else None} if self.place else None
        if sql == PC.PRIOR_SQL:
            assert args == ("photo_place_cover.chosen", PLACE)
            return self.prior
        if sql == PC.PLACE_SQL:
            return {"destination_id": PLACE, "name": "Torvane Cove", "country": "Vietnam", "duplicate_of": None,
                    "cover_image_url": self.stored, "chosen_photo_id": NEW, "chosen_by": "admin:zz",
                    "chosen_at": dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)}
        if sql == PC.COVER_SQL:
            return {"photo_id": NEW, "path": f"/content/photos/{NEW}"}
        if sql == PC.CANDIDATE_SQL:
            return {"source": self.candidate} if self.candidate else None
        raise AssertionError(sql)

    async def fetchval(self, sql, *args):
        if "SELECT cover_image_url" in sql:
            return self.stored
        raise AssertionError(sql)

    async def fetch(self, sql, *args):
        assert sql == PC.PHOTOS_SQL
        return [{"photo_id": NEW, "file_name": "b.jpg", "place_label": "Torvane Cove", "chosen": True, "served": True,
                 "has_small": True},
                {"photo_id": OLD, "file_name": "a.jpg", "place_label": None, "chosen": False, "served": False,
                 "has_small": False}]


@pytest.fixture
def audit(monkeypatch):
    rows = []

    async def write(conn, **kw):
        rows.append(kw)

    import services.acp_shared.audit_log as A
    monkeypatch.setattr(A, "write_audit_log", write)
    return rows


@pytest.fixture
def fills(monkeypatch):
    calls = []

    async def fill(conn, destination_id=None):
        calls.append(destination_id)
        return 0

    import services.photos.sync as S
    monkeypatch.setattr(S, "fill_destination_covers", fill)
    return calls


def _sqls(conn):
    return [sql for sql, _ in conn.calls]


def test_a_choice_stores_the_photo_who_and_the_cover_and_audits_last(audit, fills):
    conn = FakeConn(stored=FOREIGN)
    done = _run(PC.choose(conn, PLACE, NEW, actor="admin:zz", base=BASE))
    assert done == {"destination_id": PLACE, "chosen_photo_id": NEW, "previous_photo_id": None, "changed": True}
    assert _sqls(conn) == [PC.SET_SQL, PC.PIN_SQL, PC.STORE_SQL]
    assert conn.calls[0][1] == (PLACE, NEW, "admin:zz")
    assert conn.calls[1][1] == (NEW, PLACE)
    assert conn.calls[2][1] == (PLACE, BASE)
    assert fills == []
    assert audit == [{"tenant_id": None, "actor": "admin:zz", "action": "photo_place_cover.chosen",
                      "resource_type": "destination", "resource_id": PLACE,
                      "details": {"before": None, "after": NEW, "undo": False, "auto_url": FOREIGN,
                                  "url_before": FOREIGN, "url_after": f"{BASE}/content/photos/{NEW}?size=large",
                                  "pinned_from": "auto"}}]


def test_back_to_automatic_restores_the_cover_from_before_the_choices_then_refills(audit, fills):
    conn = FakeConn(current=NEW, stored=f"{BASE}/content/photos/{NEW}?size=large",
                    prior={"photo_id": NEW, "auto_url": FOREIGN, "pinned_from": "auto"})
    done = _run(PC.choose(conn, PLACE, None, actor="admin:zz", base=BASE, expect=True, expected_photo_id=NEW))
    assert done["chosen_photo_id"] is None and done["previous_photo_id"] == NEW
    assert conn.calls == [(PC.UNPIN_SQL, (NEW, PLACE)), (PC.CLEAR_SQL, (PLACE, FOREIGN))]
    assert fills == [PLACE]
    assert audit[0]["details"]["undo"] is True and audit[0]["details"]["url_after"] == FOREIGN


def test_a_chain_of_choices_carries_the_first_cover(audit, fills):
    conn = FakeConn(current=OLD, stored=f"{BASE}/content/photos/{OLD}?size=large",
                    prior={"photo_id": OLD, "auto_url": None, "pinned_from": "auto"})
    _run(PC.choose(conn, PLACE, NEW, actor="admin:zz", base=BASE))
    assert audit[0]["details"]["auto_url"] is None
    assert _sqls(conn) == [PC.UNPIN_SQL, PC.SET_SQL, PC.PIN_SQL, PC.STORE_SQL]
    assert conn.calls[0][1] == (OLD, PLACE)


@pytest.mark.parametrize("pinned_from", ["manual", None])
def test_a_photo_that_was_set_by_hand_keeps_its_mark_when_the_choice_leaves(pinned_from, audit, fills):
    conn = FakeConn(current=OLD, stored=f"{BASE}/content/photos/{OLD}?size=large",
                    prior={"photo_id": OLD, "auto_url": None, "pinned_from": pinned_from}, candidate="manual")
    _run(PC.choose(conn, PLACE, NEW, actor="admin:zz", base=BASE))
    assert PC.UNPIN_SQL not in _sqls(conn)
    assert audit[0]["details"]["pinned_from"] == "manual"


def test_a_prior_row_of_another_choice_is_not_trusted(audit, fills):
    stored = f"{BASE}/content/photos/{OLD}?size=large"
    conn = FakeConn(current=OLD, stored=stored, prior={"photo_id": NEW, "auto_url": FOREIGN, "pinned_from": "auto"})
    _run(PC.choose(conn, PLACE, None, actor="admin:zz", base=BASE))
    assert conn.calls == [(PC.CLEAR_SQL, (PLACE, stored))]


def test_an_undo_over_a_newer_choice_is_refused(audit, fills):
    conn = FakeConn(current=NEW)
    with pytest.raises(PC.CoverError) as exc:
        _run(PC.choose(conn, PLACE, OLD, actor="admin:zz", base=BASE, expect=True, expected_photo_id=OLD))
    assert (exc.value.status, exc.value.code) == (409, "cover_changed")
    assert conn.calls == [] and audit == []


def test_the_same_choice_writes_nothing(audit, fills):
    conn = FakeConn(current=NEW)
    assert _run(PC.choose(conn, PLACE, NEW, actor="admin:zz", base=BASE))["changed"] is False
    assert conn.calls == [] and audit == []


@pytest.mark.parametrize("kw, code, status", [
    ({"place": False}, "not_found", 404), ({"merged": True}, "merged", 409),
    ({"candidate": None}, "not_a_place_photo", 422)])
def test_refusals(kw, code, status, audit, fills):
    conn = FakeConn(**kw)
    with pytest.raises(PC.CoverError) as exc:
        _run(PC.choose(conn, PLACE, NEW, actor="admin:zz", base=BASE))
    assert (exc.value.code, exc.value.status) == (code, status)
    assert conn.calls == [] and audit == []


def test_a_long_actor_is_cut_to_the_column_check(audit, fills):
    conn = FakeConn()
    _run(PC.choose(conn, PLACE, NEW, actor="admin:" + "z" * 100, base=BASE))
    assert len(conn.calls[0][1][2]) == PC.ACTOR_MAX


def test_describe_lists_the_chosen_photo_who_and_the_cover_shown():
    view = _run(PC.describe(FakeConn(stored=FOREIGN), PLACE, base=BASE))
    assert view["chosen_photo_id"] == NEW and view["chosen_by"] == "admin:zz"
    assert view["chosen_at"].startswith("2026-12-01")
    assert view["cover"] == {"photo_id": NEW, "url": f"{BASE}/content/photos/{NEW}?size=small"}
    assert [p["photo_id"] for p in view["photos"]] == [NEW, OLD]
    assert view["photos"][1]["url_small"] is None and view["stored_cover_url"] == FOREIGN


class _CoverConn:
    def __init__(self):
        self.calls = []

    async def execute(self, sql, *args):
        self.calls.append((sql, args))
        return "UPDATE 1"


def test_the_refill_of_one_place_runs_the_same_rule_for_that_place(monkeypatch):
    from services.photos import sync as S
    monkeypatch.setenv("PUBLIC_API_BASE", "https://api.example.invalid/")
    conn = _CoverConn()
    assert _run(S.fill_destination_covers(conn, PLACE)) == 2
    (fill, args), (gone, gone_args) = conn.calls
    assert fill.startswith(S.FILL_COVERS_SQL) and "AND d.id = $3::uuid" in fill
    assert args == (BASE, f"{BASE}/content/photos/", PLACE)
    assert gone.startswith(S.CLEAR_GONE_COVERS_SQL) and gone_args == (f"{BASE}/content/photos/", PLACE)


def test_the_view_order_puts_a_chosen_cover_first_for_the_refill():
    """The refill writes position 1 of shared.v_destination_photos; CIS 562 puts the chosen photo there."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2]
    sql = next((root / "api" / "migrations").glob("*_aa1452_place_cover_choice.sql"), None)
    if sql is None:
        pytest.skip("the migration ships in its own PR")
    text = " ".join(sql.read_text(encoding="utf-8").split())
    assert "ORDER BY (ch.id IS NOT NULL) DESC, (p.match_source = 'manual') DESC, p.file_name" in text


def test_small_url_only_for_library_covers():
    from services.photos.urls import PhotoUrls

    small_url = PhotoUrls().of_stored_cover
    assert small_url(f"{BASE}/content/photos/{NEW}?size=large") == f"{BASE}/content/photos/{NEW}?size=small"
    assert small_url(FOREIGN) is None and small_url(None) is None


def test_the_routes_policy():
    from api.core.staff_authz import PHOTOS_WRITE, POLICY
    assert POLICY[("POST", "/admin/photos/places/{destination_id}/cover")] == PHOTOS_WRITE
    # the reads are unlisted (content.read), like the tour cover's
    assert ("GET", "/admin/photos/places/covers") not in POLICY
    assert ("GET", "/admin/photos/places/{destination_id}/cover") not in POLICY


def test_the_module_is_checked_by_the_tour_sync_check():
    from services.tour_sync.readers import CHECKED, EXEMPT
    assert CHECKED["services/photos/place_cover.py"] == ("place_cover_of_its_photo",)
    assert "api/routers/admin_place_cover.py" in EXEMPT


def test_role_x_route_only_the_photo_writers_choose_and_every_reader_reads():
    """Role x route (S267): the write is the tour cover's photos.write roles, no new role; the reads are content.read."""
    from tests.unit.test_aa1035_role_matrix import ROLES, current_matrix
    matrix = current_matrix()
    post = "POST /admin/photos/places/{destination_id}/cover"
    assert {r for r in ROLES if post in matrix[r]} == {"admin", "content_lead", "content"}
    assert {r for r in ROLES if post in matrix[r]} == {
        r for r in ROLES if "POST /admin/photos/tours/{tour_id}/cover" in matrix[r]}
    for get in ("GET /admin/photos/places/covers", "GET /admin/photos/places/{destination_id}/cover"):
        assert {r for r in ROLES if get in matrix[r]} == {
            r for r in ROLES if "GET /admin/photos/tours/{tour_id}/cover" in matrix[r]}
