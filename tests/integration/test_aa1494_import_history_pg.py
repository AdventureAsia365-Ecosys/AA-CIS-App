"""AA-1494 — the report and the undo of one import, on real Postgres with real workbooks (the ``imports`` fixture of the
AA-1488 file: the Commit opens its own connections). Invented tours only."""
import csv
import io
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, os.path.dirname(__file__))
from test_aa1488_import_nothing_lost_pg import _hint, imports  # noqa: E402,F401  fixtures

from api.routers import admin_pipeline as ap  # noqa: E402
from services.content_workspace import sku  # noqa: E402
from services.ingestion import handler, import_undo, policy, row_checks  # noqa: E402

HEADERS = ["NAME", "SKU", "COUNTRY", "DURATION", "PROVIDER", "PRICE", "ITINERARIES"]
PLACES = ["Orrin", "Velmora", "Kavora", "Zorvane", "Tamsin", "Brindle", "Corvale", "Dunmere", "Elstow", "Farrow", "Galden",
          "Hesper", "Isolde", "Jorvik", "Keldan", "Lumira", "Morwen", "Nerys", "Ostrava", "Pelham"]
ACTS = ["weaves", "paddles", "climbs", "harvests", "sketches"]
STAFF = "11111111-1111-4111-8111-111111111494"


def _row(i, name=None, itinerary=None, sku="auto"):
    """The i-th invented tour: no two share a name or enough words to look alike."""
    p = PLACES[i % len(PLACES)]
    text = itinerary or " ".join(f"{p.lower()}{w}{i}" for w in (
        "gate", "mill", "ridge", "ford", "lantern", "orchard", "quay", "tower", "meadow", "bridge", "kiln", "harbour",
        "grove", "chapel", "bend", "falls", "steps", "market", "cellar", "dune", "ferry", "loft", "arch", "well", "yard",
        "pier", "hollow", "spring"))
    code = f"LA-LPQ-{26500 + i}" if sku == "auto" else sku
    return [name or f"{p} {ACTS[i % 5]} number {i}", code, "Laos", "3 days", "Kavora Trails Co", "410", f"Day 1 {text}."]


@pytest.fixture(autouse=True)
def _short_itineraries(monkeypatch):
    monkeypatch.setattr(row_checks.policy, "itinerary_min_words", lambda: 5)


@pytest_asyncio.fixture(autouse=True)
async def _clean(imports):  # noqa: F811
    """The database is reset per module, and the Commit really commits: each test starts without tours."""
    for table in ("gold_aa_internal.published_tours", "silver_aa_internal.generated_content",
                  "silver_aa_internal.upload_staging", "silver_aa_internal.raw_tours", "silver_aa_internal.raw_sources"):
        await imports.pool.execute(f"DELETE FROM {table}")


@pytest_asyncio.fixture
async def http(imports, monkeypatch):  # noqa: F811
    from api.routers import admin
    monkeypatch.setattr(admin, "ADMIN_SECRET", "zz")
    from api.routers.admin_pipeline import import_history
    monkeypatch.setattr(import_history, "verify_admin_secret", lambda *_a, **_k: None)
    app = FastAPI()
    from api.routers.admin_pipeline._shared import router
    app.include_router(router)
    app.state.pool = imports.pool
    headers = {"x-admin-secret": "zz", "x-admin-role": "admin", "x-admin-user-id": STAFF}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t", headers=headers) as c:
        yield c


async def _commit(imports, key, tabs=None, by=f"admin:{STAFF}"):  # noqa: F811
    return await handler.process_file("b", key, tabs=tabs, imported_by=by)


def _csv(text):
    return list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))


async def _undo(http, batch, remove=None):
    if remove is None:
        remove = (await http.get(f"/admin/upload-history/{batch}/undo-preview")).json()["remove"]
    return await http.post(f"/admin/upload-history/{batch}/undo", json={"remove": remove})


async def _tour_ids(pool, batch):
    return {r["src_name"]: r["tour_id"] for r in await pool.fetch(
        "SELECT src_name, tour_id::text FROM silver_aa_internal.raw_tours WHERE batch_id = $1::uuid", batch)}


@pytest.mark.asyncio
async def test_two_tabs_of_one_workbook_are_told_apart_with_the_person(imports, http):  # noqa: F811
    await imports.pool.execute(
        "INSERT INTO shared.admin_users (id, username, email, display_name, role) VALUES ($1::uuid, 'zz1494', "
        "'zz1494@adventure.asia', 'Zed Tester', 'admin') ON CONFLICT DO NOTHING", STAFF)
    book = imports.workbook({"Laos": [_row(0)], "Nepal": [_row(1)]}, HEADERS)
    await _commit(imports, book, ["Laos"])
    await _commit(imports, book, ["Nepal"], by=None)
    body = (await http.get("/admin/upload-history")).json()
    assert body["total"] == 2 and [s["tabs"] for s in body["sources"]] == [["Nepal"], ["Laos"]]
    assert [s["imported_by"] for s in body["sources"]] == [None, "Zed Tester"]
    assert all(s["report"] and s["undo"]["state"] == "open" for s in body["sources"])
    second = (await http.get("/admin/upload-history", params={"page": 2, "page_size": 1})).json()
    assert second["total"] == 2 and [s["tabs"] for s in second["sources"]] == [["Laos"]]
    name = book.split("_", 1)[1]
    assert (await http.get("/admin/upload-history", params={"q": name.upper()})).json()["total"] == 2
    assert (await http.get("/admin/upload-history", params={"q": "no-such-file"})).json()["total"] == 0
    later = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    assert (await http.get("/admin/upload-history", params={"since": later})).json()["total"] == 0


@pytest.mark.asyncio
async def test_the_report_has_one_line_per_row_and_the_counts_of_the_result_card(imports, http):  # noqa: F811
    await _commit(imports, imports.workbook({"Old": [_row(3, sku=None)]}, HEADERS))
    rows = [_row(0), _row(1, name='+1 day of paddling'), _row(2, itinerary="too short"), _row(3, sku="LA-LPQ-26999"),
            _row(4, sku="LA-LPQ-26500"), _row(5, name="n" * 600)]
    card = await _commit(imports, imports.workbook({"Laos": rows[:3], "Nepal": rows[3:]}, HEADERS))
    res = await http.get(f"/admin/upload-history/{card['source_id']}/report.csv")
    assert res.headers["content-type"].startswith("text/csv") and res.text.startswith("\ufeff")
    lines = _csv(res.text)
    assert list(lines[0]) == ["SKU", "Name", "Tab", "Row", "Result", "Reason", "Tour ID"]
    assert len(lines) == card["rows_parsed"] == 6
    results = [x["Result"] for x in lines]
    assert (results.count("New tour"), results.count("Duplicate Review"), results.count("Not saved")) == (
        card["tours_written"], card["tours_staged"], card["rows_dropped"]) == (3, 1, 2)
    assert [(x["Tab"], x["Row"]) for x in lines] == [("Laos", "2"), ("Laos", "3"), ("Laos", "4"), ("Nepal", "2"),
                                                     ("Nepal", "3"), ("Nepal", "4")]
    assert lines[1]["Name"].startswith("'+")                                  # shown, never run
    assert "too short" in lines[2]["Reason"] and lines[2]["SKU"] == "LA-LPQ-26502"
    assert lines[4]["SKU"] == "LA-LPQ-26500" and "another tour has it" in lines[4]["Reason"]
    ids = await _tour_ids(imports.pool, card["source_id"])
    assert {x["Tour ID"] for x in lines if x["Tour ID"]} == set(ids.values()) and lines[3]["Tour ID"] == ""
    said = " ".join(v for x in lines for k, v in x.items() if k != "Tour ID")  # a random tour id may hold the digits
    assert "Kavora Trails Co" not in res.text and "410" not in said           # no supplier, no price

    item = (await imports.staged(card["source_id"]))[0]                       # decided later: the tour id joins its line
    made = await ap.decide_staging(item["staging_id"], ap.DecideRequest(decision="create_new"), imports.request,
                                   x_admin_secret="x", x_admin_user_id=None)
    after = _csv((await http.get(f"/admin/upload-history/{card['source_id']}/report.csv")).text)
    assert after[3]["Tour ID"] == made["new_tour_id"] and after[3]["Result"] == "Duplicate Review"


@pytest.mark.asyncio
async def test_undo_removes_17_of_20_names_the_3_and_the_file_can_be_imported_again(imports, http):  # noqa: F811
    from api.routers.admin_pipeline.tour_detail import record_raw_revision
    pool, book = imports.pool, imports.workbook({"Laos": [_row(i) for i in range(20)]}, HEADERS)
    card = await _commit(imports, book)
    batch = card["source_id"]
    assert card["tours_written"] == 20
    ids = await _tour_ids(pool, batch)
    edited = sorted(ids)[:3]
    async with pool.acquire() as c, c.transaction():
        for name in edited:
            await record_raw_revision(c, ids[name], source="staff_edit", before={"duration": "3 days"},
                                      after={"duration": "4 days"}, actor="admin:zz", reason=None)
    seen = (await http.get(f"/admin/upload-history/{batch}/undo-preview")).json()
    assert seen["remove"] == 17 and sorted(k["src_name"] for k in seen["kept"]) == edited
    assert {k["reason"] for k in seen["kept"]} == {"edited"}
    live = "SELECT count(*) FROM silver_aa_internal.raw_tours WHERE source_status = 'active'"
    assert await pool.fetchval(live) == 20                                    # the count came first, nothing was written

    stale = await _undo(http, batch, remove=20)
    assert stale.status_code == 409 and stale.headers["x-error-code"] == "changed" and await pool.fetchval(live) == 20
    done = (await _undo(http, batch)).json()
    assert done["removed"] == 17 and sorted(k["src_name"] for k in done["kept"]) == edited
    assert await pool.fetchval(live) == 3

    audit = await pool.fetchrow("SELECT actor, details::text AS d FROM acp_shared.audit_log WHERE action = 'tour_import.undone' "
                                "AND resource_id = $1", batch)
    details = json.loads(audit["d"])
    assert audit["actor"] == f"admin:{STAFF}" and details["removed"] == len(details["removed_tour_ids"]) == 17
    assert {k["tour_id"] for k in details["kept"]} == {ids[n] for n in edited}
    row = (await http.get("/admin/upload-history")).json()["sources"][0]
    assert row["undo"] == {**row["undo"], "state": "undone", "removed": 17, "kept": 3}
    again = await _undo(http, batch, remove=0)
    assert again.status_code == 409 and again.headers["x-error-code"] == "undone"
    report = _csv((await http.get(f"/admin/upload-history/{batch}/report.csv")).text)
    assert len(report) == 20 and sum("undone" in x["Reason"] for x in report) == 17

    # the same file: the preview lets it in, the 17 are new tours again, the 3 that stayed wait against their live tour
    assert (await imports.preview(book))["ready_count"] == 17
    second = await _commit(imports, book)
    assert (second["status"], second["tours_written"], second["tours_staged"]) == ("done", 17, 3)


@pytest.mark.asyncio
async def test_each_reason_keeps_its_tour(imports, http):  # noqa: F811
    pool = imports.pool
    old = await _commit(imports, imports.workbook({"Old": [_row(9)]}, HEADERS))
    old_id = next(iter((await _tour_ids(pool, old["source_id"])).values()))
    card = await _commit(imports, imports.workbook({"Laos": [_row(i) for i in range(10)]}, HEADERS))
    batch, names = card["source_id"], {i: _row(i)[0] for i in range(10)}
    ids = await _tour_ids(pool, batch)
    item = (await imports.staged(batch))[0]
    replaced = await ap.decide_staging(item["staging_id"], ap.DecideRequest(decision="replace"), imports.request,
                                       x_admin_secret="x", x_admin_user_id=None)
    tenant = "00000000-0000-0000-0000-000000000001"
    await pool.execute("INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, status) "
                       "VALUES ($1::uuid, $2::uuid, 1, 'draft')", ids[names[0]], tenant)
    await pool.execute("INSERT INTO shared.job (kind, payload, status) VALUES ('s1_rewrite', $1::jsonb, 'queued')",
                       json.dumps({"tour_id": ids[names[1]]}))
    await pool.execute("INSERT INTO shared.job (kind, payload, status) VALUES ('s1_batch_ingest', $1::jsonb, 'queued')",
                       json.dumps({"tour_ids": [ids[names[2]]]}))
    await sku.set_one(pool, ids[names[3]], "LA-LPQ-26777", reason="checked by hand", actor=f"admin:{STAFF}")
    await pool.execute("UPDATE silver_aa_internal.raw_tours SET source_status = 'trashed', deleted_at = now(), "
                       "deleted_by = 'admin' WHERE tour_id = $1::uuid", ids[names[4]])
    text = await pool.fetchval("INSERT INTO silver_aa_internal.generated_content (tour_id, tenant_id, version_num, status) "
                               "VALUES ($1::uuid, $2::uuid, 1, 'draft') RETURNING id", ids[names[5]], tenant)
    await pool.execute("INSERT INTO gold_aa_internal.published_tours (tour_id, tenant_id, generated_content_id, aa_name, "
                       "master_status) VALUES ($1::uuid, $2::uuid, $3, 'Zz', 'inactive')", ids[names[5]], tenant, text)
    await _commit(imports, imports.workbook({"More": [_row(6, sku="LA-LPQ-26888")]}, HEADERS))      # waits against 6
    seen = (await http.get(f"/admin/upload-history/{batch}/undo-preview")).json()
    assert {k["src_name"]: k["reason"] for k in seen["kept"]} == {
        names[0]: "rewritten", names[1]: "rewritten", names[2]: "rewritten", names[3]: "edited", names[4]: "deleted",
        names[5]: "published", names[6]: "waiting", names[9]: "replaced"}
    link = next(k for k in seen["kept"] if k["reason"] == "replaced")
    assert (link["tour_id"], link["previous_tour_id"]) == (replaced["new_tour_id"], old_id)
    assert seen["remove"] == 2 and (await _undo(http, batch)).json()["removed"] == 2
    gone = await pool.fetch("SELECT src_name FROM silver_aa_internal.raw_tours WHERE deleted_by = 'import_undo'")
    assert {r["src_name"] for r in gone} == {names[7], names[8]}


@pytest.mark.asyncio
async def test_waiting_rows_leave_duplicate_review(imports, http):  # noqa: F811
    await _commit(imports, imports.workbook({"Old": [_row(1)]}, HEADERS))
    card = await _commit(imports, imports.workbook({"Laos": [_row(0), _row(1)]}, HEADERS))
    batch = card["source_id"]
    assert (await http.get(f"/admin/upload-history/{batch}/undo-preview")).json()["waiting"] == 1
    assert (await _undo(http, batch)).json()["waiting_dropped"] == 1
    assert await imports.staged(batch) == []
    report = _csv((await http.get(f"/admin/upload-history/{batch}/report.csv")).text)
    assert [x["Result"] for x in report] == ["New tour", "Duplicate Review"] and "undone" in report[1]["Reason"]


@pytest.mark.asyncio
async def test_the_report_does_not_say_the_undo_dropped_a_row_a_person_decided(imports, http):  # noqa: F811
    await _commit(imports, imports.workbook({"Old": [_row(1), _row(2), _row(3)]}, HEADERS))
    card = await _commit(imports, imports.workbook({"Laos": [_row(i) for i in range(4)]}, HEADERS))
    batch = card["source_id"]
    waiting = {r["name"]: r["id"] for r in await imports.pool.fetch(
        "SELECT id::text, parsed_payload->>'src_name' AS name FROM silver_aa_internal.upload_staging "
        "WHERE batch_id = $1::uuid", batch)}
    for i, decision in ((1, "bypass"), (2, "merge")):
        await ap.decide_staging(waiting[_row(i)[0]], ap.DecideRequest(decision=decision, reason="checked by hand"),
                                imports.request, x_admin_secret="x", x_admin_user_id=None)
    assert (await _undo(http, batch)).json()["waiting_dropped"] == 1
    report = _csv((await http.get(f"/admin/upload-history/{batch}/report.csv")).text)
    assert [x["Result"] for x in report] == ["New tour"] + ["Duplicate Review"] * 3
    assert ["undone" in x["Reason"] for x in report] == [True, False, False, True]
    assert "waiting_rows" not in (await http.get("/admin/upload-history")).text


@pytest.mark.asyncio
async def test_a_tab_name_with_spaces_around_it_joins_its_tours(imports, http):  # noqa: F811
    """The line has the tab as the workbook has it, the tour has it trimmed: every tour with a SKU looked edited."""
    tab = " Lao's \"é, "
    await _commit(imports, imports.workbook({"Old": [_row(2), _row(3)]}, HEADERS))
    card = await _commit(imports, imports.workbook({tab: [_row(i) for i in range(4)]}, HEADERS))
    batch = card["source_id"]
    waiting = {r["name"]: r["id"] for r in await imports.pool.fetch(
        "SELECT id::text, parsed_payload->>'src_name' AS name FROM silver_aa_internal.upload_staging "
        "WHERE batch_id = $1::uuid", batch)}
    await ap.decide_staging(waiting[_row(2)[0]], ap.DecideRequest(decision="keep_both", reason="checked by hand"),
                            imports.request, x_admin_secret="x", x_admin_user_id=None)
    kept = (await _tour_ids(imports.pool, batch))[_row(2)[0]]
    preview = (await http.get(f"/admin/upload-history/{batch}/undo-preview")).json()
    assert (preview["remove"], preview["waiting"]) == (2, 1)
    assert [(k["tour_id"], k["reason"]) for k in preview["kept"]] == [(kept, "replaced")]
    assert (await _undo(http, batch)).json()["removed"] == 2
    report = _csv((await http.get(f"/admin/upload-history/{batch}/report.csv")).text)
    assert ["undone" in x["Reason"] for x in report] == [True, True, False, True]
    assert report[2]["Tour ID"] == kept


@pytest.mark.asyncio
async def test_a_sku_a_person_took_away_or_gave_back_keeps_the_tour(imports, http):  # noqa: F811
    """A tour the import saved without its SKU (another tour has it) is untouched; the same SKU given by a person later
    is an edit, although it equals the sheet."""
    pool, who = imports.pool, {"reason": "checked by hand", "actor": f"admin:{STAFF}"}
    shared = _row(0)[1]
    first = await _commit(imports, imports.workbook({"Old": [_row(9, sku=shared)]}, HEADERS))
    holder = next(iter((await _tour_ids(pool, first["source_id"])).values()))
    card = await _commit(imports, imports.workbook({"Laos": [_row(0), _row(1), _row(2)]}, HEADERS))
    batch, ids = card["source_id"], await _tour_ids(pool, card["source_id"])
    assert len(card["sku_refused"]) == 1
    look = f"/admin/upload-history/{batch}/undo-preview"
    assert (await http.get(look)).json()["remove"] == 3
    await sku.set_one(pool, holder, "LA-LPQ-26999", **who)
    await sku.set_one(pool, ids[_row(0)[0]], shared, **who)
    await sku.set_one(pool, ids[_row(1)[0]], None, **who)
    seen = (await http.get(look)).json()
    assert {k["src_name"]: k["reason"] for k in seen["kept"]} == {_row(0)[0]: "edited", _row(1)[0]: "edited"}
    assert (await _undo(http, batch)).json()["removed"] == 1


@pytest.mark.asyncio
async def test_a_deleted_tour_is_still_offered_for_restore(imports, http):  # noqa: F811
    """Only the undo's own tours are forgotten: a tour a person deleted is matched as before (AA-986)."""
    card = await _commit(imports, imports.workbook({"Laos": [_row(0)]}, HEADERS))
    await imports.pool.execute("UPDATE silver_aa_internal.raw_tours SET source_status = 'trashed', deleted_at = now(), "
                               "deleted_by = NULL WHERE batch_id = $1::uuid", card["source_id"])
    out = await imports.preview(imports.workbook({"Laos": [_row(0), _row(1)]}, HEADERS))
    assert (out["ready_count"], out["review_count"]) == (1, 1)


@pytest.mark.asyncio
async def test_an_old_import_and_a_late_undo_are_refused(imports, http, monkeypatch):  # noqa: F811
    card = await _commit(imports, imports.workbook({"Laos": [_row(0)]}, HEADERS))
    batch = card["source_id"]
    await imports.pool.execute("UPDATE silver_aa_internal.raw_sources SET parsed_at = now() - interval '31 days'")

    async def code():
        a = await http.get(f"/admin/upload-history/{batch}/undo-preview")
        b = await _undo(http, batch, remove=1)
        assert a.status_code == b.status_code == 409 and a.headers["x-error-code"] == b.headers["x-error-code"]
        assert (await http.get("/admin/upload-history")).json()["sources"][0]["undo"]["state"] == a.headers["x-error-code"]
        return a.headers["x-error-code"]

    assert await code() == "expired"
    monkeypatch.setattr(policy, "undo_days", lambda: 0)
    assert await code() == "off"
    await imports.pool.execute("UPDATE shared.pipeline_runs SET ingest_details = ingest_details - 'rows' - 'tabs'")
    assert await code() == "not_recorded"
    assert (await http.get(f"/admin/upload-history/{batch}/report.csv")).status_code == 409
    assert (await http.get(f"/admin/upload-history/{uuid.uuid4()}/report.csv")).status_code == 404
    assert (await _undo(http, uuid.uuid4(), remove=1)).status_code == 404


@pytest.mark.asyncio
async def test_a_failed_undo_changes_nothing(imports, http, monkeypatch):  # noqa: F811
    card = await _commit(imports, imports.workbook({"Laos": [_row(0)]}, HEADERS))

    async def broken(*_a, **_k):
        raise HTTPException(status_code=503, detail="audit is down")

    monkeypatch.setattr("services.acp_shared.audit_log.write_audit_log", broken)
    assert (await _undo(http, card["source_id"])).status_code == 503
    assert await imports.pool.fetchval("SELECT source_status::text FROM silver_aa_internal.raw_tours") == "active"
    assert import_undo.REASONS[0] == "replaced"
