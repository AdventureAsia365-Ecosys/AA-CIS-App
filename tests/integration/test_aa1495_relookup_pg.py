"""AA-1495 — refused place names looked up again, against real Postgres: the report writes nothing, a confirm puts back
only the report's names, a name refused by the rule of today waits until a stop near it is located, the log keeps what
each name was, and a whole pass with a fake map search links the places and nights. Places whose point is far from
their hint are asked again and move only on evidence. The settings are checked too.
Invented country, towns and tours; rows tagged and removed at the end; no call."""
import glob
import json
import os
import sys
import uuid

import asyncpg
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
from _audit_cleanup import delete_audit_rows  # noqa: E402

from services.places import geocoder as gc  # noqa: E402
from services.places import geomatch, hint_recheck, known_join, locate, lookup_detail, pipeline, policy  # noqa: E402
from services.places import relookup, store, validity  # noqa: E402
from services.places.names import name_norm  # noqa: E402
from shared import settings  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
MIGRATIONS = [glob.glob(os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations", f"*_aa1495_{n}.sql"))[0]
              for n in ("place_lookup_settings", "hint_conflict_setting")]       # the number is given at ship


@pytest_asyncio.fixture
async def env():
    tag = "zr" + uuid.uuid4().hex[:8]
    country, source, tour = f"Quillmark {tag}", f"src-{tag}", str(uuid.uuid4())
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=4)

    async def town(name, lat, lng):
        return await pool.fetchval(
            """INSERT INTO shared.destinations (name, country, lat, lng, located_by, geo_status, geo_precision,
                                                name_norm, locality_norm, geocoder_meta)
               VALUES ($1, $2, $3, $4, 'geoapify', 'ok', 'point', $5, '', '{"result_type": "city"}'::jsonb)
               RETURNING id::text""", name, country, lat, lng, name_norm(name))

    async def name(n, error="unconfirmed_by_geocoder", status="unknown"):
        await pool.execute(
            """INSERT INTO geo.place_name (name_norm, country_norm, locality_norm, display_name, country, status, tries,
                                           last_error, next_retry_at)
               VALUES ($1, $2, '', $3, $4, $5, 2, $6, now() + interval '1 day')""",
            name_norm(n), name_norm(country), n, country, status, error)

    async def place(day, n, src=source):
        cid = str(uuid.uuid4())
        await pool.execute(
            """INSERT INTO geo.tour_place (component_id, source_id, tour_id, day_index, name, name_norm, country,
                   country_norm, locality_norm, activity, intensity_level, season_months, duration_hint,
                   text_extract, text_hash, atom_ids)
               VALUES ($1::uuid, $2, $3::uuid, $4, $5, $6, $7, $8, '', 'cultural_heritage', 'leisurely',
                       '{}', 'half_day', $5, $5, '{}')""",
            cid, src, tour, day, n, name_norm(n), country, name_norm(country))
        return cid

    async def night(day, n, dest=None):
        await pool.execute(
            """INSERT INTO geo.tour_day (source_id, day_index, tour_id, title, overnight_place, anchor_place, anchor_norm,
                   anchor_country_norm, anchor_locality_norm, overnight_destination_id, places, extracted_by,
                   is_transit_day)
               VALUES ($1, $2, $3::uuid, 'Day', $4, $4, $5, $6, '', $7::uuid, '{}', 'rule', false)""",
            source, day, tour, n, name_norm(n), name_norm(country), dest)

    async def status(n):
        return await pool.fetchrow("SELECT status, destination_id::text AS d, last_error, tries FROM geo.place_name "
                                   "WHERE name_norm = $1 AND country_norm = $2", name_norm(n), name_norm(country))

    async def finished(report):
        return await pool.fetchval(
            "INSERT INTO shared.job (kind, status, payload, result, created_by, finished_at) VALUES ('place_relocate', "
            "'succeeded', '{\"mode\": \"relookup\"}'::jsonb, $1::jsonb, $2, now()) RETURNING id::text",
            json.dumps(report), source)

    before = {r["id"] for r in await pool.fetch("SELECT id FROM shared.job WHERE kind = 'place_geocode'")}
    yield {"pool": pool, "country": country, "source": source, "tour": tour, "town": town, "name": name,
           "place": place, "night": night, "status": status, "finished": finished}
    try:
        async with pool.acquire() as c:
            await c.execute("DELETE FROM geo.tour_place WHERE source_id LIKE $1", source + "%")
            await c.execute("DELETE FROM geo.tour_day WHERE source_id = $1", source)
            await c.execute("DELETE FROM geo.place_name WHERE country_norm = $1", name_norm(country))
            await c.execute("DELETE FROM shared.destinations WHERE country = $1", country)
            await c.execute("DELETE FROM shared.job WHERE created_by = $1", source)
            await c.execute("DELETE FROM shared.job WHERE kind = 'place_geocode' AND payload ->> 'reason' = 'relookup' "
                            "AND NOT (id = ANY($1::uuid[]))", list(before))
        await delete_audit_rows(pool, "resource_id LIKE $1", f"relookup:{country}:%")
        await delete_audit_rows(pool, "details ->> 'country' = $1", country)
    finally:
        await pool.close()


def _sel(e, **kw):
    return relookup.selection(**{"country": e["country"], "tour_ids": None, "include": None, "again": False, **kw})


@pytest.mark.asyncio
async def test_report_then_confirm_then_nothing_left(env):
    e = env
    await e["night"](1, "Veldmoor", await e["town"]("Veldmoor", 10.0, 50.0))
    for n, err, st in (("Ostrand", "unconfirmed_by_geocoder:strict=kind", "unknown"), ("Brack", "unknown_to_model", "unknown"),
                       ("ger camp", "non_place:generic", "unknown"), ("Hidden Bay", "unconfirmed_by_geocoder", "suspect"),
                       ("Kelda", "outside_country_bbox", "unknown"), ("Gone", "unconfirmed_by_geocoder", "unknown")):
        await e["name"](n, err, st)
        if n != "Gone":                     # no tour has it any more
            await e["place"](2, n)
    await e["night"](9, "Brack")
    jobs = "SELECT count(*) FROM shared.job WHERE kind = 'place_geocode'"
    n_jobs = await e["pool"].fetchval(jobs)

    rep = await relookup.run(e["pool"], sel=_sel(e), confirm=False)
    assert sorted((r["name"], r["reason"], r["uses"], r["route"]) for r in rep["rows"]) == [
        ("Brack", "unknown_to_model", 2, True), ("Kelda", "outside_country_bbox", 1, True),
        ("Ostrand", "unconfirmed_by_geocoder", 1, True)]
    assert (rep["names"], rep["uses"], rep["tours"], rep["with_route"], rep["capped"]) == (3, 4, 1, 3, 0)
    assert rep["by_reason"] == {"unconfirmed_by_geocoder": 1, "unknown_to_model": 1, "other": 1}
    assert rep["estimate"]["model_calls"] == 1 and rep["estimate"]["geoapify_credits_max"] == 18
    assert (await e["status"]("Ostrand"))["status"] == "unknown" and await e["pool"].fetchval(jobs) == n_jobs
    one = await relookup.run(e["pool"], sel=_sel(e, include=["unconfirmed"]), confirm=False)
    assert [r["name"] for r in one["rows"]] == ["Ostrand"]

    job = await e["finished"](rep)
    await e["name"]("Later")                # came after the report
    await e["place"](2, "Later")
    wrong = await relookup.run(e["pool"], sel=_sel(e, again=True), confirm=True, dry_run_job=job)
    assert wrong["status"] == "refused_no_report"
    done = await relookup.run(e["pool"], sel=_sel(e), confirm=True, dry_run_job=job, actor="admin:t", job_id="j1")
    assert (done["names"], done["not_written"]) == (3, 0) and done["geocode_job"]
    got = {n: (await e["status"](n))["status"] for n in ("Ostrand", "Brack", "Later", "ger camp", "Hidden Bay", "Kelda", "Gone")}
    assert got == {"Ostrand": "pending", "Brack": "pending", "Later": "unknown", "ger camp": "unknown",
                   "Hidden Bay": "suspect", "Kelda": "pending", "Gone": "unknown"}
    assert (await e["status"]("Ostrand"))["tries"] == 0
    log = await e["pool"].fetch("SELECT details FROM acp_shared.audit_log WHERE resource_id = $1 AND action = $2",
                                f"relookup:{e['country']}:j1", relookup.AUDIT_ACTION)
    assert {n["name"]: n["was"] for r in log for n in json.loads(r["details"])["names"]} == {
        "Ostrand": {"status": "unknown", "last_error": "unconfirmed_by_geocoder:strict=kind", "tries": 2},
        "Brack": {"status": "unknown", "last_error": "unknown_to_model", "tries": 2},
        "Kelda": {"status": "unknown", "last_error": "outside_country_bbox", "tries": 2}}

    # refused again meanwhile: the same confirm does not pay for it twice
    async with e["pool"].acquire() as c:
        await store.mark_name(c, (name_norm("Ostrand"), name_norm(e["country"]), ""), error="unconfirmed_by_geocoder",
                              final=True)
    again = await relookup.run(e["pool"], sel=_sel(e), confirm=True, dry_run_job=job, actor="admin:t", job_id="j2")
    assert (again["names"], again["not_written"]) == (0, 3)


@pytest.mark.asyncio
async def test_the_confirm_finds_its_report_by_mode(env):
    from fastapi import HTTPException
    e = env
    rep = await relookup.run(e["pool"], sel=_sel(e), confirm=False)
    job = await e["finished"](rep)
    kw = {"mode": relookup.MODE, "rule_version": relookup.RULE_VERSION}
    async with e["pool"].acquire() as c:
        assert await known_join.report_to_confirm(c, None, selection=_sel(e), **kw) == job
        with pytest.raises(HTTPException):
            await known_join.report_to_confirm(c, None, selection=_sel(e, again=True), **kw)


class _Map:
    """A fake map search: {name: (lat, lng)} are cities; everything else is not found."""
    name, calls_external, cost_per_request, requests = "geoapify", True, 0.0, 0

    def __init__(self, known, country):
        self.known, self.country, self.asked = known, country, []

    async def confirm(self, name, lat, lng, _country, *, routes=(), **kw):
        self.asked.append((name, kw.get("town_search"), kw.get("partial_route")))
        if name not in self.known:
            return gc.Unconfirmed({"seen": [{"name": name, "type": "county", "why": "type"}]})
        return gc.Confirmed(*self.known[name], self.country, None, "geoapify", {"result_type": "city"})


@pytest.mark.asyncio
async def test_a_whole_pass_links_places_and_nights_and_the_rest_waits(env, monkeypatch):
    e, pool = env, env["pool"]
    real = store.due_names

    async def only_ours(conn, _limit):
        return [r for r in await real(conn, 5000) if r["country"] == e["country"]]

    async def no_outliers(*_a):
        return 0, []
    monkeypatch.setattr(store, "due_names", only_ours)
    monkeypatch.setattr(pipeline, "apply_outlier_rule", no_outliers)
    # the invented country has no polygon: the country guards are tested elsewhere
    monkeypatch.setattr(locate.guards, "point_ok", lambda *_a: None)
    monkeypatch.setattr(locate.guards, "lenient_country", lambda _t: e["country"])
    monkeypatch.setattr(locate.guards, "same_country", lambda _a, _b: True)
    for n in ("Ostrand", "Brack"):
        await e["name"](n)
    cid = await e["place"](1, "Ostrand")
    await e["night"](1, "Ostrand")
    await e["place"](2, "Brack")

    async def generate(_system, _user):
        return json.dumps({"Ostrand": [11.0, 51.0, "X", "Ostrand"], "Brack": [11.1, 51.0, "X", "Brack"]})

    async def one_pass(job_id):
        rep = await relookup.run(pool, sel=_sel(e), confirm=False)
        if rep["names"]:
            await relookup.run(pool, sel=_sel(e), confirm=True, dry_run_job=await e["finished"](rep), job_id=job_id)
        fake = _Map({"Ostrand": (11.0, 51.0)}, e["country"])
        return rep, await pipeline.geocode_pending(pool, generate, fake, limit=10), fake

    rep, out, fake = await one_pass("p1")
    assert (rep["names"], out["resolved"], out["unknown"]) == (2, 1, 1)
    assert set(fake.asked) == {("Ostrand", True, True), ("Brack", True, True)}
    dest = (await e["status"]("Ostrand"))["d"]
    assert dest and await pool.fetchval("SELECT destination_id::text FROM geo.tour_place WHERE component_id = $1::uuid",
                                        cid) == dest
    assert await pool.fetchval("SELECT overnight_destination_id::text FROM geo.tour_day WHERE source_id = $1",
                               e["source"]) == dest
    brack = await e["status"]("Brack")
    assert (brack["status"], brack["last_error"].split(";")[0]) == (
        "unknown", f"unconfirmed_by_geocoder:v={relookup.RULE_VERSION}")
    # Ostrand is a stop next to Brack now: asked once more, then not again until the route changes
    rep, _, fake = await one_pass("p2")
    assert [r["name"] for r in rep["rows"]] == ["Brack"] and fake.asked
    rep, _, fake = await one_pass("p3")
    assert (rep["names"], rep["already_looked_up"]["names"], fake.asked) == (0, 1, [])
    forced = await relookup.run(pool, sel=_sel(e, again=True), confirm=False)
    assert [r["name"] for r in forced["rows"]] == ["Brack"]

    # the name is in the work queue with its reason
    async with pool.acquire() as c:
        rows = [dict(r) for r in await c.fetch(validity.UNLOCATED_SQL, [e["source"]])]
    base = {"country": e["country"], "source_id": e["source"], "tour_id": e["tour"], "title": "T"}
    (item,) = validity.not_located_items(base, rows)
    assert (item.reason, item.names, item.day) == ("place_not_confirmed", ["Brack"], 2)
    assert item.detail == "The map search found: Brack (district) has the name but is not the place itself."


@pytest.mark.asyncio
@pytest.mark.parametrize("answer,bad,stored,words", [
    ([60.0, 51.0, "X"], "outside_country_polygon", "outside_country_polygon", "The lookup put this place outside"),
    ([60.0, 51.0, "Nowhere at all"], None, "unknown_country:Nowhere at all", "The lookup gave a country that could not"),
    (None, None, "missing_in_answer", "The lookup gave no usable answer")])
async def test_a_name_asked_again_that_ends_in_another_reason_stays_in_reach(env, monkeypatch, answer, bad, stored,
                                                                             words):
    e, pool = env, env["pool"]
    real = store.due_names

    async def only_ours(conn, _limit):
        return [r for r in await real(conn, 5000) if r["country"] == e["country"]]
    monkeypatch.setattr(store, "due_names", only_ours)
    monkeypatch.setattr(locate.guards, "point_ok", lambda *_a: bad)
    if stored.startswith("outside"):
        monkeypatch.setattr(locate.guards, "lenient_country", lambda _t: e["country"])
    await e["name"]("Ostrand")
    await e["place"](1, "Ostrand")

    async def generate(_system, _user):
        return json.dumps({"Ostrand": answer} if answer else {"Somewhere": None})
    rep = await relookup.run(pool, sel=_sel(e), confirm=False)
    await relookup.run(pool, sel=_sel(e), confirm=True, dry_run_job=await e["finished"](rep), job_id="o1")
    for _ in range(3):           # three tries, one a day
        await pool.execute("UPDATE geo.place_name SET next_retry_at = now() WHERE country_norm = $1",
                           name_norm(e["country"]))
        await pipeline.geocode_pending(pool, generate, _Map({}, e["country"]), limit=10)
    row = await e["status"]("Ostrand")
    assert (row["status"], row["last_error"], row["d"]) == ("unknown", stored, None)

    async with pool.acquire() as c:
        rows = [dict(r) for r in await c.fetch(validity.UNLOCATED_SQL, [e["source"]])]
    (item,) = validity.not_located_items({"country": e["country"], "source_id": e["source"], "tour_id": e["tour"],
                                          "title": "T"}, rows)
    assert (item.reason, item.names) == ("place_not_confirmed", ["Ostrand"]) and item.detail.startswith(words)
    for sel in (_sel(e), _sel(e, include=["other"])):
        assert [r["name"] for r in (await relookup.run(pool, sel=sel, confirm=False))["rows"]] == ["Ostrand"]


@pytest.mark.asyncio
async def test_tours_select_their_own_names_and_the_cap_leaves_the_rest(env, monkeypatch):
    e = env
    for n in ("Ostrand", "Brack", "Kelda"):
        await e["name"](n)
    await e["place"](1, "Ostrand")
    await e["place"](1, "Brack")
    await e["place"](1, "Kelda", e["source"] + "-other")
    dead = str(uuid.uuid4())

    async def live(_conn, ids):
        return [{"tour_id": e["tour"], "source_id": e["source"]}] if e["tour"] in ids else []
    monkeypatch.setattr(store, "live_tours_by_ids", live)
    sel = _sel(e, country=None, tour_ids=[e["tour"], dead])
    rep = await relookup.run(e["pool"], sel=sel, confirm=False)
    assert [r["name"] for r in rep["rows"]] == ["Ostrand", "Brack"] and rep["skipped"] == [dead]

    async def one():
        return 1
    monkeypatch.setattr(policy, "relookup_max_names", one)
    rep = await relookup.run(e["pool"], sel=sel, confirm=False)
    assert ([r["name"] for r in rep["rows"]], rep["capped"]) == (["Ostrand"], 1)
    async with e["pool"].acquire() as conn:     # asked and refused without a stamp: behind the one still waiting
        await conn.execute("UPDATE geo.place_name SET last_error = 'outside_country_polygon', updated_at = now() "
                           "WHERE display_name = 'Ostrand' AND country = $1", e["country"])
    rep = await relookup.run(e["pool"], sel=sel, confirm=False)
    assert [r["name"] for r in rep["rows"]] == ["Brack"]


@pytest.mark.asyncio
async def test_a_night_in_a_town_accepted_on_a_partial_route_is_read_for_the_queue(env):
    e = env
    velmora, kelda = await e["town"]("Velmora", 10.0, 50.0), await e["town"]("Kelda", 11.0, 50.0)
    await e["night"](1, "Velmora", velmora)
    await e["night"](2, "Kelda", kelda)
    async with e["pool"].acquire() as conn:
        await conn.execute("UPDATE shared.destinations SET review_reason = 'partial_route' WHERE id = $1::uuid", velmora)
        rows = [dict(r) for r in await conn.fetch(validity.PARTIAL_ROUTE_NIGHTS_SQL, [e["source"]])]
    (item,) = validity.partial_route_items({"country": e["country"], "source_id": e["source"], "tour_id": e["tour"],
                                            "title": "T"}, rows)
    assert (item.reason, item.day, item.names, item.destination_ids) == ("partial_route", 1, ["Velmora"], [velmora])


@pytest.mark.asyncio
async def test_again_above_the_cap_moves_on_to_the_names_that_waited_longest(env, monkeypatch):
    e = env
    refused = f"{locate.REASON_UNCONFIRMED}:{lookup_detail.build(())}"
    for i, n in enumerate(("Brack", "Kelda", "Ostrand"), start=1):
        await e["name"](n)
        await e["place"](i, n)
    async with e["pool"].acquire() as conn:
        for n, error, days in (("brack", refused, 1), ("kelda", refused, 3), ("ostrand", "unknown_to_model", 0)):
            await conn.execute("UPDATE geo.place_name SET last_error = $2, updated_at = now() - make_interval(days => $3) "
                               "WHERE name_norm = $1 AND country_norm = $4", n, error, days, name_norm(e["country"]))

    async def two():
        return 2
    monkeypatch.setattr(policy, "relookup_max_names", two)
    rep = await relookup.run(e["pool"], sel=_sel(e, again=True), confirm=False)
    assert ([r["name"] for r in rep["rows"]], rep["capped"]) == (["Ostrand", "Kelda"], 1)
    assert [r["name"] for r in (await relookup.run(e["pool"], sel=_sel(e), confirm=False))["rows"]] == ["Ostrand"]


# ── places whose point and hint disagree ────────────────────────────────────────────────────────────────────────────

class _Known(_Map):
    """The map search of today: the town is where the hint says; nothing else has an answer."""
    async def confirm(self, name, lat, lng, country, **kw):
        res = await super().confirm(name, lat, lng, country, **kw)
        return res if isinstance(res, gc.Unconfirmed) else gc.Confirmed(
            res.lat, res.lng, res.country, None, "geoapify", {"result_type": "city", "choice": geomatch.HINT_AGREES})


@pytest.mark.asyncio
async def test_a_place_far_from_its_hint_moves_only_on_evidence(env, monkeypatch):
    e, pool = env, env["pool"]

    async def no_outliers(*_a):
        return 0, []
    monkeypatch.setattr(pipeline, "apply_outlier_rule", no_outliers)
    monkeypatch.setattr(locate.guards, "point_ok", lambda *_a: None)
    monkeypatch.setattr(locate.guards, "lenient_country", lambda _t: e["country"])
    monkeypatch.setattr(locate.guards, "same_country", lambda _a, _b: True)
    ids = {"Ostrand": await e["town"]("Ostrand", 12.0, 50.0), "Kelda": await e["town"]("Kelda", 13.5, 50.0),
           "Ostrand Fort": await e["town"]("Ostrand Fort", 12.0, 50.0), "Velmora Palace": await e["town"]("Velmora Palace", 13.5, 50.1),
           "Unused": await e["town"]("Unused", 12.0, 50.0)}
    for n, meta in (("Ostrand", {"hint": [10.0, 50.0], "result_type": "suburb"}), ("Unused", {"hint": [10.0, 50.0]}),
                    ("Ostrand Fort", {"hint": [10.02, 50.0], "town": "Ostrand", "outcome": "town_fallback"}),
                    ("Velmora Palace", {"hint": [13.5, 51.0]})):
        await pool.execute("UPDATE shared.destinations SET geocoder_meta = geocoder_meta || $2::jsonb WHERE id = $1::uuid",
                           ids[n], json.dumps(meta))
    for n in ("Ostrand", "Ostrand Fort", "Velmora Palace"):      # the names the lookup resolved to them
        await e["name"](n, None, "pending")
        await pool.execute("UPDATE geo.place_name SET status = 'resolved', destination_id = $3::uuid WHERE name_norm = $1 "
                           "AND country_norm = $2", name_norm(n), name_norm(e["country"]), ids[n])
    await e["night"](1, "Ostrand", ids["Ostrand"])
    await e["night"](3, "Kelda", ids["Kelda"])
    for day, n in ((1, "Ostrand Fort"), (3, "Velmora Palace")):
        await pool.execute("UPDATE geo.tour_place SET destination_id = $2::uuid WHERE component_id = $1::uuid",
                           await e["place"](day, n), ids[n])

    async def rows():
        return {r["name"]: (r["lat"], r["lng"], r["geo_status"], r["geo_precision"], json.loads(r["m"])) for r in await pool.fetch(
            "SELECT name, lat, lng, geo_status, geo_precision, geocoder_meta::text AS m FROM shared.destinations "
            "WHERE country = $1", e["country"])}
    was = await rows()

    plain = await relookup.run(pool, sel=_sel(e), confirm=False)
    assert (plain["places"], plain["place_rows"]) == (0, [])            # only when named
    sel = _sel(e, include=["far_from_hint"])
    rep = await relookup.run(pool, sel=sel, confirm=False)
    assert sorted((r["name"], r["km"], r["uses"], r["town_area"]) for r in rep["place_rows"]) == [
        ("Ostrand", 222, 1, False), ("Ostrand Fort", 220, 1, True), ("Velmora Palace", 97, 1, False)]
    assert (rep["names"], rep["places"], rep["estimate"]["model_calls"], rep["estimate"]["geoapify_credits_max"]) == (
        0, 3, 0, 3 + 5 + 2)
    assert await rows() == was

    job = await e["finished"](rep)
    done = await relookup.run(pool, sel=sel, confirm=True, dry_run_job=job, actor="admin:t", job_id="h1")
    assert (done["places"], done["places_not_written"]) == (3, 0) and done["geocode_job"]
    queued = await rows()
    assert {n: v[:4] for n, v in queued.items()} == {n: v[:4] for n, v in was.items()}      # still in use, unmoved
    fake = _Known({"Ostrand": (10.0, 50.0)}, e["country"])
    out = await hint_recheck.run_queued(pool, fake, limit=50, job_id="g1")
    assert (out["done"], out["moved"], out["kept"], out["failed"]) == (3, 2, 1, 0)
    now = await rows()
    assert now["Ostrand"][:2] == (10.0, 50.0) and now["Ostrand"][4]["hint_recheck"]["why"] == "town_agrees"
    # the town went first, so its fort is judged on the route of today
    assert now["Ostrand Fort"][:2] == (10.0, 50.0) and now["Ostrand Fort"][4]["hint_recheck"]["why"] == "old_off_route"
    assert now["Velmora Palace"][:4] == was["Velmora Palace"][:4]       # nothing said the point is wrong
    assert now["Velmora Palace"][4]["hint_recheck"]["state"] == "kept" and now["Unused"] == was["Unused"]

    log = {d["name"]: d for d in (json.loads(r["details"]) for r in await pool.fetch(
        "SELECT details FROM acp_shared.audit_log WHERE action = $1 AND details ->> 'country' = $2",
        hint_recheck.AUDIT_MOVE, e["country"]))}
    assert set(log) == {"Ostrand", "Ostrand Fort"}
    assert (log["Ostrand"]["was"]["lat"], log["Ostrand"]["was"]["geocoder_meta"]) == (12.0, was["Ostrand"][4])
    marked = await pool.fetchval("SELECT details FROM acp_shared.audit_log WHERE resource_id = $1 AND action = $2",
                                 f"relookup:{e['country']}:h1", relookup.AUDIT_ACTION)
    assert {p["name"]: p["was"]["lat"] for p in json.loads(marked)["places"]} == {
        "Ostrand": 12.0, "Ostrand Fort": 12.0, "Velmora Palace": 13.5}

    # the same confirm again pays nothing, and the kept place waits until its route changes
    again = await relookup.run(pool, sel=sel, confirm=True, dry_run_job=job, actor="admin:t", job_id="h2")
    assert (again["places"], again["places_not_written"]) == (0, 3)
    assert await hint_recheck.run_queued(pool, fake, limit=50) == {}
    rep = await relookup.run(pool, sel=sel, confirm=False)
    assert (rep["places"], rep["places_already_looked_up"]) == (0, 1)
    forced = await relookup.run(pool, sel=_sel(e, include=["far_from_hint"], again=True), confirm=False)
    assert [r["name"] for r in forced["place_rows"]] == ["Velmora Palace"]


@pytest.mark.asyncio
async def test_a_kept_site_waits_also_when_its_night_was_kept(env, monkeypatch):
    """The night is far from its own hint too: the report must read the site's route with that night in it, as the run
    did, or the site is paid again in every round."""
    e, pool = env, env["pool"]
    monkeypatch.setattr(locate.guards, "point_ok", lambda *_a: None)
    ids = {"Kelda": await e["town"]("Kelda", 13.5, 50.0), "Velmora Palace": await e["town"]("Velmora Palace", 13.5, 50.1)}
    for n, d in ids.items():
        await pool.execute("UPDATE shared.destinations SET geocoder_meta = geocoder_meta || $2::jsonb WHERE id = $1::uuid",
                           d, json.dumps({"hint": [13.5, 51.0]}))
        await e["name"](n, None, "pending")
        await pool.execute("UPDATE geo.place_name SET status = 'resolved', destination_id = $3::uuid WHERE name_norm = $1 "
                           "AND country_norm = $2", name_norm(n), name_norm(e["country"]), d)
    await e["night"](3, "Kelda", ids["Kelda"])
    await pool.execute("UPDATE geo.tour_place SET destination_id = $2::uuid WHERE component_id = $1::uuid",
                       await e["place"](3, "Velmora Palace"), ids["Velmora Palace"])
    sel = _sel(e, include=["far_from_hint"])
    rep = await relookup.run(pool, sel=sel, confirm=False)
    assert {r["name"]: r["route"] for r in rep["place_rows"]} == {"Kelda": False, "Velmora Palace": True}
    done = await relookup.run(pool, sel=sel, confirm=True, dry_run_job=await e["finished"](rep), actor="admin:t", job_id="k1")
    assert done["places"] == 2
    out = await hint_recheck.run_queued(pool, _Map({}, e["country"]), limit=50, job_id="k2")
    assert (out["done"], out["kept"]) == (2, 2)
    rep = await relookup.run(pool, sel=sel, confirm=False)
    assert (rep["places"], rep["places_already_looked_up"]) == (0, 2)


@pytest.mark.asyncio
async def test_a_credit_stop_leaves_the_rest_marked(env, monkeypatch):
    e, pool = env, env["pool"]
    d = await e["town"]("Ostrand", 12.0, 50.0)
    await pool.execute("UPDATE shared.destinations SET geocoder_meta = geocoder_meta || $2::jsonb WHERE id = $1::uuid", d,
                       json.dumps({"hint": [10.0, 50.0], "hint_recheck": {"state": "queued"}}))
    monkeypatch.setattr(locate.guards, "point_ok", lambda *_a: None)

    class Stopped(_Map):
        async def confirm(self, *_a, **_k):
            raise gc.CreditLimitReached("daily credits")
    out = await hint_recheck.run_queued(pool, Stopped({}, e["country"]), limit=50)
    assert out["stopped_credit_limit"] and out["done"] == 0
    async with pool.acquire() as c:
        assert await hint_recheck.queued_due(c) == 1


@pytest.mark.asyncio
async def test_a_night_far_from_its_hint_is_read_for_the_queue(env):
    e = env
    d = await e["town"]("Ostrand", 12.0, 50.0)
    await e["night"](2, "Ostrand", d)
    async with e["pool"].acquire() as c:
        await c.execute("UPDATE shared.destinations SET geocoder_meta = geocoder_meta || '{\"hint\": [10.0, 50.0]}'::jsonb "
                        "WHERE id = $1::uuid", d)
        rows = [dict(r) for r in await c.fetch(validity.FAR_NIGHTS_SQL, [e["source"]], 30)]
        assert await c.fetch(validity.FAR_NIGHTS_SQL, [e["source"]], 300) == []
    (item,) = validity.far_from_hint_items({"country": e["country"], "source_id": e["source"], "tour_id": e["tour"],
                                            "title": "T"}, rows, 30)
    assert (item.reason, item.day, item.point, item.hint, item.km) == ("far_from_hint", 2, [12.0, 50.0], [10.0, 50.0], 222)


# ── the settings migration ──────────────────────────────────────────────────────────────────────────────────────────

INS = ("INSERT INTO shared.setting_value (key, value, version, proposed_by, reason, evidence_ref) "
       "VALUES ($1, $2::jsonb, 1, 'admin:zz-a', 'zz test: a reason of at least twenty characters', NULL) RETURNING id")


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


@pytest.mark.asyncio
async def test_the_settings_rows_are_the_compiled_defaults(conn):
    rows = {r["key"]: r for r in await conn.fetch(
        "SELECT key, default_value::text AS d, min_value::int AS lo, max_value::int AS hi, label, enforced, approval, "
        "shared.setting_guide_complete(guide) AS guided FROM shared.setting_definition WHERE key = ANY($1::text[])",
        list(policy.SEEDED))}
    assert {k: json.loads(r["d"]) for k, r in rows.items()} == policy.SEEDED
    for k, r in rows.items():
        d = settings.definition(k)
        assert (r["lo"], r["hi"], r["label"]) == (d.min_value, d.max_value, d.label)
        assert r["guided"] and r["enforced"] and r["approval"] == "single"
    for key, value in ((policy.RELOOKUP_MAX_NAMES_KEY, "0"), (policy.RELOOKUP_MAX_NAMES_KEY, "2001"),
                       (policy.RELOOKUP_MAX_TOURS_KEY, "501")):
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            async with conn.transaction():
                await conn.fetchval(INS, key, value)
    assert await conn.fetchval(INS, policy.TOWN_SEARCH_KEY, "false") is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("path", MIGRATIONS, ids=["lookup", "hint"])
async def test_registered_and_rerun_changes_nothing(conn, path):
    version = os.path.basename(path).split("_aa1495_")[0]
    registered = f"SELECT count(*) AS n FROM shared.schema_versions WHERE version = '{version}'"
    definitions = "SELECT count(*) AS n FROM shared.setting_definition"
    body = open(path, encoding="utf-8").read().replace("BEGIN;", "", 1).rsplit("COMMIT;", 1)[0]
    before = await conn.fetchval(definitions)
    await conn.execute(body)
    assert await conn.fetchval(definitions) == before and await conn.fetchval(registered) == 1
