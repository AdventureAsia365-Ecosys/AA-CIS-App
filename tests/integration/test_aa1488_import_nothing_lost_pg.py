"""AA-1488 — nothing is lost silently at import, on real Postgres and a real workbook: each test failed before the fix.

The Commit (services/ingestion/handler.py process_file) opens its own connections and commits; the database is reset per
module (conftest). S3 and the Jev gates are replaced. Invented tours only."""
import asyncio
import os
import sys
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import asyncpg
import pytest
import pytest_asyncio
from openpyxl import Workbook

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from services.ingestion import handler, row_checks  # noqa: E402

DSN = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
HEADERS = ["NAME", "COUNTRY", "DURATION", "PROVIDER", "PRICE", "ITINERARIES"]
RIDGE = "Day 1 arrive orchard village welcome supper. Day 2 climb granite ridge viewpoint picnic. Day 3 canoe home."
SHORE = "Day 1 meet harbour pilot lighthouse stroll. Day 2 sail coral islets snorkel. Day 3 market breakfast farewell."


def _tour(name, country="Laos", itinerary=RIDGE, provider="Kavora Trails Co", duration="3 days"):
    return [name, country, duration, provider, "410", itinerary]


@pytest_asyncio.fixture
async def imports(monkeypatch, tmp_path):
    """run(tabs of the workbook, chosen tabs) = the Commit; ``preview`` = the dry run of the same file."""
    from api.routers import admin_pipeline
    from services.ingestion import jev_gates

    async def none(rows, *_a, **_k):
        return [jev_gates.RowVerdict() for _ in rows]

    monkeypatch.setattr(jev_gates, "assess_rows", none)
    monkeypatch.setattr(jev_gates, "assess_rows_standalone", none)
    monkeypatch.setattr(handler, "get_database_url", lambda: DSN)
    files = {}
    s3 = MagicMock()
    s3.head_object.side_effect = lambda Bucket, Key: {"ContentLength": len(files[Key])}
    s3.download_fileobj.side_effect = lambda _b, key, out: (out.write(files[key]), out.flush())
    monkeypatch.setattr(handler, "_s3", lambda: s3)
    monkeypatch.setattr(admin_pipeline, "_boto3", MagicMock(client=MagicMock(return_value=s3)))
    monkeypatch.setattr(admin_pipeline, "verify_admin_secret", lambda *_a, **_k: None)
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=2)
    # The replayed schema lacks the column and its unique index (_replay_guard.py, 123); Dev has both (123 + 281).
    await pool.execute("ALTER TABLE silver_aa_internal.raw_sources ADD COLUMN IF NOT EXISTS file_hash varchar(64)")
    await pool.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_raw_sources_file_hash ON silver_aa_internal.raw_sources "
                       "(file_hash) WHERE file_hash IS NOT NULL")
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool)))

    def workbook(sheets, headers=HEADERS):
        wb = Workbook()
        wb.remove(wb.active)
        for title, rows in sheets.items():
            ws = wb.create_sheet(title)
            for r in [headers, *rows]:
                ws.append(r)
        path = tmp_path / f"{uuid.uuid4()}.xlsx"
        wb.save(path)
        key = f"raw-inbox/t/{uuid.uuid4()}_{path.name}"
        files[key] = path.read_bytes()
        return key

    def again(key):
        files[new := f"raw-inbox/t/{uuid.uuid4()}_other-name.xlsx"] = files[key]
        return new

    async def commit(key, tabs=None):
        return await handler.process_file("b", key, tabs=tabs)

    async def preview(key, tabs=None, **kw):
        return await admin_pipeline.ingest_s3(
            admin_pipeline.IngestS3Request(s3_key=key, bucket="b", dry_run=True, tabs=tabs, **kw), request,
            x_admin_secret="x")

    async def staged(batch_id):
        return (await admin_pipeline.list_upload_staging(batch_id, request, x_admin_secret="x"))["items"]

    yield SimpleNamespace(workbook=workbook, again=again, commit=commit, preview=preview, staged=staged, pool=pool,
                          request=request)
    await pool.close()


async def _names(pool):
    return [r["src_name"] for r in await pool.fetch("SELECT src_name FROM silver_aa_internal.raw_tours")]


@pytest.fixture(autouse=True)
def _hint(monkeypatch):
    from api.routers.admin_pipeline import uploads
    monkeypatch.setattr(uploads, "hold_for_approval_of", lambda _r: False)


@pytest.mark.asyncio
async def test_a_near_duplicate_and_a_renamed_copy_wait_in_duplicate_review(imports):
    await imports.commit(imports.workbook({"A": [_tour("Orrin Granite Trek")]}))
    key = imports.workbook({"A": [_tour("Orrin Granite Trek!"), _tour("Hidden Orchard Climb"),
                                  _tour("Velmora Ascent", provider="Kavora Trails Limited"),
                                  _tour("Harbour Light Sail", itinerary=SHORE)]})
    plan = await imports.preview(key)
    assert (plan["ready_count"], plan["review_count"], plan["blocked_count"]) == (1, 3, 0)
    done = await imports.commit(key)
    assert (done["tours_written"], done["tours_staged"], done["rows_dropped"]) == (1, 3, 0)
    items = await imports.staged(done["source_id"])
    assert [i["incoming"]["src_name"] for i in items] == ["Orrin Granite Trek!", "Hidden Orchard Climb", "Velmora Ascent"]
    assert {i["existing"]["src_name"] for i in items} == {"Orrin Granite Trek"}
    assert all(i["matched_other_name"] for i in items) and items[2]["matched_other_provider"]
    assert all(i["twice_in_file"] for i in items)
    assert not {"Hidden Orchard Climb", "Velmora Ascent"} & set(await _names(imports.pool))


@pytest.mark.asyncio
async def test_one_workbook_is_committed_tab_by_tab(imports):
    sheets = {"North": [_tour("Pale Cedar Walk", itinerary="Day 1 cedar grove lanterns fireflies. Day 2 valley bridge tea.")],
              "South": [_tour("Amber Dune Ride", itinerary="Day 1 saddle up amber dunes. Day 2 desert stars camp.")]}
    key = imports.workbook(sheets)
    north = await imports.commit(key, ["North"])
    assert north["tours_written"] == 1
    assert (await imports.preview(imports.again(key), ["South"]))["status"] == "parsed"
    south = await imports.commit(imports.again(key), ["South"])
    assert (south["status"], south["tours_written"]) == ("done", 1)
    # the same tab again: refused by the preview and by Commit alike, whatever the file is called now
    plan = await imports.preview(imports.again(key), ["South"])
    assert (plan["status"], plan["reason"]) == ("blocked", "duplicate_file_hash")
    assert [t["name"] for t in plan["tabs"]] == ["North", "South"]
    assert (await imports.commit(imports.again(key), ["South"]))["status"] == "skipped_duplicate"


@pytest.mark.asyncio
async def test_a_failed_commit_leaves_nothing_and_does_not_block_a_retry(imports, monkeypatch):
    first = imports.workbook({"A": [_tour("Copper Mill Path", itinerary="Day 1 copper mill sluice path otters.")]})
    await imports.commit(first)
    key = imports.workbook({"A": [_tour("Copper Mill Path", itinerary="Day 1 rewritten mill path herons."),
                                  _tour("Lantern Reed Boat", itinerary="Day 1 reed boat lantern festival drums.")]})
    details = handler._write_ingest_details

    async def broken(*_a, **_k):
        raise RuntimeError("the connection was lost")

    monkeypatch.setattr(handler, "_write_ingest_details", broken)
    with pytest.raises(RuntimeError):
        await imports.commit(key)
    assert "Lantern Reed Boat" not in await _names(imports.pool)
    run = await imports.pool.fetchrow("SELECT status, error_message, batch_id FROM shared.pipeline_runs WHERE "
                                      "s3_source_path = $1", key)
    assert (run["status"], run["error_message"]) == ("ingest_failed", "the connection was lost")
    assert await imports.staged(str(run["batch_id"])) == []
    monkeypatch.setattr(handler, "_write_ingest_details", details)
    done = await imports.commit(key)
    assert (done["status"], done["tours_written"], done["tours_staged"]) == ("done", 1, 1)


@pytest.mark.asyncio
async def test_a_source_row_an_older_failed_import_left_is_released(imports):
    key = imports.workbook({"A": [_tour("Saltmarsh Loop", itinerary="Day 1 saltmarsh boardwalk curlews tide.")]})
    first = await imports.commit(key)
    await imports.pool.execute("UPDATE shared.pipeline_runs SET status = 'ingest_failed' WHERE batch_id = $1::uuid",
                               first["source_id"])
    assert (await imports.preview(key))["status"] == "parsed"
    assert (await imports.commit(key))["status"] == "done"


@pytest.mark.asyncio
async def test_two_rows_of_one_tour_are_marked_twice_in_this_file(imports):
    itin = "Day 1 basalt cove kayaks seals. Day 2 fern gully rope bridge."
    await imports.commit(imports.workbook({"A": [_tour("Basalt Cove Paddle", itinerary=itin)]}))
    fresh = "Day 1 windmill hamlet bicycles. Day 2 pottery barn clay kiln."
    key = imports.workbook({"A": [
        _tour("Basalt Cove Paddle", itinerary="Day 1 new cove text alpha."),
        _tour("Basalt Cove Paddle", itinerary="Day 1 other cove words beta gamma."),
        _tour("Windmill Clay Days", itinerary=fresh),
        _tour("Windmill Clay Days", country="Cambodia", itinerary="Day 1 riverside clay studio Cambodia edition."),
        _tour("Quiet Fern Alone", itinerary="Day 1 solitary mossy hermitage bells.")]})
    plan = await imports.preview(key)
    assert [(r["reason"], r["twice_in_file"]) for r in plan["review_tours"]] == [
        ("duplicate_tour", True), ("duplicate_tour", True), ("duplicate_in_file", True)]
    done = await imports.commit(key)
    assert (done["tours_written"], done["tours_staged"], done["rows_dropped"]) == (2, 3, 0)
    items = await imports.staged(done["source_id"])
    assert [i["twice_in_file"] for i in items] == [True, True, True]
    assert items[2]["existing"]["src_name"] == "Windmill Clay Days"      # held against the row written before it


@pytest.mark.asyncio
@pytest.mark.parametrize("tour,copy,copy_first", [("Teal Heron Marsh", "Heron Dusk Days", False),
                                                  ("Rust Barn Orchard", "Orchard Cider Days", True)])
async def test_a_renamed_copy_of_a_rewritten_tour_never_becomes_a_second_tour(imports, tour, copy, copy_first):
    """The new content of a tour in CIS and the same content under another name, in one workbook, in both orders."""
    await imports.commit(imports.workbook({"A": [_tour(tour, itinerary=f"Day 1 first {tour} wording.")]}))
    text = f"Day 1 {tour} rewritten sunrise. Day 2 {tour} thatched barns kettle."
    rows = [_tour(tour, itinerary=text), _tour(copy, itinerary=text)]
    key = imports.workbook({"A": rows[::-1] if copy_first else rows})
    plan = await imports.preview(key)
    assert (plan["ready_count"], [r["twice_in_file"] for r in plan["review_tours"]]) == (0, [True, True])
    done = await imports.commit(key)
    assert (done["tours_written"], done["tours_staged"]) == (0, 2)
    items = await imports.staged(done["source_id"])
    assert {i["existing"]["src_name"] for i in items} == {tour}
    assert all(i["twice_in_file"] for i in items)
    assert copy not in await _names(imports.pool)


@pytest.mark.asyncio
async def test_the_preview_covers_every_row_and_commit_names_each_skipped_row(imports, monkeypatch):
    # a row only the database refuses: the check that finds the length before the save (AA-1490) is out of the way
    monkeypatch.setitem(row_checks.COLUMN_LIMITS, "src_name", 10_000)
    words = ("amber", "birch", "cobalt", "dahlia", "ember", "fennel", "garnet", "hazel")
    rows = [_tour(f"Route {w} {v}", itinerary=f"Day 1 {w} {v} quay. Day 2 {v} {w} mill {w}{v}.")
            for w in words for v in words if w != v]                      # 56 tours, more than the old default of 50
    rows.append(_tour("Row Without Text", itinerary=None))
    rows.append(_tour("N" * 501, itinerary="Day 1 overlong name plateau zephyr."))
    key = imports.workbook({"Plan": rows})
    plan = await imports.preview(key, max_tours=50)
    assert (plan["tours_found"], plan["tours_checked"]) == (58, 58)
    done = await imports.commit(key)
    assert plan["ready_count"] == done["tours_written"] + done["rows_failed"]
    assert plan["review_count"] == done["tours_staged"]
    assert [(x["source_tab"], x["source_row_from"], x["reason"]) for x in done["skipped"]] == [
        ("Plan", 58, "empty_itinerary"), ("Plan", 59, "insert_failed")]
    assert "too long" in done["skipped"][1]["message"]
    kept = await imports.pool.fetchval("SELECT ingest_details->'skipped' FROM shared.pipeline_runs "
                                       "WHERE batch_id = $1::uuid", done["source_id"])
    assert "Row Without Text" in kept


@pytest.mark.asyncio
async def test_rows_nobody_decided_can_be_opened_again(imports):
    from api.routers import admin_pipeline
    itin = "Day 1 juniper terrace bakery. Day 2 slate quarry echo songs."
    await imports.commit(imports.workbook({"A": [_tour("Juniper Echo", itinerary=itin)]}))
    done = await imports.commit(imports.workbook({"A": [_tour("Juniper Echo", itinerary=itin + " Day 3 rest.")]}))
    waiting = await admin_pipeline.list_waiting_staging(imports.request, x_admin_secret="x")
    entry = next(i for i in waiting["imports"] if i["batch_id"] == done["source_id"])
    assert entry["waiting"] == 1 and entry["filename"].endswith(".xlsx")
    assert waiting["total"] >= 1


@pytest.mark.asyncio
async def test_two_saves_of_one_file_at_once_import_it_once(imports):
    key = imports.workbook({"A": [_tour("Willow Weir Punt", itinerary="Day 1 willow weir punting dragonflies.")]})
    out = await asyncio.gather(imports.commit(key), imports.commit(key))
    assert sorted(r["status"] for r in out) == ["done", "skipped_duplicate"]
    assert (await _names(imports.pool)).count("Willow Weir Punt") == 1


@pytest.mark.asyncio
async def test_a_row_like_an_older_version_is_held_against_the_live_one(imports):
    old = "Day 1 sundial plaza murals tram. Day 2 observatory hill planets."
    first = await imports.commit(imports.workbook({"A": [_tour("Sundial Stars", itinerary=old)]}))
    old_id = await imports.pool.fetchval("UPDATE silver_aa_internal.raw_tours SET source_status = 'superseded' "
                                         "WHERE batch_id = $1::uuid RETURNING tour_id", first["source_id"])
    live = await imports.pool.fetchval(
        "INSERT INTO silver_aa_internal.raw_tours (tenant_id, batch_id, src_name, country, provider, src_itineraries, "
        "source_group_id, source_version) SELECT tenant_id, batch_id, 'Sundial Nights', country, provider, "
        "'Day 1 wholly rewritten telescope evening.', source_group_id, 2 FROM silver_aa_internal.raw_tours "
        "WHERE tour_id = $1 RETURNING tour_id::text", old_id)
    done = await imports.commit(imports.workbook({"A": [_tour("Planet Tram", itinerary=old)]}))
    assert [i["matched_tour_id"] for i in await imports.staged(done["source_id"])] == [live]


@pytest.fixture(autouse=True)
def _short_itineraries_are_enough(monkeypatch):
    """The rows here have one-line itineraries; the least number of words is tested in test_aa1490_row_checks.py."""
    monkeypatch.setattr("services.ingestion.policy.itinerary_min_words", lambda: 0)
