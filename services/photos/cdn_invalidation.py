"""AA-1480 slice 2b — a rejected photo leaves the edge caches of the photos CDN (root photo-delivery.md 3.4).

Runs after the reject is committed and the answer is sent (a FastAPI background task), so it never blocks or fails a
reject: every error is one warning line, ``photo_reject_invalidation_failed``. Without ``PHOTO_CDN_DISTRIBUTION_ID`` it
does nothing. The task role needs ``cloudfront:CreateInvalidation`` on that distribution.

One wildcard path per photo, ``/<slug>/<drive file id>-*``: every rendition, the original and every ``?v=``. The S3
objects stay (a reject can be undone), so this empties the edge caches only: a request for a URL someone kept makes the
CDN read the file from S3 again.
"""
from __future__ import annotations

import asyncio
import os
import uuid
from typing import Any, Iterable, Optional
from urllib.parse import quote

import structlog

from services.photos.sync import PHOTO_KEY_PREFIX

logger = structlog.get_logger()

MAX_WILDCARDS = 15   # technical-constant: CloudFront's quota of wildcard invalidation paths in progress
KEYS_SQL = """SELECT k.s3_key FROM shared.place_photo p
               CROSS JOIN LATERAL (VALUES (p.s3_key_large), (p.s3_key_medium), (p.s3_key_small), (p.s3_key_original))
                    AS k(s3_key)
               WHERE p.id = ANY($1::uuid[]) AND p.status = 'rejected' AND k.s3_key IS NOT NULL"""


def distribution_id() -> Optional[str]:
    return (os.environ.get("PHOTO_CDN_DISTRIBUTION_ID") or "").strip() or None


def paths(keys: Iterable[str]) -> list[str]:
    """The invalidation paths of stored photo keys. More photos than one invalidation may name: one path per country
    folder (it also drops good copies, which the CDN reads again)."""
    out = set()
    for key in keys:
        slug, _, name = key[len(PHOTO_KEY_PREFIX):].partition("/")
        stem = name.rpartition("-")[0]
        if key.startswith(PHOTO_KEY_PREFIX) and slug and stem:
            out.add(f"/{quote(slug)}/{quote(stem, safe='/')}-*")
    if len(out) > MAX_WILDCARDS:
        out = {f"/{p.split('/')[1]}/*" for p in out}
    return sorted(out)


def _create(cf: Any, dist: str, items: list[str]) -> str:
    if cf is None:
        import boto3
        from botocore.config import Config

        cf = boto3.client("cloudfront", config=Config(connect_timeout=3, read_timeout=20,
                                                      retries={"max_attempts": 2, "mode": "standard"}))
    resp = cf.create_invalidation(DistributionId=dist, InvalidationBatch={
        "Paths": {"Quantity": len(items), "Items": items}, "CallerReference": f"photo_reject:{uuid.uuid4()}"})
    return str(resp["Invalidation"]["Id"])


async def after_reject(pool: Any, photo_ids: list[str], *, cf: Any = None) -> Optional[str]:
    """Invalidate the CDN paths of the photos that are rejected now; the invalidation id, or None. Never raises."""
    dist = distribution_id()
    if dist is None or not photo_ids:
        return None
    try:
        items = paths([r["s3_key"] for r in await pool.fetch(KEYS_SQL, photo_ids)])
        if not items:
            return None
        done = await asyncio.to_thread(_create, cf, dist, items)
    except Exception as exc:  # noqa: BLE001 — the reject is done; the copies then expire with the CDN's TTL
        logger.warning("photo_reject_invalidation_failed", photos=len(photo_ids),
                       error=f"{type(exc).__name__}: {str(exc)[:200]}")
        return None
    logger.info("photo_reject_invalidated", photos=len(photo_ids), paths=len(items), invalidation_id=done)
    return done


__all__ = ["after_reject", "distribution_id", "paths"]
