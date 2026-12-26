"""AA-1181 (f), S300 — photo credits: read from the image file's metadata at sync time (services/photos/credit.py),
written by the photo sync with every download, and the revalidation's brand word list read as a list.

Why: the photo library answered ``credit: null`` for every photo because the sync never wrote the column (CIS 198
created it); the credits are inside the files (EXIF / IPTC / XMP), measured on a sample of the stored originals
(S300: 4 of 28 name someone). The backfill of the rows stored before reads the same function
(scripts/aa1181/photo_credit_backfill.py).
"""
import asyncio
import io
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image

from services.photos import cdn_state as CS
from services.photos import credit as C
from services.photos import sync as S
from services.photos.drive import DriveFile


def _jpeg(exif: dict | None = None, app13: bytes = b"", xmp: bytes = b"") -> bytes:
    """A small JPEG with the given EXIF IFD0 tags, an APP13 (IPTC) segment and an XMP APP1 segment."""
    buf = io.BytesIO()
    im = Image.new("RGB", (32, 24), (90, 140, 200))
    ex = Image.Exif()
    for tag, value in (exif or {}).items():
        ex[tag] = value
    im.save(buf, "JPEG", exif=ex.tobytes() if exif else b"")
    data = buf.getvalue()
    extra = b""
    if xmp:
        payload = b"http://ns.adobe.com/xap/1.0/\x00" + xmp
        extra += b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
    if app13:
        extra += b"\xff\xed" + (len(app13) + 2).to_bytes(2, "big") + app13
    return data[:2] + extra + data[2:]          # right after SOI


def _iptc(records: dict[tuple[int, int], str]) -> bytes:
    """An APP13 "Photoshop 3.0" segment holding one 8BIM 0x0404 (IPTC IIM) resource."""
    iim = b"".join(b"\x1c" + bytes([r, d]) + len(v.encode()).to_bytes(2, "big") + v.encode()
                   for (r, d), v in records.items())
    if len(iim) % 2:
        iim += b"\x00"
    res = b"8BIM" + (0x0404).to_bytes(2, "big") + b"\x00\x00" + len(iim).to_bytes(4, "big") + iim
    return b"Photoshop 3.0\x00" + res


def _xmp(creator: str = "", rights: str = "", credit: str = "") -> bytes:
    parts = []
    if creator:
        parts.append(f"<dc:creator><rdf:Seq><rdf:li>{creator}</rdf:li></rdf:Seq></dc:creator>")
    if rights:
        parts.append(f'<dc:rights><rdf:Alt><rdf:li xml:lang="x-default">{rights}</rdf:li></rdf:Alt></dc:rights>')
    attr = f' photoshop:Credit="{credit}"' if credit else ""
    return (f'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            f'<rdf:Description{attr}>{"".join(parts)}</rdf:Description></rdf:RDF></x:xmpmeta>').encode()


# ── what one file names ───────────────────────────────────────────────────────────────────────────────────────────

def test_exif_copyright_alone_is_the_credit():
    assert C.extract_credit(_jpeg({0x8298: "Zz Quillmoor"})) == "Zz Quillmoor"


def test_a_stock_notice_loses_its_boilerplate_and_keeps_the_agency():
    data = _jpeg({0x013B: "zzlens", 0x8298: "Copyright (c) 2017 zzlens/Stockzz.  No use without permission."})
    assert C.extract_credit(data) == "zzlens/Stockzz"


def test_an_iptc_credit_line_wins_with_the_creator_in_front():
    data = _jpeg(app13=_iptc({(2, 80): "zzlens", (2, 110): "Stockzz", (2, 116): "(c) Stockzz"}))
    assert C.extract_credit(data) == "zzlens / Stockzz"


def test_xmp_fields_are_read_and_a_label_is_dropped():
    assert C.extract_credit(_jpeg(xmp=_xmp(credit="Credit: Zz Ann/Alamyzz Photo"))) == "Zz Ann/Alamyzz Photo"
    assert C.extract_credit(_jpeg(xmp=_xmp(creator="Zz Ann", rights="© 2015-2018 Zz Ann. All rights reserved."))) \
        == "Zz Ann"
    assert C.extract_credit(_jpeg(xmp=_xmp(creator="Zz &amp; Co"))) == "Zz & Co"


def test_a_windows_author_tag_is_read():
    data = _jpeg({0x9C9D: "Zz Win".encode("utf-16-le") + b"\x00\x00"})
    assert C.extract_credit(data) == "Zz Win"


@pytest.mark.parametrize("exif", [{}, {0x8298: "    "}, {0x013B: "Canon"}, {0x8298: "Copyright 2019"},
                                  {0x013B: "unknown", 0x8298: "All rights reserved"}, {0x010F: "FUJIFILM"}])
def test_values_that_name_nobody_give_no_credit(exif):
    assert C.extract_credit(_jpeg(exif)) is None


def test_bad_bytes_and_a_cut_header_never_raise():
    assert C.extract_credit(b"") is None
    assert C.extract_credit(b"not an image at all") is None
    data = _jpeg({0x8298: "Zz Quillmoor"})
    assert C.extract_credit(data[: len(data) // 2]) in ("Zz Quillmoor", None)   # never an exception


def test_the_header_holds_the_credit_of_a_big_file():
    data = _jpeg({0x8298: "Zz Quillmoor"}) + b"\x00" * (2 * C.HEADER_BYTES)
    assert C.extract_credit(data[:C.HEADER_BYTES]) == "Zz Quillmoor"


def test_a_png_xmp_packet_is_read():
    from PIL import PngImagePlugin
    info = PngImagePlugin.PngInfo()
    info.add_itxt("XML:com.adobe.xmp", _xmp(creator="Zz Png").decode())
    buf = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buf, "PNG", pnginfo=info)
    assert C.extract_credit(buf.getvalue()) == "Zz Png"


def test_an_xmp_packet_larger_than_the_cap_is_ignored_and_a_small_one_read():
    """A closing tag far into a big file never makes the whole span a packet (review S300: up to 40 MiB decoded)."""
    big = _xmp(creator="Zz Far").replace(b"<rdf:RDF", b"<rdf:RDF" + b" " * (5 << 20), 1)
    assert C.extract_credit(_jpeg(xmp=big[:60000]) + big) is None              # start tag, end 5 MiB later
    padded = _xmp(creator="Zz Near").replace(b"<rdf:RDF", b"<rdf:RDF" + b" " * (C.XMP_MAX - 2048), 1)
    assert len(padded) < C.XMP_MAX and C.extract_credit(_jpeg(xmp=padded)) == "Zz Near"
    huge = b"<x:xmpmeta>" + b"z" * (C.XMP_MAX + 10) + b"<dc:creator>Zz</dc:creator></x:xmpmeta>"
    assert C._xmp(huge) == {}


@pytest.mark.parametrize("raw, credit", [
    ("John Zz <john@zz.example.com>", "John Zz"),
    ("Jane Zz (+84 912 345 678)", "Jane Zz"),
    ("Studio Zz, www.zz-photo.com", "Studio Zz"),
    ("https://zz.example.org/p/1 Ann Zz", "Ann Zz"),
    ("Zz Ann, tel 0912345678, ann@zz.vn", "Zz Ann"),
    ("Zz / zzphoto.com / +1 (415) 555-0199", "Zz"),
    ("zz@zz.example.com", None),
])
def test_contacts_never_reach_the_credit(raw, credit):
    assert C.compose(creator=raw) == credit
    assert C.compose(rights=f"Copyright 2020 {raw}. All rights reserved.") == credit
    out = C.extract_credit(_jpeg({0x013B: raw}))
    assert out == credit and (out is None or ("@" not in out and "www" not in out))


def test_a_boilerplate_only_notice_does_not_hide_the_next_one():
    # EXIF Copyright says only "Copyright 2019"; the XMP rights name the agency: the agency is the credit
    data = _jpeg({0x8298: "Copyright 2019"}, xmp=_xmp(rights="(c) Stockzz"))
    assert C.extract_credit(data) == "Stockzz"


def test_compose_rules_and_length_cap():
    assert C.compose(creator="Zz Ann", rights="(c) Zz Ann") == "Zz Ann"
    assert C.compose(creator="Zz Ann", rights="Stockzz") == "Zz Ann / Stockzz"
    assert C.compose(credit_line="Photo by Zz Ann") == "Zz Ann"
    assert C.compose(creator="Byron Zz") == "Byron Zz"                   # "By" inside a name is kept
    assert C.compose() is None
    long = C.compose(creator="Zz " + "word " * 60)
    assert long is not None and len(long) <= C.MAX_LEN


# ── the sync writes it with every download ────────────────────────────────────────────────────────────────────────

class _Conn:
    def __init__(self):
        self.writes = []

    def transaction(self):
        class _Tx:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False
        return _Tx()

    async def fetch(self, sql, *a):
        return []

    async def fetchval(self, sql, *a):      # AA-1480: no reject waits for its check
        return None

    async def execute(self, sql, *a):
        if "set_config" in sql:
            return
        if sql in (CS.STORE_LOCK_SQL, CS.MARK_STEM_SQL, CS.STORE_UNLOCK_SQL):     # around every store
            return
        self.writes.append(a)


class _Drive:
    def __init__(self, blobs):
        self.blobs = blobs

    async def list_children(self, folder_id):
        return [DriveFile(fid, f"{fid}.jpg", "image/jpeg", "2026-09-01T00:00:00Z", 1000) for fid in self.blobs] \
            if folder_id == "root" else []

    async def download_to(self, file_id, dest, *, thumbnail_link=None, max_bytes=None):
        dest.write(self.blobs[file_id])
        return len(self.blobs[file_id])


class _S3:
    def put_object(self, **kw):
        pass


def test_the_sync_passes_the_file_credit_as_the_last_argument():
    conn = _Conn()
    blobs = {"zz1": _jpeg({0x8298: "Zz Quillmoor"}), "zz2": _jpeg()}
    asyncio.run(S.sync_folder(conn, _Drive(blobs), _S3(), country="Bhutan", root_id="root"))
    credits = {w[0]: w[22] for w in conn.writes}
    assert credits == {"zz1": "Zz Quillmoor", "zz2": None}


def test_the_upsert_writes_the_credit_only_with_a_download():
    flat = " ".join(S.UPSERT_SQL.split())
    # AA-1367 (CIS 528) appended tour_match_rule ($24) after the credit; AA-1413 (CIS 541) drive_source_id and md5
    assert "destination_match_source, credit, tour_match_rule, drive_source_id, md5, " \
           "match_source, drive_folder_id)" in flat                        # AA-1414 (CIS 548) the last two
    assert "'auto' END, $23, $24, $25::uuid, $26, coalesce($27::text, 'auto'), $28)" in flat
    assert "credit = CASE WHEN $11::text IS NOT NULL THEN $23 ELSE place_photo.credit END" in flat


# ── the revalidation reads the brand's words as a list (the jsonb arrives as text on its connection) ──────────────

def test_the_revalidation_passes_the_brand_words_as_words_not_characters():
    from api.routers import admin_pipeline

    gc = {"id": "c", "tour_id": "t", "tenant_id": "00000000-0000-0000-0000-000000000001", "version_num": 1,
          "aa_name": "T", "aa_subtitle": None, "aa_summary": None, "aa_description": None,
          "aa_highlights": "[]", "aa_itineraries": None, "mobile_card_text": None, "seo_title": None,
          "seo_meta": None, "seo_keywords_used": "[]", "og_tags": "{}", "brand_rules_version": 1, "metadata": "{}",
          "edited_at": None, "src_name": "T", "country": "Vietnam", "duration": "2 days", "src_subtitle": None,
          "src_summary": None, "src_description": None, "src_highlights": "[]", "src_itineraries": None,
          "price_raw": None, "inclusions": None, "exclusions": None, "group_size": None, "best_time_to_go": None}
    brand = {"forbidden_words": json.dumps(["deals", "book now"]), "voice_examples": json.dumps(["zz one"])}
    conn = MagicMock()
    conn.fetchrow = AsyncMock(side_effect=[gc, None])
    conn.close = AsyncMock()
    seen = {}

    def invoke(state):
        seen.update(state)
        raise RuntimeError("stop after the state is built")

    graph = MagicMock()
    graph.invoke.side_effect = invoke
    with patch("api.routers.admin_pipeline.asyncpg.connect", AsyncMock(return_value=conn)), \
         patch("api.routers.admin_pipeline._resolve_brand_rule", AsyncMock(return_value=brand)), \
         patch("services.content_generation.graph.build_revalidation_graph", MagicMock(return_value=graph)), \
         pytest.raises(RuntimeError):
        asyncio.run(admin_pipeline._revalidate_tour("c"))
    assert seen["brand_forbidden_words"] == ["deals", "book now"]
    assert seen["brand_voice_examples"] == ["zz one"]
    from services.content_generation.forbidden_words import all_forbidden, forbidden_in
    assert forbidden_in("A walk as the sun sets.", all_forbidden(seen["brand_forbidden_words"])) == set()


# ── the backfill script of the photos stored before (scripts/aa1181/photo_credit_backfill.py) ─────────────────────

class _BackfillConn:
    def __init__(self, rows):
        self.rows, self.updates = rows, []

    async def fetch(self, sql, country, cursor, limit):
        return [r for r in self.rows if r["id"] > cursor][:limit]

    async def fetchval(self, sql, *a):
        return 0

    async def execute(self, sql, *a):
        self.updates.append(a)
        return "UPDATE 1"

    async def close(self):
        pass


class _BackfillS3:
    def __init__(self, blobs):
        self.blobs, self.ranges = blobs, []

    def get_object(self, Bucket, Key, Range):
        self.ranges.append(Range)
        if Key not in self.blobs:
            raise KeyError(Key)
        return {"Body": io.BytesIO(self.blobs[Key])}


@pytest.mark.parametrize("apply", [False, True])
def test_the_backfill_reads_the_header_and_writes_only_when_applied(monkeypatch, capsys, apply):
    import importlib.util
    import pathlib
    import sys
    import types

    path = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "aa1181" / "photo_credit_backfill.py"
    spec = importlib.util.spec_from_file_location("aa1181_credit_backfill", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rows = [{"id": "00000000-0000-0000-0000-00000000000%d" % i, "country": "Bhutan", "s3_key_original": f"k{i}",
             "sha256": f"s{i}"} for i in (1, 2, 3)]
    conn = _BackfillConn(rows)
    s3 = _BackfillS3({"k1": _jpeg({0x8298: "Zz Quillmoor"}), "k2": _jpeg()})   # k3 missing: unreadable
    monkeypatch.setitem(sys.modules, "asyncpg", types.SimpleNamespace(connect=AsyncMock(return_value=conn)))
    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(client=lambda *a, **k: s3))
    monkeypatch.setenv("DATABASE_URL", "postgresql://zz/zz")
    monkeypatch.setenv("CREDIT_APPLY", "1" if apply else "0")
    asyncio.run(mod.main())
    out = capsys.readouterr().out
    assert "total read=3 found=1" in out and "unreadable=1" in out and "Zz Quillmoor" not in out   # counts only
    assert set(s3.ranges) == {f"bytes=0-{C.HEADER_BYTES - 1}"}
    assert conn.updates == ([("00000000-0000-0000-0000-000000000001", "Zz Quillmoor", "s1")] if apply else [])


# ── EXIF text written as UTF-8, read back by Pillow as Latin-1 ("© Jane Doe" arrived as "Â© Jane Doe") ─────────────

@pytest.mark.parametrize("tag", [0x8298, 0x013B])
def test_a_utf8_exif_credit_read_as_latin1_is_repaired(tag):
    data = _jpeg({tag: "© Jane Doe".encode("utf-8")})
    assert C.extract_credit(data) == "Jane Doe"


def test_an_accented_utf8_exif_name_is_repaired():
    data = _jpeg({0x013B: "Zoë Ångström".encode("utf-8"), 0x8298: "© 2021 Zoë Ångström".encode("utf-8")})
    assert C.extract_credit(data) == "Zoë Ångström"


def test_a_correct_ascii_credit_is_unchanged():
    assert C.extract_credit(_jpeg({0x8298: b"(c) Jane Doe"})) == "Jane Doe"
    assert C.fix_mojibake("Jane Doe / Stockzz") == "Jane Doe / Stockzz"


def test_a_genuine_latin1_credit_is_unchanged():
    # Latin-1 bytes in the file ("Müller" as 4D FC ...): not valid UTF-8, kept as Pillow read them
    assert C.extract_credit(_jpeg({0x013B: "Zz Müller".encode("latin-1")})) == "Zz Müller"
    for text in ("Zz Müller", "Ångström Zz", "Zoë", "Ã la carte", "© Jane Doe", "Zz 東京"):
        assert C.fix_mojibake(text) == text


def test_fix_mojibake_repairs_only_a_full_utf8_round_trip():
    assert C.fix_mojibake("Â© Jane Doe") == "© Jane Doe"
    assert C.fix_mojibake("ZoÃ« Ã\x85ngstrÃ¶m") == "Zoë Ångström"
    assert C.fix_mojibake("Â© Zz Müller") == "Â© Zz Müller"   # half garbled, half genuine: left as it is
    assert C.fix_mojibake("") == ""


# ── the repair of the credits stored garbled (scripts/aa1181/photo_credit_repair_mojibake.py) ─────────────────────

class _RepairConn:
    def __init__(self):
        self.executed = []

    async def fetch(self, sql):
        return [{"country": "Bhutan", "clearable": 2, "kept": 1}]

    async def execute(self, sql, *a):
        self.executed.append(" ".join(sql.split()))
        return "UPDATE 2"

    def transaction(self):
        class _Tx:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False
        return _Tx()

    async def close(self):
        pass


def _repair_module():
    import importlib.util
    import pathlib

    path = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "aa1181" / "photo_credit_repair_mojibake.py"
    spec = importlib.util.spec_from_file_location("aa1181_credit_repair", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("argv,env,apply", [([], "0", False), (["--apply"], "0", True), ([], "1", True)])
def test_the_repair_counts_and_clears_only_when_applied(monkeypatch, capsys, argv, env, apply):
    import sys
    import types

    mod = _repair_module()
    conn = _RepairConn()
    monkeypatch.setitem(sys.modules, "asyncpg", types.SimpleNamespace(connect=AsyncMock(return_value=conn)))
    monkeypatch.setenv("DATABASE_URL", "postgresql://zz/zz")
    monkeypatch.setenv("REPAIR_APPLY", env)
    asyncio.run(mod.main(argv))
    out = capsys.readouterr().out
    assert "country=Bhutan garbled_clearable=2 garbled_kept_no_original=1" in out
    assert f"cleared={2 if apply else 0}" in out
    if apply:
        (sql,) = conn.executed
        assert "SET credit = NULL" in sql and "s3_key_original IS NOT NULL" in sql and "status <> 'rejected'" in sql
        assert "'Â'" in sql and "'Ã'" in sql
    else:
        assert conn.executed == []


def test_the_repair_refuses_an_unknown_argument():
    with pytest.raises(SystemExit):
        _repair_module()._apply(["--aply"])
