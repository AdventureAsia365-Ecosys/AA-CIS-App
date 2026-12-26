"""AA-708 — Drive photo sync: labels, tour/destination matching, folder walk, WebP sizes, upsert args."""
import io

import pytest

from services.photos import cdn_state as CS
from services.photos import match as M
from services.photos import sync as S
from services.photos.drive import FOLDER_MIME, DriveFile, walk_tree


def test_place_label_strips_extension_and_counters():
    assert M.place_label("Olkhon Island1.jpeg") == "Olkhon Island"
    assert M.place_label("Bukchon_Hanok-Village (2).JPG") == "Bukchon Hanok Village"
    assert M.place_label("Gyeongbokgung Palace copy.png") == "Gyeongbokgung Palace"


def test_match_tour_exact_fuzzy_and_ambiguous():
    tours = [("t1", "THE DRUK PATH"), ("t2", "LAYA-GASA TREK"), ("t3", "Laya Gasa Trek Short")]
    assert M.match_tour("The Druk Path", tours) == "t1"
    assert M.match_tour("Laya-Gasa Trek ", tours) == "t2"
    assert M.match_tour("Paro", tours) is None
    assert M.match_tour(None, tours) is None


def test_tour_title_strips_real_folder_suffixes():
    assert M.tour_title("Best of Bhutan - 9 days") == "Best of Bhutan"
    assert M.tour_title("Dabajianshan Trek 3 Day / 2 Night (Guided)") == "Dabajianshan Trek"
    assert M.tour_title("GB-01 MANILA and SUBURBS - 4 hours") == "MANILA and SUBURBS"
    assert M.tour_title("Beijing, Xi'an and Shanghai — Nine Days") == "Beijing, Xi'an and Shanghai"


def test_match_tour_uses_rewritten_name_and_word_share():
    tours = [("k1", "Guided Seoul to Busan Bike Tour", "Seoul to Busan: Eight Days by Bicycle"),
             ("b1", "BEST OF BHUTAN", None)]
    assert M.match_tour("Seoul to Busan: Eight Days by Bicycle - 8 DAYS", tours) == "k1"
    assert M.match_tour("Best of Bhutan - 9 days", tours) == "b1"


def test_match_destination_longest_whole_word_unique():
    dests = [("d1", "Olkhon Island"), ("d2", "Olkhon"), ("d3", "Lake Baikal")]
    assert M.match_destination("Olkhon Island sunset", dests) == "d1"
    assert M.match_destination("Lake Baikal", dests) == "d3"
    assert M.match_destination("Ulaanbaatar", dests) is None
    # AA-671 S257: two places of one tour with the same name -> ambiguous, never the first one listed
    assert M.match_destination("Paro", [("a", "Paro"), ("b", "paro")]) is None
    assert M.match_destination("Paro", [("a", "Paro"), ("a", "paro")]) == "a"   # one place, two spellings


class _FakeDrive:
    def __init__(self, tree, blobs=None):
        self.tree, self.blobs = tree, blobs or {}

    async def list_children(self, folder_id):
        return self.tree.get(folder_id, [])

    async def download_to(self, file_id, dest, *, thumbnail_link=None, max_bytes=None):
        data = self.blobs[file_id]
        dest.write(data)
        return len(data)


def _img(fid, name, mod="2026-09-01T00:00:00Z"):
    return DriveFile(fid, name, "image/jpeg", mod, 1000)


@pytest.mark.asyncio
async def test_walk_keeps_folder_path_and_skips_sheets():
    tree = {"root": [DriveFile("f1", "THE DRUK PATH", FOLDER_MIME, None, None), _img("i0", "Paro.jpg"),
                     DriveFile("s1", "list", "application/vnd.google-apps.spreadsheet", None, None)],
            "f1": [_img("i1", "Tango Monastery1.jpg")]}
    found = await walk_tree(_FakeDrive(tree), "root", max_depth=12)
    assert sorted((w.path, w.file.id) for w in found.photos) == [([], "i0"), (["THE DRUK PATH"], "i1")]
    assert found.skipped == {"sheet": 1} and found.complete


def _jpeg(w=2400, h=1600) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 120, 40)).save(buf, "JPEG")
    return buf.getvalue()


def test_make_sizes_webp_widths():
    from PIL import Image
    sizes, w, h = S.make_sizes(_jpeg())
    assert (w, h) == (2400, 1600)
    assert Image.open(io.BytesIO(sizes["large"])).size[0] == 1600
    assert Image.open(io.BytesIO(sizes["small"])).size[0] == 600
    assert Image.open(io.BytesIO(sizes["medium"])).size[0] == 960          # AA-995
    assert S.s3_key("South Korea", "abc", "small") == "photos/south-korea/abc-600.webp"
    assert S.s3_key("South Korea", "abc", "medium") == "photos/south-korea/abc-960.webp"


def test_make_sizes_only_the_asked_widths():
    sizes, _, _ = S.make_sizes(_jpeg(), {"medium": 960})
    assert list(sizes) == ["medium"]


class _Conn:
    def __init__(self, existing=()):
        self.existing, self.writes = list(existing), []

    def transaction(self):          # the candidate read pins app.tenant_id in its own transaction
        return _Tx()

    async def fetch(self, sql, *a):
        if "geo.tour_place" in sql:     # AA-671 S257: the places of the photo's own tour (services.photos.destinations)
            self.candidate_tours = a[0]
            return [{"tour_id": "11111111-1111-1111-1111-111111111111",
                     "destination_id": "22222222-2222-2222-2222-222222222222",
                     "destination_name": "Tango Monastery", "place_name": "Tango Lhakhang"}]
        if "raw_tours" in sql:
            return [{"tour_id": "11111111-1111-1111-1111-111111111111", "src_name": "THE DRUK PATH", "aa_name": None,
                     "sku": None}]
        if "shared.destinations" in sql:
            return [{"id": "22222222-2222-2222-2222-222222222222", "name": "Tango Monastery"}]
        if "place_photo" in sql:
            return self.existing
        return []

    async def fetchval(self, sql, *a):      # AA-1480: no reject waits for its check
        return None

    async def execute(self, sql, *a):
        if "set_config('app.tenant_id'" in sql:      # the candidate read's tenant pin, not a write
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
        self.keys.append(kw["Key"])


@pytest.mark.asyncio
async def test_sync_matches_tour_and_destination_and_uploads_three_sizes():
    tree = {"root": [DriveFile("sup", "Wangchuk Tour&Trek", FOLDER_MIME, None, None)],
            "sup": [DriveFile("f1", "The Druk Path - 8 days", FOLDER_MIME, None, None)],
            "f1": [_img("i1", "Tango Monastery1.jpg")]}
    conn, s3 = _Conn(), _S3()
    res = await S.sync_folder(conn, _FakeDrive(tree, {"i1": _jpeg()}), s3, country="Bhutan", root_id="root")
    # AA-671 S257: the destination is matched on every sync (was only on request)
    assert res["matched_tour"] == 1 and res["matched_destination"] == 1 and res["downloaded"] == 1
    assert sorted(s3.keys) == ["photos/bhutan/i1-1600.webp", "photos/bhutan/i1-600.webp", "photos/bhutan/i1-960.webp",
                               "photos/bhutan/i1-orig.jpg"]
    a = conn.writes[0]
    assert a[4] == "The Druk Path - 8 days" and a[2] == "Wangchuk Tour&Trek › The Druk Path - 8 days"
    assert a[7] == "11111111-1111-1111-1111-111111111111" and a[9] == "matched"
    assert a[8] == "22222222-2222-2222-2222-222222222222"
    assert a[19] is False                                   # match_destinations off: an existing destination kept
    assert a[20] == "photos/bhutan/i1-orig.jpg"             # original kept (migration 202)
    assert a[21] == "photos/bhutan/i1-960.webp"             # 960 w kept (migration 301, AA-995)
    assert a[22] is None                                    # credit (AA-1181 f): this plain JPEG names nobody


@pytest.mark.asyncio
async def test_sync_matches_destination_when_asked_and_skips_unchanged_download():
    from datetime import datetime, timezone
    tree = {"root": [DriveFile("f1", "THE DRUK PATH", FOLDER_MIME, None, None)],
            "f1": [_img("i1", "Tango Monastery1.jpg")]}
    existing = [{"drive_file_id": "i1", "drive_modified_at": datetime(2026, 9, 1, tzinfo=timezone.utc),
                 "s3_key_small": "photos/bhutan/i1-600.webp", "s3_key_original": "photos/bhutan/i1-orig.jpg",
                 "match_source": "auto", "status": "matched"}]
    conn, s3 = _Conn(existing), _S3()
    res = await S.sync_folder(conn, _FakeDrive(tree, {}), s3, country="Bhutan", root_id="root",
                              match_destinations=True)
    assert res["unchanged"] == 1 and res["downloaded"] == 0 and s3.keys == []
    assert conn.writes[0][8] == "22222222-2222-2222-2222-222222222222"
    assert conn.writes[0][19] is True                        # re-match: the tour's places were read


@pytest.mark.asyncio
async def test_sync_records_error_for_bad_image():
    tree = {"root": [_img("i9", "broken.jpg")]}
    conn = _Conn()
    res = await S.sync_folder(conn, _FakeDrive(tree, {"i9": b"not an image"}), _S3(), country="Bhutan",
                              root_id="root")
    assert res["errors"] == 1
    assert conn.writes[0][17]                                # error text stored


def test_migration_198_and_job_registered():
    from pathlib import Path
    sql = (Path(__file__).resolve().parents[2] / "api/migrations/198_place_photo.sql").read_text()
    assert "CREATE TABLE IF NOT EXISTS shared.place_photo" in sql and "drive_file_id     TEXT NOT NULL UNIQUE" in sql
    import services.jobs  # noqa: F401
    from shared.jobs.registry import _KINDS
    assert "photo_sync" in _KINDS


@pytest.mark.asyncio
async def test_destination_only_from_the_tours_own_itinerary():
    """A place on another tour's itinerary is not a candidate (S207: narrow by itinerary)."""
    tree = {"root": [DriveFile("f1", "Unknown Folder", FOLDER_MIME, None, None)],
            "f1": [_img("i1", "Tango Monastery1.jpg")]}
    conn = _Conn()
    res = await S.sync_folder(conn, _FakeDrive(tree, {"i1": _jpeg()}), _S3(), country="Bhutan", root_id="root",
                              match_destinations=True)
    assert res["matched_tour"] == 0 and res["matched_destination"] == 0      # no tour -> no place


def test_migration_200_read_views():
    from pathlib import Path
    sql = (Path(__file__).resolve().parents[2] / "api/migrations/200_photo_read_views.sql").read_text()
    assert "CREATE OR REPLACE VIEW shared.v_tour_photos" in sql
    assert "CREATE OR REPLACE VIEW shared.v_destination_photos" in sql
    assert "p.status = 'matched'" in sql


@pytest.mark.asyncio
async def test_api_key_goes_in_header_never_in_url_or_error():
    import httpx
    from services.photos import drive as Dr
    seen = {}

    def handler(request):
        seen["url"], seen["key"] = str(request.url), request.headers.get("X-Goog-Api-Key")
        return httpx.Response(403, json={"error": {"message": "nope key=SECRET123",
                                                   "errors": [{"reason": "forbidden"}]}})
    c = Dr.DriveClient({"api_key": "SECRET123"}, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    with pytest.raises(Dr.DriveError) as ei:
        await c.download("f1")
    assert seen["key"] == "SECRET123" and "SECRET123" not in seen["url"]
    assert "SECRET123" not in str(ei.value) and "forbidden" in str(ei.value)


@pytest.mark.asyncio
async def test_rate_limit_is_retried(monkeypatch):
    import httpx
    from services.photos import drive as Dr
    monkeypatch.setattr(Dr, "RETRY_DELAYS", (0, 0))
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(403, json={"error": {"errors": [{"reason": "userRateLimitExceeded"}]}})
        return httpx.Response(200, content=b"img")
    c = Dr.DriveClient({"api_key": "k"}, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    c._last_download = -100
    monkeypatch.setattr(Dr, "MIN_DOWNLOAD_INTERVAL", 0)
    assert await c.download("f1") == b"img" and calls["n"] == 3


@pytest.mark.asyncio
async def test_sync_stops_after_consecutive_failures():
    tree = {"root": [_img(f"i{n}", f"p{n}.jpg") for n in range(12)]}
    with pytest.raises(S.DriveQuotaStop):
        await S.sync_folder(_Conn(), _FakeDrive(tree, {}), _S3(), country="Bhutan", root_id="root")


@pytest.mark.asyncio
async def test_download_prefers_thumbnail_link_then_media(monkeypatch):
    import httpx
    from services.photos import drive as Dr
    monkeypatch.setattr(Dr, "MIN_DOWNLOAD_INTERVAL", 0)
    hits = []

    def handler(request):
        hits.append(request.url.host)
        if request.url.host == "lh3.googleusercontent.com":
            assert str(request.url).endswith("=s0")      # original file, no resize
            return httpx.Response(200, content=b"thumb", headers={"content-type": "image/jpeg"})
        return httpx.Response(200, content=b"media")
    c = Dr.DriveClient({"api_key": "k"}, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert await c.download("f1", "https://lh3.googleusercontent.com/drive-storage/abc=s220") == b"thumb"
    assert await c.download("f2") == b"media"
    assert hits == ["lh3.googleusercontent.com", "www.googleapis.com"]


@pytest.mark.asyncio
async def test_row_without_original_is_downloaded_again():
    from datetime import datetime, timezone
    tree = {"root": [_img("i1", "Tango Monastery1.jpg")]}
    existing = [{"drive_file_id": "i1", "drive_modified_at": datetime(2026, 9, 1, tzinfo=timezone.utc),
                 "s3_key_small": "photos/bhutan/i1-600.webp", "s3_key_original": None,
                 "match_source": "auto", "status": "unmatched"}]
    s3 = _S3()
    res = await S.sync_folder(_Conn(existing), _FakeDrive(tree, {"i1": _jpeg()}), s3, country="Bhutan", root_id="root")
    assert res["downloaded"] == 1 and "photos/bhutan/i1-orig.jpg" in s3.keys


def test_format_read_from_the_bytes_not_the_name():
    """AA-1413: a .jfif, a PNG named .jpg and a file with no extension keep their real format."""
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (1, 2, 3)).save(buf, "PNG")
    assert S.sniff(buf.getvalue()) == ("png", "image/png")
    assert S.sniff(_jpeg(40, 30)) == ("jpg", "image/jpeg")
    with pytest.raises(S.DecodeError):
        S.sniff(b"not an image")


def test_large_jpeg_decoded_at_reduced_scale(monkeypatch):
    """S207: an 8256x5504 original OOM-killed the 1 GB API task — JPEGs are drafted, not fully decoded."""
    import io as _io
    from PIL import Image
    buf = _io.BytesIO()
    Image.new("RGB", (8000, 5000), (10, 20, 30)).save(buf, "JPEG", quality=70)
    from PIL import JpegImagePlugin
    seen = {}
    real_draft = JpegImagePlugin.JpegImageFile.draft

    def spy(self, mode, size):
        seen.setdefault("size", size)
        return real_draft(self, mode, size)
    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "draft", spy)
    sizes, w, h = S.make_sizes(buf.getvalue())
    assert (w, h) == (8000, 5000) and seen["size"] == (1600, 1000)
    assert Image.open(_io.BytesIO(sizes["large"])).size[0] == 1600


class _CoverConn:
    def __init__(self):
        self.calls = []

    async def execute(self, sql, *args):
        self.calls.append((sql, args))
        return "UPDATE 2"


@pytest.mark.asyncio
async def test_destination_cover_uses_canonical_photo_path(monkeypatch):
    """AA-995: the cover comes from v_destination_photos.path (mig 290 canonical id of the same sha256), not from a
    duplicate copy's own place_photo.id; covers set earlier by this job (same prefix) are rewritten."""
    monkeypatch.setenv("PUBLIC_API_BASE", "https://api.example.invalid/")
    conn = _CoverConn()
    assert await S.fill_destination_covers(conn) == 4        # 2 set + 2 emptied (AA-1428, the second statement)
    (sql, args), (gone, gone_args) = conn.calls
    assert "cover_image_url = NULL" in gone and "NOT EXISTS" in gone and "LIKE $1 || '%'" in gone
    assert gone_args == ("https://api.example.invalid/content/photos/",)      # only a cover this job set
    flat = " ".join(sql.split())
    assert "FROM shared.v_destination_photos p" in flat and "p.position = 1" in flat
    assert "shared.place_photo" not in flat and "p.id" not in flat
    assert "SET cover_image_url = $1 || p.path || '?size=large'" in flat
    assert "LIKE $2 || '%'" in flat
    assert args == ("https://api.example.invalid", "https://api.example.invalid/content/photos/")


def test_migration_290_view_path_is_the_canonical_row():
    from pathlib import Path
    sql = (Path(__file__).resolve().parents[2] / "api/migrations/290_photo_path_by_content.sql").read_text()
    view = sql[sql.index("CREATE OR REPLACE VIEW shared.v_destination_photos"):]
    assert "'/content/photos/' || COALESCE(c.id, p.id)::text AS path" in view
    assert "ORDER BY q.created_at, q.id LIMIT 1" in view


# ── AA-671 S257: destination at sync time ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_manual_row_without_destination_is_matched_with_its_kept_tour():
    """A photo whose tour was assigned by hand keeps that tour, and its destination is looked up among THAT tour's
    places (not the folder's automatic match, here none)."""
    from datetime import datetime, timezone
    tree = {"root": [DriveFile("f1", "Unknown Folder", FOLDER_MIME, None, None)],
            "f1": [_img("i1", "Tango Monastery1.jpg")]}
    existing = [{"drive_file_id": "i1", "drive_modified_at": datetime(2026, 9, 1, tzinfo=timezone.utc),
                 "s3_key_small": "photos/bhutan/i1-600.webp", "s3_key_original": "photos/bhutan/i1-orig.jpg",
                 "match_source": "manual", "status": "matched",
                 "tour_id": "11111111-1111-1111-1111-111111111111", "destination_id": None}]
    conn = _Conn(existing)
    res = await S.sync_folder(conn, _FakeDrive(tree, {}), _S3(), country="Bhutan", root_id="root")
    assert conn.candidate_tours == ["11111111-1111-1111-1111-111111111111"]
    assert res["matched_tour"] == 0 and res["matched_destination"] == 1
    a = conn.writes[0]
    assert a[8] == "22222222-2222-2222-2222-222222222222" and a[18] is True      # keep_match: tour kept by SQL


@pytest.mark.asyncio
async def test_ambiguous_label_matches_no_destination_and_is_counted():
    class _TwoPlaces(_Conn):
        async def fetch(self, sql, *a):
            if "geo.tour_place" in sql:
                return [{"tour_id": "11111111-1111-1111-1111-111111111111", "destination_id": d,
                         "destination_name": "Night Market", "place_name": None} for d in ("d-a", "d-b")]
            return await super().fetch(sql, *a)

    tree = {"root": [DriveFile("f1", "THE DRUK PATH", FOLDER_MIME, None, None)],
            "f1": [_img("i1", "Night Market (2).jpg")]}
    conn = _TwoPlaces()
    res = await S.sync_folder(conn, _FakeDrive(tree, {"i1": _jpeg()}), _S3(), country="Bhutan", root_id="root")
    assert res["matched_destination"] == 0 and res["destination_ambiguous"] == 1
    assert conn.writes[0][8] is None


@pytest.mark.asyncio
async def test_candidate_read_failure_fails_open_and_logs_an_error():
    from structlog.testing import capture_logs

    class _Broken(_Conn):
        async def fetch(self, sql, *a):
            if "geo.tour_place" in sql:
                raise RuntimeError("permission denied for schema geo")
            return await super().fetch(sql, *a)

    tree = {"root": [DriveFile("f1", "THE DRUK PATH", FOLDER_MIME, None, None)],
            "f1": [_img("i1", "Tango Monastery1.jpg")]}
    with capture_logs() as logs:
        res = await S.sync_folder(_Broken(), _FakeDrive(tree, {"i1": _jpeg()}), _S3(), country="Bhutan",
                                  root_id="root")
    assert res["matched_tour"] == 1 and res["matched_destination"] == 0
    errors = [e for e in logs if e["event"] == "photo_sync_destination_candidates_unavailable"]
    assert errors and errors[0]["log_level"] == "error" and "permission denied" in errors[0]["error"]


@pytest.mark.asyncio
async def test_rematch_is_off_when_the_candidate_read_fails():
    """review S257: match_destinations=True and a failed place read must not clear the existing destinations (the
    re-match branch takes this run's answer, here "none" for every row)."""
    class _Broken(_Conn):
        async def fetch(self, sql, *a):
            if "geo.tour_place" in sql:
                raise RuntimeError("canceling statement due to statement timeout")
            return await super().fetch(sql, *a)

    tree = {"root": [DriveFile("f1", "THE DRUK PATH", FOLDER_MIME, None, None)],
            "f1": [_img("i1", "Tango Monastery1.jpg")]}
    conn = _Broken()
    res = await S.sync_folder(conn, _FakeDrive(tree, {"i1": _jpeg()}), _S3(), country="Bhutan", root_id="root",
                              match_destinations=True)
    assert res["destination_candidates_unavailable"] is True and res["matched_destination"] == 0
    a = conn.writes[0]
    assert a[8] is None and a[19] is False                   # no answer, and no re-match: the SQL keeps the old one


@pytest.mark.asyncio
async def test_rematch_is_off_for_a_tour_without_places():
    """A tour whose places are being re-extracted (no geo rows right now) keeps its photos' destinations."""
    class _NoPlaces(_Conn):
        async def fetch(self, sql, *a):
            if "geo.tour_place" in sql:
                return []
            return await super().fetch(sql, *a)

    tree = {"root": [DriveFile("f1", "THE DRUK PATH", FOLDER_MIME, None, None)],
            "f1": [_img("i1", "Tango Monastery1.jpg")]}
    conn = _NoPlaces()
    res = await S.sync_folder(conn, _FakeDrive(tree, {"i1": _jpeg()}), _S3(), country="Bhutan", root_id="root",
                              match_destinations=True)
    assert res["destination_candidates_unavailable"] is False and res["matched_tour"] == 1
    assert conn.writes[0][19] is False


@pytest.mark.asyncio
async def test_weak_label_is_counted_never_written():
    class _Landmark(_Conn):
        async def fetch(self, sql, *a):
            if "geo.tour_place" in sql:
                return [{"tour_id": "11111111-1111-1111-1111-111111111111", "destination_id": "d-tk",
                         "destination_name": "Paro Taktsang", "place_name": None}]
            return await super().fetch(sql, *a)

    tree = {"root": [DriveFile("f1", "THE DRUK PATH", FOLDER_MIME, None, None)],
            "f1": [_img("i1", "Paro (3).jpg")]}
    conn = _Landmark()
    res = await S.sync_folder(conn, _FakeDrive(tree, {"i1": _jpeg()}), _S3(), country="Bhutan", root_id="root")
    assert res["destination_weak"] == 1 and res["matched_destination"] == 0
    assert conn.writes[0][8] is None


def test_upsert_destination_rules_in_order():
    """The rules themselves run on real Postgres in tests/integration/test_aa671_photo_destination_match.py."""
    import inspect
    assert "UPSERT_SQL" in inspect.getsource(S.sync_folder)
    flat = " ".join(S.UPSERT_SQL.split())
    assert ("destination_id = CASE WHEN place_photo.status = 'rejected' "
            "OR (place_photo.destination_match_source = 'manual' AND place_photo.destination_id IS NOT NULL) "
            "THEN place_photo.destination_id "
            "WHEN {meanwhile} THEN place_photo.destination_id "                  # AA-1414: decided during the run
            "WHEN NOT {keep} AND place_photo.tour_id IS DISTINCT FROM EXCLUDED.tour_id THEN EXCLUDED.destination_id "
            "WHEN $20 THEN EXCLUDED.destination_id "
            "ELSE coalesce(place_photo.destination_id, EXCLUDED.destination_id) END").format(
                meanwhile=" ".join(S.DECIDED_MEANWHILE.split()), keep=" ".join(S.KEEP_ROW.split())) in flat
    assert "CASE WHEN $9::uuid IS NULL THEN NULL ELSE 'auto' END" in flat
