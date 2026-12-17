"""AA-1428 (S314 tour sync) — atoms that sit in more than one Segment: count them, then leave each in one.

Until this issue the segment stage never removed the old membership of an atom that moved (224 live atoms on Dev in 2
or 3 Segments on 16/12/2026), so one moment of one tour counted in several scores. New runs keep one membership
(services/acp_contract/segment_members.py) and every tour that is read again heals by itself; this script cleans the
rows of the tours that are not. Orchestrator only, in the CIS api container like copy_repair_masters.py next to it
(DATABASE_URL = cis_app); $0, no model call.

    (no variable)          # DRY RUN: counts, every membership it would remove, and the pin
    APPLY=1 PIN=<pin>      # removes exactly those rows

DRY RUN (default) writes nothing. The membership that stays is the one whose Segment reads like the atom itself by the
grouping rule of the segment stage (services/acp_contract/segment_matching: same moment, then the same wording), then
the Segment with the most members, then the lowest id. No atom and no Segment is deleted; a Segment left without members
is the `segment_gc` stage's to judge.

APPLY=1 needs the PIN of a DRY RUN: when the rows changed since, it stops with nothing written. It takes the segment
write lock (no segment stage runs meanwhile), saves the removed rows to the bronze bucket FIRST
(``scripts/restore/aa1428/double-segment-atoms-<pin>.json``; INSERT them again to undo) and deletes them in one
transaction. Then queue one platform recompute for the Segments it touched (RECOMPUTE=1 does it): scores and routes are
rebuilt there, and its question check is held above the Jev cap like every recompute.

Exit codes: 0 done or nothing to do, 2 refused, 3 the pin moved.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
from collections import Counter
from typing import Any, Callable, Iterable

DOUBLE_SQL = """
    WITH double AS (
        SELECT m.atom_id FROM acp_contract.atom_segment_member m
          JOIN acp_contract.tour_atoms a ON a.atom_id = m.atom_id AND NOT a.deleted AND NOT a.is_empty_marker
         GROUP BY m.atom_id HAVING count(*) > 1)
    SELECT d.atom_id, a.tour_id::text AS tour_id, a.place, a.action, m.segment_id, m.is_alias,
           s.canonical_place, s.canonical_action,
           (SELECT count(*) FROM acp_contract.atom_segment_member x WHERE x.segment_id = m.segment_id) AS members
      FROM double d
      JOIN acp_contract.tour_atoms a ON a.atom_id = d.atom_id
      JOIN acp_contract.atom_segment_member m ON m.atom_id = d.atom_id
      JOIN acp_contract.atom_segment s ON s.segment_id = m.segment_id
     ORDER BY d.atom_id, m.segment_id"""
DELETE_SQL = """
    DELETE FROM acp_contract.atom_segment_member m
     USING unnest($1::text[], $2::text[]) AS x(segment_id, atom_id)
     WHERE m.segment_id = x.segment_id AND m.atom_id = x.atom_id"""
RESTORE_KEY = "scripts/restore/aa1428/double-segment-atoms-{pin}.json"


def keeps(rows: list[dict]) -> str:
    """The Segment one atom stays in. ``rows``: its memberships. Pure."""
    from services.acp_contract.segment_matching import SegmentAtom, _key, _looks_like_one_moment, place_norm

    def key(place: Any, action: Any):
        return _key(SegmentAtom("", "", None, place or "", action or ""))

    def fit(r: dict) -> tuple:
        own, seg = (r["place"], r["action"]), (r["canonical_place"], r["canonical_action"])
        same = [place_norm(a or "") == place_norm(b or "") for a, b in zip(own, seg)]
        return (bool(_looks_like_one_moment(key(*own), key(*seg))), sum(same), int(r["members"]))
    best = max(fit(r) for r in rows)
    return min(r["segment_id"] for r in rows if fit(r) == best)


def plan(rows: Iterable[Any]) -> list[dict]:
    """The memberships to remove, with what is kept instead. Pure."""
    by_atom: dict[str, list[dict]] = {}
    for r in rows:
        by_atom.setdefault(r["atom_id"], []).append(dict(r))
    out = []
    for atom_id, own in sorted(by_atom.items()):
        stays = keeps(own)
        out += [{"atom_id": atom_id, "segment_id": r["segment_id"], "is_alias": r["is_alias"],
                 "tour_id": r["tour_id"], "kept": stays} for r in own if r["segment_id"] != stays]
    return out


def pin_of(removed: list[dict]) -> str:
    text = "\n".join(f"{r['atom_id']} {r['segment_id']} {r['kept']}" for r in removed)
    return f"{len(removed)}:{hashlib.sha256(text.encode()).hexdigest()[:16]}"


def save_s3(key: str, body: str) -> None:
    import boto3
    region = os.environ.get("AWS_REGION", "us-west-1")
    bucket = os.environ.get("BRONZE_BUCKET", "").strip() or (
        "aa-cis-bronze-" + boto3.client("sts", region_name=region).get_caller_identity()["Account"])
    boto3.client("s3", region_name=region).put_object(Bucket=bucket, Key=key, Body=body.encode("utf-8"),
                                                      ContentType="application/json")


def report(rows: list, removed: list[dict], out: Callable) -> None:
    per_atom = Counter(r["atom_id"] for r in rows)
    out(f"atoms_in_several_segments={len(per_atom)} by_count="
        + json.dumps(dict(sorted(Counter(per_atom.values()).items())))
        + f" alias_rows={sum(1 for r in rows if r['is_alias'])} tours={len({r['tour_id'] for r in rows})}")
    for r in removed:
        out(f"  REMOVE atom={r['atom_id']} segment={r['segment_id']} KEEP={r['kept']} tour={r['tour_id']}")
    out(f"memberships_to_remove={len(removed)} segments_touched={len({r['segment_id'] for r in removed})}")


def refusal(env: dict, pin: str) -> tuple[int, str]:
    """(exit code, why) of an APPLY that may not run; (0, "") when it may."""
    given = (env.get("PIN") or "").strip()
    if not given:
        return 2, "refused: APPLY=1 needs the PIN of a DRY RUN"
    if given != pin:
        return 3, f"refused: the rows changed since the DRY RUN (now PIN={pin}). Nothing written."
    return 0, ""


async def _apply(conn, removed: list[dict], pin: str, save: Callable[[str, str], None], out: Callable) -> None:
    from services.acp_contract.segment_members import rows_affected

    key = RESTORE_KEY.format(pin=pin.replace(":", "-"))
    await asyncio.to_thread(save, key, json.dumps(removed))
    gone = rows_affected(await conn.execute(DELETE_SQL, [r["segment_id"] for r in removed],
                                            [r["atom_id"] for r in removed]))
    if gone != len(removed):
        raise RuntimeError(f"{gone} rows deleted, {len(removed)} planned: rolled back")
    out(f"applied: removed={gone} restore_file=s3:{key}")


async def run(pool, env: dict, *, out: Callable = print, save: Callable[[str, str], None] = save_s3) -> int:
    from services.acp_contract.segment_gc import lock_segment_writes_exclusive

    async with pool.acquire() as conn, conn.transaction():
        if env.get("APPLY") == "1":
            await lock_segment_writes_exclusive(conn)
        rows = await conn.fetch(DOUBLE_SQL)
        removed = plan(rows)
        pin = pin_of(removed)
        report(rows, removed, out)
        if env.get("APPLY") != "1":
            out(f"DRY RUN: nothing written. PIN={pin}")
            return 0
        code, why = refusal(env, pin)
        if code:
            out(why)
            return code
        if not removed:
            out("nothing to do")
            return 0
        await _apply(conn, removed, pin, save, out)
    if env.get("RECOMPUTE") == "1":
        from services.jobs.recompute_job import enqueue_recompute
        touched = sorted({r["segment_id"] for r in removed} | {r["kept"] for r in removed})
        job_id, created = await enqueue_recompute(pool, scope="platform", reason="aa1428_double_segment_atoms",
                                                  segment_ids=touched, created_by="script:aa1428")
        out(f"recompute_job={job_id} created={created} segments={len(touched)}")
    return 0


async def main() -> int:
    import asyncpg

    pool = await asyncpg.create_pool(os.environ["DATABASE_URL"], ssl="require", min_size=1, max_size=2)
    try:
        return await run(pool, dict(os.environ), out=lambda line: print(line, flush=True))
    finally:
        await pool.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
