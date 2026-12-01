#!/usr/bin/env python3
"""AA-1181 (f), S300 — fill ``shared.place_photo.credit`` of the photos stored before the photo sync read credits.

The sync (services/photos/sync.py) now reads the credit of every file it downloads (services/photos/credit.py), but a
file whose Drive copy is unchanged is not downloaded again, so the ~3,200 photos stored before keep ``credit`` NULL.
This script reads the first megabyte of each stored original (``s3_key_original`` in the photo bucket: the metadata
segments sit before the pixels), extracts the credit with the same function and writes it where the row still has no
credit. No Drive call, no model call, no new file: S3 range GETs in the region and one UPDATE per row that names
someone. Cost: about 0 USD (a few thousand GET requests).

DRY RUN by default: counts only. Runs in the CIS api container through the ECS exec wrapper (database login
``cis_app`` from the container's DATABASE_URL, the photo bucket from the task role), settings as environment variables
(VAR=value pairs of tools/ecs/ecsx.sh):

  CREDIT_APPLY=1        write the credits (default: DRY RUN, nothing written)
  CREDIT_COUNTRY=Bhutan one country of shared.place_photo.country (default: every country)
  CREDIT_LIMIT=4000     rows read at most this run (default 4000; a later run starts with what is still NULL)

Rows read: not rejected, with a stored original, credit still NULL, keyset order by id. A row whose file names nobody
stays NULL (so a re-run reads it again; that is cheap). The UPDATE only lands while the row still has no credit and
the sha256 it was read from (a sync that downloaded a new file in between wins). The output is aggregate only: counts
per country (rows read, credits found, written, files unreadable) and the number of distinct credits; never a name
or a row (the guard of the ECS exec wrapper, and credits name people).

Re-runnable, safe to stop at any time: each row is its own statement.
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from collections import defaultdict

sys.path.insert(0, os.environ.get("ECSX_APP_DIR", "/app"))

ROWS_SQL = """
    SELECT id::text AS id, country, s3_key_original, sha256
      FROM shared.place_photo
     WHERE credit IS NULL AND status <> 'rejected' AND s3_key_original IS NOT NULL
       AND ($1::text IS NULL OR country = $1)
       AND id > $2::uuid
     ORDER BY id
     LIMIT $3
"""
SET_SQL = """
    UPDATE shared.place_photo SET credit = $2, updated_at = now()
     WHERE id = $1::uuid AND credit IS NULL AND sha256 IS NOT DISTINCT FROM $3
"""
BATCH = 200
_FIRST_ID = "00000000-0000-0000-0000-000000000000"


def _settings() -> tuple[bool, str | None, int]:
    apply = os.environ.get("CREDIT_APPLY", "0").strip() == "1"
    country = (os.environ.get("CREDIT_COUNTRY") or "").strip() or None
    limit = int(os.environ.get("CREDIT_LIMIT", "4000"))
    if not 1 <= limit <= 20000:
        raise SystemExit("CREDIT_LIMIT must be from 1 to 20000")
    return apply, country, limit


def _head(s3, bucket: str, key: str, size: int) -> bytes:
    return s3.get_object(Bucket=bucket, Key=key, Range=f"bytes=0-{size - 1}")["Body"].read()


async def main() -> None:
    import asyncpg
    import boto3
    from botocore.config import Config

    from services.photos.credit import HEADER_BYTES, extract_credit
    from services.photos.sync import photo_bucket

    apply, country, limit = _settings()
    conn = await asyncpg.connect(os.environ["DATABASE_URL"], ssl="require")   # DM-8.8: always SSL
    s3 = boto3.client("s3", config=Config(connect_timeout=3, read_timeout=30,
                                          retries={"max_attempts": 3, "mode": "standard"}))
    bucket = photo_bucket()
    stats: dict[str, dict[str, int]] = defaultdict(lambda: {"read": 0, "found": 0, "written": 0, "unreadable": 0})
    distinct: set[str] = set()
    cursor, done, started = _FIRST_ID, 0, time.monotonic()
    print(f"aa1181_photo_credit_backfill mode={'APPLY' if apply else 'DRY RUN'} country={country or 'all'} "
          f"limit={limit}", flush=True)
    try:
        while done < limit:
            rows = await conn.fetch(ROWS_SQL, country, cursor, min(BATCH, limit - done))
            if not rows:
                break
            for r in rows:
                cursor, done = r["id"], done + 1
                st = stats[r["country"]]
                st["read"] += 1
                try:
                    data = await asyncio.to_thread(_head, s3, bucket, r["s3_key_original"], HEADER_BYTES)
                except Exception:  # noqa: BLE001 — a missing object: counted, the row stays as it is
                    st["unreadable"] += 1
                    continue
                credit = extract_credit(data)
                if not credit:
                    continue
                st["found"] += 1
                distinct.add(credit)
                if apply:
                    res = await conn.execute(SET_SQL, r["id"], credit, r["sha256"])
                    st["written"] += int(res.split()[-1])
            print(f"progress rows={done} elapsed_s={time.monotonic() - started:.0f}", flush=True)
        remaining = await conn.fetchval(
            "SELECT count(*) FROM shared.place_photo WHERE credit IS NULL AND status <> 'rejected' "
            "AND s3_key_original IS NOT NULL AND ($1::text IS NULL OR country = $1)", country)
        with_credit = await conn.fetchval(
            "SELECT count(*) FROM shared.place_photo WHERE credit IS NOT NULL AND status <> 'rejected' "
            "AND ($1::text IS NULL OR country = $1)", country)
    finally:
        await conn.close()
    for c in sorted(stats):
        s = stats[c]
        print(f"country={c} read={s['read']} found={s['found']} written={s['written']} unreadable={s['unreadable']}")
    tot = {k: sum(s[k] for s in stats.values()) for k in ("read", "found", "written", "unreadable")}
    print(f"total read={tot['read']} found={tot['found']} written={tot['written']} unreadable={tot['unreadable']} "
          f"distinct_credits={len(distinct)} rows_with_credit_now={with_credit} still_null_with_original={remaining} "
          f"elapsed_s={time.monotonic() - started:.0f}")


if __name__ == "__main__":
    asyncio.run(main())
