"""AA-1307 — the limits of Import tours in one place: what the page shows (GET /admin/upload-limits) and what the API
refuses (POST /admin/upload-url, POST /admin/ingest-s3). The values are the settings cis.content.upload.max_file_mb /
default_tours / max_tours (services/ingestion/policy.py).

A file goes straight to S3 with a presigned URL, so the API sees its size only afterwards: ``check_stored_size`` reads
the size of the stored object before the file is downloaded, for the preview and for the save. A caller that skips the
page cannot go past it. The refusals are plain sentences that name the limit.
"""
from __future__ import annotations

from typing import Any, Optional

from services.ingestion import policy

MB = 1024 * 1024


class FileTooLarge(Exception):
    """The file is larger than the setting allows (the route answers 413)."""


class TooManyTours(ValueError):
    """More tours than the setting allows (the route answers 422)."""


def limits() -> dict[str, int]:
    """The limits in force, as the page shows them."""
    return {"max_file_mb": policy.upload_max_file_mb(), "default_tours": policy.upload_default_tours(),
            "max_tours": policy.upload_max_tours()}


def check_size(size_bytes: int) -> None:
    """Refuse a file above the limit."""
    limit = policy.upload_max_file_mb()
    if size_bytes > limit * MB:
        # Rounded up, so a file just above the limit never reads as the limit itself.
        size = -(-size_bytes * 10 // MB) / 10
        raise FileTooLarge(f"This file is {size:g} MB. The limit is {limit} MB per file. "
                           "Split it into smaller files and import them one by one.")


def check_stored_size(s3: Any, bucket: str, key: str) -> int:
    """Refuse a stored file above the limit, before anything downloads it; else its size in bytes."""
    size = int(s3.head_object(Bucket=bucket, Key=key)["ContentLength"])
    check_size(size)
    return size


def tours_to_check(asked: Optional[int]) -> int:
    """The number of tours the preview checks: the caller's number, or the highest one when none is given."""
    limit = policy.upload_max_tours()
    if asked is None:
        return limit
    if not 1 <= asked <= limit:
        raise TooManyTours(f"You asked for {asked} tours per file. Choose a number from 1 to {limit}.")
    return asked


def check_tours_to_save(found: int) -> None:
    """Refuse to save a file with more tours than one file may hold; nothing is saved."""
    limit = policy.upload_max_tours()
    if found > limit:
        raise TooManyTours(f"This file has {found} tours. The limit is {limit} tours per file, so nothing was saved. "
                           "Choose fewer tabs or split the file.")
