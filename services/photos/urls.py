"""AA-1480 slice 2b — the one Python builder of a public AA photo URL (root docs/architecture/photo-delivery.md 3.1).

Every CIS answer that carries a photo URL builds it here, by the rule of the SQL function ``shared.photo_public_url``
(CIS 566), which the catalog views use (tests/integration/test_aa1480_photo_url_parity_pg.py compares the two):

- host ``cis_api`` (setting ``cis.photos.public_host``, the default): the CIS route,
  ``<public_base()>/content/photos/<id>?size=<size>``;
- host ``cdn``: the photos CDN file the route redirects to. ``medium`` falls back to the large file; a photo without a
  file of the size, or with a key that is not a plain ``photos/...`` key, keeps the CIS route URL;
- ``original`` (and any other size) has no public URL.

``PHOTO_CDN_BASE=off`` or an unreadable setting means ``cis_api``. A rejected photo never gets a CDN URL here: its
route URL answers 404, as before. While the host is ``cis_api``, :func:`load` reads no photo row.

The stored covers (``shared.destinations.cover_image_url``) keep the CIS route form whatever the host is: the refill
recognises its own covers by that prefix (:func:`stored_cover_prefix`; sync.fill_destination_covers).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional

import structlog

from services.photos import policy
from services.photos.sync import cdn_url, photo_cdn_base, public_base

logger = structlog.get_logger()

HOST_CIS, HOST_CDN = "cis_api", "cdn"
ROUTE = "/content/photos/"
# The key columns tried per size, in order (sync.SIZE_FALLBACK without the original).
KEYS = {"large": ("s3_key_large",), "medium": ("s3_key_medium", "s3_key_large"), "small": ("s3_key_small",)}
_PLAIN_KEY = re.compile(r"photos/[A-Za-z0-9_.~/-]+")
_ID_IN_URL = re.compile(re.escape(ROUTE) + r"([0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12})(?![^?])")
_LARGE = "?size=large"

ROWS_SQL = """SELECT p.id::text AS id, p.s3_key_large, p.s3_key_medium, p.s3_key_small, p.sha256
                FROM shared.place_photo p WHERE p.id = ANY($1::uuid[]) AND p.status <> 'rejected'"""


async def host_in_force() -> str:
    """``cdn`` only when the setting says so and the CDN is on; anything else is the safe ``cis_api``."""
    if photo_cdn_base() is None:
        return HOST_CIS
    try:
        return HOST_CDN if await policy.public_host() == HOST_CDN else HOST_CIS
    except Exception as exc:  # noqa: BLE001 — a photo URL never fails a page
        logger.warning("photo_public_host_unreadable", error=type(exc).__name__)
        return HOST_CIS


def path_url(path: str, base: Optional[str] = None, size: str = "large") -> Optional[str]:
    """The CIS route URL of a view's ``path`` (a full https URL is kept); None for anything else."""
    if not path:
        return None
    if path.startswith("https://"):
        url = path
    elif path.startswith("/"):
        url = (public_base() if base is None else base).rstrip("/") + path
    else:
        return None
    if "size=" in url:
        return url
    return url + ("&" if "?" in url else "?") + f"size={size}"


def photo_url(photo: Mapping[str, Any], size: str, *, host: str, base: Optional[str] = None) -> Optional[str]:
    """The public URL of one size of a photo row (``id``, the ``s3_key_*`` columns, ``sha256``)."""
    if size not in KEYS:
        return None
    if host == HOST_CDN:
        key = next((photo[c] for c in KEYS[size] if photo.get(c) is not None), None)
        if key is not None and _PLAIN_KEY.fullmatch(key):
            url = cdn_url(key, photo.get("sha256"))
            if url:
                return url
    return path_url(f"{ROUTE}{photo['id']}", base, size)


def stored_cover_prefix(base: str) -> str:
    """What a cover stored by the photo jobs starts with (shared.destinations.cover_image_url)."""
    return base + ROUTE


def id_in(url: Optional[str]) -> Optional[str]:
    """The photo id of a CIS route path or URL, else None."""
    found = _ID_IN_URL.search(url or "")
    return found.group(1).lower() if found else None


@dataclass(frozen=True)
class PhotoUrls:
    """The host in force and the rows it needs, so a caller builds many URLs from one read (see :func:`load`)."""
    host: str = HOST_CIS
    base: Optional[str] = None
    rows: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)

    def url(self, photo_id: Any, size: str = "small") -> Optional[str]:
        row = self.rows.get(str(photo_id).lower())
        if row is None:
            return photo_url({"id": photo_id}, size, host=HOST_CIS, base=self.base)
        return photo_url(row, size, host=self.host, base=self.base)

    def of_path(self, path: str, size: str = "small") -> Optional[str]:
        """The URL of a photo view's ``path`` (it names the canonical row of the file, CIS 290)."""
        photo_id = id_in(path)
        return self.url(photo_id, size) if photo_id in self.rows else path_url(path, self.base, size)

    def of_stored_cover(self, stored: Optional[str], size: str = "small") -> Optional[str]:
        """Another size of a stored cover the photo library serves; None for a cover from elsewhere."""
        if not stored or ROUTE not in stored or not stored.endswith(_LARGE):
            return None
        photo_id = id_in(stored)
        return self.url(photo_id, size) if photo_id in self.rows else f"{stored[:-len(_LARGE)]}?size={size}"


async def load(db: Any, photos: Iterable[Any], *, base: Optional[str] = None) -> PhotoUrls:
    """The builder for ``photos`` (ids, or paths / stored URLs that name one). ``db`` has ``fetch`` and reads
    shared.place_photo (the main pool or a connection of it). Nothing is read while the host is ``cis_api``; an
    unreadable library gives the CIS route URLs."""
    if await host_in_force() != HOST_CDN:
        return PhotoUrls(base=base)
    ids = sorted({i for i in (id_in(p if ROUTE in p else ROUTE + p) for p in (str(x) for x in photos if x)) if i})
    if not ids:
        return PhotoUrls(base=base)
    try:
        rows = {r["id"]: dict(r) for r in await db.fetch(ROWS_SQL, ids)}
    except Exception as exc:  # noqa: BLE001 — the CIS route still serves the photo
        logger.warning("photo_urls_unreadable", error=type(exc).__name__, photos=len(ids))
        rows = {}
    return PhotoUrls(host=HOST_CDN, base=base, rows=rows)


async def with_samples(db: Any, rows: Iterable[Mapping[str, Any]]) -> list[dict]:
    """The rows with their ``sample`` photo ids turned into thumbnail URLs."""
    out = [dict(r) for r in rows]
    built = await load(db, [i for d in out for i in d["sample"] or []])
    for d in out:
        d["sample"] = [built.url(i) for i in d["sample"] or []]
    return out


async def fill_covers(pool: Any, rows: list[dict]) -> list[dict]:
    """The agency pool rows with their cover's path turned into ``cover_image_url`` and ``cover_image_large_url``.
    ``pool`` is the main pool: the tenant pool may not read the photo rows."""
    paths = [row["cover_image_url"] for row in rows]
    built = await load(pool, paths)
    for row, path in zip(rows, paths):
        if path:
            row["cover_image_url"], row["cover_image_large_url"] = built.of_path(path), built.of_path(path, "large")
    return rows


__all__ = ["HOST_CDN", "HOST_CIS", "PhotoUrls", "fill_covers", "host_in_force", "id_in", "load", "path_url", "photo_url",
           "stored_cover_prefix", "with_samples"]
