"""The image side of the photo sync (AA-708; memory bounds AA-1413 follow-up, S313): the WebP renditions of one photo,
its format read from its bytes, and the decode budget the worker shares across its photo_sync jobs.

Split out of services/photos/sync.py (file-size limit); sync re-exports SIZES, sniff, make_sizes, register_heif and
DecodeError, so callers keep importing them from there.

Memory: a camera JPEG with an embedded preview opens in Pillow as format MPO, which the JPEG-only reduced decode
skipped (an 8000x6000 file took ~600 MB while its renditions were cut, and the 1 GB worker was OOM-killed twice on a
source of 2,070 photos). Every JPEG-family file is now decoded at a reduced scale, any other large decode is shrunk once
by whole steps before the renditions, each image is closed as soon as the next exists, and the decodes running at once
share :class:`DecodeBudget` (setting cis.photos.sync_decode_budget_mb).
"""
from __future__ import annotations

import asyncio
import ctypes
import io
import math
import os
import weakref
from collections import deque
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, BinaryIO, Optional, Union

# AA-995: "medium" (960 w) is the phone hero size (a ~850 CSS px hero takes the 1600 w file otherwise). Files stored
# before it existed get it from services/jobs/photo_medium_backfill_job.py (rendered from the stored original).
SIZES = {"large": 1600, "medium": 960, "small": 600}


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
