"""AA-1413 (CIS 541) — Drive source registry and the full-tree photo walk, unit level (no DB, no Drive, no S3).

- parse_drive_link reads the id out of every link shape staff paste; skip_reason names why an item is not a photo;
- walk_tree reads every level (a photo four folders down), counts a folder past the depth setting as depth_limit and
  says the walk is not complete, follows shortcuts (folder and file) once, counts a loop, an unreadable target and a
  file met twice;
- sync_folder: a second file with the same md5 is not downloaded (reused), the per-run cap defers the rest (no row),
  a place library has no tour folder, a sheets source imports nothing, an unchanged md5 is not downloaded again even
  when modifiedTime moved, skipped items are counted by reason, the upsert carries the source and the md5;
- the format of a download is read from its bytes (AVIF; HEIC with pillow-heif);
- the worker reads a kind's settings-driven cap (photo_sync: cis.photos.sync_max_parallel_sources) within its ceiling;
- sync_one_source marks gone only after a complete, unlimited, real walk that saw a photo, refuses a source the reader
  key cannot open before walking it, and records a failure on the source; a gone photo is never matched again;
- the source routes are photos.bulk writes; the Preview's kind and country suggestions.
Invented ids, names and places only.
"""
from __future__ import annotations

import io
from collections import Counter
from types import SimpleNamespace

import pytest

from services.photos import cdn_state as CS
from services.photos import drive as D
from services.photos import sync as S
from services.photos.drive import FOLDER_MIME, SHORTCUT_MIME, DriveFile, WalkResult, WalkedFile

MD5_A = "a" * 32
MD5_B = "b" * 32
MD5_C = "c" * 32


def _img(fid, name, md5=None, mod="2026-09-01T00:00:00Z", mime="image/jpeg"):
    return DriveFile(fid, name, mime, mod, 1000, None, md5)


def _folder(fid, name):
    return DriveFile(fid, name, FOLDER_MIME, None, None)


def _jpeg(w=800, h=600) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (90, 140, 60)).save(buf, "JPEG")
    return buf.getvalue()


class _Drive:
    def __init__(self, tree, blobs=None, files=None):
        self.tree, self.blobs, self.files = tree, blobs or {}, files or {}
        self.downloads = []

    async def list_children(self, folder_id):
        return self.tree.get(folder_id, [])

    async def get_file(self, file_id):
        if file_id not in self.files:
            raise D.DriveError(404, "notFound", "")
        return self.files[file_id]

    async def download_to(self, file_id, dest, *, thumbnail_link=None, max_bytes=None):
        self.downloads.append(file_id)
        dest.write(self.blobs[file_id])
        return len(self.blobs[file_id])


# ── links and skip reasons ─────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOp_qr-st?usp=sharing", "1AbCdEfGhIjKlMnOp_qr-st"),
    ("https://drive.google.com/drive/u/1/folders/1AbCdEfGhIjKlMnOp_qr-st", "1AbCdEfGhIjKlMnOp_qr-st"),
    ("https://drive.google.com/open?id=1AbCdEfGhIjKlMnOp_qr-st", "1AbCdEfGhIjKlMnOp_qr-st"),
    ("https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOp_qr-st/edit#gid=0", "1AbCdEfGhIjKlMnOp_qr-st"),
    ("https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp_qr-st/view", "1AbCdEfGhIjKlMnOp_qr-st"),
    ("  1AbCdEfGhIjKlMnOp_qr-st  ", "1AbCdEfGhIjKlMnOp_qr-st"),
    ("https://example.invalid/not/drive", None),
    ("", None),
])
def test_parse_drive_link(text, expected):
    assert D.parse_drive_link(text) == expected


def test_skip_reason_names_every_non_photo():
    assert D.skip_reason(_img("x", "Zz falls.jfif")) is None
    assert D.skip_reason(_img("x", "Zz cover", mime="application/octet-stream")) == "other"   # no extension, untyped
    assert D.skip_reason(_img("x", "Zz falls.jfif", mime="application/octet-stream")) is None
    assert D.skip_reason(_img("x", "desktop.ini", mime="application/octet-stream")) == "desktop_ini"
    assert D.skip_reason(_img("x", "Zz.mp4", mime="video/mp4")) == "video"
    assert D.skip_reason(_img("x", "Zz.pdf", mime="application/pdf")) == "doc"
    assert D.skip_reason(_img("x", "Zz", mime="application/vnd.google-apps.document")) == "doc"
    assert D.skip_reason(_img("x", "Zz", mime="application/vnd.google-apps.spreadsheet")) == "sheet"
    assert D.skip_reason(_img("x", "Zz.svg", mime="image/svg+xml")) == "other"
    assert D.skip_reason(_img("x", "Zz.zip", mime="application/zip")) == "other"


# ── the walk ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _deep_tree():
    """Root > Products > Biking > Group > ZQ-3 tour (photos four folders down), a flat library, a sheet and a doc."""
    return {"root": [_folder("p", "Products"), _folder("lib", "Photos of Zz"), _img("r1", "Zz river.jpg", MD5_A),
                     DriveFile("sh", "Zz tours", "application/vnd.google-apps.spreadsheet", None, None),
                     DriveFile("dc", "Zz itinerary.docx", "application/vnd.openxmlformats-officedocument."
                               "wordprocessingml.document", None, None)],
            "p": [_folder("b", "Biking")], "b": [_folder("g", "Group")], "g": [_folder("t", "ZQ-3 Zz loop")],
            "t": [_img("d1", "Zz pass.jpg", MD5_B)], "lib": [_img("l1", "Zz temple.jpg", MD5_C)]}


@pytest.mark.asyncio
async def test_walk_reads_four_levels_and_counts_the_rest():
    res = await D.walk_tree(_Drive(_deep_tree()), "root", max_depth=12)
    paths = sorted((w.path, w.file.id) for w in res.photos)
    assert paths == [([], "r1"), (["Photos of Zz"], "l1"), (["Products", "Biking", "Group", "ZQ-3 Zz loop"], "d1")]
    assert res.max_depth == 4 and res.complete and res.folders == 5
    assert res.skipped == Counter({"sheet": 1, "doc": 1})
    assert [s["name"] for s in res.sheets] == ["Zz tours"]
    assert sorted(c["name"] for c in res.children) == ["Photos of Zz", "Products"]
    counts = res.counts()
    assert counts["photos"] == 3 and counts["distinct_md5"] == 3 and counts["skipped"] == {"doc": 1, "sheet": 1}


@pytest.mark.asyncio
async def test_walk_past_the_depth_setting_is_counted_and_not_complete():
    res = await D.walk_tree(_Drive(_deep_tree()), "root", max_depth=3)
    assert "d1" not in {w.file.id for w in res.photos}
    assert res.skipped["depth_limit"] == 1 and res.complete is False


@pytest.mark.asyncio
async def test_shortcuts_are_followed_once_and_loops_counted():
    tree = {"root": [_folder("f", "Zz tour"),
                     DriveFile("s1", "to shared", SHORTCUT_MIME, None, None, shortcut_target="shared",
                               shortcut_target_mime=FOLDER_MIME),
                     DriveFile("s2", "back to root", SHORTCUT_MIME, None, None, shortcut_target="root",
                               shortcut_target_mime=FOLDER_MIME),
                     DriveFile("s3", "one photo", SHORTCUT_MIME, None, None, shortcut_target="far",
                               shortcut_target_mime="image/jpeg"),
                     DriveFile("s4", "gone photo", SHORTCUT_MIME, None, None, shortcut_target="nowhere",
                               shortcut_target_mime="image/jpeg")],
            "f": [_img("i1", "Zz a.jpg", MD5_A), DriveFile("s5", "same photo", SHORTCUT_MIME, None, None,
                                                            shortcut_target="i1", shortcut_target_mime="image/jpeg")],
            "shared": [_img("i2", "Zz b.jpg", MD5_B)]}
    files = {"far": _img("far", "Zz far.jpg", MD5_C), "i1": _img("i1", "Zz a.jpg", MD5_A)}
    res = await D.walk_tree(_Drive(tree, files=files), "root", max_depth=12)
    by_id = {w.file.id: w for w in res.photos}
    assert set(by_id) == {"i1", "i2", "far"}
    assert by_id["i2"].path == ["to shared"] and by_id["far"].via_shortcut and not by_id["i1"].via_shortcut
    assert by_id["i2"].via_shortcut      # below a folder shortcut: never taken from the source that holds it
    assert res.skipped == Counter({"shortcut_loop": 1, "shortcut_unreadable": 1, "duplicate_item": 1})


@pytest.mark.asyncio
async def test_a_folder_that_is_another_source_is_not_entered():
    """A registered source inside this one (a place library inside a country folder) keeps its files: the walk does
    not enter it, counts it, lists it with its path and stays complete; a folder shortcut into it is not followed."""
    tree = {"root": [_folder("t", "Zz tours"), _folder("lib", "Photos of Zz"),
                     DriveFile("s1", "to lib", SHORTCUT_MIME, None, None, shortcut_target="lib2",
                               shortcut_target_mime=FOLDER_MIME)],
            "t": [_img("i1", "Zz a.jpg", MD5_A), _folder("deep", "Zz deep")],
            "deep": [_folder("lib2", "Zz other library")],
            "lib": [_img("l1", "Zz temple.jpg", MD5_B)], "lib2": [_img("l2", "Zz falls.jpg", MD5_C)]}
    res = await D.walk_tree(_Drive(tree), "root", max_depth=12, other_sources={"lib", "lib2", "root"})
    assert {w.file.id for w in res.photos} == {"i1"}
    assert res.complete and res.skipped["other_source"] == 3
    assert res.nested_sources == [{"id": "lib", "path": "Photos of Zz"}, {"id": "lib2", "path": "to lib"}]
    assert sorted(c["id"] for c in res.children) == ["lib", "t"]          # a root still lists the child source
    assert res.counts()["nested_sources"] == 2


# ── the sync ───────────────────────────────────────────────────────────────────────────────────────────────────────

class _Conn:
    """Answers the sync's reads; records the upserts (execute)."""

    def __init__(self, existing=(), stored=()):
        self.existing, self.stored, self.writes = list(existing), list(stored), []

    def transaction(self):
        return _Tx()

    async def fetch(self, sql, *a):
        if "geo.tour_place" in sql:
            return []
        if "raw_tours" in sql:
            return []
        if "DISTINCT ON (md5)" in sql:
            return [r for r in self.stored if r["md5"] in a[0]]
        if "place_photo" in sql:
            return self.existing
        return []

    async def fetchval(self, sql, *a):      # AA-1480: no reject waits for its check
        return None

    async def execute(self, sql, *a):
        if "set_config" in sql:
            return
        if sql in (CS.STORE_LOCK_SQL, CS.MARK_STEM_SQL, CS.STORE_UNLOCK_SQL):     # around every store
            return
        self.writes.append(a)


class _Tx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _S3:
    def __init__(self):
        self.keys = []

    def put_object(self, **kw):
        self.keys.append((kw["Key"], kw["ContentType"]))


def _walk(*photos, kind_path=("Zz tour",)):
    res = WalkResult()
    res.photos = [WalkedFile(list(kind_path), f) for f in photos]
    res.folders = 1
    res.skipped = Counter({"desktop_ini": 1})
    return res


async def _sync(conn, drive, walked, **kw):
    kw.setdefault("max_new", 50)
    return await S.sync_folder(conn, drive, _S3(), country="Zzland", root_id="root", walked=walked,
                               source_id="11111111-2222-3333-4444-555555555555", name_fallback=False, **kw)


@pytest.mark.asyncio
async def test_same_md5_is_downloaded_once_and_reused():
    walked = _walk(_img("i1", "Zz a.jpg", MD5_A), _img("i2", "Zz a copy.jpg", MD5_A), _img("i3", "Zz b.jpg", MD5_B))
    drive = _Drive({}, blobs={"i1": _jpeg(), "i2": _jpeg(), "i3": _jpeg()})
    conn = _Conn()
    res = await _sync(conn, drive, walked)
    assert drive.downloads == ["i1", "i3"]
    assert res["downloaded"] == 2 and res["reused"] == 1 and res["errors"] == 0
    first, copy = conn.writes[0], conn.writes[1]
    assert copy[10] == first[10] and copy[15] == first[15]          # same renditions and sha256
    assert copy[24] == "11111111-2222-3333-4444-555555555555" and copy[25] == MD5_A
    assert res["skipped"] == {"desktop_ini": 1}


@pytest.mark.asyncio
async def test_md5_already_stored_by_another_row_is_not_downloaded():
    stored = [{"md5": MD5_A, "s3_key_large": "photos/zz/x-1600.webp", "s3_key_small": "photos/zz/x-600.webp",
               "s3_key_medium": "photos/zz/x-960.webp", "s3_key_original": "photos/zz/x-orig.jpg", "width": 10,
               "height": 10, "bytes": 99, "sha256": "f" * 64, "credit": None}]
    drive = _Drive({})
    conn = _Conn(stored=stored)
    res = await _sync(conn, drive, _walk(_img("i9", "Zz again.jpg", MD5_A)))
    assert drive.downloads == [] and res["reused"] == 1
    assert conn.writes[0][10] == "photos/zz/x-1600.webp" and conn.writes[0][20] == "photos/zz/x-orig.jpg"


@pytest.mark.asyncio
async def test_the_per_run_cap_defers_the_rest_without_a_row():
    walked = _walk(_img("i1", "Zz a.jpg", MD5_A), _img("i2", "Zz b.jpg", MD5_B), _img("i3", "Zz c.jpg", MD5_C))
    drive = _Drive({}, blobs={"i1": _jpeg(), "i2": _jpeg(), "i3": _jpeg()})
    conn = _Conn()
    res = await _sync(conn, drive, walked, max_new=1)
    assert drive.downloads == ["i1"] and res["downloaded"] == 1 and res["deferred"] == 2
    assert len(conn.writes) == 1 and res["skipped"]["deferred_cap"] == 2


@pytest.mark.asyncio
async def test_unchanged_md5_is_not_downloaded_when_only_metadata_moved():
    from datetime import datetime, timezone
    existing = [{"drive_file_id": "i1", "drive_modified_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
                 "s3_key_small": "s", "s3_key_original": "o", "match_source": "auto", "status": "gone",
                 "tour_id": None, "md5": MD5_A, "drive_source_id": None}]
    drive = _Drive({})
    conn = _Conn(existing)
    res = await _sync(conn, drive, _walk(_img("i1", "Zz renamed.jpg", MD5_A, mod="2026-12-01T00:00:00Z")))
    assert drive.downloads == [] and res["unchanged"] == 1 and conn.writes[0][25] == MD5_A


@pytest.mark.asyncio
async def test_place_library_has_no_tour_folder_and_sheets_import_nothing():
    drive = _Drive({}, blobs={"i1": _jpeg()})
    conn = _Conn()
    await _sync(conn, drive, _walk(_img("i1", "Zz temple.jpg", MD5_A), kind_path=("Region",)), kind="place_library")
    assert conn.writes[0][4] is None and conn.writes[0][2] == "Region"
    conn2 = _Conn()
    res = await _sync(conn2, _Drive({}), _walk(_img("i1", "Zz temple.jpg", MD5_A)), kind="sheets")
    assert conn2.writes == [] and res["images"] == 0 and res["photos"] == 1


@pytest.mark.asyncio
async def test_too_large_is_skipped_and_decode_errors_are_counted_by_reason():
    """AA-1413 follow-up (S313): a file over cis.photos.sync_max_file_mb is never downloaded, gets no row and is not an
    error (counted as too_large); an undecodable file is an error row (decode_error)."""
    big = DriveFile("i1", "Zz huge.jpg", "image/jpeg", "2026-09-01T00:00:00Z", 40 * 1024 * 1024 + 1, None, MD5_A)
    drive = _Drive({}, blobs={"i2": b"not an image"})
    conn = _Conn()
    res = await _sync(conn, drive, _walk(big, _img("i2", "Zz broken.jpg", MD5_B)))
    assert drive.downloads == ["i2"] and res["too_large"] == 1 and res["skipped"]["too_large"] == 1
    assert res["errors"] == 1 and res["skipped"]["decode_error"] == 1 and "oversize" not in res["skipped"]
    assert [w[0] for w in conn.writes] == ["i2"] and conn.writes[0][17]       # the error row says why
    assert res["max_file_mb"] == 40 and res["decode_budget_mb"] == 256        # the compiled defaults (CIS 544)


@pytest.mark.asyncio
async def test_a_shortcut_file_of_another_source_stays_there():
    existing = [{"drive_file_id": "i1", "drive_modified_at": None, "s3_key_small": "s", "s3_key_original": "o",
                 "match_source": "auto", "status": "matched", "tour_id": None, "md5": MD5_A,
                 "drive_source_id": "99999999-9999-9999-9999-999999999999"}]
    walked = WalkResult()
    walked.photos = [WalkedFile([], _img("i1", "Zz a.jpg", MD5_A), via_shortcut=True)]
    conn = _Conn(existing)
    res = await _sync(conn, _Drive({}), walked)
    assert conn.writes == [] and res["skipped"]["shortcut_elsewhere"] == 1


def test_avif_and_heic_formats_from_the_bytes():
    from PIL import Image, features
    if features.check("avif"):
        buf = io.BytesIO()
        Image.new("RGB", (32, 24), (5, 6, 7)).save(buf, "AVIF")
        assert S.sniff(buf.getvalue()) == ("avif", "image/avif")
        sizes, w, h = S.make_sizes(buf.getvalue(), {"small": 16})
        assert (w, h) == (32, 24) and sizes["small"]
    pytest.importorskip("pillow_heif")
    assert S.register_heif()
    buf = io.BytesIO()
    try:
        Image.new("RGB", (32, 24), (5, 6, 7)).save(buf, "HEIF")
    except Exception:  # noqa: BLE001 — a build without a HEIF encoder can still read HEIC
        pytest.skip("no HEIF encoder in this pillow-heif build")
    assert S.sniff(buf.getvalue()) == ("heic", "image/heic")


# ── the worker's cap, the job, the routes ──────────────────────────────────────────────────────────────────────────

def test_kind_cap_reads_the_setting_within_its_ceiling():
    from shared.jobs.registry import JobKind

    async def _h(ctx):
        return None
    assert JobKind("zz", _h, 6, concurrency_cap=lambda: 2).cap() == 2
    assert JobKind("zz", _h, 3, concurrency_cap=lambda: 9).cap() == 3
    assert JobKind("zz", _h, 4, concurrency_cap=lambda: 0).cap() == 1

    def _broken():
        raise RuntimeError("settings down")
    assert JobKind("zz", _h, 4, concurrency_cap=_broken).cap() == 4
    assert JobKind("zz", _h, 5).cap() == 5


def test_photo_sync_runs_up_to_the_parallel_sources_setting():
    import services.jobs  # noqa: F401
    from services.photos import policy
    from shared import settings
    from shared.jobs.registry import get_kind
    kind = get_kind("photo_sync")
    assert kind.concurrency == int(settings.definition(policy.MAX_PARALLEL_SOURCES_KEY).max_value)
    assert kind.cap() == policy.max_parallel_sources() == 2       # the compiled default


class _JobConn:
    def __init__(self):
        self.calls = []

    async def execute(self, sql, *a):
        self.calls.append((" ".join(sql.split())[:40], a))
        return "UPDATE 3"

    async def fetch(self, sql, *a):
        return []


@pytest.mark.asyncio
async def test_sync_one_source_marks_gone_only_after_a_complete_real_walk(monkeypatch):
    from services.jobs import photo_sync_job as J
    seen = {}

    async def fake_walk(client, root_id, *, max_depth, result=None, other_sources=()):
        res = WalkResult()
        res.photos = [WalkedFile([], _img("i1", "Zz.jpg", MD5_A))]
        res.complete = seen.get("complete", True)
        return res

    async def fake_sync(conn, client, s3, **kw):
        return {"images": 1}
    monkeypatch.setattr(D, "walk_tree", fake_walk)
    monkeypatch.setattr(S, "sync_folder", fake_sync)
    source = {"id": "11111111-2222-3333-4444-555555555555", "drive_id": "root", "label": "Zz", "kind": "auto",
              "country": "Zzland"}
    conn = _JobConn()
    drive = _Drive({}, files={"root": _folder("root", "Zz")})
    res = await J.sync_one_source(conn, drive, None, source, limit=None, dry_run=False, match_dest=False)
    assert res["gone"] == 3 and any("UPDATE shared.place_photo" in c[0] for c in conn.calls)
    assert any("UPDATE shared.drive_source SET last_walk" in c[0] for c in conn.calls)
    for kw, complete in (({"limit": 5, "dry_run": False}, True), ({"limit": None, "dry_run": True}, True),
                         ({"limit": None, "dry_run": False}, False)):
        seen["complete"] = complete
        conn = _JobConn()
        res = await J.sync_one_source(conn, drive, None, source, match_dest=False, **kw)
        assert res["gone"] == 0 and not any("UPDATE shared.place_photo" in c[0] for c in conn.calls)
    assert res["gone_not_marked"] == "incomplete_walk"


@pytest.mark.asyncio
async def test_the_walk_skips_other_sources_and_the_gone_sweep_spares_their_folders(monkeypatch):
    """Overlap: the job hands every other source's Drive id to the walk, and a row of this source stored under a
    folder that is now another source is not marked gone (it moves to that source on its next sync)."""
    from services.jobs import photo_sync_job as J
    walked_with = {}

    async def fake_walk(client, root_id, *, max_depth, result=None, other_sources=()):
        walked_with["others"] = list(other_sources)
        res = WalkResult()
        res.photos = [WalkedFile([], _img("i1", "Zz.jpg", MD5_A))]
        res.nested_sources = [{"id": "inner", "path": "Zz country › Photos of Zz"}]
        return res

    async def fake_sync(conn, client, s3, **kw):
        return {"images": 1}

    class _Conn(_JobConn):
        async def fetch(self, sql, *a):
            self.calls.append((" ".join(sql.split())[:40], a))
            return [{"drive_id": "inner"}] if sql == J.OTHER_SOURCES_SQL else []
    monkeypatch.setattr(D, "walk_tree", fake_walk)
    monkeypatch.setattr(S, "sync_folder", fake_sync)
    conn = _Conn()
    source = {"id": "11111111-2222-3333-4444-555555555555", "drive_id": "root", "label": "Zz", "kind": "auto",
              "country": "Zzland"}
    await J.sync_one_source(conn, _Drive({}, files={"root": _folder("root", "Zz")}), None, source, limit=None,
                            dry_run=False, match_dest=False)
    assert walked_with["others"] == ["inner"]
    assert ("SELECT drive_id FROM shared.drive_source", (source["id"],)) in conn.calls
    gone = next(args for sql, args in conn.calls if sql.startswith("UPDATE shared.place_photo"))
    assert gone[2] == ["i1"] and gone[3] == ["Zz country › Photos of Zz"]


@pytest.mark.asyncio
async def test_an_empty_walk_never_marks_the_source_gone(monkeypatch):
    from services.jobs import photo_sync_job as J

    async def empty_walk(client, root_id, *, max_depth, result=None, other_sources=()):
        return WalkResult()

    async def fake_sync(conn, client, s3, **kw):
        return {"images": 0}
    monkeypatch.setattr(D, "walk_tree", empty_walk)
    monkeypatch.setattr(S, "sync_folder", fake_sync)
    conn = _JobConn()
    res = await J.sync_one_source(conn, _Drive({}, files={"root": _folder("root", "Zz")}), None,
                                  {"id": "s", "drive_id": "root", "label": "Zz", "kind": "auto", "country": "Zzland"},
                                  limit=None, dry_run=False, match_dest=False)
    assert res["gone"] == 0 and res["gone_not_marked"] == "empty_walk"
    assert not any("UPDATE shared.place_photo" in c[0] for c in conn.calls)


@pytest.mark.asyncio
async def test_a_source_the_reader_key_cannot_open_fails_before_the_walk(monkeypatch):
    from services.jobs import photo_sync_job as J
    from shared.jobs.registry import NonRetryable
    walks = []

    async def walk(client, root_id, *, max_depth, result=None, other_sources=()):
        walks.append(root_id)
        return WalkResult()
    monkeypatch.setattr(D, "walk_tree", walk)
    conn = _JobConn()
    with pytest.raises(NonRetryable):
        await J.sync_one_source(conn, _Drive({}), None, {"id": "s", "drive_id": "root", "label": "Zz", "kind": "auto",
                                                         "country": "Zzland"},
                                limit=None, dry_run=False, match_dest=False)
    (sql, args), = conn.calls
    assert walks == [] and "sharing" in args[1]


@pytest.mark.asyncio
async def test_a_failed_walk_records_the_error_on_the_source(monkeypatch):
    from services.jobs import photo_sync_job as J

    async def broken_walk(client, root_id, *, max_depth, result=None, other_sources=()):
        raise D.DriveError(500, "backendError", "Zz down key=SECRET9")
    monkeypatch.setattr(D, "walk_tree", broken_walk)
    conn = _JobConn()
    with pytest.raises(D.DriveError):
        await J.sync_one_source(conn, _Drive({}, files={"root": _folder("root", "Zz")}), None, {"id": "s", "drive_id": "root", "label": "Zz", "kind": "auto",
                                                   "country": "Zzland"}, limit=None, dry_run=False, match_dest=False)
    (sql, args), = conn.calls
    assert "last_error" in J.SOURCE_FAILED_SQL and "SECRET9" not in args[1] and "backendError" in args[1]


def test_source_routes_are_bulk_photo_writes():
    from api.core.staff_authz import PHOTOS_BULK, POLICY
    from api.routers import admin_photo_sources, admin_photos
    for key in (("POST", "/admin/photos/sources/preview"), ("POST", "/admin/photos/sources"),
                ("PATCH", "/admin/photos/sources/{source_id}"), ("POST", "/admin/photos/sources/{source_id}/sync")):
        assert POLICY[key] == PHOTOS_BULK
    paths = {r.path for r in admin_photo_sources.router.routes}
    assert {"/admin/photos/sources", "/admin/photos/sources/preview", "/admin/photos/sources/{source_id}",
            "/admin/photos/sources/{source_id}/sync"} <= paths
    assert "gone" in admin_photos.STATUSES
    # a gone photo is never put back in the catalogue by a folder-wide tour change or the photo sheet, and the
    # prefilled template never names one (its row would fail the import: PHOTOS_SQL skips gone rows)
    assert "status <> 'gone'" in " ".join(admin_photos.FOLDER_ASSIGN_SQL.split())
    from services.photos import sheet, sku_report
    assert "p.status <> 'gone'" in sheet.PHOTOS_SQL and "p.status <> 'gone'" in sheet.COVERS_SQL
    assert "p.status <> 'gone'" in sheet.TEMPLATE_SQL and "p.status <> 'gone'" in sku_report.FOLDERS_SQL


@pytest.mark.asyncio
async def test_matching_a_gone_photo_is_refused(monkeypatch):
    from fastapi import HTTPException

    from api.routers import admin_photos
    monkeypatch.setattr(admin_photos, "verify_admin_secret", lambda secret: None)

    class _Conn:
        def transaction(self):          # AA-1414: the photo, its folder and the folder's link in one transaction
            return _Tx()

        async def fetchrow(self, sql, *a):
            return {"country": "Zzland", "folder_path": "Zz", "status": "gone"}

    class _Acq:
        async def __aenter__(self):
            return _Conn()

        async def __aexit__(self, *a):
            return False

    class _Pool:
        def acquire(self):
            return _Acq()

    class _Req:
        class app:
            class state:
                pool = _Pool()
    body = admin_photos.AssignRequest(tour_id="11111111-2222-3333-4444-555555555555")
    with pytest.raises(HTTPException) as e:
        await admin_photos.assign("11111111-2222-3333-4444-666666666666", body, _Req(), x_admin_secret="zz")
    assert e.value.status_code == 409


def test_preview_suggests_a_kind_from_the_tree():
    from services.photos.sources import suggest_kind as _suggest_kind
    flat = _walk(_img("i1", "Zz.jpg"), kind_path=())
    flat.max_depth = 0
    assert _suggest_kind(flat) == "place_library"
    nested = _walk(_img("i1", "Zz.jpg"))
    nested.max_depth = 1
    assert _suggest_kind(nested) == "auto"
    only_sheets = WalkResult(sheets=[{"id": "s"}])
    assert _suggest_kind(only_sheets) == "sheets"
    root = WalkResult(children=[{"id": "c", "name": "Zz"}])
    assert _suggest_kind(root) == "root"


@pytest.mark.asyncio
async def test_preview_suggests_one_country_from_the_folder_name():
    from services.photos.sources import suggest_country as _suggest_country

    class _C:
        async def fetch(self, sql, *a):
            return [{"iso2": "ZA", "name": "Zzland", "aliases": ["zz republic"]},
                    {"iso2": "ZB", "name": "Other Zz", "aliases": []}]
    assert await _suggest_country(_C(), "ZZLAND - Zz Trail Travel") == "ZA"
    assert await _suggest_country(_C(), "zz-republic photos") == "ZA"
    assert await _suggest_country(_C(), "Unknown folder") is None


# ── the registry is audited ──────────────────────────────────────────────────────────────────────────────────────

class _AuditConn:
    """One connection of the source routes: the row before the change, the write and the audit insert."""

    def __init__(self, before):
        self.before, self.executed = before, []

    def transaction(self):
        return _Tx()

    async def fetchrow(self, sql, *a):
        return self.before

    async def fetchval(self, sql, *a):
        self.executed.append((sql, a))
        return "11111111-2222-3333-4444-777777777777"

    async def execute(self, sql, *a):
        self.executed.append((sql, a))
        return "UPDATE 1"


class _AuditPool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        conn = self.conn

        class _Acq:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *a):
                return False
        return _Acq()

    async def fetchval(self, sql, *a):
        return 1                                   # the country exists

    async def fetchrow(self, sql, *a):
        return {"id": a[0] if a else None}         # SOURCES_SQL after the write


def _audit_rows(conn):
    import json
    return [(a[2], a[4], json.loads(a[5])) for sql, a in conn.executed if "acp_shared.audit_log" in sql]


@pytest.mark.asyncio
async def test_a_source_change_writes_one_audit_row_with_before_and_after(monkeypatch):
    from api.routers import admin_photo_sources as APS
    monkeypatch.setattr(APS, "source_row", lambda row: dict(row))
    before = {"country_iso2": "ZA", "label": "Zz", "kind": "auto", "supplier_hint": None, "active": True}
    conn = _AuditConn(before)
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_AuditPool(conn))))
    sid = "11111111-2222-3333-4444-777777777777"
    await APS.update_source(sid, APS.SourceUpdateRequest(country_iso2="zb", active=False, label="Zz"), req,
                            x_admin_user_id="zz7")
    (action, resource_id, details), = _audit_rows(conn)
    assert action == "photo_source.changed" and resource_id == sid
    assert details == {"before": {"country_iso2": "ZA", "active": True}, "after": {"country_iso2": "ZB",
                                                                                     "active": False}}
    actor = next(a[1] for sql, a in conn.executed if "acp_shared.audit_log" in sql)
    assert actor == "admin:zz7"
    assert "audit_log" in conn.executed[-1][0]          # the audit row is the last write of the transaction
    # a PATCH that changes nothing writes no audit row
    conn2 = _AuditConn(before)
    req2 = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_AuditPool(conn2))))
    await APS.update_source(sid, APS.SourceUpdateRequest(label="Zz"), req2, x_admin_user_id="zz7")
    assert _audit_rows(conn2) == []


@pytest.mark.asyncio
async def test_adding_a_source_writes_an_audit_row(monkeypatch):
    from api.routers import admin_photo_sources as APS
    monkeypatch.setattr(APS, "source_row", lambda row: dict(row))
    conn = _AuditConn(None)
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_AuditPool(conn))))
    await APS.create_source(APS.SourceCreateRequest(link="1ZzAbCdEfGhIjKlMnOp_qr", country_iso2="za",
                                                    label=" Zz library ", kind="place_library"),
                            req, x_admin_user_id="zz7")
    (action, resource_id, details), = _audit_rows(conn)
    assert action == "photo_source.added" and resource_id == "11111111-2222-3333-4444-777777777777"
    assert details["before"] is None and details["drive_id"] == "1ZzAbCdEfGhIjKlMnOp_qr"
    assert details["after"]["country_iso2"] == "ZA" and details["after"]["label"] == "Zz library"


@pytest.mark.asyncio
async def test_a_change_of_an_unknown_source_is_404_and_writes_nothing():
    from fastapi import HTTPException

    from api.routers import admin_photo_sources as APS
    conn = _AuditConn(None)
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=_AuditPool(conn))))
    with pytest.raises(HTTPException) as e:
        await APS.update_source("11111111-2222-3333-4444-777777777777", APS.SourceUpdateRequest(active=True), req)
    assert e.value.status_code == 404 and conn.executed == []
