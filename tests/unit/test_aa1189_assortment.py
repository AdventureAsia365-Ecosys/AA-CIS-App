"""AA-1189 D2: the per-agency assortment read from AA-Booking (contract booking.assortment.v1) — the rule order
(tour > country > mode), the rules from the view rows, the SQL fragment's parameters, the fail-soft read (view missing /
no grant = every tour; any other error is raised), and the "add a tour" refusal (409 tour_not_offered).

The SQL fragment, the pool and "In my catalog" on real PostgreSQL: tests/integration/test_aa1189_assortment_pool.py."""
import os
import sys
import uuid
from contextlib import asynccontextmanager
from unittest.mock import MagicMock

import asyncpg
import pytest
from structlog.testing import capture_logs

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from api.routers import v1_tours  # noqa: E402
from shared import ops_checks  # noqa: E402
from shared import tour_liveness as _tl  # noqa: E402
from shared import booking_assortment as ba  # noqa: E402
from shared.booking_assortment import Assortment  # noqa: E402

TENANT = str(uuid.uuid4())
pytestmark = pytest.mark.real_assortment  # the real reads (tests/unit/conftest.py stubs them elsewhere)


def _rows(*rules):
    return [{"mode": m, "scope": s, "country_code": c, "source_id": t, "effect": e} for m, s, c, t, e in rules]


class _Conn:
    def __init__(self, rows=None, error=None, row=None):
        self.rows, self.error, self.row, self.sql = rows or [], error, row, []

    async def fetch(self, sql, *args):
        self.sql.append((sql, args))
        if self.error:
            raise self.error
        return self.rows

    async def fetchrow(self, sql, *args):
        self.sql.append((sql, args))
        return self.row

    async def fetchval(self, sql, *args):
        self.sql.append((sql, args))
        return True

    @asynccontextmanager
    async def transaction(self):
        yield


class _Pool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self.conn


def test_no_rule_offers_every_tour():
    assert ba.OPEN.restricted is False and ba.OPEN.offers("any", "VN") and ba.OPEN.offers(None, None)
    assert ba.OPEN.sql_condition([], "k", "c") == "TRUE"


def test_tour_rule_beats_country_rule_beats_mode():
    deny_vn = Assortment(countries={"VN": "deny"}, tours={"hanoi": "allow"})
    assert not deny_vn.offers("halong", "VN") and deny_vn.offers("hanoi", "VN") and deny_vn.offers("bkk", "TH")
    allow_list = Assortment(mode="allow_list", countries={"TH": "allow"}, tours={"cm": "deny", "hanoi": "allow"})
    assert allow_list.offers("bkk", "th") and allow_list.offers("hanoi", "VN")
    assert not allow_list.offers("cm", "TH") and not allow_list.offers("halong", "VN")
    assert not allow_list.offers("x", None)


def test_rules_from_view_rows():
    offer = ba.from_rows(_rows(("allow_list", "country", "th", None, "allow"),
                               ("allow_list", "trip_plan", None, "hanoi", "deny")))
    assert offer == Assortment(mode="allow_list", countries={"TH": "allow"}, tours={"hanoi": "deny"})
    assert ba.from_rows(_rows(("allow_list", None, None, None, None))) == Assortment(mode="allow_list")


def test_sql_condition_appends_its_parameters_after_the_callers():
    params = ["kept"]
    offer = Assortment(mode="allow_list", countries={"TH": "allow", "VN": "deny"}, tours={"a": "allow", "b": "deny"})
    sql = offer.sql_condition(params, "KEY", "ISO")
    assert params == ["kept", ["a"], ["b"], ["TH"], ["VN"]]
    assert sql.startswith("(CASE WHEN (KEY) = ANY($3::text[]) THEN FALSE WHEN (KEY) = ANY($2::text[]) THEN TRUE")
    assert "upper((ISO)::text) = ANY($5::text[]) THEN FALSE" in sql and sql.endswith("ELSE FALSE END)")
    assert Assortment(countries={"VN": "deny"}).sql_condition([], "K", "I").endswith("ELSE TRUE END)")


@pytest.mark.asyncio
async def test_load_reads_the_view_and_fails_soft_only_when_it_is_not_there():
    conn = _Conn(_rows(("all", "country", "VN", None, "deny")))
    assert await ba.load(_Pool(conn), TENANT) == Assortment(countries={"VN": "deny"})
    assert "booking.v_tenant_assortment_v1" in conn.sql[0][0] and conn.sql[0][1] == (TENANT,)
    for error in (asyncpg.UndefinedTableError("missing"), asyncpg.InsufficientPrivilegeError("no grant")):
        assert await ba.load(_Pool(_Conn(error=error)), TENANT) is ba.OPEN
    with pytest.raises(asyncpg.PostgresConnectionError):
        await ba.load(_Pool(_Conn(error=asyncpg.PostgresConnectionError("down"))), TENANT)
    untouched = _Conn()
    assert await ba.load(_Pool(untouched), "not-a-uuid") is ba.OPEN and untouched.sql == []


@pytest.mark.asyncio
async def test_offers_tour_reads_the_key_only_when_restricted():
    open_conn = _Conn()
    assert await ba.offers_tour(_Pool(open_conn), ba.OPEN, uuid.uuid4()) and open_conn.sql == []
    conn = _Conn(row={"source_key": "hanoi", "country_iso2": "VN"})
    assert not await ba.offers_tour(_Pool(conn), Assortment(countries={"VN": "deny"}), uuid.uuid4())
    assert await ba.offers_tour(_Pool(_Conn(row=None)), Assortment(mode="allow_list"), uuid.uuid4())


@pytest.mark.asyncio
async def test_adding_a_tour_outside_the_assortment_is_409_before_any_charge(monkeypatch):
    async def restricted(*_a, **_k):
        return Assortment(countries={"VN": "deny"})

    async def no_allowance_block(*_a, **_k):
        return None

    monkeypatch.setattr(ba, "load", restricted)
    monkeypatch.setattr(v1_tours, "refuse_if_allowance_used", no_allowance_block)
    conn = _Conn(row={"source_key": "hanoi", "country_iso2": "VN"})
    request = MagicMock()
    request.app.state.pool = _Pool(conn)
    with pytest.raises(_tl.TourNotOfferedError) as caught:
        await v1_tours.trigger_rewrite(str(uuid.uuid4()), v1_tours.RewriteRequest(), request, {"sub": TENANT})
    assert caught.value.status_code == 409 and caught.value.code == "tour_not_offered"
    assert caught.value.headers == {"X-Error-Code": "tour_not_offered"}
    assert caught.value.detail.startswith("tour_not_offered: ") and "add this tour" in caught.value.detail
    assert len(conn.sql) == 1  # only the key read: no tour row, no quota


def test_a_tour_without_a_country_fails_closed_under_a_country_deny():
    offer = Assortment(countries={"VN": "deny"}, tours={"hanoi": "allow"})
    assert not offer.offers("nowhere", None) and offer.offers("hanoi", None)
    assert Assortment(countries={"TH": "allow"}).offers("nowhere", None)  # no deny: the mode decides
    sql = offer.sql_condition([], "K", "I")
    assert "WHEN (I) IS NULL AND cardinality($4::text[]) > 0 THEN FALSE" in sql


class _Served:
    """served_states answers "served" (a live tour) and the assortment reads come from fixed answers."""

    def __init__(self, view_rows=None, key_row=None, view_error=None):
        self.view_rows, self.key_row, self.view_error, self.sql = view_rows or [], key_row, view_error, []

    async def fetch(self, sql, *args):
        self.sql.append(sql)
        if "v_tenant_assortment_v1" in sql:
            if self.view_error:
                raise self.view_error
            return self.view_rows
        return []

    async def fetchrow(self, sql, *args):
        self.sql.append(sql)
        return self.key_row

    async def fetchval(self, sql, *args):
        self.sql.append(sql)
        return True

    @asynccontextmanager
    async def transaction(self):
        yield


@pytest.mark.asyncio
async def test_ensure_served_refuses_new_work_outside_the_assortment(monkeypatch):
    async def all_served(conn, ids):
        return {}

    monkeypatch.setattr(_tl, "served_states", all_served)
    tour = str(uuid.uuid4())
    key = {"source_key": "hanoi", "country_iso2": "VN"}
    await _tl.ensure_served(_Served(key_row=key), tour, "write new content")  # no tenant: served only
    with pytest.raises(_tl.TourNotOfferedError) as caught:  # tenant_id: the view read on the same (cis_app) conn
        await _tl.ensure_served(_Served(_rows(("all", "country", "VN", None, "deny")), key), tour, "write new content",
                                tenant_id=TENANT)
    assert "write new content" in caught.value.detail
    with pytest.raises(_tl.TourNotOfferedError):  # a preloaded offer (a tenant-pool route): the key read only
        await _tl.ensure_served(_Served(key_row=key), tour, "publish a new post", offer=Assortment(mode="allow_list"))
    await _tl.ensure_served(_Served(key_row=key), tour, "publish a new post", offer=Assortment(tours={"hanoi": "allow"},
                                                                                                mode="allow_list"))


@pytest.mark.asyncio
async def test_a_missing_view_after_bk079_raises_the_ops_signal():
    with capture_logs() as logs:
        got = await ba.load_on(_Served(view_error=asyncpg.UndefinedTableError("gone")), TENANT)
    assert got is ba.OPEN
    assert [e["event"] for e in logs] == [ba.UNAVAILABLE_EVENT]
    assert ops_checks.EVENT_CHECKS[ba.UNAVAILABLE_EVENT] == "booking_assortment_unavailable"
    assert "booking_assortment_unavailable" in ops_checks.CHECKS

    class _NotYet(_Served):
        async def fetchval(self, sql, *args):
            return False

    with capture_logs() as logs:
        await ba.load_on(_NotYet(view_error=asyncpg.InsufficientPrivilegeError("no grant")), TENANT)
    assert [e["event"] for e in logs] == ["aa1189_assortment_view_not_deployed"]


def test_every_new_work_check_passes_the_assortment():
    """Every ensure_served call for new tenant work names the tenant (tenant_id=) or a preloaded assortment (offer=)."""
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    found = []
    for path in ("api/routers/v1_publish.py", "api/routers/v1_tours.py", "services/acp_angle_gate/service.py",
                 "services/acp_content_writing/service.py"):
        with open(os.path.join(root, path), encoding="utf-8") as fh:
            for line in fh:
                if "_tl.ensure_served(" in line:
                    found.append((path, "tenant_id=" in line or "offer=" in line))
    assert len(found) == 6 and all(ok for _, ok in found), found
