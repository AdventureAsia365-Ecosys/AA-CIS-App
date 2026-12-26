"""Stand-ins for the AA-1480 reject-tag tests on real Postgres: an S3 with object tags, a CloudFront that remembers what
was invalidated, and one photo_sync of a list of Drive files. Invented names only."""
import io
import uuid
from contextlib import asynccontextmanager

import asyncpg
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER
from services.photos import reject_tag as RT
from services.photos import sync as S
from services.photos.drive import DriveFile, WalkedFile, WalkResult
from services.photos.policy import MemoryPolicy

ROOT = "zz1480-reject"
OURS = [{"Key": RT.TAG_KEY, "Value": RT.TAG_VALUE}]
SIZES = ("1600.webp", "960.webp", "600.webp", "orig.jpg")


class S3:
    """``fail_after``: that many calls work, the rest raise. ``on_tag`` / ``on_put`` / ``on_get`` run once per call,
    before it; ``on_stored`` after a put was applied (it may raise: S3 stored the file, the answer got lost)."""

    def __init__(self):
        self.tags, self.puts, self.fail_after, self.on_tag, self.on_put = {}, [], None, None, None
        self.on_get, self.on_stored = None, None

    def get_object(self, Bucket, Key):
        if self.on_get:
            self.on_get()
        return {"Body": io.BytesIO(BYTES)}

    def _call(self):
        if self.fail_after is not None:
            if self.fail_after == 0:
                raise RuntimeError("S3 is down")
            self.fail_after -= 1

    def get_object_tagging(self, Bucket, Key):
        if self.on_tag:
            self.on_tag()
        self._call()
        return {"TagSet": self.tags.get(Key, [])}

    def put_object_tagging(self, Bucket, Key, Tagging):
        self._call()
        self.tags[Key] = Tagging["TagSet"]

    def delete_object_tagging(self, Bucket, Key):
        self._call()
        self.tags.pop(Key, None)

    def put_object(self, Bucket, Key, **_kw):
        if self.on_put:
            self.on_put()
        self._call()
        self.puts.append(Key)
        self.tags.pop(Key, None)               # a new object has no tag
        if self.on_stored:
            self.on_stored()

    def is_closed(self, key):
        return self.tags.get(key) == OURS

    def closed(self, stem):
        return {self.is_closed(f"photos/laos/{stem}-{s}") for s in SIZES}


class Cf:
    """The edge keeps the answer S3 gave when the path was last invalidated (at first every file is readable).
    ``during`` runs once per call, after the tags were written and before the rows are settled."""

    def __init__(self, s3):
        self.s3, self.down, self.paths, self.shut, self.during = s3, False, [], set(), None

    def create_invalidation(self, DistributionId, InvalidationBatch):
        if self.during:
            self.during()
        if self.down:
            raise RuntimeError("CloudFront is down")
        items = InvalidationBatch["Paths"]["Items"]
        if sum(i.endswith("*") for i in items) > 15:
            raise RuntimeError("TooManyInvalidationsInProgress")
        self.paths.append(items)
        hit = tuple(f"photos{i.removesuffix('*')}" for i in items)
        self.shut = {k for k in self.shut if not k.startswith(hit)}
        self.shut |= {k for k in self.s3.tags if k.startswith(hit) and self.s3.is_closed(k)}
        return {"Invalidation": {"Id": "IZZ"}}

    def closed(self, stem):
        return {f"photos/laos/{stem}-{s}" in self.shut for s in SIZES}


def stand_ins():
    s3 = S3()
    return s3, Cf(s3)


@asynccontextmanager
async def open_pool():
    pool = await asyncpg.create_pool(host=DB_HOST, port=int(DB_PORT), database=DB_NAME, user=DB_USER, password=DB_PASS,
                                     min_size=1, max_size=4)
    clear = "DELETE FROM shared.place_photo WHERE drive_root_id = $1"
    await pool.execute(clear, ROOT)
    try:
        yield pool
    finally:
        await pool.execute(clear, ROOT)
        await pool.close()


def _jpeg() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (32, 24), (10, 120, 40)).save(buf, "JPEG")
    return buf.getvalue()


BYTES = _jpeg()


class _Drive:
    async def download_to(self, file_id, dest, *, thumbnail_link=None, max_bytes=None):
        return dest.write(BYTES)


class _Dies:
    """The worker dies where the sync writes a photo row."""

    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    async def execute(self, sql, *args):
        if sql == S.UPSERT_SQL:
            raise RuntimeError("the worker died")
        return await self._conn.execute(sql, *args)


async def sync(db, s3, files, *, country="Laos", crash=False):
    """services.photos.sync.sync_folder over ``files`` {Drive file id: md5} (the md5 is the content), on a connection
    or one of a pool."""
    if isinstance(db, asyncpg.Pool):
        async with db.acquire() as conn:
            return await sync(conn, s3, files, country=country, crash=crash)
    walked = WalkResult()
    walked.photos = [WalkedFile(["x"], DriveFile(fid, "a.jpg", "image/jpeg", "2026-12-01T00:00:00Z", 900, None, md5))
                     for fid, md5 in files.items()]
    return await S.sync_folder(_Dies(db) if crash else db, _Drive(), s3, country=country, root_id=ROOT, walked=walked,
                               limit=1000, max_new=500, name_fallback=False,
                               memory=MemoryPolicy(max_file_bytes=1 << 20, decode_budget_bytes=1 << 28))


async def gone(pool, *file_ids):
    """The next complete walk of the source does not see these files."""
    seen = await pool.fetch("SELECT drive_file_id FROM shared.place_photo WHERE drive_root_id = $1 "
                            "AND NOT (drive_file_id = ANY($2::text[]))", ROOT, list(file_ids))
    await S.mark_gone(pool, source_id=str(uuid.uuid4()), root_id=ROOT, seen=[r["drive_file_id"] for r in seen])
