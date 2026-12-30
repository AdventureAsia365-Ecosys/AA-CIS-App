"""AA-1492 — migration NEXT_cis: the two price reference views AA-Booking reads (CIS 365 / 403) give no net price text,
and no amount of a net price before a person confirms a selling reference.

conftest skips the file (catalog recipe over 253's _live_tour). Built like test_aa1091_migration_403: one transaction on
the RDS-like state, 253 ... 289 + 365 + 403 + NEXT_cis applied as cis_owner, checks, rollback. Invented names only.
"""
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
import test_aa712_migration_228 as t228  # noqa: E402  (seed helpers only)
import test_aa860_migration_245 as t245  # noqa: E402
import test_aa990_migration_289 as t289  # noqa: E402
from test_aa860_migration_245 import rds_like_245  # noqa: E402,F401  (module fixture: Dev after 244 + 245)
from test_aa990_migration_289 import migration_255  # noqa: E402,F401  (module autouse fixture)

BEFORE = t289.BEFORE + (t289.MIGRATION, "365_tour_price_reference_view.sql", "403_tour_price_reference_view_v2.sql")
MIGRATION = "NEXT_cis_aa1492_net_price_views.sql"
V1, V2 = "catalog.v_tour_price_reference_v1", "catalog.v_tour_price_reference_v2"
V2_SQL = (f"SELECT source_id, price_raw, reference_amount::text, reference_currency, reference_basis, reference_status "
          f"FROM {V2} WHERE source_system = 'cis'")
HIDDEN = (None, None, None, None, "needs_review")


@pytest.fixture
def cur(rds_like_245):  # noqa: F811
    conn = t245._connect()
    conn.autocommit = False
    c = conn.cursor()
    try:
        c.execute("ALTER TABLE gold_aa_internal.published_tours DROP COLUMN IF EXISTS updated_at")   # Dev before 273
        c.execute("SELECT 1 FROM pg_attribute WHERE attrelid = 'geo.tour_place'::regclass AND attname = 'embedding'")
        if not c.fetchone():
            c.execute("ALTER TABLE geo.tour_place ADD COLUMN IF NOT EXISTS embedding float8[]")
        for name in BEFORE:
            t289._apply(c, name)
        t289._apply(c, MIGRATION)
        t289._apply(c, MIGRATION)                                     # idempotent re-run
        yield c
    finally:
        conn.rollback()
        conn.close()


def _as(c, role, sql):
    c.execute(f"SET LOCAL ROLE {role}")
    c.execute(sql)
    out = c.fetchall()
    c.execute("RESET ROLE")
    return out


def _tour(c, text, tag):
    tid, _ = t228._tour(c, name=f"Invented Walk {tag} {uuid.uuid4().hex[:8]}", country="Laos")
    c.execute("UPDATE silver_aa_internal.raw_tours SET price_raw = %s WHERE tour_id = %s "
              "RETURNING source_key AS key", (text, tid))
    return c.fetchone()[0]


def _price(c, key, *, seen, reviewed, needs_review=False, reasons=(), amount="640", origin="parsed"):
    c.execute(
        "INSERT INTO silver_aa_internal.tour_reference_price (source_key, amount, currency, basis, origin, "
        "needs_review, review_reasons, price_raw_seen, reviewed_by, reviewed_at, updated_by) VALUES (%s, %s::numeric, "
        "'USD', 'per_person', %s, %s, %s::text[], %s, %s, CASE WHEN %s THEN now() END, 'admin:pytest')",
        (key, amount, origin, needs_review, list(reasons), seen, "admin:pytest" if reviewed else None, reviewed))


def test_registered_and_booking_only(cur):
    cur.execute("SELECT count(*) AS n FROM shared.schema_versions WHERE version = 'NEXT_cis'")
    assert cur.fetchone()[0] == 1
    for view in (V1, V2):
        cur.execute("SELECT has_table_privilege('booking', %s, 'SELECT') AS a, "
                    "has_table_privilege('cis_app', %s, 'SELECT') AS b", (view, view))
        assert cur.fetchone() == (True, False)


@pytest.mark.parametrize("text", [
    "USD 480 nett per person", "Net rate USD 480", "B2B only: USD 480", "Agent rate (USD): 2 pax 480",
    "USD 480 pp, not for publishing", "USD 480, not\u00a0for publication", "USD 480 do not publish",
    "FYI only USD 480", "USD 480 incl. 10% commission", "contracted rates USD 480",
    "USD 480, not-for-publishing", "USD 480 not\u2011for\u2011publishing", "USD 480 not public", "USD 480 non-publishable",
    "USD 480 do-not-publish", "USD 480, cannot be published", "Internal only: USD 480", "USD 480 internal-use",
    "USD 480 (FYI-only)", "contract-rate USD 480"])
def test_a_net_text_never_parsed_is_hidden(cur, text):
    key = _tour(cur, text, "unparsed")
    rows = {r[0]: r[1:] for r in _as(cur, "booking", V2_SQL)}
    assert rows[key] == HIDDEN           # a row (the tour is live), and a status that stops Booking's own parse
    assert key not in {r[0] for r in _as(cur, "booking", f"SELECT source_id FROM {V1}")}


def test_the_value_of_a_net_price_needs_a_confirmed_selling_reference(cur):
    text = "USD 480 nett per person"
    parsed, doubted, confirmed, moved, accepted = (
        _tour(cur, text, t) for t in ("parsed", "doubted", "confirmed", "moved", "accepted"))
    _price(cur, accepted, seen=text, reviewed=True, amount="480")           # an accepted parse is still the net amount
    _price(cur, parsed, seen=text, reviewed=False, amount="480")            # parsed before the net reason existed
    _price(cur, doubted, seen=text, reviewed=False, needs_review=True, reasons=["net_price"], amount="480")
    _price(cur, confirmed, seen=text, reviewed=True, origin="staff")
    _price(cur, moved, seen="USD 470 nett per person", reviewed=True, origin="staff")   # the text changed since
    rows = {r[0]: r[1:] for r in _as(cur, "booking", V2_SQL)}
    assert rows[parsed] == rows[doubted] == rows[moved] == rows[accepted] == HIDDEN
    assert rows[confirmed] == (None, "640.00", "USD", "per_person", "confirmed")   # the value, never the net text


def test_other_prices_are_served_as_before(cur):
    plain, public, none = _tour(cur, "USD 900 per person", "plain"), _tour(cur, "From USD 70 pp", "public"), \
        _tour(cur, "  ", "none")
    unpublished = _tour(cur, "Not published \u2013 price on request", "unpublished")     # no price at all, no net price
    marked = _tour(cur, "USD 480 per person", "marked")
    _price(cur, plain, seen="USD 900 per person", reviewed=False, amount="900")
    _price(cur, marked, seen="USD 480 per person", reviewed=False, needs_review=True, reasons=["net_price"])
    rows = {r[0]: r[1:] for r in _as(cur, "booking", V2_SQL)}
    assert rows[plain] == ("USD 900 per person", "900.00", "USD", "per_person", "parsed")
    assert rows[public] == ("From USD 70 pp", None, None, None, None)
    assert rows[unpublished] == ("Not published \u2013 price on request", None, None, None, None)
    assert rows[none] == (None, None, None, None, None)
    assert rows[marked] == HIDDEN                                            # the saved reason hides it too
    v1 = {r[0] for r in _as(cur, "booking", f"SELECT source_id FROM {V1}")}
    assert {plain, public} <= v1 and not {none, marked} & v1
