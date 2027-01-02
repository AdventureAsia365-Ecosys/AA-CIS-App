"""AA-1495 — the names no one could place, put back in the lookup queue (job place_relocate, mode `relookup`, queued by
POST /admin/places/relocate).

A refused name is closed on its first try (locate.FINAL_REASONS). It is worth asking again when the rule changed or when
the stops near its days are located now. This module only selects, reports and puts names back to `pending`;
place_geocode then does the work: join to known places, model, geocoder, guards, relink, graph, budget, daily credits.

- Takes: status `unknown` with any reason but `non_place:*`, still waited for by an unlinked place or night: the same
  names Places > To fix lists, so a name asked again that ends in another reason can be asked once more. Never `suspect`
  (the hide policy owns those).
- Leaves out a name the rule of today already refused against the stops it has today (lookup_detail), unless `again`.
- Report first (no call, no write). A confirm writes only the names of its report that nothing touched since.
- `include` `far_from_hint` (off by default) also takes places in use whose point and hint disagree: no model call, the
  point moves only on evidence against it, and the place keeps its point otherwise (services/places/hint_recheck.py).
- Undo: the audit rows keep each name's status, last_error and tries as they were."""
from __future__ import annotations

import math
from typing import Iterable, Optional

from services.places import (
    geomatch, guards, hint_recheck, known_join, llm, locate, lookup_detail, name_filter, policy, relocate, store,
)
from services.places import geocoder as geocoder_mod
from services.places.enqueue import GEOCODE_KIND, enqueue_debounced
from services.places.names import country_norm

MODE = "relookup"
RULE_VERSION = lookup_detail.RULE_VERSION
AUDIT_ACTION = "places.relocate.relookup"
OTHER = "other"      # a point outside the country, an unreadable country, no usable answer, a failed call
# the payload's `include` values -> the reason word of geo.place_name.last_error (OTHER: every word but these two)
REASONS = {"unconfirmed": locate.REASON_UNCONFIRMED, "unknown_to_model": locate.REASON_NULL, "other": OTHER}
INCLUDES = (*REASONS, hint_recheck.INCLUDE)      # the last one only when asked for
PRICE_DAYS = 30      # technical-constant: the window the price estimate averages over, no limit
SPLIT_NOTE = ("an answer that cannot be read is asked again as two halves: up to 2 more model calls per call; a name "
              "with no usable answer is asked again on up to 2 later days")


def group_of(last_error: Optional[str]) -> Optional[str]:
    """The REASONS value of a stored reason; None for a text that is no place. `hint_conflict` is a way of not being
    confirmed."""
    word = lookup_detail.reason_of(last_error)
    if word == lookup_detail.NON_PLACE:
        return None
    if word == locate.REASON_HINT_CONFLICT:
        return locate.REASON_UNCONFIRMED
    return word if word in (locate.REASON_UNCONFIRMED, locate.REASON_NULL) else OTHER


def include_list(value) -> list[str]:
    return sorted({v for v in (value or ()) if v in INCLUDES}) or sorted(REASONS)


def selection(*, country: Optional[str], tour_ids: Optional[Iterable], include, again) -> dict:
    """What a report and its confirm must share."""
    return {"country": country or None, "tour_ids": sorted({str(t) for t in tour_ids}) if tour_ids else None,
            "include": include_list(include), "again": bool(again)}


# ── the names ──────────────────────────────────────────────────────────────────────────────────────────────────────

_SOURCE_KEYS_SQL = """
    SELECT tp.name_norm AS n, tp.country_norm AS c, tp.locality_norm AS l
      FROM geo.tour_place tp WHERE tp.source_id = ANY($1::text[]) AND tp.destination_id IS NULL
    UNION
    SELECT td.anchor_norm, td.anchor_country_norm, td.anchor_locality_norm
      FROM geo.tour_day td WHERE td.source_id = ANY($1::text[]) AND td.overnight_destination_id IS NULL
       AND td.anchor_norm IS NOT NULL
"""
_TOURS_SQL = """
    WITH k AS (SELECT * FROM unnest($1::text[], $2::text[], $3::text[]) AS k(n, c, l))
    SELECT count(DISTINCT u.source_id)::int FROM (
        SELECT tp.source_id FROM geo.tour_place tp JOIN k
            ON (tp.name_norm, tp.country_norm, tp.locality_norm) = (k.n, k.c, k.l) WHERE tp.destination_id IS NULL
        UNION
        SELECT td.source_id FROM geo.tour_day td JOIN k
            ON (td.anchor_norm, td.anchor_country_norm, td.anchor_locality_norm) = (k.n, k.c, k.l)
         WHERE td.overnight_destination_id IS NULL) u
"""


def _key(r: dict) -> tuple:
    return (r["name_norm"], r["country_norm"], r["locality_norm"])


async def _tour_keys(conn, tour_ids: list[str]) -> tuple[list[tuple], list[str], list[str]]:
    """(the name keys the live tours among `tour_ids` wait for, their source ids, the ids that are no live tour)."""
    live = await store.live_tours_by_ids(conn, tour_ids)
    known = {str(t[k]) for t in live for k in ("tour_id", "source_id")}
    sources = sorted({str(t["source_id"]) for t in live})
    rows = await conn.fetch(_SOURCE_KEYS_SQL, sources)
    return [(r["n"], r["c"], r["l"]) for r in rows], sources, [t for t in tour_ids if t not in known]


def _by_reason(rows: list[dict]) -> dict[str, int]:
    out = dict.fromkeys(REASONS.values(), 0)
    for r in rows:
        out[group_of(r["last_error"])] += 1
    return out


# ── the price ──────────────────────────────────────────────────────────────────────────────────────────────────────

_PRICE_SQL = """
    SELECT avg(cost_usd)::float8 FROM shared.llm_call_log
     WHERE stage = $1 AND cost_usd > 0 AND created_at >= now() - make_interval(days => $2)
"""


def credits_max(item: locate.Item, town_search: bool, *, has_town: bool = True) -> int:
    """The most Geoapify requests one name can send: its own texts (and its local script in Taiwan / South Korea), the
    towns-only search, one more near the model's point, then the town the model names, searched the same way
    (`has_town` False: a stored place without a town)."""
    texts = geomatch.normalise(item.name)
    own = len(texts) + (1 if texts and guards.iso2(item.country) in geocoder_mod.NATIVE_RETRY_ISO2 else 0)
    if texts and town_search and geomatch.is_town_query(texts[0]):
        own += 1
    return own + (1 if texts else 0) + (2 + int(town_search) if has_town else 0)


def estimate(items: list[locate.Item], *, avg_cost: Optional[float], cost_per_request: float, credits_left: int,
             daily_limit: int, town_search: bool, place_credits: int = 0) -> dict:
    """Model calls and Geoapify credits of a lookup of `items`; the credits are an upper bound (HTTP retries apart).
    `place_credits`: the credits of the places asked again, which make no model call."""
    calls = len(locate.batches(items))
    credits = sum(credits_max(i, town_search) for i in items) + place_credits
    left = max(0, credits_left)
    if credits <= left:
        days = 1 if credits else 0
    else:
        days = 1 + math.ceil((credits - left) / daily_limit) if daily_limit > 0 else None
    return {"model_calls": calls, "model_cost_usd": round(calls * (avg_cost or llm.ESTIMATE_USD[llm.LOCATE_STAGE]), 4),
            "cost_basis": (f"average {llm.LOCATE_STAGE} call of the last {PRICE_DAYS} days" if avg_cost
                           else f"{llm.ESTIMATE_USD[llm.LOCATE_STAGE]} USD a call (no call in {PRICE_DAYS} days)"),
            "note": SPLIT_NOTE, "geoapify_credits_max": credits,
            "geoapify_cost_usd": round(credits * cost_per_request, 4), "credits_left_today": left, "days": days}


async def _estimate(conn, rows: list[dict], places: list[dict]) -> dict:
    limit = await geocoder_mod.refresh_daily_credit_limit(conn)
    geocoder = geocoder_mod.get_geocoder()
    used = await store.geocoder_requests_today(conn, geocoder.name)
    items = [locate.Item(_key(r), verdict.query, r["country"], locality=r["locality"])
             for r in rows if (verdict := name_filter.classify(r["display_name"], r["locality"])).is_place]
    town_search = await policy.town_search_enabled()
    place_credits = sum(credits_max(hint_recheck.item_of(p), town_search, has_town=bool(hint_recheck.town_of(p)))
                        for p in places)
    return estimate(items, avg_cost=await conn.fetchval(_PRICE_SQL, llm.LOCATE_STAGE, PRICE_DAYS),
                    cost_per_request=geocoder.cost_per_request, credits_left=limit - used, daily_limit=limit,
                    town_search=town_search, place_credits=place_credits)


# ── the report ─────────────────────────────────────────────────────────────────────────────────────────────────────

async def report(conn, sel: dict) -> dict:
    """No call and no write."""
    as_of = await conn.fetchval("SELECT clock_timestamp()::text")
    keys, sources, skipped = await _tour_keys(conn, sel["tour_ids"]) if sel["tour_ids"] else (None, None, [])
    wanted = {REASONS[i] for i in sel["include"] if i in REASONS}
    country = country_norm(sel["country"]) if sel["country"] else None
    rows = [r for r in await known_join.unknown_names(conn, country=country, keys=keys)
            if r["uses"] and group_of(r["last_error"]) in wanted]
    routes = await store.route_anchors(conn, [_key(r) for r in rows])
    done = [r for r in rows if lookup_detail.refused_by_current_rule(r["last_error"], routes.get(_key(r), ()))]
    asked = {_key(r) for r in done}
    # the longest waiting first, so each round above the cap moves on (a refusal without a stamp is asked every round)
    todo = sorted((r for r in rows if _key(r) not in asked), key=lambda r: r["updated_at"])
    if sel["again"]:
        todo, done = todo + sorted(done, key=lambda r: r["updated_at"]), []
    cap = await policy.relookup_max_names()
    todo, capped = todo[:cap], max(0, len(todo) - cap)
    places, places_done = ([], []) if hint_recheck.INCLUDE not in sel["include"] else await hint_recheck.far_places(
        conn, country_norm=country, sources=sources, again=sel["again"])
    places, places_capped = places[:cap - len(todo)], max(0, len(places) - (cap - len(todo)))
    joins = await known_join.match_rows(conn, todo, routes)
    paid = [r for r in todo if _key(r) not in joins]
    with_route = sum(1 for r in todo if routes.get(_key(r)))
    return {
        "mode": MODE, "rule_version": RULE_VERSION, "selection": sel, "country": sel["country"], "confirm": False,
        "as_of": as_of, "skipped": skipped, "names": len(todo), "uses": sum(r["uses"] for r in todo),
        "tours": await conn.fetchval(_TOURS_SQL, *store._keys_arrays([_key(r) for r in todo])),
        "by_reason": _by_reason(todo), "with_route": with_route, "no_route": len(todo) - with_route,
        "joins_known_free": len(joins), "already_looked_up": {"names": len(done), "by_reason": _by_reason(done)},
        "capped": capped, "estimate": await _estimate(conn, paid, places),
        "places": len(places), "places_already_looked_up": len(places_done), "places_capped": places_capped,
        "place_rows": [hint_recheck.report_row(p) for p in places],
        "rows": [{"key": list(_key(r)), "name": r["display_name"],
                  "reason": lookup_detail.reason_of(r["last_error"]) or OTHER, "uses": r["uses"],
                  "route": bool(routes.get(_key(r)))} for r in todo]}


# ── the confirm ────────────────────────────────────────────────────────────────────────────────────────────────────

# `updated_at` <= the report's start: a name looked up again since is not paid twice by a repeated confirm
_REOPEN_SQL = """
    WITH k AS (SELECT * FROM unnest($1::text[], $2::text[], $3::text[]) AS k(n, c, l)),
         was AS (SELECT pn.name_norm, pn.country_norm, pn.locality_norm, pn.display_name, pn.status, pn.last_error,
                        pn.tries
                   FROM geo.place_name pn JOIN k ON (pn.name_norm, pn.country_norm, pn.locality_norm) = (k.n, k.c, k.l)
                  WHERE pn.status = 'unknown' AND split_part(COALESCE(pn.last_error, ''), ':', 1) <> 'non_place'
                    AND pn.updated_at <= $4::text::timestamptz
                    FOR UPDATE OF pn)
    UPDATE geo.place_name pn SET status = 'pending', tries = 0, next_retry_at = now(), updated_at = now()
      FROM was WHERE (pn.name_norm, pn.country_norm, pn.locality_norm)
                     = (was.name_norm, was.country_norm, was.locality_norm)
    RETURNING was.name_norm, was.country_norm, was.locality_norm, was.display_name, was.status AS was_status,
              was.last_error AS was_error, was.tries AS was_tries
"""


async def _confirm(pool, sel: dict, rep: dict, *, actor: str, job_id, dry_run_job) -> dict:
    keys = [tuple(r["key"]) for r in rep["rows"]]
    async with pool.acquire() as conn:
        async with conn.transaction():
            await store.lock_destinations(conn)
            rows = await conn.fetch(_REOPEN_SQL, *store._keys_arrays(keys), rep["as_of"])
            names = [{"key": [r["name_norm"], r["country_norm"], r["locality_norm"]], "name": r["display_name"],
                      "was": {"status": r["was_status"], "last_error": r["was_error"], "tries": r["was_tries"]}}
                     for r in rows]
            reported = rep.get("place_rows") or []
            places = await hint_recheck.queue(conn, reported, rep["as_of"], job_id)
            for what, listed in (("names", names), ("places", places)):
                for i in range(0, len(listed), relocate.HIDE_BATCH):
                    await relocate._audit_batch(
                        conn, actor=actor, action=AUDIT_ACTION,
                        resource_id=f"{MODE}:{sel['country'] or 'tours'}:{job_id or '-'}",
                        details={"selection": sel, "job": job_id, "dry_run_job": dry_run_job,
                                 "rule_version": RULE_VERSION, what: listed[i:i + relocate.HIDE_BATCH]})
    out = {"mode": MODE, "rule_version": RULE_VERSION, "selection": sel, "country": sel["country"], "confirm": True,
           "dry_run_job": dry_run_job, "names": len(names), "not_written": len(keys) - len(names),
           "places": len(places), "places_not_written": len(reported) - len(places)}
    # queued whatever the count: a retry after a crash finds the names already pending
    out["geocode_job"], _ = await enqueue_debounced(pool, GEOCODE_KIND, reason=MODE, created_by=relocate.AUDIT_RESOURCE)
    return out


async def _read_report(pool, report_job: Optional[str], sel: dict) -> Optional[dict]:
    res = await known_join.finished_report(pool, report_job, MODE)
    ok = res is not None and res.get("rule_version") == RULE_VERSION and res.get("selection") == sel
    return res if ok else None


async def run(pool, *, sel: dict, confirm: bool, actor: str = "job", job_id: Optional[str] = None,
              dry_run_job: Optional[str] = None) -> dict:
    """The report, or with `confirm` the write of the report a person read (`dry_run_job`)."""
    if not confirm:
        async with pool.acquire() as conn:
            return await report(conn, sel)
    rep = await _read_report(pool, dry_run_job, sel)
    if rep is None:
        return {"status": "refused_no_report", "mode": MODE, "dry_run_job": dry_run_job}
    return await _confirm(pool, sel, rep, actor=actor, job_id=job_id, dry_run_job=dry_run_job)
