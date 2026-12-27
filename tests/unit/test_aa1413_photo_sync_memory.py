"""AA-1413 follow-up (S313) — the photo sync is memory-bounded (the worker was OOM-killed twice on a source of 2,070
photos, files up to 32.6 MB). Unit level: no DB, no Drive, no S3.

- a camera JPEG with an embedded preview (Pillow format MPO) is decoded at a reduced scale like any JPEG: an 8000x6000
  file stays under a measured native memory bound (ru_maxrss of a child process; Pillow's pixels are allocated
  outside Python's allocator, so tracemalloc cannot see them) and gets the same rendition sizes as before;
- the renditions are byte-for-byte those of the previous algorithm (Pillow thumbnail on the decoded image) for the
  shapes the sync meets (rotations, grey, palette, alpha, small, tall); a large non-JPEG decode is shrunk once by whole
  steps first and keeps the same sizes; the thumbnail size rule is Pillow's own;
- a download streams to a file (tracemalloc peak far below the file size), refuses a body past the per-file ceiling
  (declared length first, then the bytes received) and a retry rewrites the file from its start;
- the sync skips a file over the ceiling as too_large (no row, not an error), also when Drive did not say its size;
- the decode budget: files that fit run side by side, a file at least the budget runs alone, a waiting large file is
  not overtaken, a cancelled waiter leaves nothing held; the cost is read from the header;
- the store step streams the original to S3 from the file and hashes it in chunks;
- the two settings are read with their compiled defaults (CIS 544) and an administrator's value.
Invented ids and names only.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import tracemalloc
from pathlib import Path

import pytest

from services.photos import cdn_state as CS
from services.photos import drive as D
from services.photos import policy as P
from services.photos import render as R
from services.photos import sync as S
from services.photos.drive import DriveFile, WalkedFile, WalkResult

ROOT = Path(__file__).resolve().parents[2]
MB = 1024 * 1024
MEMORY = P.MemoryPolicy(max_file_bytes=40 * MB, decode_budget_bytes=256 * MB)


def _image(w, h, mode="RGB"):
    from PIL import Image
    colour = {"RGB": (70, 130, 50), "L": 120, "P": 3, "RGBA": (70, 130, 50, 160)}[mode]
    im = Image.new(mode, (w, h), colour)
    for x in range(0, w, max(1, w // 37)):          # some structure, so the resize filters have work to do
        for y in range(0, h, max(1, h // 29)):
            im.putpixel((x, y), (x % 251, y % 241, (x + y) % 239) if mode == "RGB" else
                        (x % 251) if mode in ("L", "P") else (x % 251, y % 241, 9, 255))
    return im


def _encode(im, fmt, orientation=None, **kw) -> bytes:
    from PIL import Image
    if orientation:
        exif = Image.Exif()
        exif[0x0112] = orientation
        kw["exif"] = exif.tobytes()
    buf = io.BytesIO()
    im.save(buf, fmt, **kw)
    return buf.getvalue()


def _previous_make_sizes(data: bytes, sizes=None):
    """The algorithm before this change (origin/main, S207), for the parity checks: draft for format JPEG only,
    exif_transpose, convert, then a thumbnail of a copy per width."""
    from PIL import Image, ImageOps
    widths = sizes or S.SIZES
    with Image.open(io.BytesIO(data)) as im:
        w, h = im.size
        if im.format == "JPEG":
            target = max(widths.values())
            im.draft("RGB", (target, max(1, target * h // w)) if w >= h else (max(1, target * w // h), target))
        im = ImageOps.exif_transpose(im).convert("RGB")
        if (im.size[0] > im.size[1]) != (w > h):
            w, h = h, w
        out = {}
        for name, width in widths.items():
            copy = im.copy()
            copy.thumbnail((width, width * 4))
            buf = io.BytesIO()
            copy.save(buf, "WEBP", quality=85, method=4)
            out[name] = buf.getvalue()
    return out, w, h


def _sizes(renditions: dict) -> dict:
    from PIL import Image
    return {name: Image.open(io.BytesIO(body)).size for name, body in renditions.items()}


# ── the decode ─────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("w, h, fmt, mode, orientation", [
    (3000, 2000, "JPEG", "RGB", None),
    (3000, 2000, "JPEG", "RGB", 6),
    (2999, 1777, "JPEG", "RGB", 8),
    (3001, 1999, "JPEG", "RGB", 3),
    (1200, 5000, "JPEG", "RGB", None),
    (2400, 1600, "JPEG", "L", None),
    (500, 400, "JPEG", "RGB", None),
    (2600, 1700, "PNG", "RGBA", None),
    (2600, 1700, "PNG", "P", None),
    (700, 300, "PNG", "RGB", None),
])
def test_renditions_are_those_of_the_previous_algorithm(w, h, fmt, mode, orientation):
    data = _encode(_image(w, h, mode), fmt, orientation)
    before, after = _previous_make_sizes(data), S.make_sizes(data)
    assert after[1:] == before[1:]
    assert after[0] == before[0]                    # same bytes: same decode, same filter, same encoder


def test_a_camera_jpeg_with_a_preview_is_decoded_at_reduced_scale(monkeypatch):
    """The OOM: Pillow opens a JPEG carrying an MPF preview as format MPO, which the JPEG-only draft skipped."""
    from PIL import Image, JpegImagePlugin, MpoImagePlugin
    data = _encode(_image(3200, 2400), "MPO", save_all=True, append_images=[_image(320, 240)])
    assert isinstance(Image.open(io.BytesIO(data)), MpoImagePlugin.MpoImageFile)
    seen = []
    real = JpegImagePlugin.JpegImageFile.draft

    def spy(self, mode, size):
        seen.append((self.format, size))
        return real(self, mode, size)
    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "draft", spy)
    sizes, w, h = S.make_sizes(data)
    assert seen == [("MPO", (1600, 1200))] and (w, h) == (3200, 2400)
    assert _sizes(sizes) == {"large": (1600, 1200), "medium": (960, 720), "small": (600, 450)}


def test_a_large_non_jpeg_is_shrunk_once_and_keeps_the_sizes(monkeypatch):
    from PIL import Image
    data = _encode(_image(6400, 4800), "PNG", compress_level=1)
    factors = []
    real = Image.Image.reduce

    def spy(self, factor, box=None):
        factors.append((self.size, factor))
        return real(self, factor, box)
    monkeypatch.setattr(Image.Image, "reduce", spy)
    sizes, w, h = S.make_sizes(data)
    assert factors[0] == ((6400, 4800), (2, 2))     # 3200x2400 >= 2x the 1600 w rendition, then bicubic
    assert (w, h) == (6400, 4800)
    assert _sizes(sizes) == {"large": (1600, 1200), "medium": (960, 720), "small": (600, 450)}


@pytest.mark.parametrize("w, h, box", [
    (8000, 6000, (1600, 6400)), (6000, 8000, (1600, 6400)), (1601, 1067, (960, 3840)), (333, 7000, (600, 2400)),
    (1000, 1000, (1600, 6400)), (5472, 3648, (600, 2400)), (4001, 2999, (960, 3840)), (1600, 900, (1600, 6400)),
])
def test_fit_is_pillows_thumbnail_rule(w, h, box):
    from PIL import Image
    im = Image.new("L", (w, h))
    im.thumbnail(box)
    assert R._fit(w, h, box) == im.size


_PEAK = """
import json, os, resource, sys
sys.path.insert(0, os.getcwd())
from services.photos import sync as S
from PIL import Image
S.register_heif()
path = sys.argv[1]
with Image.open(path):
    pass
before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
with open(path, "rb") as fp:
    sizes, w, h = S.make_sizes(fp)
after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
print(json.dumps({"peak_mb": (after - before) / 1024, "w": w, "h": h,
                  "sizes": {n: Image.open(__import__("io").BytesIO(b)).size for n, b in sizes.items()}}))
"""


@pytest.mark.parametrize("fmt", ["JPEG", "MPO"])
def test_an_8000x6000_photo_is_cut_under_a_measured_memory_bound(tmp_path, fmt):
    """Native peak of make_sizes in a child process: ~35 MB now; the previous code decoded an 8000x6000 MPO at full
    size (~600 MB with its copies), which is what stopped the 1 GB worker."""
    resource = pytest.importorskip("resource")
    assert resource
    from PIL import Image
    path = tmp_path / f"big.{fmt.lower()}"
    im = Image.new("RGB", (8000, 6000), (90, 140, 60))
    extra = {"save_all": True, "append_images": [Image.new("RGB", (800, 600))]} if fmt == "MPO" else {}
    im.save(path, fmt, quality=80, **extra)
    im.close()
    del im
    env = {**os.environ, "ENVIRONMENT": "test"}
    out = subprocess.run([sys.executable, "-c", _PEAK, str(path)], cwd=ROOT, env=env, capture_output=True, text=True,
                         timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert got["peak_mb"] < 120, got
    assert (got["w"], got["h"]) == (8000, 6000)
    assert got["sizes"] == {"large": [1600, 1200], "medium": [960, 720], "small": [600, 450]}


def test_decode_cost_is_read_from_the_header():
    jpeg = _encode(_image(3200, 2400), "JPEG")
    png = _encode(_image(2000, 1000), "PNG")
    assert R.decode_cost(jpeg) == 1600 * 1200 * 8           # the reduced JPEG decode
    assert R.decode_cost(png) == 2000 * 1000 * 8             # a PNG is decoded at full size
    assert R.decode_cost(b"not an image") is None


def test_trim_heap_never_raises():
    R.trim_heap()
    R.trim_heap()


# ── the download ───────────────────────────────────────────────────────────────────────────────────────────────────

def _client(handler):
    import httpx
    return D.DriveClient({"api_key": "k"}, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


CHUNK = bytes(range(256)) * 4096          # 1 MiB, the same object yielded again and again (no new allocation)


async def _chunks(n: int, fail_after: int | None = None):
    for i in range(n):
        if fail_after is not None and i == fail_after:
            import httpx
            raise httpx.ReadError("connection reset")
        yield CHUNK


@pytest.mark.asyncio
async def test_a_download_streams_to_the_file_not_into_memory(monkeypatch):
    import httpx
    monkeypatch.setattr(D, "MIN_DOWNLOAD_INTERVAL", 0)
    client = _client(lambda request: httpx.Response(200, content=_chunks(32)))
    with tempfile.TemporaryFile() as fp:
        tracemalloc.start()
        try:
            size = await client.download_to("f1", fp, max_bytes=40 * MB)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        fp.seek(0, os.SEEK_END)
        assert size == 32 * MB == fp.tell()
    assert peak < 8 * MB, peak                             # the 32 MiB body was never held whole


@pytest.mark.asyncio
async def test_a_download_past_the_ceiling_is_refused(monkeypatch):
    import httpx
    monkeypatch.setattr(D, "MIN_DOWNLOAD_INTERVAL", 0)
    reads = []

    def declared(request):
        return httpx.Response(200, headers={"content-length": str(50 * MB)}, content=_chunks(0))

    def undeclared(request):
        reads.append(1)
        return httpx.Response(200, content=_chunks(6))
    with tempfile.TemporaryFile() as fp:
        with pytest.raises(D.FileTooLarge) as e1:
            await _client(declared).download_to("f1", fp, max_bytes=40 * MB)
        assert e1.value.size == 50 * MB and e1.value.max_bytes == 40 * MB
        with pytest.raises(D.FileTooLarge) as e2:
            await _client(undeclared).download_to("f1", fp, max_bytes=5 * MB)
        assert e2.value.size == 6 * MB and reads == [1]    # refused, never retried
    assert "over 41943040 bytes" in str(e1.value)


@pytest.mark.asyncio
async def test_a_retry_rewrites_the_file_from_its_start(monkeypatch):
    import httpx
    monkeypatch.setattr(D, "MIN_DOWNLOAD_INTERVAL", 0)
    monkeypatch.setattr(D, "RETRY_DELAYS", (0, 0))
    calls = []

    def handler(request):
        calls.append(request.url.host)
        if len(calls) == 1:
            return httpx.Response(200, content=_chunks(3, fail_after=2))   # 2 MiB, then the connection drops
        return httpx.Response(200, content=_chunks(1))
    with tempfile.TemporaryFile() as fp:
        size = await _client(handler).download_to("f1", fp)
        fp.seek(0, os.SEEK_END)
        assert size == MB == fp.tell() and len(calls) == 2


@pytest.mark.asyncio
async def test_a_failed_thumbnail_stream_falls_back_to_media(monkeypatch):
    import httpx
    monkeypatch.setattr(D, "MIN_DOWNLOAD_INTERVAL", 0)
    hosts = []

    def handler(request):
        hosts.append(request.url.host)
        if request.url.host == "lh3.googleusercontent.com":
            return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=_chunks(3, fail_after=1))
        return httpx.Response(200, content=b"media bytes")
    with tempfile.TemporaryFile() as fp:
        size = await _client(handler).download_to("f1", fp, thumbnail_link="https://lh3.googleusercontent.com/x=s220")
        fp.seek(0)
        assert fp.read() == b"media bytes" and size == 11
    assert hosts == ["lh3.googleusercontent.com", "www.googleapis.com"]


# ── the sync ───────────────────────────────────────────────────────────────────────────────────────────────────────

class _Conn:
    def __init__(self):
        self.writes = []

    async def fetch(self, sql, *a):
        return []

    async def fetchval(self, sql, *a):      # AA-1480: no reject waits for its check
        return None

    async def execute(self, sql, *a):
        if sql in (CS.STORE_LOCK_SQL, CS.MARK_STEM_SQL, CS.STORE_UNLOCK_SQL):     # around every store
            return
        self.writes.append(a)


class _S3:
    def __init__(self):
        self.objects = {}

    def put_object(self, **kw):
        body = kw["Body"]
        self.objects[kw["Key"]] = (body if isinstance(body, bytes) else body.read(), kw)


class _Drive:
    """Drive that does not say the size of one file and streams past the ceiling for it."""

    def __init__(self, blobs, too_big=()):
        self.blobs, self.too_big = blobs, set(too_big)
        self.downloads = []

    async def download_to(self, file_id, dest, *, thumbnail_link=None, max_bytes=None):
        self.downloads.append(file_id)
        if file_id in self.too_big:
            raise D.FileTooLarge(max_bytes + 1, max_bytes)
        dest.write(self.blobs[file_id])
        return len(self.blobs[file_id])


def _walk(*files):
    res = WalkResult()
    res.photos = [WalkedFile(["Zz tour"], f) for f in files]
    return res


@pytest.mark.asyncio
async def test_a_file_without_a_declared_size_that_streams_past_the_ceiling_is_too_large(monkeypatch):
    monkeypatch.setenv("PHOTO_BUCKET", "zz-bucket")
    data = _encode(_image(400, 300), "JPEG")
    walked = _walk(DriveFile("u1", "Zz unsized.jpg", "image/jpeg", None, None, None, "d" * 32),
                   DriveFile("u2", "Zz fine.jpg", "image/jpeg", None, len(data), None, "e" * 32))
    drive, conn, s3 = _Drive({"u2": data}, too_big={"u1"}), _Conn(), _S3()
    res = await S.sync_folder(conn, drive, s3, country="Zzland", root_id="root", walked=walked, max_new=5,
                              name_fallback=False, memory=MEMORY)
    assert drive.downloads == ["u1", "u2"] and res["too_large"] == 1 and res["skipped"] == {"too_large": 1}
    assert res["errors"] == 0 and res["downloaded"] == 1 and [w[0] for w in conn.writes] == ["u2"]


def test_store_streams_the_original_and_hashes_it_in_chunks():
    data = _encode(_image(900, 600), "JPEG")
    s3 = _S3()
    with tempfile.TemporaryFile() as fp:
        fp.write(data)
        meta = S._store(s3, "zz-bucket", "Zzland", "f9", fp, len(data))
    body, kw = s3.objects["photos/zzland/f9-orig.jpg"]
    assert body == data and kw["ContentLength"] == len(data) and kw["ContentType"] == "image/jpeg"
    assert meta["sha256"] == hashlib.sha256(data).hexdigest() and meta["bytes"] == len(data)
    assert (meta["width"], meta["height"]) == (900, 600)
    assert sorted(s3.objects) == ["photos/zzland/f9-1600.webp", "photos/zzland/f9-600.webp",
                                  "photos/zzland/f9-960.webp", "photos/zzland/f9-orig.jpg"]


# ── the decode budget ──────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_budget_runs_what_fits_and_a_large_file_alone_in_order():
    budget, log = R.DecodeBudget(), []
    gates = {name: asyncio.Event() for name in ("a", "b", "big", "c")}

    async def job(name, cost):
        async with budget.hold(cost, 100):
            log.append(("start", name, budget.running))
            await gates[name].wait()
        log.append(("end", name))

    tasks = [asyncio.create_task(job("a", 40))]
    await asyncio.sleep(0)
    tasks.append(asyncio.create_task(job("b", 40)))
    await asyncio.sleep(0)
    tasks.append(asyncio.create_task(job("big", 500)))        # at least the budget: waits for the room to empty
    await asyncio.sleep(0)
    tasks.append(asyncio.create_task(job("c", 10)))           # would fit, but never overtakes the waiting big file
    await asyncio.sleep(0)
    assert [e for e in log if e[0] == "start"] == [("start", "a", 1), ("start", "b", 2)]
    gates["a"].set()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert ("start", "big", 1) not in log and ("start", "c", 2) not in log
    gates["b"].set()
    for _ in range(4):
        await asyncio.sleep(0)
    assert ("start", "big", 1) in log and not any(e[1] == "c" for e in log if e[0] == "start")
    gates["big"].set()
    gates["c"].set()
    await asyncio.gather(*tasks)
    assert [e[1] for e in log if e[0] == "start"] == ["a", "b", "big", "c"]
    assert budget.running == 0 and budget.in_use == 0


@pytest.mark.asyncio
async def test_a_cancelled_waiter_leaves_nothing_held():
    budget = R.DecodeBudget()
    release = asyncio.Event()

    async def hold(cost):
        async with budget.hold(cost, 100):
            await release.wait()
    first = asyncio.create_task(hold(80))
    await asyncio.sleep(0)
    waiting = asyncio.create_task(hold(80))
    await asyncio.sleep(0)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    release.set()
    await first
    assert budget.running == 0 and budget.in_use == 0
    async with budget.hold(100, 100):
        assert budget.running == 1


@pytest.mark.asyncio
async def test_one_budget_per_event_loop():
    assert R.decode_budget() is R.decode_budget()


# ── the settings ───────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_memory_settings_read_with_their_defaults_and_an_admin_value(monkeypatch):
    from shared import settings
    assert set(P.MEMORY_KEYS) == {"cis.photos.sync_max_file_mb", "cis.photos.sync_decode_budget_mb"}
    assert settings.definition(P.MAX_FILE_MB_KEY).default_value == 40
    assert settings.definition(P.DECODE_BUDGET_MB_KEY).default_value == 256
    real = settings.aget

    async def compiled(key, tenant_id=None):
        if key in P.MEMORY_KEYS:
            return settings.definition(key).default_value
        return await real(key, tenant_id)
    monkeypatch.setattr(settings, "aget", compiled)
    assert await P.memory_policy() == P.MemoryPolicy(40 * MB, 256 * MB)

    async def admin(key, tenant_id=None):
        return {P.MAX_FILE_MB_KEY: 90, P.DECODE_BUDGET_MB_KEY: 128}[key]
    monkeypatch.setattr(settings, "aget", admin)
    got = await P.memory_policy()
    assert got == P.MemoryPolicy(90 * MB, 128 * MB) and got.as_dict() == {"max_file_mb": 90, "decode_budget_mb": 128}
