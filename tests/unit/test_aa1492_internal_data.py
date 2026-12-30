"""AA-1492 — net prices, supplier names and contacts never leave CIS: the price parser and store rules, the supplier's
names, the fact table and the grounding source, the scan of a page, and the settings. Invented names only."""
import asyncio
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from services.content_generation import grounding
from services.quality import internal_data as idata, internal_data_policy as policy
from services.quality import s1_facts
from services.quality.supplier_names import find_names, supplier_names
from services.reference_price import parse as rp, store
from shared import settings

ROOT = Path(__file__).resolve().parents[2]
PROVIDER = "Zorvane DMC (Zorvane Holding Co.) - agent sheet"

# ── the price cell ───────────────────────────────────────────────────────────────────────────────────────────────

NET_TEXTS = ["NET USD 450 per person", "USD 450 nett pp", "Agent rate: USD 300 pp", "B2B price USD 120",
             "USD 99 per person, not for publishing", "USD 99 - not to be published", "Do not publish: USD 80 pp",
             "FYI only USD 100 per person", "Wholesale USD 210 pp", "USD 500 pp, commissionable",
             "Contract rate USD 70", "Agency price\u00a0USD 55 pp",
             "USD 40, not-for-publishing", "USD 40 not\u2011for\u2011publishing",
             "USD 40 not public", "USD 40, not to publish",
             "USD 40 non-publishable", "USD 40 nonpublic", "USD 40 do-not-publish", "USD 40, cannot be published",
             "USD 40 - no publication", "Internal only: USD 40", "USD 40 internal-use", "USD 40 (FYI-only)",
             "Contract-rate USD 40", "Internal price USD 40"]
SELLING_TEXTS = ["USD 450 per person", "From USD 99 pp", "USD 1,450 per group", "EUR 80 pp incl. network fee",
                 "USD 40 pp, not valid on public holidays", "USD 40, no public transport",
                 "Not published - from USD 40"]


@pytest.mark.parametrize("text", NET_TEXTS)
def test_a_net_price_always_needs_review(text):
    parsed = rp.parse(text)
    assert rp.is_net_price(text) and rp.NET_PRICE in parsed.reasons and parsed.found and parsed.needs_review
    plan = store.parse_plan([_row(text)])                     # what the import saves
    assert [p.needs_review for _, p in plan["create"]] == [True]


@pytest.mark.parametrize("text", SELLING_TEXTS)
def test_a_selling_price_is_no_net_price(text):
    assert not rp.is_net_price(text) and rp.NET_PRICE not in rp.parse(text).reasons


def test_the_views_booking_reads_use_the_same_wording():
    files = sorted((ROOT / "api" / "migrations").glob("*aa1492_net_price_views.sql"))
    if not files:
        pytest.skip("the view migration ships in its own PR, before this code")
    assert rp.NET_PRICE_PATTERN.replace(r"\b", r"\y") in files[0].read_text(encoding="utf-8")


def _row(text, **saved):
    base = {"source_key": "k1", "tour_id": "t1", "price_raw": text, "live": True}
    if saved:
        base.update({"amount": 450, "currency": "USD", "basis": "per_person", "origin": "parsed", "needs_review": False,
                     "review_reasons": [], "price_raw_seen": text, "note": None, "reviewed_by": None,
                     "reviewed_at": None, "updated_by": "x", "updated_at": None, **saved})
    return base


def test_a_saved_net_parse_stays_in_review_and_a_typed_selling_price_does_not():
    text = "NET USD 450 per person"
    assert store.status_of(_row(text, reviewed_at="2026-12-01")) == "needs_review"     # accepted before AA-1492
    assert store.status_of(_row(text, origin="staff", reviewed_at="2026-12-01")) == "confirmed"
    plan = store.parse_plan([_row(text, reviewed_at="2026-12-01")])
    assert len(plan["update"]) == 1
    assert not store.parse_plan([_row(text, origin="staff", reviewed_at="2026-12-01")])["update"]
    marked = _row(text, needs_review=True, review_reasons=["net_price"])
    assert not store.parse_plan([marked])["update"]


def _plan_one(line):
    """The plan of one import line over a tour whose text is a net price, nothing saved."""
    class Conn:
        async def fetch(self, *args):
            return [_row("NET USD 450 per person")]
    plan, _ = asyncio.run(store.plan_import(Conn(), [line]))
    return plan.rows[0]


def test_an_import_line_cannot_confirm_a_net_price_but_can_give_the_selling_one():
    line = store.ImportRow(line=2, source_key="k1", amount=None, currency=None, basis=None, confirm="yes", note=None)
    entry = _plan_one(line)
    assert entry["action"] == "error" and "net price" in entry["error"]
    typed = store.ImportRow(line=2, source_key="k1", amount="600", currency="USD", basis="per_person", confirm="yes",
                            note=None)
    assert _plan_one(typed)["action"] == "create"


# ── the supplier's names ─────────────────────────────────────────────────────────────────────────────────────────

def _names(cell, short=5):
    return [n.text for n in supplier_names(cell, short)]


@pytest.mark.parametrize("cell", ["hokkaido adventures", "Kerala Travel", "Chiang Mai Tours", "Annapurna Treks"])
def test_a_region_or_city_is_never_a_short_supplier_name(cell):
    """A page must name the place it goes to; only the whole supplier name is looked for."""
    assert _names(cell) == [cell]


def test_the_names_of_a_provider_cell():
    assert _names(PROVIDER) == [PROVIDER, "Zorvane Holding Co.", "Zorvane DMC", "Zorvane"]
    assert _names("Mossfen Travel Laos") == ["Mossfen Travel Laos", "Mossfen"]
    assert _names("Laos Travel") == ["Laos Travel"]                  # only places and business words: no short form
    assert "Zorv" not in _names("Zorv Tours") and "Zorv" in _names("Zorv Tours", 4)
    assert _names("") == _names(None) == []


def test_a_short_name_matches_with_its_capitals_only():
    names = supplier_names("Amber Fox DMC", 5)
    assert [m.group(0) for m in find_names("Amber Fox and AMBER FOX, an amber fox; Amber Foxes", names)] == [
        "Amber Fox", "AMBER FOX"]
    assert [m.group(0) for m in find_names("run by amber fox dmc", names)] == ["amber fox dmc"]


# ── what the writer gets ─────────────────────────────────────────────────────────────────────────────────────────

TOUR = {"name": "Quillmere Walk", "summary": "A 12km walk with Zorvane guides.", "country": "Laos", "duration": "1 day",
        "itineraries": "Day 1: Walk 12km to Quillmere. Zorvane DMC provides the van.", "highlights": [],
        "price": "NET USD 437 per person, 2-3 pax USD 391", "inclusions": "Guide", "exclusions": "Tips",
        "provider": PROVIDER}


def test_the_fact_table_gives_no_figure_of_the_price_field():
    table = s1_facts.build_fact_table(TOUR)
    dumped = json.dumps(table)
    assert "437" not in dumped and "391" not in dumped
    assert all(e.get("field") != "price" for e in table["numbers"])
    assert any("12" in e["value"] for e in table["numbers"])


def test_the_supplier_is_on_the_do_not_use_list_and_no_place():
    table = s1_facts.build_fact_table(TOUR)
    banned = {e["value"] for e in table["do_not_use"] if e.get("reason") == "operator"}
    assert {"Zorvane", "Zorvane DMC"} <= banned
    assert not any("Zorvane" in e["value"] for e in table["places"])
    assert not s1_facts.verify_pointers(table, TOUR)
    without = s1_facts.build_fact_table({**TOUR, "provider": None})
    assert "Zorvane" not in {e["value"] for e in without["do_not_use"]}


def test_a_price_is_no_grounding_source():
    assert "price" not in grounding.SOURCE_FIELDS


# ── the scan ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _kinds(text, provider=PROVIDER):
    return {f.kind for f in idata.scan({"inclusions": text}, provider=provider, short_min=5)}


@pytest.mark.parametrize("text,kind", [
    ("Guide of Zorvane DMC", idata.SUPPLIER), ("Write to desk@quillmere.example", idata.EMAIL),
    ("Hotline 0912 345 678", idata.PHONE), ("+84 91 234 5678", idata.PHONE), ("see www.quillmere.example", idata.LINK),
    ("Contact us for the menu", idata.CONTACT), ("WhatsApp for pickup", idata.CONTACT),
    ("Net price USD 40", idata.NET), ("agent rate applies", idata.NET), ("not for publishing", idata.NET),
    ("USD 40 net", idata.NET), ("40 USD net", idata.NET), ("USD 40 (net)", idata.NET), ("$40 net", idata.NET),
    ("40$ net", idata.NET), ("USD40/pax net", idata.NET), ("USD 40 per person (net)", idata.NET),
    ("EUR 1,240.50 - net", idata.NET), ("net: USD 40", idata.NET), ("Net 40 USD pp, net: 40", idata.NET),
    ("net €40", idata.NET), ("SGD 40-60 net", idata.NET), ("Price: net", idata.NET), ("price (net)", idata.NET),
    ("Rates are net", idata.NET), ("cost net", idata.NET), ("not-for-publishing", idata.NET),
    ("internal use only", idata.NET), ("do not publish", idata.NET),
    ("Rates 240 180 150 120 90", idata.RATES)])
def test_internal_data_is_found(text, kind):
    assert kind in _kinds(text)


@pytest.mark.parametrize("text", [
    "Mosquito net in every room", "Pickup 06.00- 07.00, lunch 12:30", "Trail of 1200 m, 850 m up",
    "Travel agent handles the visa", "Founded in 1998, 2004 and 2010", "Entrance fees and 2 bottles of water",
    "Group 2-12 guests", "A net of canals",
    "Mosquito net: USD 5", "Fishing net $10", "Mosquito net per person", "Fishing licence USD 5, net provided",
    "USD 5 net rental", "Boat 40 USD, fishing net", "Internet USD 5", "Entrance price: network of caves",
    "Not on public holidays"])
def test_ordinary_tour_text_is_not(text):
    assert _kinds(text) == set()


def test_a_finding_names_the_cell_and_never_shows_the_text():
    found = idata.scan({"aa_itineraries": json.dumps([{"title": "Zorvane DMC walk"}]),
                        "inclusions": "Call 0912 345 678"}, provider=PROVIDER, short_min=5)
    text = idata.describe(found)
    assert text == "Itinerary: the supplier's name; Includes (source): a phone number"
    assert idata.places(found) == [("version", "aa_itineraries", "supplier_name"), ("source", "inclusions", "phone")]
    more = found + [idata.Finding("source", "inclusions", idata.EMAIL, "a@b.example")]
    assert idata.fingerprint(found) == idata.fingerprint(list(reversed(found))) != idata.fingerprint(more)


# ── the settings ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_settings_ship_in_count_mode():
    assert {k: settings.definition(k).default_value for k in policy.KEYS} == policy.SEEDED
    assert policy.SEEDED[policy.MODE_KEY] == "count"
    assert tuple(settings.definition(policy.MODE_KEY).allowed_values) == policy.MODES
    assert settings.definition(policy.SHORT_NAME_MIN_KEY).min_value == 3


def test_the_pattern_uses_only_what_python_and_postgres_read_alike():
    assert not re.search(r"\(\?|\\[dwBAZ]", rp.NET_PRICE_PATTERN)


# ── the mode in force ────────────────────────────────────────────────────────────────────────────────────────────

class _SettingsDb:
    """A connection (and a pool of it) that serves one approved mode, or fails."""

    def __init__(self, stored=None, error=None):
        self.stored, self.error, self.savepoints = stored, error, 0

    @asynccontextmanager
    async def transaction(self):
        self.savepoints += 1
        yield

    @asynccontextmanager
    async def acquire(self):
        yield self

    async def fetch(self, *_):
        if self.error:
            raise self.error
        return [] if self.stored is None else [{"key": policy.MODE_KEY, "tenant_id": None, "version": 1,
                                                "value_text": json.dumps(self.stored), "effective_from": None}]


@pytest.fixture
def reader(monkeypatch):
    """A fresh settings reader in a process that is no test process: nothing installed, nothing read."""
    fresh = settings.SettingsReader(settings.load_definitions(), key_prefix=settings.KEY_PREFIX)
    monkeypatch.setattr(settings, "READER", fresh)
    monkeypatch.setenv("ENVIRONMENT", "dev")
    return fresh


def _mode(conn=None):
    return asyncio.run(policy.publish_check_mode(conn))


def test_a_script_without_a_settings_pool_reads_the_stored_mode(reader):
    conn = _SettingsDb("hold")
    assert _mode(conn) == "hold" and conn.savepoints == 1
    conn.stored = "off"
    assert _mode(conn) == "off"                                # read again at the next publish


def test_nothing_stored_is_the_shipped_mode(reader):
    assert _mode(_SettingsDb()) == "count"
    reader.install(_SettingsDb())
    assert _mode() == "count"


def test_an_installed_pool_is_read_before_the_first_refresh(reader):
    reader.install(_SettingsDb("hold"))
    assert _mode() == "hold"


@pytest.mark.parametrize("db", [{"error": OSError("no database")}, {"stored": "block"}])
@pytest.mark.parametrize("installed", [True, False])
def test_an_unread_or_refused_mode_holds(reader, db, installed):
    conn = _SettingsDb(**db)
    if installed:
        reader.install(conn)
    assert _mode(conn) == "hold"


def test_the_last_good_mode_outlives_a_failed_refresh(reader):
    conn = _SettingsDb("off")
    assert _mode(conn) == "off"
    conn.error = OSError("no database")
    assert _mode(conn) == "off"


def test_the_live_count_command_stops_when_the_settings_cannot_be_read(reader, monkeypatch):
    import asyncpg

    from services.quality import internal_data_gate as gate
    pool = _SettingsDb(error=OSError("no database"))

    async def close():
        pool.closed = True

    async def create_pool(*_, **__):
        return pool
    pool.close = close
    monkeypatch.setattr(asyncpg, "create_pool", create_pool)
    monkeypatch.setenv("DATABASE_URL", "postgresql://zz@localhost/zz")
    monkeypatch.delenv("SECRET_DB_ARN", raising=False)
    with pytest.raises(SystemExit, match="settings could not be read"):
        asyncio.run(gate._main())
    assert pool.closed


# ── a stored fact sheet is compared by the builder version that made it ──────────────────────────────────────────

RAW_ROW = {"src_name": "Quillmere Walk", "src_summary": "A walk with Zorvane DMC above the lake.", "src_highlights": "[]",
           "src_itineraries": "Day 1: Walk 3 km to Lake Quillmere.", "country": "Laos", "duration": "1 day",
           "price_raw": "$437 for 2-3 pax", "inclusions": "Guide", "provider": "Zorvane DMC"}
# What the version 1 builder stored for RAW_ROW (rendered by the code before this change).
V1_FIGURES = "- 3 km\n- 1 day\n- $437\n- 2-3 pax\n"
V1_SHA = "dd9fa4a7382041100c97b5c9b52fc8a66fa61263dda9742d157b9754b94d5d2c"


def test_a_version_1_sheet_is_rebuilt_as_it_was_written():
    import hashlib

    from services.quality import factsheet as fs
    from services.quality.source_fanout import current_tour_render, current_tour_renders
    v1, now = current_tour_render(RAW_ROW, "1"), current_tour_render(RAW_ROW)
    assert V1_FIGURES in v1 and hashlib.sha256(v1.encode()).hexdigest() == V1_SHA
    assert "$437" not in now and "2-3 pax" not in now
    assert now.split("DO NOT USE")[1].count("Zorvane DMC") == 1 and "Zorvane" not in v1.split("DO NOT USE")[1]
    assert current_tour_renders(RAW_ROW, ["1", None, fs.BUILDER_VERSION, "1"]) == {"1": v1, "2": now}
    assert current_tour_render(RAW_ROW, "0") is None           # a version nobody can rebuild counts as changed


@pytest.mark.parametrize("builder", ["1", "2"])
def test_a_new_builder_is_no_new_fact(builder):
    from services.quality import source_fanout as sf, t2_follow as tf
    stored = sf.current_tour_render(RAW_ROW, builder)
    copy = {"version_id": "v", "tenant_id": "t", "published_tour_id": "p", "tenant_active": True,
            "status": "ai_generated", "edit_source": "ai_generated", "fs_render": stored, "fs_builder": builder}
    budget = tf.Budget(cap_usd=10.0, alert_pct=80.0, spent_usd=0.0, open_jobs=0, per_copy_usd=0.1)

    def decide(row):
        return tf.plan([copy], sf.current_tour_renders(row, [builder]), budget)[0].decision
    assert decide(RAW_ROW) == tf.UNCHANGED
    assert decide({**RAW_ROW, "inclusions": "Guide and tea"}) == tf.QUEUED


def test_the_sheet_reads_have_every_column_the_builder_reads():
    from services.jobs.t2_rewrite_job import _PT_SQL
    from services.quality import source_fanout as sf
    for column in (*RAW_ROW, "src_subtitle", "src_description", "exclusions", "group_size", "best_time_to_go"):
        assert re.search(rf"\b{column}\b", sf.RAW_ROW_SQL) and re.search(rf"\brt\.{column}\b", _PT_SQL), column


# ── the check is off only where it is not packaged ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("missing,skipped", [("services.quality", True), ("services.quality.internal_data_gate", True),
                                             ("services.quality.supplier_names", False), ("structlog", False)])
def test_a_broken_import_never_switches_the_check_off(monkeypatch, missing, skipped):
    import builtins

    from services.export import internal_data_check as check
    real = builtins.__import__

    def broken(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "services.quality" and "internal_data_gate" in (fromlist or ()):
            raise ModuleNotFoundError(f"No module named {missing!r}", name=missing)
        return real(name, globals, locals, fromlist, level)
    warned = []
    monkeypatch.setattr(check, "logger", type("L", (), {"warning": lambda self, event, **kw: warned.append(event)})())
    monkeypatch.setattr(builtins, "__import__", broken)
    if skipped:
        asyncio.run(check.guard(None, "v", "t", "approve"))
        assert warned == ["internal_data_check_not_packaged"]
    else:
        with pytest.raises(ModuleNotFoundError):
            asyncio.run(check.guard(None, "v", "t", "approve"))
