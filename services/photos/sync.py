"""AA-708 — sync one CON photo folder (one country) from Google Drive into S3 + shared.place_photo.

Incremental: a file whose Drive modifiedTime is unchanged and already has its S3 sizes is not
downloaded again (its match is still refreshed). A manual assignment or a rejection made on the
admin Photos page is never overwritten.

AA-1367 (S308, business owner D6 / D7): a folder is matched to its tour by the tour SKU its name starts with
(match.match_folder; exact, a SKU two tours share is refused), then — while the setting
cis.content.photo_sync.name_fallback is on — by its name. place_photo.tour_match_rule (CIS 528) records which rule
matched, and the result reports the folders per rule (folder_report: the ones still to rename).

AA-1413 (CIS 541): one call syncs one Drive source (shared.drive_source; the hard-coded folder list is gone). The walk
reads the whole tree (services/photos/drive.walk_tree) and every item that is not a photo is counted by reason. Before
a download, a file whose Drive md5 is already stored is not downloaded again: its row points at the stored renditions
(``reused``). At most ``max_new`` files are downloaded per run (setting cis.photos.sync_max_new_per_run); the rest is
``deferred`` to the next run and gets no row yet. The format of a download is read from its bytes (``sniff``, Pillow +
pillow-heif), never from the file name. A file seen again under another folder, source or country follows it (folder
path, root, source, country). After a complete walk, :func:`mark_gone` sets the files of the source the walk no longer
saw to status ``gone`` (a soft delete; a rejected row keeps its status and only gets gone_at).

AA-1413 follow-up (S313, CIS 544): the worker (1 GB) was OOM-killed twice on the Laos source. A camera JPEG that carries
an embedded preview opens in Pillow as format MPO, which the JPEG-only reduced decode skipped: an 8000x6000 file was
decoded at full size (~600 MB with its copies). Now a download is streamed to a temporary file (never one bytes object),
every JPEG-family file is decoded at a reduced scale, a large decode is shrunk once before the renditions are cut,
images are closed as soon as they are used, and the decodes running at once across every photo_sync job of the worker
share a memory budget (setting cis.photos.sync_decode_budget_mb, each file's cost estimated from its header; a file
whose cost is at least the budget runs alone). A file over cis.photos.sync_max_file_mb is not downloaded: it is counted
as ``too_large`` and gets no row.
"""
from __future__ import annotations

import asyncio
import ctypes
import hashlib
import io
import math
import os
import re
import tempfile
import weakref
from collections import Counter, deque
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, AsyncIterator, Awaitable, BinaryIO, Callable, Optional, Union
from urllib.parse import quote

import structlog

from services.photos.credit import HEADER_BYTES, extract_credit
from services.photos.drive import DriveClient, FileTooLarge, WalkResult, walk_tree
from services.photos.policy import MemoryPolicy
from shared.aws_client.bronze import bronze_bucket
from services.photos.match import (AMBIGUOUS, NAME, SKU, SKU_DUPLICATE, UNMATCHED, WEAK, build_sku_index, match_folder,
                                   place_label, resolve_destination, sku_key)

logger = structlog.get_logger()

# AA-995: "medium" (960 w) is the phone hero size (a ~850 CSS px hero takes the 1600 w file otherwise). Files stored
# before it existed get it from services/jobs/photo_medium_backfill_job.py (rendered from the stored original).
SIZES = {"large": 1600, "medium": 960, "small": 600}
# GET /content/photos/{id}?size=: the files tried in order. A 960 w request falls back to the 1600 w file until the
# backfill has rendered it; never to the original (up to 14 MB, not a web image).
SIZE_FALLBACK = {"small": ("small",), "medium": ("medium", "large"), "large": ("large",), "original": ("original",)}
MAX_CONSECUTIVE_ERRORS = 10   # Drive quota reached: stop the job, the next sync resumes


class DriveQuotaStop(RuntimeError):
    pass


# The stored-original read ceiling of the 960 w backfill (services/jobs/photo_medium_backfill_job.py). The sync itself
# reads its per-file ceiling from the setting cis.photos.sync_max_file_mb (CIS 544).
MAX_BYTES = 40 * 1024 * 1024
# Folders listed by name in one job result; the counts are complete and GET /admin/photos/sku-report lists every
# folder.
FOLDER_REPORT_MAX = 25   # technical-constant: keeps shared.job.result small; the counts stay complete

# AA-1413: the source kinds that import photos (a 'sheets' source is read by AA-1415, a 'root' source only lists its
# child folders for a person to confirm as sources).
PHOTO_KINDS = ("auto", "tour_folders", "place_library")


def public_base() -> str:
    return os.environ.get("PUBLIC_API_BASE", "https://api-cis.lumiguides.it.com").rstrip("/")


def photo_bucket() -> str:
    return os.environ.get("PHOTO_BUCKET") or bronze_bucket()


# AA-844: the photos CDN (AA-CIS-Infra accounts/aa365/photos_cdn.tf) serves the bucket's photos/
# prefix at its root (CloudFront origin_path /photos), so photos/<slug>/<file> is <base>/<slug>/<file>.
PHOTO_KEY_PREFIX = "photos/"
_CDN_OFF = ("", "off")


def photo_cdn_base() -> Optional[str]:
    """Base URL of the photos CDN, or None when it is switched off (PHOTO_CDN_BASE=off: the public
    route falls back to a presigned S3 URL). A code default like public_base(), so no deployed
    config is needed."""
    base = os.environ.get("PHOTO_CDN_BASE", "https://img.lumiguides.it.com").strip()
    return None if base.lower() in _CDN_OFF else base.rstrip("/")


def cdn_url(key: Optional[str], sha256: Optional[str] = None) -> Optional[str]:
    """CDN URL of one stored photo key, or None (CDN off, or a key outside photos/ the CDN can not
    reach). ``?v=<sha256[:12]>`` of the source bytes busts the edge cache when a Drive edit
    overwrites the same key (the CDN cache key is path + v)."""
    base = photo_cdn_base()
    if not base or not key or not key.startswith(PHOTO_KEY_PREFIX):
        return None
    url = f"{base}/{quote(key[len(PHOTO_KEY_PREFIX):], safe='/')}"
    return f"{url}?v={sha256[:12]}" if sha256 else url


def country_slug(country: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", country.lower()).strip("-")


def s3_key(country: str, file_id: str, size: str, ext: str = "jpg") -> str:
    slug = country_slug(country)
    if size == "original":
        return f"photos/{slug}/{file_id}-orig.{ext}"
    return f"photos/{slug}/{file_id}-{SIZES[size]}.webp"


# Pillow format -> (stored extension, Content-Type) of the original. .jfif / .jpe / no extension are JPEG (CON-44).
_FORMATS = {"JPEG": ("jpg", "image/jpeg"), "MPO": ("jpg", "image/jpeg"), "PNG": ("png", "image/png"),
            "WEBP": ("webp", "image/webp"), "AVIF": ("avif", "image/avif"), "HEIF": ("heic", "image/heic"),
            "GIF": ("gif", "image/gif"), "TIFF": ("tif", "image/tiff"), "BMP": ("bmp", "image/bmp")}


class DecodeError(ValueError):
    """The bytes are not an image Pillow can read (counted as decode_error)."""


_heif_registered = False


def register_heif() -> bool:
    """Teach Pillow HEIC / HEIF (pillow-heif; Pillow 13 reads AVIF itself). Once per process; False when the package
    is missing (a HEIC file is then a decode_error, never a crash)."""
    global _heif_registered
    if not _heif_registered:
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
            _heif_registered = True
        except ImportError:   # pragma: no cover — the image installs it (requirements.txt)
            return False
    return True


# An image to read: its bytes, a path, or a seekable binary file (read from its start).
ImageSource = Union[bytes, bytearray, str, "os.PathLike[str]", BinaryIO]


def _source(src: ImageSource):
    if isinstance(src, (bytes, bytearray, memoryview)):
        return io.BytesIO(src)
    if hasattr(src, "seek"):
        src.seek(0)
    return src


def sniff(data: ImageSource) -> tuple[str, str]:
    """(extension, Content-Type) of an image from its bytes, never from its name. Raises DecodeError."""
    from PIL import Image, UnidentifiedImageError
    register_heif()
    try:
        with Image.open(_source(data)) as im:
            fmt = (im.format or "").upper()
    except (UnidentifiedImageError, OSError, ValueError) as e:
        raise DecodeError(f"not a readable image: {type(e).__name__}") from None
    if fmt not in _FORMATS:
        raise DecodeError(f"unsupported image format {fmt or 'unknown'}")
    return _FORMATS[fmt]


# EXIF orientation -> the transpose that shows the image upright (the map of Pillow's ImageOps.exif_transpose).
_ORIENTATION_TAG = 0x0112
_TRANSPOSE = {2: "FLIP_LEFT_RIGHT", 3: "ROTATE_180", 4: "FLIP_TOP_BOTTOM", 5: "TRANSPOSE", 6: "ROTATE_270",
              7: "TRANSVERSE", 8: "ROTATE_90"}
_QUARTER_TURNS = frozenset({5, 6, 7, 8})
REDUCING_GAP = 2.0   # technical-constant: Pillow's thumbnail default (reduce by whole steps to >= 2x, then bicubic)


def _fit(w: int, h: int, box: tuple[int, int]) -> tuple[int, int]:
    """The size ``Image.thumbnail(box)`` gives a w x h image (Pillow's own aspect rule), or (w, h) when it fits."""
    x, y = box
    if x >= w and y >= h:
        return w, h

    def round_aspect(number: float, key) -> int:
        return max(min(math.floor(number), math.ceil(number), key=key), 1)

    aspect = w / h
    if x / y >= aspect:
        x = round_aspect(y * aspect, key=lambda n: abs(aspect - n / y))
    else:
        y = round_aspect(x / aspect, key=lambda n: 0 if n == 0 else abs(aspect - x / n))
    return x, y


def _swap(im, new):
    """Close ``im`` (its pixels are freed now, not at the next garbage collection) and go on with ``new``."""
    if new is not im:
        im.close()
    return new


def _draft(opened, largest: int) -> None:
    """Ask a JPEG-family file (JPEG, and MPO: a camera JPEG with an embedded preview) to decode at a reduced scale
    whose both sides stay >= the largest rendition. Lazy: only the size changes until the pixels are read."""
    from PIL import JpegImagePlugin
    if isinstance(opened, JpegImagePlugin.JpegImageFile):
        w, h = opened.size
        # draft() only scales down while BOTH sides stay >= the request — ask in the image's ratio.
        opened.draft("RGB", (largest, max(1, largest * h // w)) if w >= h else (max(1, largest * w // h), largest))


# Pillow keeps RGB, RGBA and CMYK pixels in 4 bytes; make_sizes holds the decode and at most one more copy of it.
_DECODE_BYTES_PER_PIXEL = 4 * 2   # technical-constant: Pillow's pixel layout, not a policy


def decode_cost(data: ImageSource, sizes: Optional[dict[str, int]] = None) -> Optional[int]:
    """The memory make_sizes needs for this image, estimated from its header (the decoded size after the reduced JPEG
    decode, times :data:`_DECODE_BYTES_PER_PIXEL`); None when the header cannot be read (the decode will fail)."""
    from PIL import Image
    register_heif()
    try:
        with Image.open(_source(data)) as opened:
            _draft(opened, max((sizes or SIZES).values()))
            w, h = opened.size
    except Exception:  # noqa: BLE001 — sniff / make_sizes report an unreadable file; this only sizes the budget
        return None
    return w * h * _DECODE_BYTES_PER_PIXEL


def make_sizes(data: ImageSource, sizes: Optional[dict[str, int]] = None) -> tuple[dict[str, bytes], int, int]:
    """WebP renditions (``sizes``: name -> width, default SIZES) of one image, EXIF rotation applied. Returns
    (renditions, w, h) — w/h of the ORIGINAL.

    S207: decoding a full 8256x5504 original (45 MP, ~180 MB in Pillow, plus copies) inside the 1 GB task OOM-killed
    it. Memory stays bounded by the renditions, not the original:
      - a JPEG-family file (JPEG, and MPO: a camera JPEG with an embedded preview, AA-1413 S313) is decoded at a
        reduced scale (``draft``, both sides >= the largest rendition);
      - any other decode much larger than the largest rendition is shrunk once by whole steps (``reduce``, down to
        >= 2x it, the first step Pillow's thumbnail takes too) before the rotation and the renditions;
      - every intermediate image is closed as soon as the next one exists.
    Each rendition has the size ``thumbnail((width, 4 * width))`` gave the decoded image before (same Pillow rule) and
    is resized with the same filter (bicubic, reducing gap 2); without the shrink step the pixels are the same."""
    from PIL import Image
    register_heif()
    widths = sizes or SIZES
    largest = max(widths.values())
    with Image.open(_source(data)) as opened:
        w, h = opened.size
        _draft(opened, largest)
        orientation = opened.getexif().get(_ORIENTATION_TAG, 1)
        method = getattr(Image.Transpose, _TRANSPOSE[orientation]) if orientation in _TRANSPOSE else None
        dw, dh = opened.size                                     # the decoded size (after the draft)
        tw, th = (dh, dw) if orientation in _QUARTER_TURNS else (dw, dh)   # as shown
        opened.load()
        im = opened
        if im.mode not in ("RGB", "L"):
            im = _swap(im, im.convert("RGB"))
        fx, fy = _fit(tw, th, (largest, largest * 4))
        if orientation in _QUARTER_TURNS:
            fx, fy = fy, fx
        factor = (int(dw / fx / REDUCING_GAP) or 1, int(dh / fy / REDUCING_GAP) or 1)
        if factor != (1, 1):
            im = _swap(im, im.reduce(factor))
        if method is not None:
            im = _swap(im, im.transpose(method))
        if im.mode != "RGB":
            im = _swap(im, im.convert("RGB"))
        out: dict[str, bytes] = {}
        try:
            for name, width in widths.items():
                size = _fit(tw, th, (width, width * 4))
                copy = im if im.size == size else im.resize(size, Image.Resampling.BICUBIC, reducing_gap=REDUCING_GAP)
                buf = io.BytesIO()
                copy.save(buf, "WEBP", quality=85, method=4)
                out[name] = buf.getvalue()
                if copy is not im:
                    copy.close()
        finally:
            im.close()
    if (tw > th) != (w > h):   # EXIF rotated: report the displayed orientation
        w, h = h, w
    return out, w, h


_libc: Any = None


def trim_heap() -> None:
    """Hand the freed heap of a large decode back to the OS (glibc keeps freed pages in each thread's arena, so the
    worker's resident size only grew from file to file). A no-op where glibc is not there."""
    global _libc
    if _libc is False:
        return
    try:
        if _libc is None:
            _libc = ctypes.CDLL("libc.so.6")
        _libc.malloc_trim(0)
    except (OSError, AttributeError):
        _libc = False


class DecodeBudget:
    """The image memory the worker decodes at once, shared by every photo_sync job of the process (one per event loop).

    A file takes ``min(its decode cost, budget)`` (:func:`decode_cost`); it starts when it fits next to the files
    already decoding, or when nothing is decoding (so a file whose cost is at least the budget runs alone). First
    come, first served: a large file waiting for the room is never overtaken by smaller ones."""

    def __init__(self) -> None:
        self.in_use = 0
        self.running = 0
        self._waiting: deque = deque()

    def _fits(self, need: int, budget: int) -> bool:
        return self.running == 0 or self.in_use + need <= budget

    def _take(self, need: int) -> None:
        self.in_use += need
        self.running += 1

    def _release(self, need: int) -> None:
        self.in_use -= need
        self.running -= 1
        while self._waiting:
            w_need, w_budget, fut = self._waiting[0]
            if fut.done():                       # cancelled while waiting
                self._waiting.popleft()
                continue
            if not self._fits(w_need, w_budget):
                break
            self._waiting.popleft()
            self._take(w_need)
            fut.set_result(None)

    @asynccontextmanager
    async def hold(self, size: int, budget: int) -> AsyncIterator[None]:
        need = max(1, min(int(size), int(budget)))
        if not self._waiting and self._fits(need, budget):
            self._take(need)
        else:
            fut = asyncio.get_running_loop().create_future()
            self._waiting.append((need, budget, fut))
            try:
                await fut
            except asyncio.CancelledError:
                if fut.done() and not fut.cancelled():   # granted, then cancelled before it ran
                    self._release(need)
                raise
        try:
            yield
        finally:
            self._release(need)


_budgets: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, DecodeBudget]" = weakref.WeakKeyDictionary()


def decode_budget() -> DecodeBudget:
    """The decode budget of the running event loop (the worker runs every job on one loop)."""
    loop = asyncio.get_running_loop()
    budget = _budgets.get(loop)
    if budget is None:
        budget = _budgets[loop] = DecodeBudget()
    return budget


async def destination_candidates(conn, tour_ids) -> Optional[dict[str, list[tuple[str, str]]]]:
    """tour id -> [(destination id, name)] of that tour's places (services.photos.destinations, AA-671 S257: the
    geo.tour_place rows of the tour's source key + the current graph build's stops). Fails open — a sync must not stop
    because the place pipeline is unreadable — but loudly, and returns None (not {}): the caller then matches no
    destination this run AND must not re-match (a re-match would clear every automatic destination, review S257).

    AA-860 (X1 S15) replaced the read of the frozen tripplanner.* tables with the CIS place pipeline (schema geo);
    S257 keys the read by the photo's own raw tour (its source key) instead of the live tour of the country, so a
    photo matched to a tour variant still finds the places of its source."""
    from services.photos.destinations import tour_candidates
    try:
        return await tour_candidates(conn, tour_ids)
    except Exception as e:
        logger.error("photo_sync_destination_candidates_unavailable", error=str(e)[:200])
        return None


# One photo row. Destination rules (AA-671 S257; destination_match_source, CIS 303):
#   - a rejected row, or a destination set by hand (source 'manual', the assign route), is never changed (a 'manual'
#     source left on an empty destination — the place was deleted, FK ON DELETE SET NULL — protects nothing);
#   - an automatic destination belongs to the tour it was matched against: when the automatic tour changes in this
#     statement (folder renamed, the tour match changed), the destination is this run's answer for the new tour;
#   - $20 (re-match this row: match_destinations=True AND this run read the tour's places) takes this run's answer;
#   - otherwise an automatic destination is kept, and an empty one is filled.
# The status keeps 'matched' for a row with no tour only while its destination is kept.
# Parameters: $1..$18 the row, $19 keep the tour + status (manual / rejected row), $20 re-match, $21/$22 renditions,
# $23 the credit read from the downloaded file (AA-1181 f, services/photos/credit.py): written only with a download
# ($11 set), so the file's own metadata decides it; a row not downloaded this run keeps its credit.
# $24 how the tour was matched ('sku' / 'name' / NULL, AA-1367 CIS 528), kept with the tour on a manual / rejected row.
# A tour-bound sheet fact (photo_kind tour_cover / body and its sort_order) belongs to the tour it was set for: when the
# sync moves the photo to another tour (folder renamed to another SKU), it is cleared (and the one-cover-per-tour index
# can never be hit by a sync).
# AA-1413 (CIS 541): $25 the source whose walk saw the file, $26 its Drive md5 when this row's renditions are those
# bytes (downloaded, reused from another row of the same md5, or unchanged). A file seen again follows its new folder,
# root, source and country (a move in Drive; a country cover role is cleared when the country changes), and a gone row
# comes back: gone_at cleared and its status recomputed (a hand-matched row is 'matched' again).
UPSERT_SQL = """
    INSERT INTO shared.place_photo (drive_file_id, drive_root_id, folder_path, country, tour_folder,
        file_name, place_label, tour_id, destination_id, status, s3_key_large, s3_key_small, width,
        height, bytes, sha256, drive_modified_at, error, synced_at, s3_key_original, s3_key_medium,
        destination_match_source, credit, tour_match_rule, drive_source_id, md5)
    VALUES ($1, $2, $3, $4, $5, $6, $7, $8::uuid, $9::uuid,
            CASE WHEN $18::text IS NOT NULL AND $11::text IS NULL THEN 'error' ELSE $10 END,
            $11, $12, $13, $14, $15, $16, $17, $18, now(), $21, $22,
            CASE WHEN $9::uuid IS NULL THEN NULL ELSE 'auto' END, $23, $24, $25::uuid, $26)
    ON CONFLICT (drive_file_id) DO UPDATE SET
        drive_root_id = EXCLUDED.drive_root_id, country = EXCLUDED.country,
        drive_source_id = coalesce(EXCLUDED.drive_source_id, place_photo.drive_source_id),
        md5 = coalesce($26, place_photo.md5), gone_at = NULL,
        folder_path = EXCLUDED.folder_path, tour_folder = EXCLUDED.tour_folder,
        file_name = EXCLUDED.file_name, place_label = EXCLUDED.place_label,
        tour_id = CASE WHEN $19 THEN place_photo.tour_id ELSE EXCLUDED.tour_id END,
        tour_match_rule = CASE WHEN $19 THEN place_photo.tour_match_rule ELSE EXCLUDED.tour_match_rule END,
        photo_kind = CASE WHEN NOT $19 AND place_photo.tour_id IS DISTINCT FROM EXCLUDED.tour_id
                               AND place_photo.photo_kind IN ('tour_cover', 'body') THEN NULL
                          WHEN place_photo.country IS DISTINCT FROM EXCLUDED.country
                               AND place_photo.photo_kind = 'country_cover' THEN NULL
                          ELSE place_photo.photo_kind END,
        sort_order = CASE WHEN NOT $19 AND place_photo.tour_id IS DISTINCT FROM EXCLUDED.tour_id
                               AND place_photo.photo_kind IN ('tour_cover', 'body') THEN NULL
                          WHEN place_photo.country IS DISTINCT FROM EXCLUDED.country
                               AND place_photo.photo_kind = 'country_cover' THEN NULL
                          ELSE place_photo.sort_order END,
        destination_id = CASE WHEN place_photo.status = 'rejected'
                                   OR (place_photo.destination_match_source = 'manual'
                                       AND place_photo.destination_id IS NOT NULL)
                                   THEN place_photo.destination_id
                              WHEN NOT $19 AND place_photo.tour_id IS DISTINCT FROM EXCLUDED.tour_id
                                   THEN EXCLUDED.destination_id
                              WHEN $20 THEN EXCLUDED.destination_id
                              ELSE coalesce(place_photo.destination_id, EXCLUDED.destination_id) END,
        destination_match_source = CASE WHEN place_photo.status = 'rejected'
                                             OR (place_photo.destination_match_source = 'manual'
                                                 AND place_photo.destination_id IS NOT NULL)
                                             THEN place_photo.destination_match_source
                                        WHEN NOT $19 AND place_photo.tour_id IS DISTINCT FROM EXCLUDED.tour_id
                                             THEN EXCLUDED.destination_match_source
                                        WHEN $20 THEN EXCLUDED.destination_match_source
                                        WHEN place_photo.destination_id IS NOT NULL
                                             THEN place_photo.destination_match_source
                                        ELSE EXCLUDED.destination_match_source END,
        status = CASE WHEN $19 AND place_photo.status = 'gone'
                           THEN CASE WHEN place_photo.tour_id IS NOT NULL OR place_photo.destination_id IS NOT NULL
                                     THEN 'matched' ELSE 'unmatched' END
                      WHEN $19 THEN place_photo.status
                      WHEN NOT $20 AND EXCLUDED.status = 'unmatched'
                           AND place_photo.destination_id IS NOT NULL
                           AND place_photo.tour_id IS NOT DISTINCT FROM EXCLUDED.tour_id THEN 'matched'
                      WHEN $18::text IS NOT NULL AND coalesce($11, place_photo.s3_key_large) IS NULL
                           THEN 'error'
                      ELSE EXCLUDED.status END,
        s3_key_large = coalesce($11, place_photo.s3_key_large),
        s3_key_small = coalesce($12, place_photo.s3_key_small),
        s3_key_original = coalesce($21, place_photo.s3_key_original),
        s3_key_medium = coalesce($22, place_photo.s3_key_medium),
        width = coalesce($13, place_photo.width), height = coalesce($14, place_photo.height),
        bytes = coalesce($15, place_photo.bytes), sha256 = coalesce($16, place_photo.sha256),
        credit = CASE WHEN $11::text IS NOT NULL THEN $23 ELSE place_photo.credit END,
        drive_modified_at = CASE WHEN $18::text IS NULL THEN EXCLUDED.drive_modified_at
                                 ELSE place_photo.drive_modified_at END,
        error = $18, synced_at = now(), updated_at = now()
"""


def _ts(value: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


# AA-1367: the SKU index reads every active tour (a SKU is one tour's code whatever its country row says); the name
# fallback reads the tours of the folder's country, as before.
SKU_TOURS_SQL = """SELECT rt.tour_id::text AS tour_id, rt.sku FROM silver_aa_internal.raw_tours rt
                    WHERE rt.source_status = 'active' AND rt.deleted_at IS NULL AND btrim(coalesce(rt.sku, '')) <> ''"""
NAME_TOURS_SQL = """SELECT rt.tour_id, rt.src_name,
                           (SELECT gc.aa_name FROM silver_aa_internal.generated_content gc
                             WHERE gc.tour_id = rt.tour_id ORDER BY gc.created_at DESC LIMIT 1) AS aa_name
                      FROM silver_aa_internal.raw_tours rt
                     WHERE rt.country = $1 AND rt.source_status = 'active' AND rt.deleted_at IS NULL"""
TOURS_WITHOUT_SKU_SQL = """SELECT rt.sku FROM silver_aa_internal.raw_tours rt
                            WHERE rt.country = $1 AND rt.source_status = 'active' AND rt.deleted_at IS NULL"""


async def folder_matcher(conn, country: str, name_fallback: Optional[bool] = None) -> Callable:
    """folder name -> match.FolderMatch, one answer per folder name (cached). name_fallback None = the setting."""
    if name_fallback is None:
        from services.photos.policy import name_fallback as read_name_fallback
        name_fallback = await read_name_fallback()
    index = build_sku_index((r["tour_id"], r["sku"]) for r in await conn.fetch(SKU_TOURS_SQL))
    # Folder names are often the rewritten (aa_name) title, so the latest written name counts too.
    tours = ([(str(r["tour_id"]), r["src_name"], r["aa_name"]) for r in await conn.fetch(NAME_TOURS_SQL, country)]
             if name_fallback else [])
    cache: dict = {}

    def match(folder: Optional[str]):
        if folder not in cache:
            cache[folder] = match_folder(folder, index, tours, bool(name_fallback))
        return cache[folder]
    return match


def folder_report(plan) -> dict:
    """Counts per folder rule and the folders still to rename (matched by name, unmatched, duplicate SKU); a photo
    whose tour is kept by hand counts under its folder's own rule."""
    folders: dict = {}
    for path, _f, tour_folder, *_rest, found in plan:
        key = " › ".join(path)
        entry = folders.setdefault(key, {"folder": tour_folder, "path": key, "rule": found.rule, "sku": found.sku,
                                         "tour_id": found.tour_id, "photos": 0})
        entry["photos"] += 1
    rules = [e["rule"] for e in folders.values()]
    todo = sorted((e for e in folders.values() if e["rule"] != SKU), key=lambda e: (e["rule"], e["path"]))
    return {"folders_by_sku": rules.count(SKU), "folders_by_name": rules.count(NAME),
            "folders_unmatched": rules.count(UNMATCHED), "folders_sku_duplicate": rules.count(SKU_DUPLICATE),
            "matched_by_sku": sum(e["photos"] for e in folders.values() if e["rule"] == SKU),
            "matched_by_name": sum(e["photos"] for e in folders.values() if e["rule"] == NAME),
            "folder_report": todo[:FOLDER_REPORT_MAX], "folder_report_truncated": len(todo) > FOLDER_REPORT_MAX}


async def tours_without_sku(conn, country: str) -> int:
    """Active tours of the country that have no usable SKU (their folders can only match by name or by hand)."""
    return sum(1 for r in await conn.fetch(TOURS_WITHOUT_SKU_SQL, country) if not sku_key(r["sku"]))


# AA-1413: the stored renditions of each md5 (the first row stored with it), reused for a new file of the same bytes.
MD5_STORED_SQL = """
    SELECT DISTINCT ON (md5) md5, s3_key_large, s3_key_small, s3_key_medium, s3_key_original, width, height, bytes,
           sha256, credit
      FROM shared.place_photo
     WHERE md5 = ANY($1::text[]) AND s3_key_large IS NOT NULL AND s3_key_small IS NOT NULL
       AND s3_key_original IS NOT NULL
     ORDER BY md5, created_at, id"""
EXISTING_SQL = """SELECT drive_file_id, drive_modified_at, s3_key_small, s3_key_original, match_source, status, tour_id,
                         md5, drive_source_id::text AS drive_source_id
                    FROM shared.place_photo WHERE drive_file_id = ANY($1::text[])"""


def _renditions(row) -> dict:
    return {"s3_key_original": row["s3_key_original"], "s3_key_medium": row.get("s3_key_medium"),
            "s3_key_large": row["s3_key_large"], "s3_key_small": row["s3_key_small"], "width": row["width"],
            "height": row["height"], "bytes": row["bytes"], "sha256": row["sha256"], "credit": row.get("credit")}


async def _stored_by_md5(conn, md5s: list[str]) -> dict[str, dict]:
    if not md5s:
        return {}
    return {r["md5"]: _renditions(dict(r)) for r in await conn.fetch(MD5_STORED_SQL, md5s)
            if r.get("md5") and r.get("s3_key_large")}


def _sha256(fp: BinaryIO) -> str:
    digest = hashlib.sha256()
    fp.seek(0)
    for chunk in iter(lambda: fp.read(1 << 20), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _store(s3, bucket: str, country: str, file_id: str, fp: BinaryIO, size: int) -> dict:
    """Read the format from the bytes, cut and store the WebP renditions and the original (streamed from ``fp``).
    Runs in a worker thread; ``fp`` holds the whole download."""
    try:
        ext, content_type = sniff(fp)
        try:
            sizes, w, h = make_sizes(fp)
        except Exception as e:  # noqa: BLE001 — Pillow knows the format but cannot decode these bytes
            raise DecodeError(f"cannot decode: {type(e).__name__}: {str(e)[:200]}") from None
        fp.seek(0)
        # the metadata segments sit before the pixels (services/photos/credit.py, the backfill reads the same)
        credit = extract_credit(fp.read(HEADER_BYTES))
        keys = {name: s3_key(country, file_id, name) for name in SIZES}
        for name, body in sizes.items():
            s3.put_object(Bucket=bucket, Key=keys[name], Body=body, ContentType="image/webp",
                          CacheControl="public, max-age=31536000")
        del sizes
        sha256 = _sha256(fp)
        orig_key = s3_key(country, file_id, "original", ext)
        fp.seek(0)
        s3.put_object(Bucket=bucket, Key=orig_key, Body=fp, ContentLength=size, ContentType=content_type,
                      CacheControl="public, max-age=31536000")
    finally:
        trim_heap()
    return {"s3_key_original": orig_key, "s3_key_medium": keys["medium"], "s3_key_large": keys["large"],
            "s3_key_small": keys["small"], "width": w, "height": h, "bytes": size, "sha256": sha256,
            "credit": credit}


async def _download(client, s3, bucket: str, country: str, f, memory: MemoryPolicy) -> dict:
    """Download one file into a temporary file (the task's disk, never one bytes object), then — within the worker's
    decode budget — read its format from the bytes and store the original and the WebP renditions. Raises
    FileTooLarge past the per-file ceiling (declared size, then the bytes actually streamed)."""
    if f.size and f.size > memory.max_file_bytes:
        raise FileTooLarge(f.size, memory.max_file_bytes)
    with tempfile.TemporaryFile(prefix="photo-sync-") as fp:
        size = await client.download_to(f.id, fp, thumbnail_link=f.thumbnail_link, max_bytes=memory.max_file_bytes)
        cost = await asyncio.to_thread(decode_cost, fp)
        async with decode_budget().hold(cost or memory.decode_budget_bytes, memory.decode_budget_bytes):
            return await asyncio.to_thread(_store, s3, bucket, country, f.id, fp, size)


def _keep_own_sources(photos, existing: dict, source_id: Optional[str], skipped: Counter) -> list:
    """A file reached through a shortcut whose row belongs to another source stays with that source (no tug of war)."""
    kept = []
    for w in photos:
        old = existing.get(w.file.id)
        if w.via_shortcut and source_id and old and old.get("drive_source_id") not in (None, source_id):
            skipped["shortcut_elsewhere"] += 1
            continue
        kept.append(w)
    return kept


def _plan(photos, existing: dict, kind: str, folder_match) -> list:
    """(path, file, tour folder, automatic tour, the tour the photo will carry, keep_match, folder match) per photo:
    the folder's match, or the kept tour of a manual / rejected row. A place library has no tour folder (its folders
    are places or regions; AA-1414 matches them)."""
    plan = []
    for w in photos:
        path, f = w.path, w.file
        tour_folder = path[-1] if path and kind != "place_library" else None   # the folder holding the image is the
        found_tour = folder_match(tour_folder)                                   # tour (Bhutan has a supplier level)
        old = existing.get(f.id)
        keep_match = bool(old and (old["match_source"] == "manual" or old["status"] == "rejected"))
        kept_tour = str(old["tour_id"]) if keep_match and old.get("tour_id") else None
        plan.append((path, f, tour_folder, found_tour.tour_id, kept_tour if keep_match else found_tour.tour_id,
                     keep_match, found_tour))
    return plan


def _unchanged(old: Optional[dict], f, modified) -> bool:
    """The row has its files and the same bytes: the same md5 or, for a row stored before CIS 541 without an md5, the
    same modifiedTime. A row without the original (synced before migration 202) is downloaded once more; a row without
    the 960 w file (before 301) is NOT: photo_medium_backfill renders it (AA-995)."""
    if not (old and old["s3_key_small"] and old.get("s3_key_original")):
        return False
    if old.get("md5") and f.md5:
        return old["md5"] == f.md5
    return old["drive_modified_at"] == modified


class _Run:
    """The per-run state of one source's sync: counts, skipped reasons, the md5 index and the download budget."""

    def __init__(self, client, s3, country: str, counts: dict, skipped: Counter, stored: dict, max_new: int,
                 dry_run: bool, memory: MemoryPolicy):
        self.client, self.s3, self.country, self.c, self.skipped = client, s3, country, counts, skipped
        self.stored, self.max_new, self.dry_run, self.memory = stored, max_new, dry_run, memory
        self.bucket = photo_bucket()
        self.attempts = 0
        self.consecutive_errors = 0

    async def renditions(self, f, old, modified) -> tuple[Optional[str], dict, Optional[str], Optional[str]]:
        """(action, renditions, md5 written, error); action None = no row this run (deferred past the cap, or a file
        over the per-file ceiling: too_large, never downloaded whole)."""
        if _unchanged(old, f, modified):
            self.c["unchanged"] += 1
            return "unchanged", {}, f.md5, None
        if f.md5 and f.md5 in self.stored:
            self.c["reused"] += 1
            return "reused", dict(self.stored[f.md5]), f.md5, None
        if f.size and f.size > self.memory.max_file_bytes:
            return self._too_large(f, FileTooLarge(f.size, self.memory.max_file_bytes))
        if self.attempts >= self.max_new:
            self.c["deferred"] += 1
            self.skipped["deferred_cap"] += 1
            return None, {}, None, None
        if self.dry_run:
            return "dry_run", {}, None, None
        self.attempts += 1
        try:
            meta = await _download(self.client, self.s3, self.bucket, self.country, f, self.memory)
        except FileTooLarge as e:     # the declared size was missing or wrong: the stream passed the ceiling
            return self._too_large(f, e)
        except Exception as e:  # one bad file must not stop the source
            return "error", {}, None, self._failed(f, e)
        if f.md5:
            self.stored[f.md5] = dict(meta)
        self.c["downloaded"] += 1
        self.consecutive_errors = 0
        return "downloaded", meta, f.md5, None

    def _too_large(self, f, e: FileTooLarge) -> tuple[None, dict, None, None]:
        """A file over cis.photos.sync_max_file_mb: counted by reason, no row, not an error (the nightly run stays
        green); it is looked at again on every run, so raising the setting brings it in."""
        self.c["too_large"] += 1
        self.skipped["too_large"] += 1
        logger.info("photo_sync_file_too_large", file_id=f.id, name=f.name, size=e.size, max_bytes=e.max_bytes)
        return None, {}, None, None

    def _failed(self, f, e: Exception) -> str:
        error = re.sub(r"key=[^&\s'\"]+", "key=***", str(e))[:500]
        self.c["errors"] += 1
        if isinstance(e, DecodeError):
            self.skipped["decode_error"] += 1
        else:
            self.consecutive_errors += 1
        logger.warning("photo_sync_file_failed", file_id=f.id, name=f.name, error=error)
        return error


async def sync_folder(conn, client: DriveClient, s3, *, country: str, root_id: str,
                      limit: Optional[int] = None, dry_run: bool = False,
                      match_destinations: bool = False, name_fallback: Optional[bool] = None,
                      progress: Optional[Callable[..., Awaitable[None]]] = None,
                      source_id: Optional[str] = None, kind: str = "auto", walked: Optional[WalkResult] = None,
                      max_new: Optional[int] = None, walk_max_depth: Optional[int] = None,
                      memory: Optional[MemoryPolicy] = None) -> dict:
    """Sync the photos of one Drive source (``root_id``) into ``country``. ``walked``: a walk already made (the job
    walks first so a failed walk never writes); else the tree is walked here to ``walk_max_depth`` (None = the
    setting). ``max_new``: downloads this run (None = the setting cis.photos.sync_max_new_per_run). ``memory``: the
    per-file ceiling and the decode budget (None = the settings cis.photos.sync_max_file_mb /
    sync_decode_budget_mb)."""
    if walked is None or max_new is None:
        from services.photos.policy import scale_policy
        scale = await scale_policy()
        max_new = scale.max_new_per_run if max_new is None else max_new
        if walked is None:
            walked = await walk_tree(client, root_id, max_depth=walk_max_depth or scale.walk_max_depth)
    photos = walked.photos[:limit] if limit else list(walked.photos)
    skipped = Counter(walked.skipped)
    c_walk = {"country": country, "source_id": source_id, "kind": kind, **walked.counts()}
    if kind not in PHOTO_KINDS:
        # a sheets / root source imports no photo: its counts only (the sheets are read by the sheet reconciler)
        return {**c_walk, "images": 0, "downloaded": 0, "reused": 0, "unchanged": 0, "deferred": 0, "too_large": 0,
                "errors": 0, "matched_tour": 0, "unmatched": 0}
    if memory is None:
        from services.photos.policy import memory_policy
        memory = await memory_policy()
    existing = {r["drive_file_id"]: dict(r) for r in await conn.fetch(EXISTING_SQL, [w.file.id for w in photos])}
    photos = _keep_own_sources(photos, existing, source_id, skipped)
    plan = _plan(photos, existing, kind, await folder_matcher(conn, country, name_fallback))
    # AA-671 S257: destinations are matched on every sync, against the places of the photo's OWN tour only (CIS place
    # pipeline, services.photos.destinations — never every place in the country), and only an unambiguous answer
    # counts (match.resolve_destination; a WEAK label-inside-a-name answer is counted, never written). Which existing
    # destination survives is UPSERT_SQL's rule: hand-set never changes, automatic follows its tour, match_destinations
    # re-matches the automatic ones. A re-match (match_destinations=True) takes this run's answer even when it is
    # "none", so it only runs for a tour whose places were read: never after a failed read, never for a tour with no
    # places (yet, e.g. re-extracting).
    candidates_read = await destination_candidates(conn, {p[4] for p in plan if p[4]})
    tour_places = candidates_read or {}
    stored = await _stored_by_md5(conn, sorted({w.file.md5 for w in photos if w.file.md5}))
    c = {**c_walk, "images": len(photos), "downloaded": 0, "reused": 0, "unchanged": 0, "deferred": 0, "too_large": 0,
         "matched_tour": 0, "matched_destination": 0, "destination_ambiguous": 0, "destination_weak": 0,
         "unmatched": 0, "errors": 0, "tour_folders": len({p[2] for p in plan if p[2]}),
         "destination_candidates_unavailable": candidates_read is None, "max_new_per_run": max_new,
         **memory.as_dict(),
         **folder_report(plan), "tours_without_sku": await tours_without_sku(conn, country)}
    run = _Run(client, s3, country, c, skipped, stored, max_new, dry_run, memory)

    for n, (path, f, tour_folder, tour_id, photo_tour, keep_match, found_tour) in enumerate(plan, 1):
        modified = _ts(f.modified_time)
        action, sizes_meta, md5_written, error = await run.renditions(f, existing.get(f.id), modified)
        if action is None:
            continue                     # past the per-run cap or too large: no row yet
        label = place_label(f.name)
        found = resolve_destination(label, tour_places.get(photo_tour, [])) if photo_tour else None
        dest_id = found.destination_id if found else None
        rematch = bool(match_destinations and photo_tour and tour_places.get(photo_tour))
        status = "matched" if (tour_id or dest_id) else "unmatched"
        _count_match(c, tour_id, dest_id, found, status)
        if dry_run:
            continue
        await conn.execute(
            UPSERT_SQL,
            f.id, root_id, " › ".join(path), country, tour_folder, f.name, label, tour_id, dest_id, status,
            sizes_meta.get("s3_key_large"), sizes_meta.get("s3_key_small"), sizes_meta.get("width"),
            sizes_meta.get("height"), sizes_meta.get("bytes"), sizes_meta.get("sha256"),
            modified, error, keep_match, rematch, sizes_meta.get("s3_key_original"),
            sizes_meta.get("s3_key_medium"), sizes_meta.get("credit"),
            found_tour.rule if found_tour.rule in (SKU, NAME) else None, source_id, md5_written)
        if progress and (n % 10 == 0 or n == len(plan)):
            await progress(step=country, done=n, total=len(plan))
        if run.consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
            raise DriveQuotaStop(f"{run.consecutive_errors} downloads failed in a row in {country} (last: {error}); "
                                 "stopped — the next sync resumes where this one stopped")
    c["skipped"] = dict(sorted(skipped.items()))
    return c


def _count_match(c: dict, tour_id, dest_id, found, status: str) -> None:
    c["matched_tour"] += bool(tour_id)
    c["matched_destination"] += bool(dest_id)
    c["destination_ambiguous"] += bool(found and found.outcome == AMBIGUOUS)
    c["destination_weak"] += bool(found and found.outcome == WEAK)
    c["unmatched"] += status == "unmatched"


# AA-1413: after a complete walk of a source, the rows of that source (or, before CIS 541's backfill, of its Drive root)
# the walk did not see. A rejected row keeps its status (a person's decision) and gets gone_at; a cover role (tour or
# country) is cleared so the one-cover indexes never hold a photo that is gone.
MARK_GONE_SQL = """
    UPDATE shared.place_photo
       SET status = CASE WHEN status = 'rejected' THEN status ELSE 'gone' END,
           gone_at = coalesce(gone_at, now()), updated_at = now(),
           photo_kind = CASE WHEN photo_kind IN ('tour_cover', 'country_cover') THEN NULL ELSE photo_kind END,
           sort_order = CASE WHEN photo_kind IN ('tour_cover', 'country_cover') THEN NULL ELSE sort_order END
     WHERE (drive_source_id = $1::uuid OR (drive_source_id IS NULL AND drive_root_id = $2))
       AND NOT (drive_file_id = ANY($3::text[])) AND gone_at IS NULL
       AND NOT EXISTS (SELECT 1 FROM unnest($4::text[]) AS x(prefix)
                        WHERE folder_path = x.prefix OR starts_with(folder_path, x.prefix || ' › '))"""


async def mark_gone(conn, *, source_id: str, root_id: str, seen: list[str], skip_paths: tuple = ()) -> int:
    """Soft-delete the files of a source a COMPLETE walk no longer saw (caller's duty: never after an incomplete walk,
    a limited trial run or a dry run). ``skip_paths``: folder paths the walk did not enter because they are other
    registered sources (WalkResult.nested_sources); a row of this source stored under one of them is not gone, it
    moves to that source on that source's next sync. Returns the rows changed."""
    res = await conn.execute(MARK_GONE_SQL, source_id, root_id, seen, list(skip_paths))
    return int(res.split()[-1])


async def fill_destination_covers(conn) -> int:
    """Set shared.destinations.cover_image_url from matched photos. Only empty covers, or covers this
    job set earlier, are written — an image set by anyone else is left alone.

    AA-995: the cover is the destination's position-1 photo in shared.v_destination_photos, whose ``path`` names the
    canonical row of the same file (mig 290: earliest matched, served row with that sha256). A cover this job set
    earlier on a duplicate copy's id is rewritten to the canonical id, so one picture has one URL everywhere."""
    base = public_base()
    prefix = f"{base}/content/photos/"
    res = await conn.execute(
        """
        UPDATE shared.destinations d SET cover_image_url = $1 || p.path || '?size=large'
          FROM shared.v_destination_photos p
         WHERE p.position = 1
           AND d.id = p.destination_id
           AND (d.cover_image_url IS NULL OR d.cover_image_url LIKE $2 || '%')
           AND d.cover_image_url IS DISTINCT FROM $1 || p.path || '?size=large'
        """, base, prefix)
    return int(res.split()[-1])
