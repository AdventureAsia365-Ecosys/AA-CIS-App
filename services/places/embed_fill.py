"""AA-1263 — fill the missing ``geo.tour_place.embedding`` of live tours (the logic of job kind ``place_embed_fill``).

The planner search (TripPlanner, ``catalog.v_component_embedding`` + the country filter on ``catalog.v_destination``)
finds a place row only when: its tour is live, the row has an embedding, the row is linked to a destination, the
destination is usable (not suspect, not a merged duplicate) and, with a country filter, the destination's country is
that country. A row whose embedding call failed keeps a NULL vector (``place_extract`` marks the build ``partial``
and only a later rebuild retries), so a country can drop out of the search without any error.

Two modes, for one country (``country``, any spelling ``shared/countries`` knows) or the whole live catalog:

- ``dry_run`` ($0, no provider call): the funnel above as counts (rows, missing embedding, no destination, unusable
  destination, searchable, searchable in the country, distinct searchable destinations), the live tours of the
  country with no build / no place rows / an ``embed_failed`` build, the country's place names by status, the rows a
  fill would embed with their characters, estimated tokens and USD, and ``next_steps`` naming the tool for each gap.
- ``fill``: pages through the in-scope rows whose embedding is NULL (component id order), embeds each page through the
  gateway in the column's space (routing stage ``a3_place_embed``, the place writer's route), writes the vectors
  (only where the row is still NULL and its ``text_hash`` unchanged, so a concurrent rebuild wins), one
  ``shared.llm_call_log`` row per call (stage ``adhoc_aa1263``, role ``embed``). Checkpoint = the data: a stopped or
  retried run reads only rows still NULL. Stops before a page whose estimate would cross ``cost_cap_usd`` (the cap
  covers the whole job: ``already_spent`` = the job's earlier ledger rows) or after ``max_rows``.

A row's scope is its own country (``country_norm``) or its destination's country: cross-border days keep their own
country, the tour's country is not used.
"""
from __future__ import annotations

import asyncio
import math
import time
from typing import Any, Awaitable, Callable, Optional

import structlog

from services.embeddings import reembed
from services.places import store
from services.places.guards import canonical_country
from services.places.llm import EMBED_STAGE, vector_literal
from services.places.names import country_norm
from shared.llm_client import connections, embedding_space
from shared.llm_client.call_log import billed_fields, record_call_with_pool

logger = structlog.get_logger()

MODES = ("dry_run", "fill")
LEDGER_STAGE = "adhoc_aa1263"
_FIRST_KEY = "00000000-0000-0000-0000-000000000000"

# $1 live source ids, $2 country_norm (NULL = every country), $3 canonical country name
_SCOPE = """
      FROM geo.tour_place gp
      LEFT JOIN shared.destinations d ON d.id = gp.destination_id
     WHERE gp.source_id = ANY($1::text[])
       AND ($2::text IS NULL OR gp.country_norm = $2::text OR d.country = $3::text)
"""

FUNNEL_SQL = """
    WITH p AS (
        SELECT gp.embedding IS NULL AS no_vec,
               btrim(gp.text_extract) = '' AS blank,
               length(gp.text_extract) AS chars,
               gp.destination_id,
               (d.id IS NOT NULL AND d.geo_status <> 'suspect' AND d.duplicate_of IS NULL) AS usable,
               d.country AS dest_country
    """ + _SCOPE + """
    )
    SELECT count(*)::int AS rows,
           count(*) FILTER (WHERE no_vec)::int AS missing_embedding,
           count(*) FILTER (WHERE no_vec AND blank)::int AS missing_blank,
           COALESCE(sum(chars) FILTER (WHERE no_vec AND NOT blank), 0)::bigint AS missing_chars,
           count(*) FILTER (WHERE destination_id IS NULL)::int AS no_destination,
           count(*) FILTER (WHERE destination_id IS NOT NULL AND NOT usable)::int AS unusable_destination,
           count(*) FILTER (WHERE usable AND no_vec)::int AS usable_missing_embedding,
           count(*) FILTER (WHERE usable AND NOT no_vec)::int AS searchable,
           count(*) FILTER (WHERE usable AND NOT no_vec
                              AND ($3::text IS NULL OR dest_country = $3::text))::int AS searchable_in_country,
           count(DISTINCT destination_id) FILTER (WHERE usable AND NOT no_vec
                              AND ($3::text IS NULL OR dest_country = $3::text))::int AS searchable_destinations
      FROM p
"""

# Linked rows by their destination's country: a place keyed on the country but located elsewhere (or the reverse)
# is outside the country filter.
DEST_COUNTRY_SQL = """
    SELECT COALESCE(d.country, '(none)') AS country, count(*)::int AS n
    """ + _SCOPE + """
       AND gp.destination_id IS NOT NULL
     GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 8
"""

TOURS_SQL = """
    SELECT s.source_id, b.status, COALESCE((b.counts ->> 'embed_failed')::boolean, false) AS embed_failed,
           (SELECT count(*) FROM geo.tour_place gp WHERE gp.source_id = s.source_id)::int AS places
      FROM unnest($1::text[]) AS s(source_id)
      LEFT JOIN geo.tour_build b ON b.source_id = s.source_id
"""

NAMES_SQL = """
    SELECT status, count(*)::int AS n FROM geo.place_name
     WHERE $1::text IS NULL OR country_norm = $1::text
     GROUP BY status ORDER BY status
"""

PAGE_SQL = """
    SELECT gp.component_id::text AS component_id, gp.text_extract AS text, gp.text_hash
    """ + _SCOPE + """
       AND gp.embedding IS NULL AND btrim(gp.text_extract) <> ''
       AND gp.component_id > $4::uuid
     ORDER BY gp.component_id
     LIMIT $5
"""

UPDATE_SQL = ("UPDATE geo.tour_place SET embedding = $1::vector "
              "WHERE component_id = $2::uuid AND embedding IS NULL AND text_hash = $3")


class FillRefused(ValueError):
    """The request cannot run as asked (not retryable): unknown country, bad cap, unpriced model, wrong space."""


def resolve_country(country: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """(canonical name, country_norm) of ``country``; (None, None) for every country. Unknown text -> FillRefused."""
    if country is None or not str(country).strip():
        return None, None
    name = canonical_country(str(country))
    if not name:
        raise FillRefused(f"unknown country {country!r}")
    return name, country_norm(name)


async def _live_ids(conn, canon: Optional[str]) -> tuple[list[str], list[str]]:
    """(every live source id, the live source ids whose tour country is ``canon``)."""
    live = {t["source_id"]: t.get("country") for t in await store.live_tours(conn)}
    ids = sorted(live)
    in_country = [s for s in ids if canon is None or canonical_country(live[s]) == canon]
    return ids, in_country


def _space() -> embedding_space.EmbeddingSpace:
    return embedding_space.space_for(embedding_space.TOUR_PLACE_EMBEDDING)


def tour_summary(rows: list[dict]) -> dict:
    """Pure: TOURS_SQL rows -> counts of the country's live tours by build state."""
    status: dict[str, int] = {}
    for r in rows:
        key = r["status"] or "no_build"
        status[key] = status.get(key, 0) + 1
    return {"live_tours": len(rows), "by_build_status": status,
            "no_place_rows": sum(1 for r in rows if not r["places"]),
            "embed_failed_builds": sum(1 for r in rows if r["embed_failed"])}


def next_steps(funnel: dict, tours: dict, names: dict) -> list[str]:
    """Pure: which tool closes each gap the counts show (plain words for the operator)."""
    out = []
    to_embed = funnel["missing_embedding"] - funnel["missing_blank"]
    if to_embed:
        out.append(f"fill: job place_embed_fill mode=fill embeds {to_embed} rows (resumable, capped)")
    if funnel["no_destination"] or names.get("pending"):
        out.append(f"geocode: {funnel['no_destination']} rows have no destination and {names.get('pending', 0)} "
                   "place names are pending: job place_geocode (Places page), check its result for a credit stop")
    if tours.get("no_place_rows"):
        out.append(f"backfill: {tours['no_place_rows']} live tours have no place rows: Places backfill for the "
                   "country (place_extract per tour, paid day/locate calls; DRY RUN first)")
    if funnel["unusable_destination"]:
        out.append(f"review: {funnel['unusable_destination']} rows point at a suspect or merged destination "
                   "(Places review queue)")
    return out or ["nothing to do: every in-scope row is searchable"]


async def dry_run(pool, country: Optional[str] = None) -> dict:
    canon, cn = resolve_country(country)
    space = _space()
    async with pool.acquire() as conn:
        ids, in_country = await _live_ids(conn, canon)
        funnel = dict(await conn.fetchrow(FUNNEL_SQL, ids, cn, canon))
        dest_countries = {r["country"]: r["n"] for r in await conn.fetch(DEST_COUNTRY_SQL, ids, cn, canon)}
        tours = tour_summary([dict(r) for r in await conn.fetch(TOURS_SQL, in_country)])
        names = {r["status"]: r["n"] for r in await conn.fetch(NAMES_SQL, cn)}
    chars = int(funnel["missing_chars"])
    texts = funnel["missing_embedding"] - funnel["missing_blank"]
    d = reembed.defaults_for(space)
    price = reembed.price_in(space)
    return {"mode": "dry_run", "country": canon or "all", "space": space.space_key, "model_key": space.model_keys[0],
            "funnel": {k: int(v) for k, v in funnel.items()}, "linked_rows_by_destination_country": dest_countries,
            "tours": tours, "place_names": names,
            "to_embed": {"rows": texts, "chars": chars, "estimated_tokens": reembed.estimate_tokens(chars),
                         "price_in_per_mtok": price, "estimated_usd": reembed.estimate_usd(chars, price),
                         "requests": math.ceil(texts / d["batch_size"]),
                         "estimated_seconds": round(math.ceil(texts / d["batch_size"]) * d["pace_seconds"], 1)},
            "next_steps": next_steps(funnel, tours, names)}


def _provider(account: str) -> str:
    conn = connections.connection_or_builtin(account)
    return "bedrock-native" if conn is not None and conn.auth_mode == "task_role" else "bedrock-satellite"


def check_cap(cost_cap_usd: Any) -> float:
    if not isinstance(cost_cap_usd, (int, float)) or isinstance(cost_cap_usd, bool) \
            or not 0 < float(cost_cap_usd) <= reembed.MAX_COST_CAP_USD:
        raise FillRefused(f"cost_cap_usd must be > 0 and <= {reembed.MAX_COST_CAP_USD}")
    return float(cost_cap_usd)


async def _embed_page(pool, embed_fn, space, rows: list[dict], canon: Optional[str]):
    """One gateway call for the page, its ledger row, then the space check (raised after the billed row)."""
    resp = await asyncio.to_thread(embed_fn, EMBED_STAGE, [r["text"] for r in rows],
                                   input_type=space.input_type("document"), dimensions=space.dimension, space=space)
    await record_call_with_pool(
        pool, stage=LEDGER_STAGE, role="embed", model=resp.model_used, tokens_in=resp.input_tokens,
        tokens_out=0, cost_usd=resp.cost_usd,
        quality_signal={"app": "cis", "issue": "AA-1263", "op": "place_embed_fill", "route_stage": EMBED_STAGE,
                        "country": canon or "all", "texts": len(rows),
                        "dimensions": len(resp.vectors[0]) if resp.vectors else None,
                        "tokens_estimated": resp.tokens_estimated, **embedding_space.ledger_signal(resp)},
        account=resp.account, fallback_used=resp.fallback_used, provider=_provider(resp.account),
        **billed_fields(resp))
    if getattr(resp, "space_key", None) != space.space_key or len(resp.vectors) != len(rows) \
            or any(len(v) != space.dimension for v in resp.vectors):
        raise FillRefused(f"embedding answer is not in {space.space_key} (space {resp.space_key!r}, "
                          f"{len(resp.vectors)} vectors): nothing written for this page")
    return resp


async def _write_page(pool, rows: list[dict], vectors: list[list[float]]) -> tuple[int, int]:
    """(written, skipped): a row filled meanwhile or rebuilt with another text keeps what it has."""
    written = 0
    async with pool.acquire() as conn:
        async with conn.transaction():
            for r, vec in zip(rows, vectors):
                status = await conn.execute(UPDATE_SQL, vector_literal(vec), r["component_id"], r["text_hash"])
                written += 1 if str(status).endswith(" 1") else 0
    return written, len(rows) - written


def _settings(batch_size: Optional[int], pace_seconds: Optional[float], space) -> tuple[int, float, float]:
    """(page size, pace seconds, USD per 1M input tokens) or FillRefused."""
    d = reembed.defaults_for(space)
    page = int(batch_size or d["batch_size"])
    if not 1 <= page <= 96:
        raise FillRefused("batch_size must be 1..96")
    pace = d["pace_seconds"] if pace_seconds is None else max(0.0, float(pace_seconds))
    price = reembed.price_in(space)
    if price is None:
        raise FillRefused(f"{space.model_keys[0]} has no catalog price: the cost cap cannot be enforced")
    return page, pace, price


async def fill(pool, country: Optional[str] = None, *, cost_cap_usd: float, max_rows: Optional[int] = None,
               batch_size: Optional[int] = None, pace_seconds: Optional[float] = None,
               embed_fn: Optional[Callable] = None,
               progress: Optional[Callable[..., Awaitable[None]]] = None,
               already_spent: float = 0.0,
               sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep) -> dict:
    cap = check_cap(cost_cap_usd)
    canon, cn = resolve_country(country)
    space = _space()
    page, pace, price = _settings(batch_size, pace_seconds, space)
    if embed_fn is None:
        from shared.llm_client.embed import embed as embed_fn
    async with pool.acquire() as conn:
        ids, _ = await _live_ids(conn, canon)

    prior = max(0.0, float(already_spent or 0.0))
    spent, written, skipped, calls = 0.0, 0, 0, 0
    last, stopped, last_call = _FIRST_KEY, None, 0.0
    while True:
        limit = page if not max_rows else min(page, max_rows - written - skipped)
        if limit <= 0:
            stopped = "max_rows"
            break
        async with pool.acquire() as conn:
            rows = [dict(r) for r in await conn.fetch(PAGE_SQL, ids, cn, canon, last, limit)]
        if not rows:
            break
        last = rows[-1]["component_id"]
        if prior + spent + (reembed.estimate_usd(sum(len(r["text"]) for r in rows), price) or 0.0) > cap:
            stopped = "cost_cap"
            break
        if calls and pace - (time.monotonic() - last_call) > 0:
            await sleep(pace - (time.monotonic() - last_call))
        last_call = time.monotonic()
        resp = await _embed_page(pool, embed_fn, space, rows, canon)
        calls += 1
        spent += float(resp.cost_usd or 0.0)
        w, k = await _write_page(pool, rows, resp.vectors)
        written, skipped = written + w, skipped + k
        if progress is not None:
            await progress(step="fill", country=canon or "all", written=written, skipped=skipped, calls=calls,
                           spent_usd=round(spent, 6), job_spent_usd=round(prior + spent, 6), last_key=last)
    async with pool.acquire() as conn:
        remaining = await conn.fetchrow(FUNNEL_SQL, ids, cn, canon)
    result = {"mode": "fill", "country": canon or "all", "space": space.space_key, "written": written,
              "skipped_changed": skipped, "calls": calls, "spent_usd": round(spent, 6),
              "job_spent_usd": round(prior + spent, 6), "cost_cap_usd": cap, "stopped": stopped,
              "remaining_missing": int(remaining["missing_embedding"]) - int(remaining["missing_blank"]),
              "remaining_blank": int(remaining["missing_blank"]),
              "searchable_in_country": int(remaining["searchable_in_country"]),
              "searchable_destinations": int(remaining["searchable_destinations"])}
    result["complete"] = result["remaining_missing"] == 0
    logger.info("place_embed_fill", **result)
    return result
