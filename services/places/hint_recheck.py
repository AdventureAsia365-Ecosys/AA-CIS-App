"""AA-1495 — the places whose point and hint disagree (hint_gap), asked again: mode `relookup`, `include`
`far_from_hint`, off by default. services/places/relookup.py reports and confirms them beside the refused names;
place_geocode then does the work (:func:`run_queued`) with its geocoder, budget, credits and lock.

No model call: the stored hint, and for a town's area the stored town, are asked again (locate.resolve_stored) under the
rule of today. One of the two points is wrong and the distance never says which, so the point moves only to an answer
that passed the whole rule AND on evidence against the old point (:func:`verdict`). Anything else leaves the place as it
is: point, flag, links and status. The place stays in Places > To fix while its two points disagree.

State on the row: `geocoder_meta.hint_recheck` = {state: queued | kept | moved, v, rt, at, job, why?}. The confirm and
each move write an audit row with the place as it was (old point and its geocoder answer): that is the undo."""
from __future__ import annotations

import json
from typing import Optional

import structlog

from services.places import geomatch, guards, hint_gap, locate, lookup_detail, name_filter, policy, relocate, store

logger = structlog.get_logger()

INCLUDE = "far_from_hint"
AUDIT_MOVE = "places.relocate.relookup_move"
STAMP = "hint_recheck"
_NO_TYPE = (None, "", "unknown")
_MAYBE_A_TOWN = (*_NO_TYPE, "city", "district")      # a stored result type that says nothing against a town's point

_COLUMNS = f"""d.id::text AS id, d.name, d.country, d.lat, d.lng, d.located_by, d.geo_status, d.geo_precision,
           d.review_reason, d.geocoder_place_id, d.confidence, d.name_norm, d.locality_norm, d.geocoder_meta,
           {hint_gap.HINT_COLUMNS}"""
_USABLE = "d.located_by = 'geoapify' AND d.geo_status = 'ok' AND d.duplicate_of IS NULL"
# used = a place or a night of a tour; $3 = only these tours (NULL: any)
_FAR_SQL = f"""
    SELECT {_COLUMNS},
           (SELECT count(*) FROM geo.tour_place tp WHERE tp.destination_id = d.id
               AND ($3::text[] IS NULL OR tp.source_id = ANY($3::text[])))::int
           + (SELECT count(*) FROM geo.tour_day td WHERE td.overnight_destination_id = d.id
               AND ($3::text[] IS NULL OR td.source_id = ANY($3::text[])))::int AS uses
      FROM shared.destinations d
     WHERE {_USABLE} AND ($1::text IS NULL OR lower(btrim(d.country)) = $1) AND {hint_gap.GAP_SQL} > $2::float8
     ORDER BY d.geocoder_meta -> '{STAMP}' ->> 'at' NULLS FIRST, lower(btrim(d.country)), d.id
"""
# towns tours sleep in first: once one is right, the sites around it are checked against it
_QUEUED_SQL = f"""
    SELECT {_COLUMNS} FROM shared.destinations d
     WHERE {_USABLE} AND d.geocoder_meta -> '{STAMP}' ->> 'state' = 'queued'
     ORDER BY EXISTS (SELECT 1 FROM geo.tour_day td WHERE td.overnight_destination_id = d.id) DESC, d.id LIMIT $1
"""
_COUNT_QUEUED_SQL = f"""
    SELECT count(*) FROM shared.destinations d
     WHERE {_USABLE} AND d.geocoder_meta -> '{STAMP}' ->> 'state' = 'queued'
"""
# only a row still on the reported point and hint, and not asked since the report began
_QUEUE_SQL = f"""
    UPDATE shared.destinations d
       SET geocoder_meta = d.geocoder_meta || jsonb_build_object('{STAMP}', jsonb_build_object(
               'state', 'queued', 'v', $7::text, 'at', clock_timestamp(), 'job', $8::text))
     WHERE d.id = $1::uuid AND {_USABLE} AND d.lat = $2 AND d.lng = $3
       AND (d.geocoder_meta #>> '{{hint,0}}')::float8 = $4 AND (d.geocoder_meta #>> '{{hint,1}}')::float8 = $5
       AND coalesce((d.geocoder_meta -> '{STAMP}' ->> 'at')::timestamptz <= $6::text::timestamptz, true)
    RETURNING {_COLUMNS}
"""
_CURRENT_SQL = f"""
    SELECT d.lat, d.lng, ({_USABLE} AND d.geocoder_meta -> '{STAMP}' ->> 'state' = 'queued') AS due
      FROM shared.destinations d WHERE d.id = $1::uuid FOR UPDATE
"""
_STAMP_SQL = f"""
    UPDATE shared.destinations
       SET geocoder_meta = geocoder_meta || jsonb_build_object('{STAMP}',
               $2::jsonb || jsonb_build_object('at', clock_timestamp()))
     WHERE id = $1::uuid
"""


def _stamp_of(row: dict) -> dict:
    return relocate._json_obj(relocate._meta(row).get(STAMP))


# ── the report and the confirm (called by relookup) ─────────────────────────────────────────────────────────────────

async def far_places(conn, *, country_norm: Optional[str], sources: Optional[list[str]], again: bool) -> tuple:
    """(rows to ask again, rows the rule of today already left where they are against the stops of today)."""
    km = await policy.hint_conflict_km()
    rows = []
    for r in await conn.fetch(_FAR_SQL, country_norm, km, sources):
        gap = hint_gap.over(r["name"], r["lat"], r["lng"], r["hint_lat"], r["hint_lng"], km)
        if r["uses"] and gap is not None and r["geo_precision"] != "line":
            rows.append({**dict(r), "gap_km": round(gap)})
    todo, done = [], []
    for r in rows:
        st = _stamp_of(r)
        if st.get("state") == "queued":
            continue                    # a confirm already queued it
        routes = await _routes_of(conn, r)
        same = st.get("v") == lookup_detail.RULE_VERSION and st.get("rt") == lookup_detail.route_hash(routes)
        (done if same and not again else todo).append({**r, "route": guards.has_route(routes)})
    return todo, done


async def _routes_of(conn, row: dict) -> tuple:
    """The routes of one place. Read one place at a time by the report and the run alike: a call for many places leaves
    all of them out of each route, so a site would lose its night when that night is far from its own hint too."""
    return (await relocate.routes_by_destination(conn, [row])).get(row["id"], ())


def item_of(row: dict, routes: tuple = ()) -> locate.Item:
    query = name_filter.classify(row["name"], row["locality_norm"] or None).query or row["name"]
    return locate.Item((row["name_norm"], row["country"].lower(), row["locality_norm"] or ""), query,
                       row["country"], locality=row["locality_norm"] or None, routes=routes)


def town_of(row: dict) -> Optional[str]:
    """The town the model named, kept only on a row that stands on its town's point."""
    return relocate._meta(row).get("town") or None


def report_row(r: dict) -> dict:
    return {"id": r["id"], "name": r["name"], "country": r["country"], "point": [r["lat"], r["lng"]],
            "hint": [r["hint_lat"], r["hint_lng"]], "km": r["gap_km"], "uses": r["uses"], "route": r["route"],
            "town_area": town_of(r) is not None}


def _was(r: dict) -> dict:
    meta = {k: v for k, v in relocate._meta(r).items() if k != STAMP}
    return {**{k: r[k] for k in ("lat", "lng", "located_by", "geo_precision", "geocoder_place_id", "confidence",
                                 "review_reason")}, "geocoder_meta": meta}


async def queue(conn, rows: list[dict], as_of: str, job_id) -> list[dict]:
    """The reported places nothing touched since, marked for place_geocode (caller's transaction and lock)."""
    out = []
    for r in rows:
        got = await conn.fetchrow(_QUEUE_SQL, r["id"], *map(float, r["point"]), *map(float, r["hint"]), as_of,
                                  lookup_detail.RULE_VERSION, str(job_id or ""))
        if got is not None:
            out.append({"id": r["id"], "name": r["name"], "was": _was(dict(got))})
    return out


# ── the run (place_geocode) ─────────────────────────────────────────────────────────────────────────────────────────

def verdict(row: dict, routes: tuple, outcome: locate.Outcome) -> tuple[bool, str]:
    """(move, why). `outcome` passed the whole rule or carries no point. The old point loses only when
      old_not_a_town   it is the area of a town, taken from a shop, a gate or a road with the town's name;
      old_off_route    no stop of any tour that uses the place is near it, and the new point is on a route that knows
                       the night of the day itself: the night before or after is often another town;
      town_agrees      it is a suburb, a shop or a road with a town's name, and map search and hint agree on the town
                       itself (geomatch.hint_agrees: the night of its days is not located). A point near
                       one of two or more located nights stays; near the straight line between them says nothing.
    Both points on the route is no evidence against the old one: two temples of one name in two cities of a tour. Nor is
    a second town of the same name at the hint: a place stored as a city stays."""
    new = outcome.point
    if new is None:
        return False, (outcome.reason or "no_answer").partition(":")[0]
    if guards.iso2(row["country"]) != guards.iso2(new.country):
        return False, "other_country"
    if guards.km(row["lat"], row["lng"], new.lat, new.lng) <= geomatch.radius_km(row["name"]):
        return False, "same_point"
    meta = relocate._meta(row)
    kind, old = meta.get("result_type"), (row["lat"], row["lng"])
    if meta.get("outcome") == "town_fallback" and kind not in _NO_TYPE and kind not in geomatch.ADMIN_TYPES:
        return True, "old_not_a_town"
    known = tuple(r for r in routes if getattr(r, "anchored", True))
    if guards.on_route(*old, routes, row["name"]) is False and guards.on_route(new.lat, new.lng, known, row["name"]):
        return True, "old_off_route"
    near_a_night = any(len(r) > 1 and guards.km(*old, *stop) <= guards.route_radius(row["name"])
                       for r in routes for stop in r)
    if ((new.meta or {}).get("choice") == geomatch.HINT_AGREES and kind not in _MAYBE_A_TOWN
            and not near_a_night):
        return True, "town_agrees"
    return False, "both_fit"


async def queued_due(conn) -> int:
    return int(await conn.fetchval(_COUNT_QUEUED_SQL))


async def _write(conn, row: dict, routes: tuple, outcome: locate.Outcome, job_id) -> Optional[str]:
    """Moves the place or leaves it, with the stamp; None when something else touched it meanwhile."""
    move, why = verdict(row, routes, outcome)
    stamp = {"state": "moved" if move else "kept", "v": lookup_detail.RULE_VERSION, "why": why,
             "rt": lookup_detail.route_hash(routes), "job": str(job_id or "")}
    async with conn.transaction():
        await store.lock_destinations(conn)
        cur = await conn.fetchrow(_CURRENT_SQL, row["id"])
        if cur is None or not cur["due"] or (cur["lat"], cur["lng"]) != (row["lat"], row["lng"]):
            return None
        if move:
            new = outcome.point
            await store._write_point(conn, row["id"], new, False)
            if new.precision == "line":
                await store.ensure_pending_shape(conn, row["id"])
            await relocate._audit_batch(
                conn, actor="place_geocode", action=AUDIT_MOVE,
                resource_id=f"relookup_move:{row['id']}:{job_id or '-'}",
                details={"id": row["id"], "name": row["name"], "country": row["country"], "job": job_id, "why": why,
                         "was": _was(row), "to": {"lat": new.lat, "lng": new.lng, "precision": new.precision,
                                                  "geocoder_meta": new.meta}})
        await conn.execute(_STAMP_SQL, row["id"], json.dumps(stamp))
    return stamp["state"]


async def run_queued(pool, geocoder, *, limit: int, job_id: Optional[str] = None) -> dict:
    """The places a confirm marked, one by one. {} when there is none. A stop (credits, geocoder not available) leaves
    the rest marked for the next run; a failed call too."""
    from services.places.geocoder import CreditLimitReached, GeocoderUnavailable
    from shared.cost_guard import BudgetExceeded

    if not geocoder.calls_external:     # model_only has nothing to check a point with
        return {}
    async with pool.acquire() as conn:
        rows = [dict(r) for r in await conn.fetch(_QUEUED_SQL, limit)]
    if not rows:
        return {}
    rules = await policy.search_rules()
    out: dict = {"places": len(rows), "done": 0, "moved": 0, "kept": 0, "failed": 0}
    moved: list[str] = []
    for row in rows:
        try:
            async with pool.acquire() as conn:      # read for each row: a town moved by this run is the route now
                routes = await _routes_of(conn, row)
            outcome = await locate.resolve_stored(item_of(row, routes), (row["hint_lat"], row["hint_lng"]),
                                                  town_of(row), geocoder, rules)
            async with pool.acquire() as conn:
                state = await _write(conn, row, routes, outcome, job_id)
        except (CreditLimitReached, GeocoderUnavailable) as e:
            out["stopped_credit_limit" if isinstance(e, CreditLimitReached) else "stopped_geocoder_unavailable"] = True
            logger.warning("place_hint_recheck_stopped", error=str(e)[:200])
            break
        except BudgetExceeded:
            raise
        except Exception as e:  # noqa: BLE001 — one bad place must not stop the run; it stays marked
            out["failed"] += 1
            logger.warning("place_hint_recheck_failed", destination_id=row["id"], error=str(e)[:200])
            continue
        out["done"] += 1
        if state is not None:
            out[state] += 1
        if state == "moved":
            moved.append(row["id"])
    if moved:
        from services.places.pipeline import apply_outlier_rule
        async with pool.acquire() as conn:
            _, out["suspects"] = await apply_outlier_rule(conn, moved)
    return out
