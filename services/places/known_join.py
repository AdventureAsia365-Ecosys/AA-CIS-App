"""AA-1488 — joining names to the places we already know: the reads and the writes around known_names.match.

- place_geocode: :func:`join_pending` before the paid call, :func:`join_late` at the end of the run;
- the names that are already `unknown`: job place_relocate, mode `join_known` (:func:`run`), queued by
  POST /admin/places/relocate. Report first; a confirm writes only the pairs its report listed. store.relink fills the
  places, nights and cards that wait, and the graph build the job queues carries it on (photos, stored browse places,
  TripPlanner cache). Undo: the audit rows keep each name's status, last_error and tries as they were.

No model call and no geocoder call in here."""
from __future__ import annotations

from typing import Iterable, Optional

from fastapi import HTTPException

from services.places import relocate, store
from services.places.known_names import RULE_VERSION, Index, Known, Match, match
from services.places.names import country_norm

MODE = "join_known"
AUDIT_ACTION = "places.relocate.join_known"

# The places a new spelling may join: the rows store.known_destinations would reuse, with a point (a line's point is
# one spot on a long feature). `settlement`: the geocoder answered a town or a district for it, or a live tour sleeps
# there.
_KNOWN_PLACES_SQL = """
    SELECT d.id::text AS id, d.name, lower(btrim(d.country)) AS country_norm, d.locality_norm, d.lat, d.lng,
           (coalesce(d.geocoder_meta ->> 'result_type', '') IN ('city', 'suburb', 'district')
            OR d.id IN (SELECT td.overnight_destination_id FROM geo.tour_day td
                         WHERE td.overnight_destination_id IS NOT NULL)) AS settlement
      FROM shared.destinations d
     WHERE lower(btrim(d.country)) = ANY($1::text[]) AND d.located_by IS NOT NULL AND d.duplicate_of IS NULL
       AND d.geo_status <> 'suspect' AND d.geo_precision IS DISTINCT FROM 'line'
       AND d.lat IS NOT NULL AND d.lng IS NOT NULL
     ORDER BY d.id
"""


async def known_places(conn, country_norms: list[str]) -> list[dict]:
    return [dict(r) for r in await conn.fetch(_KNOWN_PLACES_SQL, list(country_norms))]


# `uses` = the unlinked places and nights that wait for the name (0: no tour has it any more); the two partial indexes
# on unlinked rows answer it
_UNKNOWN_NAMES_SQL = """
    SELECT pn.name_norm, pn.country_norm, pn.locality_norm, pn.display_name, pn.country, pn.locality, pn.last_error,
           pn.tries, pn.updated_at,
           (SELECT count(*) FROM geo.tour_place tp
             WHERE tp.destination_id IS NULL AND (tp.name_norm, tp.country_norm, tp.locality_norm)
                   = (pn.name_norm, pn.country_norm, pn.locality_norm))::int
           + (SELECT count(*) FROM geo.tour_day td
               WHERE td.overnight_destination_id IS NULL AND td.anchor_norm IS NOT NULL
                 AND (td.anchor_norm, td.anchor_country_norm, td.anchor_locality_norm)
                     = (pn.name_norm, pn.country_norm, pn.locality_norm))::int AS uses
      FROM geo.place_name pn
     WHERE pn.status = 'unknown' AND ($1::text IS NULL OR pn.country_norm = $1)
       AND ($2::text[] IS NULL OR (pn.name_norm, pn.country_norm, pn.locality_norm) IN (
             SELECT * FROM unnest($2::text[], $3::text[], $4::text[])))
     ORDER BY pn.country_norm, pn.name_norm, pn.locality_norm
"""


async def unknown_names(conn, *, country: Optional[str] = None, keys: Optional[Iterable[tuple]] = None) -> list[dict]:
    """The names no one could place, of one country (its country_norm) or of `keys`; all when neither is given."""
    a, b, c = store._keys_arrays(keys) if keys is not None else (None, None, None)
    return [dict(r) for r in await conn.fetch(_UNKNOWN_NAMES_SQL, country, a, b, c)]


async def match_rows(conn, rows: list[dict], routes: Optional[dict] = None) -> dict[tuple, Match]:
    """{name key: Match} for geo.place_name rows (name_norm, country_norm, locality_norm, display_name, country,
    locality). `routes` = store.route_anchors of those keys when the caller has read them."""
    if not rows:
        return {}
    keys = {(r["name_norm"], r["country_norm"], r["locality_norm"]): r for r in rows}
    indexes: dict[str, list[Known]] = {}
    for d in await known_places(conn, sorted({k[1] for k in keys})):
        indexes.setdefault(d["country_norm"], []).append(
            Known(d["id"], d["name"], float(d["lat"]), float(d["lng"]), d["locality_norm"] or "",
                  bool(d["settlement"])))
    built = {c: Index(v) for c, v in indexes.items()}
    if routes is None:
        routes = await store.route_anchors(conn, keys)
    out = {}
    for k, r in keys.items():
        if k[1] in built:
            m = match(r["display_name"], r["country"], built[k[1]], routes.get(k, ()), r.get("locality"))
            if m is not None:
                out[k] = m
    return out


async def join_unknown(conn, *, country: Optional[str] = None, keys: Optional[Iterable[tuple]] = None,
                       only: Optional[dict] = None, write: bool = False) -> list[dict]:
    """The `unknown` names (of one country, or of `keys`) that name a known place, with what they were before. With
    `write` they become resolved (inside the caller's transaction, under store.lock_destinations); `only` = {name key:
    destination id} of the report a person read, and no other pair is written. The caller runs store.relink after."""
    rows = await unknown_names(conn, country=country, keys=keys)
    found = await match_rows(conn, rows)
    out = []
    for r in rows:
        key = (r["name_norm"], r["country_norm"], r["locality_norm"])
        m = found.get(key)
        if m is None or (only is not None and only.get(key) != m.destination_id):
            continue
        if write:
            await store.mark_name(conn, key, destination_id=m.destination_id)
        out.append({"key": list(key), "name": r["display_name"], "destination_id": m.destination_id, "to": m.name,
                    "reason": m.reason, "uses": r["uses"],
                    "was": {"status": "unknown", "last_error": r["last_error"], "tries": r["tries"]}})
    return out


async def join_pending(conn, todo: list[tuple], routes: dict, out: dict) -> list[tuple]:
    """place_geocode, before the paid call: resolves the names that name a known place and returns the rest.
    `todo` = [(geo.place_name row, name key, query)]; counts into the job result `out`."""
    joined = await match_rows(conn, [r for r, _, _ in todo], routes)
    async with conn.transaction():
        await store.lock_destinations(conn)
        for k, m in joined.items():
            await store.mark_name(conn, k, destination_id=m.destination_id)
    out["joined_known"] = len(joined)
    out["resolved"] += len(joined)
    return [t for t in todo if t[1] not in joined]


async def join_late(conn, keys: list[tuple], out: dict) -> None:
    """place_geocode, after its relink and in the same transaction: the towns this run located are the route now, so a
    phrase around one of them that the run could not place joins it."""
    late = await join_unknown(conn, keys=keys, write=True) if keys else []
    if not late:
        return
    out["joined_known"] += len(late)
    out["resolved"] += len(late)
    out["unknown"] -= len(late)
    again = await store.relink(conn)
    out["relinked"] = {k: n + again[k] for k, n in out["relinked"].items()}


# ── the run over the unknown names ─────────────────────────────────────────────────────────────────────────────────

async def run(pool, *, country: Optional[str], confirm: bool, actor: str = "job", job_id: Optional[str] = None,
              dry_run_job: Optional[str] = None) -> dict:
    """The `unknown` names with the place each one would join, and with `confirm` the write: only the pairs of the
    report a person read (`dry_run_job`) that still hold, so a second confirm writes nothing."""
    only = await _report_pairs(pool, dry_run_job) if confirm else None
    if confirm and only is None:
        return {"status": "refused_no_report", "mode": MODE, "dry_run_job": dry_run_job}
    out: dict = {"mode": MODE, "rule_version": RULE_VERSION, "country": country, "confirm": bool(confirm)}
    async with pool.acquire() as conn:
        async with conn.transaction():
            if confirm:
                await store.lock_destinations(conn)
            rows = await join_unknown(conn, country=country_norm(country) if country else None, only=only,
                                      write=confirm)
            if confirm:
                out["relinked"] = await store.relink(conn)
                await _audit(conn, rows, country=country, actor=actor, job_id=job_id, dry_run_job=dry_run_job)
    by: dict = {}
    for r in rows:
        by[r["reason"]] = by.get(r["reason"], 0) + 1
    return {**out, "names": len(rows), "uses": sum(r["uses"] for r in rows), "by_reason": by,
            "not_written": len(only) - len(rows) if only is not None else None, "rows": rows}


async def _audit(conn, rows: list[dict], *, country, actor: str, job_id, dry_run_job) -> None:
    for i in range(0, len(rows), relocate.HIDE_BATCH):
        await relocate._audit_batch(conn, actor=actor, action=AUDIT_ACTION,
                                    resource_id=f"{MODE}:{country or '*'}:{job_id or '-'}",
                                    details={"country": country, "job": job_id, "dry_run_job": dry_run_job,
                                             "rule_version": RULE_VERSION, "names": rows[i:i + relocate.HIDE_BATCH]})


async def finished_report(pool, report_job: Optional[str], mode: str) -> Optional[dict]:
    """The result of a finished report of `mode`; None when the job is not one."""
    row = await pool.fetchrow(relocate._REPORT_JOB_SQL, report_job) if report_job else None
    res = relocate._json_obj(row["result"]) if row is not None else {}
    if row is None or row["status"] != "succeeded" or res.get("mode") != mode or res.get("confirm"):
        return None
    return res


async def _report_pairs(pool, report_job: Optional[str]) -> Optional[dict]:
    """{name key: destination id} of a finished report; None when the job is not one."""
    res = await finished_report(pool, report_job, MODE)
    return None if res is None else {tuple(r["key"]): r["destination_id"] for r in res.get("rows") or []}


# the newest finished report of a mode, whatever its selection: a confirm follows the list that was read last
_LAST_REPORT_SQL = """
    SELECT id::text AS id, extract(epoch FROM (now() - finished_at))::float8 AS age_s,
           result ->> 'rule_version' AS rule_version, result ->> 'country' AS country,
           result -> 'selection' AS selection
      FROM shared.job
     WHERE kind = 'place_relocate' AND status = 'succeeded' AND payload ->> 'mode' = $1
       AND coalesce((payload ->> 'confirm')::boolean, false) = false
     ORDER BY finished_at DESC NULLS LAST LIMIT 1
"""


async def report_to_confirm(conn, country: Optional[str], *, mode: str = MODE, rule_version: str = RULE_VERSION,
                            selection: Optional[dict] = None) -> str:
    """The id of the report a confirm for `country` (or, AA-1495, for a whole `selection`) follows: the newest finished
    one of `mode`, of the same selection and rule and not older than relocate.REPORT_MAX_AGE_S; 409 otherwise."""
    row = await conn.fetchrow(_LAST_REPORT_SQL, mode)
    same = row is not None and ((row["country"] or None) == (country or None) if selection is None
                                else relocate._json_obj(row["selection"]) == selection)
    if not same or row["rule_version"] != rule_version or row["age_s"] > relocate.REPORT_MAX_AGE_S:
        what = "country" if selection is None else "selection"
        raise HTTPException(status_code=409, detail={
            "error": f"run the {mode} report of this {what} first (confirm=false), read it, then confirm",
            "max_age_s": relocate.REPORT_MAX_AGE_S, "last_report": row["id"] if row is not None else None})
    return row["id"]
