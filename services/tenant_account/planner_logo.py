"""AA-1486: the picture side of an agency's planner logo: read the upload, render the one stored WebP, keep it in S3.

* :func:`render` takes the base64 text of an upload and answers a :class:`Logo`, or raises :class:`LogoError` with the
  contract's code (tenant.addons.v1 1.3). The format is decided from the bytes, never from a name: PNG, JPEG or WebP,
  not animated. SVG (it can carry script), GIF, HEIC and TIFF are refused. The size is checked before base64 is
  decoded, and the pixel sides from the header before any pixel is. The picture is turned upright (EXIF), fitted into
  the render box and re-encoded with its transparency; EXIF, XMP and the colour profile are left out and the original
  file is never stored.
* One object per agency, ``photos/agency-logos/<random uuid>-logo.webp``: an upload overwrites it, because the task
  role may not delete outside ``photos/supply/`` and a key per upload would leave public files an erasure cannot
  find. The uuid is not the tenant id (the URL is public). ``?v=<sha12>`` in the URL gives every picture its own
  address.
* A removed logo is closed for the photos CDN with the reject tag (``services/photos/reject_tag.py``); the next
  upload is a new object version without the tag.

The limits are settings (:mod:`services.tenant_account.planner_brand_settings`). The rows are written by
``services/tenant_account/tripplanner_site.py``. Nothing here logs the picture.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import uuid
from dataclasses import dataclass
from typing import Any, Optional

import structlog

from services.photos import cdn_invalidation, reject_tag
from services.photos.policy import memory_policy
from services.photos.render import decode_budget
from services.photos.sync import cdn_url, photo_bucket
from services.tenant_account import planner_brand_settings as keys
from shared import settings

logger = structlog.get_logger()

TOO_LARGE = "logo_too_large"
TYPE_NOT_ALLOWED = "logo_type_not_allowed"
UNREADABLE = "logo_unreadable"
DIMENSIONS_TOO_LARGE = "logo_dimensions_too_large"

KEY_FOLDER = "photos/agency-logos/"
KIB = 1024
WEBP_QUALITY = 90       # technical-constant: encoder quality of the stored rendition, as in services/photos/render.py
# The decoded picture (4 bytes a pixel), its upright copy and its converted copy may exist at once.
_BYTES_PER_PIXEL = 4 * 3   # technical-constant: Pillow's pixel layout, not a policy
_MODES = {True: "RGBA", False: "RGB"}   # keyed by "has transparency"


@dataclass(frozen=True)
class Limits:
    logo_max_kb: int
    logo_max_side_px: int
    logo_render_px: int
    intro_max_chars: int

    def as_view(self) -> dict:
        """The contract's ``PlannerBrandLimits`` (the render box is CIS's own business)."""
        return {"logo_max_kb": self.logo_max_kb, "logo_max_side_px": self.logo_max_side_px,
                "intro_max_chars": self.intro_max_chars}


@dataclass(frozen=True)
class Logo:
    body: bytes
    sha256: str
    width: int
    height: int


class LogoError(ValueError):
    """An upload the logo rules refuse; ``code`` is the contract's reason."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code, message)
        self.code = code
        self.message = message


def limits() -> Limits:
    """The values in force (platform scope)."""
    return Limits(logo_max_kb=int(settings.get(keys.LOGO_MAX_KB)),
                  logo_max_side_px=int(settings.get(keys.LOGO_MAX_SIDE_PX)),
                  logo_render_px=int(settings.get(keys.LOGO_RENDER_PX)),
                  intro_max_chars=int(settings.get(keys.INTRO_MAX_CHARS)))


def new_key() -> str:
    return f"{KEY_FOLDER}{uuid.uuid4()}-logo.webp"


def view(key: Optional[str], sha256: Optional[str], width: Optional[int], height: Optional[int]) -> Optional[dict]:
    """The contract's ``PlannerLogo``; None without a shown logo (or while the photos CDN is switched off)."""
    url = cdn_url(key, sha256) if sha256 else None
    return {"url": url, "width": width, "height": height} if url else None


# ── reading an upload ───────────────────────────────────────────────────────────────────────────────────────────

def _unreadable() -> LogoError:
    return LogoError(UNREADABLE, "The file cannot be read as a picture. Save it again as PNG, JPEG or WebP.")


def _type_not_allowed() -> LogoError:
    return LogoError(TYPE_NOT_ALLOWED, "The logo must be a PNG, JPEG or WebP picture that is not animated.")


def decode_upload(image_base64: str, max_kb: int) -> bytes:
    """The file of an upload. Its size is known from the length of the text, so a large one is never decoded."""
    max_bytes = max_kb * KIB
    too_large = LogoError(TOO_LARGE, f"The logo file is larger than {max_kb} KB.")
    if len(image_base64) > (max_bytes + 2) // 3 * 4:
        raise too_large
    try:
        data = base64.b64decode(image_base64, validate=True)
    except ValueError:   # binascii.Error is one
        raise _unreadable() from None
    if len(data) > max_bytes:
        raise too_large
    return data


def allowed_format(data: bytes) -> str:
    """The Pillow format the first bytes name, or :class:`LogoError` for any other kind of file."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    raise _type_not_allowed()


def header_size(data: bytes, max_side: int) -> tuple[int, int]:
    """(width, height) from the header, no pixel decoded; refuses another format, an animation and a side over the
    limit."""
    from PIL import Image

    fmt = allowed_format(data)
    too_big = LogoError(DIMENSIONS_TOO_LARGE, f"The logo is larger than {max_side} pixels on a side.")
    try:
        with Image.open(io.BytesIO(data), formats=(fmt,)) as opened:
            size = opened.size
            # A camera JPEG with an embedded preview (MPO) has two frames and is no animation.
            animated = fmt != "JPEG" and getattr(opened, "is_animated", False)
    except Image.DecompressionBombError:
        raise too_big from None
    except Exception:  # noqa: BLE001: whatever a hostile file makes the parser raise, it is not a readable picture
        raise _unreadable() from None
    if animated:
        raise _type_not_allowed()
    if max(size) > max_side:
        raise too_big
    return size


def _eight_bit(im: Any) -> Any:
    """A 16-bit grey picture scaled to 8 bits (Pillow's own convert would clip it to white)."""
    return im.convert("I").point(lambda v: v / 256).convert("L") if im.mode.startswith("I") else im


def render_file(data: bytes, box: int) -> Logo:
    """The stored WebP of a checked file (blocking; :func:`render` runs it in a thread)."""
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(data), formats=(allowed_format(data),)) as opened:
            im = _eight_bit(ImageOps.exif_transpose(opened))
        im = im.convert(_MODES[im.has_transparency_data])
        im.thumbnail((box, box), Image.Resampling.LANCZOS)
        im.info = {}    # Pillow writes a colour profile it finds here into the file
        out = io.BytesIO()
        im.save(out, "WEBP", quality=WEBP_QUALITY, method=4)
    except Exception:  # noqa: BLE001: a truncated or broken file, in whatever way the decoder says so
        raise _unreadable() from None
    body = out.getvalue()
    return Logo(body=body, sha256=hashlib.sha256(body).hexdigest(), width=im.width, height=im.height)


def _checked(image_base64: str, lim: Limits) -> tuple[bytes, tuple[int, int]]:
    data = decode_upload(image_base64, lim.logo_max_kb)
    return data, header_size(data, lim.logo_max_side_px)


async def render(image_base64: str, lim: Limits) -> Logo:
    """The logo to store for an upload, or :class:`LogoError`. The decode shares the process's image memory budget with
    the photo work (cis.photos.sync_decode_budget_mb)."""
    data, (width, height) = await asyncio.to_thread(_checked, image_base64, lim)
    budget = (await memory_policy()).decode_budget_bytes
    async with decode_budget().hold(width * height * _BYTES_PER_PIXEL, budget):
        return await asyncio.to_thread(render_file, data, lim.logo_render_px)


# ── the stored object ───────────────────────────────────────────────────────────────────────────────────────────

def client() -> Any:
    import boto3
    from botocore.config import Config

    # One attempt: the caller holds the agency's rows while it waits, and the owner can send the logo again.
    return boto3.client("s3", config=Config(connect_timeout=3, read_timeout=10,
                                            retries={"total_max_attempts": 1, "mode": "standard"}))


def put(key: str, logo: Logo) -> None:
    """Store the picture (blocking). A new object version carries no reject tag, so this also reopens a closed key."""
    client().put_object(Bucket=photo_bucket(), Key=key, Body=logo.body, ContentType="image/webp",
                        CacheControl="public, max-age=31536000")


def close(key: str) -> None:
    """Close a removed logo for the photos CDN (blocking)."""
    reject_tag.set_tag(client(), photo_bucket(), key, True)


async def forget_edge_copies(key: str) -> None:
    """Drop the CDN's copies of the key, also a refusal it kept; nothing without a configured distribution."""
    dist = cdn_invalidation.distribution_id()
    if dist is not None:
        await cdn_invalidation.invalidate(dist, [key])


__all__ = ["DIMENSIONS_TOO_LARGE", "KEY_FOLDER", "Limits", "Logo", "LogoError", "TOO_LARGE", "TYPE_NOT_ALLOWED",
           "UNREADABLE", "allowed_format", "client", "close", "decode_upload", "forget_edge_copies", "header_size",
           "limits", "new_key", "put", "render", "render_file", "view"]
