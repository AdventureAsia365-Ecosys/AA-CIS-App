"""AA-1219 — Reference prices offer and accept only the enabled currencies (AA-1191 setting, USD only today): the list
serves ``enabled_currencies``, a save that moves a price into a closed currency is refused (422
``currency_not_enabled``) while a save keeping the stored currency is accepted, and Accept skips a parser suggestion in
a closed currency. Invented data only."""
from __future__ import annotations

from decimal import Decimal

import pytest

from api.routers import admin_reference_prices as routes
from tests.unit.test_aa1091_reference_price import _row
from tests.unit import test_aa1091_reference_price_routes as base
from tests.unit.test_aa1091_reference_price_routes import RouteConn, _h

make_client = base.make_client  # the AA-1091 route fixture (real app, fake pool)


@pytest.fixture
def usd_only(monkeypatch):
    async def aenabled():
        return ("USD",)
    monkeypatch.setattr(routes.enabled_currency, "aenabled", aenabled)


def _rows():
    return [_row("a", name="Invented Alpha Loop"),
            _row("e", name="Invented Euro Ridge", price_raw="EUR 990 per person"),
            _row("s", name="Invented Stored Baht", amount=Decimal("30000"), currency="THB", origin="staff")]


def test_list_serves_the_enabled_currencies(make_client, usd_only):
    r = make_client(RouteConn(_rows())).get("/admin/reference-prices", headers=_h())
    assert r.status_code == 200 and r.json()["enabled_currencies"] == ["USD"]


def test_save_in_a_closed_currency_is_refused_unless_it_keeps_the_stored_one(make_client, usd_only):
    conn = RouteConn(_rows())
    client = make_client(conn)
    r = client.patch("/admin/reference-prices/a", json={"amount": 900, "currency": "EUR", "basis": "from"},
                     headers=_h())
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "currency_not_enabled"
    assert "EUR is not an enabled currency" in r.json()["detail"]["message"]
    assert conn.audit == []
    # the stored THB price is kept as it is: a note edit in the same currency saves
    r = client.patch("/admin/reference-prices/s", json={"amount": 30000, "currency": "THB", "basis": "per_person",
                                                         "note": "Contract rate"}, headers=_h())
    assert r.status_code == 200 and r.json()["saved"]["currency"] == "THB"
    # and USD is always accepted
    r = client.patch("/admin/reference-prices/e", json={"amount": 1070, "currency": "USD", "basis": "per_person",
                                                         "note": "Source: EUR 990"}, headers=_h())
    assert r.status_code == 200 and r.json()["saved"]["currency"] == "USD"


def test_accept_skips_a_suggestion_in_a_closed_currency(make_client, usd_only):
    conn = RouteConn(_rows())
    r = make_client(conn).post("/admin/reference-prices/accept", json={"source_keys": ["a", "e"]}, headers=_h())
    assert r.json() == {"confirmed": ["a"], "skipped": [{"source_key": "e", "reason": "currency_not_enabled"}]}


def test_import_refuses_a_move_into_a_closed_currency_but_keeps_a_stored_one(make_client, usd_only):
    conn = RouteConn(_rows())
    client = make_client(conn)
    moved = base._file([["Key", "Amount", "Currency", "Basis"], ["a", 900, "EUR", "per_person"]])
    r = client.post("/admin/reference-prices/import", json={"file_base64": moved, "dry_run": False}, headers=_h())
    assert r.status_code == 422 and r.json()["detail"]["summary"]["errors"] == 1
    assert "EUR is not an enabled currency" in r.json()["detail"]["rows"][0]["error"]
    assert conn.rows["a"]["amount"] is None and conn.audit == []
    # the stored THB price with a new note keeps its currency: imported
    kept = base._file([["Key", "Amount", "Currency", "Basis", "Note"],
                       ["s", 30000, "THB", "per_person", "Contract rate"]])
    r = client.post("/admin/reference-prices/import", json={"file_base64": kept, "dry_run": False}, headers=_h())
    assert r.status_code == 200 and r.json()["applied"] == 1 and conn.rows["s"]["currency"] == "THB"
    # Confirm = yes on a suggestion in a closed currency is an error line, never saved
    yes = base._file([["Key", "Amount", "Currency", "Basis", "Confirm"], ["e", None, None, None, "yes"]])
    r = client.post("/admin/reference-prices/import", json={"file_base64": yes, "dry_run": False}, headers=_h())
    assert r.status_code == 422 and r.json()["detail"]["rows"][0]["action"] == "error"
    assert "EUR, which is not enabled" in r.json()["detail"]["rows"][0]["error"]
    assert conn.rows["e"]["amount"] is None


def test_parse_source_texts_does_not_write_a_parse_in_a_closed_currency(make_client, usd_only):
    conn = RouteConn(_rows())
    client = make_client(conn)
    r = client.post("/admin/reference-prices/parse", json={"dry_run": False}, headers=_h())
    assert r.status_code == 200 and r.json()["currency_not_enabled"] == 1
    assert conn.rows["e"]["amount"] is None
