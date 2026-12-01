#!/usr/bin/env python3
"""AA-1181 (f), S300 — clear the photo credits stored with a UTF-8 / Latin-1 mix-up, so the backfill reads them again.

Pillow reads the EXIF text tags (Artist, Copyright) as Latin-1, so a UTF-8 "©" arrived as "Â©" and the credit was
stored as "Â Neil Wade" once "©" was removed. services/photos/credit.py now repairs such values (``fix_mojibake``);
the credits already stored keep the artefact. This script sets those credits back to NULL, and the existing backfill
(scripts/aa1181/photo_credit_backfill.py, which fills NULL credits only) then reads them again with the fixed code.

A credit is cleared when it contains "Â" or "Ã" (the Latin-1 form of the UTF-8 lead bytes C2 / C3, which carry every
accented Latin letter and "©") and the row is one the backfill reads again: not rejected, with a stored original.
Rows the backfill cannot read again are only counted, never cleared (a garbled credit beats none).

DRY RUN by default: counts only. ``--apply`` (or the environment variable REPAIR_APPLY=1, for the VAR=value pairs of
the ECS exec wrapper tools/ecs/ecsx.sh) writes. Runs in the CIS api container with the database login ``cis_app``
from the container's DATABASE_URL. No S3 call, no Drive call, no model call: one UPDATE. Cost: 0 USD.
The output is aggregate only: counts per country, never a credit or a row (credits name people).

Then run the backfill (CREDIT_APPLY=1) to fill the cleared credits again. Re-runnable: a second run finds nothing.
"""
from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.environ.get("ECSX_APP_DIR", "/app"))

# The rows the backfill reads again (photo_credit_backfill.ROWS_SQL without the NULL condition).
_REREADABLE = "status <> 'rejected' AND s3_key_original IS NOT NULL"
_GARBLED = "credit IS NOT NULL AND (strpos(credit, 'Â') > 0 OR strpos(credit, 'Ã') > 0)"

COUNT_SQL = f"""
    SELECT country,
           count(*) FILTER (WHERE {_REREADABLE}) AS clearable,
           count(*) FILTER (WHERE NOT ({_REREADABLE})) AS kept
      FROM shared.place_photo
     WHERE {_GARBLED}
     GROUP BY country
     ORDER BY country
"""
CLEAR_SQL = f"""
    UPDATE shared.place_photo SET credit = NULL, updated_at = now()
     WHERE {_GARBLED} AND {_REREADABLE}
"""


def _apply(argv: list[str]) -> bool:
    unknown = [a for a in argv if a != "--apply"]
    if unknown:
        raise SystemExit(f"unknown argument(s): {' '.join(unknown)} (only --apply)")
    return "--apply" in argv or os.environ.get("REPAIR_APPLY", "0").strip() == "1"


async def main(argv: list[str] | None = None) -> None:
    import asyncpg

    apply = _apply(sys.argv[1:] if argv is None else argv)
    conn = await asyncpg.connect(os.environ["DATABASE_URL"], ssl="require")   # DM-8.8: always SSL
    print(f"aa1181_photo_credit_repair_mojibake mode={'APPLY' if apply else 'DRY RUN'}", flush=True)
    try:
        rows = await conn.fetch(COUNT_SQL)
        cleared = 0
        if apply:
            async with conn.transaction():
                res = await conn.execute(CLEAR_SQL)
            cleared = int(res.split()[-1])
    finally:
        await conn.close()
    for r in rows:
        print(f"country={r['country']} garbled_clearable={r['clearable']} garbled_kept_no_original={r['kept']}")
    print(f"total garbled_clearable={sum(r['clearable'] for r in rows)} "
          f"garbled_kept_no_original={sum(r['kept'] for r in rows)} cleared={cleared}")
    if apply and cleared:
        print("next: run scripts/aa1181/photo_credit_backfill.py with CREDIT_APPLY=1 to read the cleared credits again")


if __name__ == "__main__":
    asyncio.run(main())
