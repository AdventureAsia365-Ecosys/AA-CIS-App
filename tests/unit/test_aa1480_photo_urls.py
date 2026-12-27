"""AA-1480 slice 2b — services/photos/urls.py builds every public photo URL of CIS, and a reject empties the CDN copies.

- With the host ``cis_api`` (the default) each builder gives byte for byte what the code before this slice gave (the
  old expressions are frozen in this file) and no photo row is read.
- With ``cdn`` the rule of the SQL function shared.photo_public_url holds (compared on Postgres in
  tests/integration/test_aa1480_photo_url_parity_pg.py); PHOTO_CDN_BASE=off and an unreadable setting force cis_api.
- No other module of CIS writes a photo URL.
- The invalidation is inert without PHOTO_CDN_DISTRIBUTION_ID and never fails a reject.
Invented names only."""
import ast
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import asyncpg
import pytest
from fastapi import BackgroundTasks

from api.routers import admin_photo_folders, admin_photos, admin_place_cover, v1_tours
from services.catalog_http import mapping
from services.content_workspace import images
from services.photos import cdn_invalidation as CI
from services.photos import reject_tag as RT
from services.photos import place_cover, policy, tour_cover
from services.photos import urls as U

ROOT = Path(__file__).resolve().parents[2]
P1, P2 = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
SHA = "0123456789ab" + "0" * 52
API, CDN = "https://api.example.test", "https://img.example.test"
ROW = {"id": P1, "s3_key_large": "photos/laos/zz_A-1-1600.webp", "s3_key_medium": None,
       "s3_key_small": "photos/laos/zz_A-1-600.webp", "sha256": SHA}
CDN_LARGE = f"{CDN}/laos/zz_A-1-1600.webp?v=0123456789ab"
CDN_SMALL = f"{CDN}/laos/zz_A-1-600.webp?v=0123456789ab"


@pytest.fixture(autouse=True)
def hosts(monkeypatch):
    monkeypatch.setenv("PUBLIC_API_BASE", API)
    monkeypatch.setenv("PHOTO_CDN_BASE", CDN)
    monkeypatch.delenv("PHOTO_CDN_DISTRIBUTION_ID", raising=False)


@pytest.fixture
def cdn(monkeypatch):
    async def host():
        return "cdn"
    monkeypatch.setattr(policy, "public_host", host)


class Db:
    """Answers the builder's row read; ``answers``: SQL -> rows of the caller's own statements."""

    def __init__(self, answers=None, rows=(ROW,)):
        self.answers, self.rows, self.reads = answers or {}, rows, []

    async def fetch(self, sql, *args):
        if sql == U.ROWS_SQL:
            self.reads.append(args[0])
            return [r for r in self.rows if r["id"] in args[0]]
        return self.answers[sql]

    async def fetchrow(self, sql, *args):
        return self.answers[sql]


def run(coro):
    return asyncio.run(coro)


# ── before / after: the expressions of the code before this slice ─────────────────────────────────────────────────
def old_url(photo_id, size="small"):
    return f"{API}/content/photos/{photo_id}?size={size}"


def _admin_row(photo_id, has_file):
    return {"id": photo_id, "country": "Laos", "error": None, "has_file": has_file,
            "synced_at": datetime(2026, 12, 1, tzinfo=timezone.utc)}


def _tour_cover_db():
    return Db({tour_cover.TOUR_SQL: {"tour_id": P2, "src_name": "Lantern walk", "country": "Laos",
                                     "entry_origin": "sheet"},
               tour_cover.COVER_SQL: {"photo_id": P2, "path": f"/content/photos/{P1}"},
               tour_cover.PHOTOS_SQL: [_cover_photo(P1, True), _cover_photo(P2, False)]})


def _cover_photo(photo_id, has_small):
    return {"photo_id": photo_id, "file_name": "a.jpg", "place_label": None, "photo_kind": None, "chosen": False,
            "served": True, "has_small": has_small}


def _place_cover_db():
    return Db({place_cover.PLACE_SQL: {"destination_id": P2, "name": "Torvane", "country": "Laos",
                                       "duplicate_of": None, "cover_image_url": old_url(P1, "large"),
                                       "chosen_photo_id": None, "chosen_by": None, "chosen_at": None},
               place_cover.COVER_SQL: {"photo_id": P2, "path": f"/content/photos/{P1}"},
               place_cover.PHOTOS_SQL: [_cover_photo(P1, True), _cover_photo(P2, False)]})


def _listed_place(stored):
    return {"destination_id": P2, "name": "Torvane", "country": "Laos", "photos": 2, "cover_image_url": stored,
            "chosen_photo_id": None, "chosen_by": None, "chosen_at": None, "total": 1}


def _pool_row(path):
    return {"id": P2, "activity_codes": ["trekking"], "intensity_rank": 1, "cover_photo_path": path}


def test_admin_list_is_unchanged():
    db = Db()
    built = run(U.load(db, [P1, P2]))
    for has_file in (True, False):
        want = {"id": P1, "country": "Laos", "error": None, "has_file": has_file,
                "synced_at": "2026-12-01T00:00:00+00:00", "tour_id": None, "destination_id": None,
                "url_small": old_url(P1) if has_file else None,
                "url_large": old_url(P1, "large") if has_file else None}
        assert json.dumps(admin_photos._photo(_admin_row(P1, has_file), built)) == json.dumps(want)
    assert db.reads == []


def test_sample_thumbnails_are_unchanged():
    db = Db()
    got = run(U.with_samples(db, [{"country": "Laos", "sample": [P1, P2], "photos": 2}, {"sample": None}]))
    assert json.dumps(got) == json.dumps([{"country": "Laos", "sample": [old_url(P1), old_url(P2)], "photos": 2},
                                          {"sample": []}])
    assert db.reads == []


def test_cover_pickers_are_unchanged():
    for describe, db in ((tour_cover.describe, _tour_cover_db()), (place_cover.describe, _place_cover_db())):
        got = run(describe(db, P2))
        assert json.dumps(got["cover"]) == json.dumps({"photo_id": P2, "url": old_url(P1)})
        assert [p["url_small"] for p in got["photos"]] == [old_url(P1), None]
        assert db.reads == []
        assert json.dumps(run(describe(db, P2, base=API))) == json.dumps(got)


def test_the_covers_list_is_unchanged():
    db = Db({admin_place_cover.LIST_SQL: [_listed_place(s) for s in (old_url(P1, "large"), None, f"{CDN}/typed.jpg")]})
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=db)))
    got = run(admin_place_cover.place_covers(request, country=None, q=None, chosen=False, page=1, page_size=50))
    assert [p["cover_url_small"] for p in got["places"]] == [old_url(P1), None, None]
    assert db.reads == []


def test_hand_made_tour_picks_are_unchanged():
    assert json.dumps(images.urls(P1)) == json.dumps(
        {"path": f"/content/photos/{P1}", "url_small": old_url(P1), "url_large": old_url(P1, "large")})


def test_the_agency_pool_is_unchanged():
    db = Db()
    paths = [f"/content/photos/{P1}", None, "nope"]
    got = run(U.fill_covers(db, [v1_tours._pool_facets(_pool_row(p)) for p in paths]))
    want = [{"id": P2, "activities": ["trekking"], "intensity": "easy", "cover_image_url": small,
             "cover_image_large_url": large} for small, large in ((old_url(P1), old_url(P1, "large")), (None, None),
                                                                  (None, None))]
    assert json.dumps(got) == json.dumps(want) and db.reads == []


def _tour(photos, **kw):
    return mapping.tour_body({"source_id": P2, "title": "Lantern walk", "country": "Laos", "duration_days": 1},
                             photos=photos, photo_base=API, **kw)


VIEW_PHOTOS = [{"photo_id": P1, "path": f"/content/photos/{P1}", "place_label": "Bay", "position": 1},
               {"photo_id": P2, "path": f"/content/photos/{P1}", "place_label": "Copy", "position": 2}]


def test_the_catalog_http_tour_is_unchanged():
    plain, named = _tour(VIEW_PHOTOS), _tour([{**p, "url_large": CDN_LARGE} for p in VIEW_PHOTOS], photo_host="cis_api")
    assert plain["photos"] == [{"url": old_url(P1, "large"), "alt": "Bay"}]
    assert json.dumps(plain) == json.dumps(named)


# ── the host cdn ──────────────────────────────────────────────────────────────────────────────────────────────────
def test_cdn_urls_and_their_fallbacks(cdn):
    built = run(U.load(Db(), [P1, P2]))
    assert (built.url(P1, "large"), built.url(P1, "medium"), built.url(P1)) == (CDN_LARGE, CDN_LARGE, CDN_SMALL)
    assert built.url(P1, "original") is None
    assert built.url(P2, "large") == old_url(P2, "large")          # no row (rejected, removed): the route answers 404
    for key in (None, "", "elsewhere/a.webp", "photos/laos/a b.webp", "photos/laos/a.webp\n"):
        assert U.photo_url({**ROW, "s3_key_small": key}, "small", host="cdn") == old_url(P1)


def test_every_builder_follows_the_cdn_host(cdn):
    assert run(U.with_samples(Db(), [{"sample": [P1]}])) == [{"sample": [CDN_SMALL]}]
    for describe, db in ((tour_cover.describe, _tour_cover_db()), (place_cover.describe, _place_cover_db())):
        got = run(describe(db, P2))
        assert got["cover"]["url"] == CDN_SMALL and got["photos"][0]["url_small"] == CDN_SMALL
    built = run(U.load(Db(), [old_url(P1, "large")]))
    assert built.of_stored_cover(old_url(P1, "large")) == CDN_SMALL
    assert built.of_stored_cover(f"{CDN}/typed.jpg") is None
    row, = run(U.fill_covers(Db(), [v1_tours._pool_facets(_pool_row(f"/content/photos/{P1}"))]))
    assert (row["cover_image_url"], row["cover_image_large_url"]) == (CDN_SMALL, CDN_LARGE)
    assert images.urls(P1, built) == {"path": f"/content/photos/{P1}", "url_small": CDN_SMALL, "url_large": CDN_LARGE}
    assert _tour([{**p, "url_large": CDN_LARGE} for p in VIEW_PHOTOS], photo_host="cdn")["photos"] == [
        {"url": CDN_LARGE, "alt": "Bay"}]


def test_cdn_off_and_unreadable_setting_force_the_cis_route(cdn, monkeypatch):
    assert run(U.host_in_force()) == "cdn"
    monkeypatch.setenv("PHOTO_CDN_BASE", "off")
    db = Db()
    assert run(U.load(db, [P1])).url(P1) == old_url(P1) and db.reads == []
    monkeypatch.setenv("PHOTO_CDN_BASE", CDN)

    async def broken():
        raise RuntimeError("zz")
    monkeypatch.setattr(policy, "public_host", broken)
    assert run(U.host_in_force()) == "cis_api"


def test_an_unreadable_library_keeps_the_route_urls(cdn):
    class Broken:
        async def fetch(self, sql, *args):
            raise RuntimeError("zz")
    assert run(U.load(Broken(), [P1])).url(P1) == old_url(P1)


# ── one builder ───────────────────────────────────────────────────────────────────────────────────────────────────
# urls.py builds; sync.py writes the stored covers (their identity, not an answer); the tour sync check reads them.
MAY_NAME_THE_ROUTE = {"services/photos/urls.py", "services/photos/sync.py", "services/tour_sync/checks/photos.py"}


def _names_the_route(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    return any(isinstance(n, ast.Constant) and isinstance(n.value, str) and "/content/photos/" in n.value
               and id(n) not in docs for n in ast.walk(tree))


def test_no_other_module_builds_a_photo_url():
    found = {str(p.relative_to(ROOT)) for d in ("api", "services", "shared") for p in (ROOT / d).rglob("*.py")
             if "content/photos/" in p.read_text(encoding="utf-8") and _names_the_route(p)}
    assert found == MAY_NAME_THE_ROUTE, "build photo URLs with services/photos/urls.py"


# ── a reject empties the CDN copies ───────────────────────────────────────────────────────────────────────────────
class Cf:
    def __init__(self, error=None):
        self.calls, self.error = [], error

    def create_invalidation(self, **kw):
        if self.error:
            raise self.error
        self.calls.append(kw)
        return {"Invalidation": {"Id": "IZZ"}}


def test_invalidation_paths():
    assert CI.paths(["photos/laos/zz_A-1-1600.webp", "photos/laos/zz_A-1-600.webp", "photos/laos/zz_A-1-orig.jpg",
                     "elsewhere/zz-1.webp", "photos/loose.webp", "photos//x-1.webp", "photos/laos/nodash"]) == [
        "/laos/zz_A-1-*"]
    many = [f"photos/{slug}/zz{n}-600.webp" for slug in ("laos", "nepal") for n in range(CI.MAX_WILDCARDS)]
    assert CI.paths(many) == ["/laos/*", "/nepal/*"]
    folders = [f"photos/zz{n:02d}/zz-600.webp" for n in range(CI.MAX_WILDCARDS + 1)]
    assert len(CI.paths(folders[1:])) == CI.MAX_WILDCARDS             # CloudFront refuses a longer list as a whole
    assert CI.paths(folders) == ["/*"]
    assert CI.paths([*many, *(f"photos/zz{n:02d}/zz-600.webp" for n in range(CI.MAX_WILDCARDS))]) == ["/*"]


def test_invalidate_sends_the_paths_and_raises_what_cloudfront_raises():
    cf = Cf()
    assert run(CI.invalidate("EZZ", ["photos/laos/zz-600.webp"], cf=cf)) == "IZZ"
    assert cf.calls[0]["DistributionId"] == "EZZ"
    assert cf.calls[0]["InvalidationBatch"]["Paths"] == {"Quantity": 1, "Items": ["/laos/zz-*"]}
    assert run(CI.invalidate("EZZ", ["elsewhere/zz-1.webp"], cf=cf)) is None and len(cf.calls) == 1
    with pytest.raises(RuntimeError):
        run(CI.invalidate("EZZ", ["photos/laos/zz-600.webp"], cf=Cf(RuntimeError("AccessDenied"))))


class Tx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class RejectConn(Tx):
    def __init__(self, status="matched"):
        self.status = status

    def transaction(self):
        return Tx()

    def acquire(self):
        return self

    async def fetchrow(self, sql, *args):
        return {"country": "Laos", "folder_path": "Laos/zz", "status": self.status, "drive_folder_id": None}

    async def execute(self, sql, *args):
        return "UPDATE 1"


@pytest.mark.parametrize("reject, before, queued", [(True, "matched", True), (False, "rejected", True),
                                                    (False, "matched", False)])
def test_the_assign_route_queues_the_cdn_step_for_a_reject_and_its_undo(monkeypatch, reject, before, queued):
    from services.photos import place_decisions, sync

    async def nothing(*a, **kw):
        return 0
    monkeypatch.setattr(admin_photos, "verify_admin_secret", lambda secret: None)
    monkeypatch.setattr(admin_photos, "_check_country", nothing)
    monkeypatch.setattr(place_decisions, "answer_for_photo", nothing)
    monkeypatch.setattr(sync, "fill_destination_covers", nothing)
    pool, tasks = RejectConn(before), BackgroundTasks()
    body = admin_photos.AssignRequest(reject=reject, destination_id=None if reject else P2, whole_folder=False)
    done = run(admin_photos.assign(P1, body, SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool))),
                                   x_admin_secret="zz", x_admin_user_id="zz1480", background=tasks))
    assert done["status"] == ("rejected" if reject else "matched")
    assert [(t.func, t.args) for t in tasks.tasks] == ([(RT.after_decision, (pool, [P1]))] if queued else [])


def test_a_label_reject_queues_its_photos_and_keeps_the_answer(monkeypatch):
    done = {"photos": 2, "state": "dismissed", "changed": 1, "left_tour": 0, "rejected_ids": [P1], "place": None}
    audited = []

    async def decide(*a, **kw):
        return dict(done)

    async def audit(*a, **kw):
        audited.append(dict(kw["done"]))
    monkeypatch.setattr(admin_photo_folders.PD, "decide_label", decide)
    monkeypatch.setattr(admin_photo_folders.PD, "audit_label", audit)
    pool, tasks = RejectConn(), BackgroundTasks()
    body = admin_photo_folders.PlaceDecisionRequest(country="Laos", kind="place", label_key="zz", action="reject",
                                                    expected=2)
    got = run(admin_photo_folders.decide_place(
        body, SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool))), x_admin_user_id="zz1480",
        background=tasks))
    want = {k: v for k, v in done.items() if k != "rejected_ids"}
    assert got == want and audited == [want]
    assert [(t.func, t.args) for t in tasks.tasks] == [(RT.after_decision, (pool, [P1]))]


def test_a_label_reject_that_loses_a_deadlock_is_done_again(monkeypatch):
    tries, audited = [], []

    async def decide(*a, **kw):
        tries.append(1)
        if len(tries) == 1:
            raise asyncpg.DeadlockDetectedError("zz")
        return {"photos": 1, "state": "dismissed", "changed": 1, "left_tour": 0, "rejected_ids": [P1], "place": None}

    async def audit(*a, **kw):
        audited.append(1)
    monkeypatch.setattr(admin_photo_folders.PD, "decide_label", decide)
    monkeypatch.setattr(admin_photo_folders.PD, "audit_label", audit)
    pool, tasks = RejectConn(), BackgroundTasks()
    body = admin_photo_folders.PlaceDecisionRequest(country="Laos", kind="place", label_key="zz", action="reject",
                                                    expected=1)
    got = run(admin_photo_folders.decide_place(
        body, SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool))), background=tasks))
    assert got["changed"] == 1 and len(tries) == 2 and len(audited) == 1 and len(tasks.tasks) == 1
