"""AA-1435 — choosing a tour's cover photo and its undo (services/photos/tour_cover.py) and the route's wiring.

A fake connection answers the module's statements; the real SQL runs in
tests/integration/test_aa1435_cover_choice_pg.py.
Invented ids only."""
import asyncio

import pytest

from services.photos import tour_cover as TC

TOUR = "11111111-1111-1111-1111-111111111111"
OLD = "22222222-2222-2222-2222-222222222222"
NEW = "33333333-3333-3333-3333-333333333333"


class FakeConn:
    def __init__(self, *, origin="sheet", current=None, candidate=True, tour=True, kind=None, order=None,
                 prior=None):
        self.origin, self.current, self.candidate, self.tour = origin, current, candidate, tour
        self.kind, self.order, self.prior = kind, order, prior
        self.calls: list[tuple[str, tuple]] = []

    async def execute(self, sql, *args):
        self.calls.append((sql, args))
        return "UPDATE 1"

    async def fetchrow(self, sql, *args):
        if sql == TC.TOUR_SQL:
            return {"tour_id": TOUR, "src_name": "Velmora loop", "country": "Vietnam",
                    "entry_origin": self.origin} if self.tour else None
        if sql == TC.COVER_SQL:
            return {"photo_id": NEW, "path": f"/content/photos/{NEW}"}
        if sql == TC.CANDIDATE_SQL:
            return {"photo_kind": self.kind, "sort_order": self.order} if self.candidate else None
        if sql == TC.PRIOR_SQL:
            assert args == ("photo_tour_cover.chosen", TOUR)
            return self.prior
        raise AssertionError(sql)

    async def fetchval(self, sql, *args):
        if sql == TC.CHOSEN_SQL:
            return self.current
        raise AssertionError(sql)

    async def fetch(self, sql, *args):
        assert sql == TC.PHOTOS_SQL
        return [{"photo_id": NEW, "file_name": "b.jpg", "place_label": "Corran Ridge", "photo_kind": "tour_cover",
                 "chosen": True, "served": True, "has_small": True},
                {"photo_id": OLD, "file_name": "a.jpg", "place_label": None, "photo_kind": "country_cover",
                 "chosen": False, "served": False, "has_small": False}]


@pytest.fixture
def audit(monkeypatch):
    rows = []

    async def write(conn, **kw):
        rows.append(kw)

    import services.acp_shared.audit_log as A
    monkeypatch.setattr(A, "write_audit_log", write)
    return rows


def _run(coro):
    return asyncio.run(coro)


def _writes(conn):
    return [(sql, args) for sql, args in conn.calls if sql in (TC.CLEAR_SQL, TC.SET_SQL)]


def test_choose_replaces_the_previous_choice_and_audits_last(audit):
    conn = FakeConn(current=OLD)
    done = _run(TC.choose(conn, TOUR, NEW, actor="admin:zz"))
    assert done == {"tour_id": TOUR, "chosen_photo_id": NEW, "previous_photo_id": OLD, "changed": True}
    # clear first: one cover per tour
    assert _writes(conn) == [(TC.CLEAR_SQL, (OLD, None, None)), (TC.SET_SQL, (NEW,))]
    assert audit == [{"tenant_id": None, "actor": "admin:zz", "action": "photo_tour_cover.chosen",
                      "resource_type": "tour", "resource_id": TOUR,
                      "details": {"before": OLD, "after": NEW, "undo": False, "replaced": None, "restored": None}}]


def test_undo_restores_the_previous_photo_or_the_automatic_cover(audit):
    conn = FakeConn(current=NEW)
    done = _run(TC.choose(conn, TOUR, OLD, actor="admin:zz", expect=True, expected_photo_id=NEW))
    assert done["chosen_photo_id"] == OLD
    assert _writes(conn) == [(TC.CLEAR_SQL, (NEW, None, None)), (TC.SET_SQL, (OLD,))]
    conn = FakeConn(current=NEW)
    done = _run(TC.choose(conn, TOUR, None, actor="admin:zz", expect=True, expected_photo_id=NEW))
    assert done["chosen_photo_id"] is None and _writes(conn) == [(TC.CLEAR_SQL, (NEW, None, None))]
    assert [a["details"]["undo"] for a in audit] == [True, True]


def test_an_undo_over_a_newer_choice_is_refused(audit):
    with pytest.raises(TC.CoverError) as err:
        _run(TC.choose(FakeConn(current=NEW), TOUR, OLD, actor="a", expect=True, expected_photo_id=OLD))
    assert (err.value.status, err.value.code) == (409, "cover_changed") and audit == []


def test_the_same_choice_writes_nothing(audit):
    conn = FakeConn(current=NEW)
    assert _run(TC.choose(conn, TOUR, NEW, actor="a"))["changed"] is False
    assert _writes(conn) == [] and audit == []


def test_choosing_an_article_photo_keeps_its_role_for_the_undo(audit):
    conn = FakeConn(current=OLD, kind="body", order=4)
    _run(TC.choose(conn, TOUR, NEW, actor="a"))
    assert audit[-1]["details"]["replaced"] == {"kind": "body", "sort_order": 4}
    # the undo clears NEW: the latest cover audit row made NEW the choice, so NEW gets 'body' 4 back
    conn = FakeConn(current=NEW, prior={"photo_id": NEW, "kind": "body", "sort_order": 4})
    _run(TC.choose(conn, TOUR, OLD, actor="a", expect=True, expected_photo_id=NEW))
    assert _writes(conn) == [(TC.CLEAR_SQL, (NEW, "body", 4)), (TC.SET_SQL, (OLD,))]
    assert audit[-1]["details"]["restored"] == {"kind": "body", "sort_order": 4}


def test_a_role_is_restored_only_from_the_row_that_made_the_photo_the_choice(audit):
    # the latest row chose another photo (the sheet set NEW since): NEW is cleared to no role
    conn = FakeConn(current=NEW, prior={"photo_id": OLD, "kind": "body", "sort_order": 4})
    _run(TC.choose(conn, TOUR, None, actor="a"))
    assert _writes(conn) == [(TC.CLEAR_SQL, (NEW, None, None))] and audit[-1]["details"]["restored"] is None


@pytest.mark.parametrize("conn,code,status", [
    (FakeConn(origin="manual"), "hand_made", 409),
    (FakeConn(tour=False), "not_found", 404),
    (FakeConn(candidate=False), "not_a_tour_photo", 422),
    (FakeConn(kind="country_cover"), "country_cover", 422),
    (FakeConn(current=OLD, kind="country_cover"), "country_cover", 422),
])
def test_refusals(conn, code, status, audit):
    with pytest.raises(TC.CoverError) as err:
        _run(TC.choose(conn, TOUR, NEW, actor="a"))
    assert (err.value.code, err.value.status) == (code, status)
    assert _writes(conn) == [] and audit == []


def test_describe_lists_the_chosen_photo_and_the_cover_shown():
    got = _run(TC.describe(FakeConn(), TOUR, base="https://img.example"))
    assert got["chosen_photo_id"] == NEW and got["hand_made"] is False
    assert got["cover"] == {"photo_id": NEW, "url": f"https://img.example/content/photos/{NEW}?size=small"}
    assert [p["url_small"] for p in got["photos"]] == [f"https://img.example/content/photos/{NEW}?size=small", None]
    assert [p["served"] for p in got["photos"]] == [True, False]
    assert [p["kind"] for p in got["photos"]] == ["tour_cover", "country_cover"]


class TxConn:
    def transaction(self):
        class _Tx:
            async def __aenter__(self):
                return None

            async def __aexit__(self, *exc):
                return False
        return _Tx()


def test_after_change_purges_and_queues_one_check_best_effort(monkeypatch):
    import services.jobs.tripplanner_purge_job as P
    from services.tour_sync import schedule

    async def purge(conn, **kw):
        assert kw == {"reason": "photos_changed", "created_by": "admin:zz"}
        return "purge-1"

    async def queued(conn, trigger, actor):
        assert trigger == schedule.AFTER_CHANGE
        return "check-1", True

    async def broken(conn, trigger, actor):
        raise RuntimeError("no queue")

    monkeypatch.setattr(P, "enqueue_catalog_text", purge)
    monkeypatch.setattr(schedule, "queue_now", queued)
    assert _run(TC.after_change(TxConn(), actor="admin:zz", tour_id=TOUR)) == ("purge-1", "check-1")
    monkeypatch.setattr(schedule, "queue_now", broken)
    assert _run(TC.after_change(TxConn(), actor="admin:zz", tour_id=TOUR)) == ("purge-1", None)


def test_the_write_route_needs_photos_write():
    from api.core.staff_authz import PHOTOS_WRITE, POLICY
    assert POLICY[("POST", "/admin/photos/tours/{tour_id}/cover")] == PHOTOS_WRITE


def test_the_module_is_listed_for_the_tour_sync_check():
    from services.tour_sync.readers import CHECKED, EXEMPT
    assert "services/photos/tour_cover.py" in EXEMPT and "services/photos/tour_cover.py" not in CHECKED


class QueueConn:
    def __init__(self, active=None):
        self.active, self.locked = active, []

    async def execute(self, sql, *args):
        self.locked.append(args)

    async def fetchval(self, sql, *args):
        return self.active


def test_queue_now_queues_one_check_at_a_time(monkeypatch):
    from services.tour_sync import schedule
    import shared.jobs.registry as R
    queued = []

    async def enqueue(conn, kind, payload, *, created_by):
        queued.append((kind, payload, created_by))
        return "job-new", True

    monkeypatch.setattr(R, "enqueue", enqueue)
    assert _run(schedule.queue_now(QueueConn(active="job-open"), schedule.AFTER_CHANGE, "admin:zz")) == (
        "job-open", False)
    conn = QueueConn()
    assert _run(schedule.queue_now(conn, schedule.AFTER_CHANGE, "admin:zz")) == ("job-new", True)
    assert conn.locked == [(schedule.KIND,)]
    assert queued == [("tour_sync_check", {"trigger": "after_change", "requested_by": "admin:zz"}, "admin:zz")]
