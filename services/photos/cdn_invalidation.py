"""AA-1480 slice 2b — empty the edge caches of the photos CDN for stored photo files (root photo-delivery.md 3.4).

One wildcard path per photo, ``/<slug>/<drive file id>-*``: every rendition, the original and every ``?v=``. The caller
is services/photos/reject_tag.py, which first makes the files unreadable for the CDN (or readable again). The task role
needs ``cloudfront:CreateInvalidation`` on the distribution ``PHOTO_CDN_DISTRIBUTION_ID``.
"""
from __future__ import annotations

import asyncio
import os
import uuid
from typing import Any, Iterable, Optional
from urllib.parse import quote

from services.photos.sync import PHOTO_KEY_PREFIX

MAX_WILDCARDS = 15   # technical-constant: CloudFront's quota of wildcard invalidation paths in progress


def distribution_id() -> Optional[str]:
    return (os.environ.get("PHOTO_CDN_DISTRIBUTION_ID") or "").strip() or None


def paths(keys: Iterable[str]) -> list[str]:
    """The invalidation paths of stored photo keys. More photos than one invalidation may name: one path per country
    folder, and with more folders than that, one path for everything (it also drops good copies, which the CDN reads
    again)."""
    out = set()
    for key in keys:
        slug, _, name = key[len(PHOTO_KEY_PREFIX):].partition("/")
        stem = name.rpartition("-")[0]
        if key.startswith(PHOTO_KEY_PREFIX) and slug and stem:
            out.add(f"/{quote(slug)}/{quote(stem, safe='/')}-*")
    if len(out) > MAX_WILDCARDS:
        out = {f"/{p.split('/')[1]}/*" for p in out}
    if len(out) > MAX_WILDCARDS:
        out = {"/*"}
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


async def invalidate(dist: str, keys: Iterable[str], *, cf: Any = None) -> Optional[str]:
    """Invalidate the CDN paths of stored photo keys; the invalidation id, or None when no key has a path. Raises what
    CloudFront raises."""
    items = paths(keys)
    return await asyncio.to_thread(_create, cf, dist, items) if items else None


__all__ = ["distribution_id", "invalidate", "paths"]
