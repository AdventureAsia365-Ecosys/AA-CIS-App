"""AA-1474 — what a content wave costs the database, how long A3 atomize takes, and whether it wrote doubles. READ ONLY.

Runs in the CIS worker (or api) container (python3 + asyncpg, DATABASE_URL = cis_app) through the root ECS exec tool.
Arguments (on the command line, or as environment variables, which is how that tool passes them):

    (none)                                        a DB-time reading
    FROM='2026-12-28T02:00:05+00:00=81234.5'      + seconds per hour since that reading (its `mark`)
    WAVE=<wave id>                                + the wave's atomize facts and the doubles check
    ESTIMATE=10                                   + the LLM cost estimate of 10 tours

Prints one JSON object per section; a section that fails prints its error name and the others go on.

  db_time   per login: seconds of statement time since the statistics started (pg_stat_statements, source of the cap
            cis.ops.wave_db_seconds_per_hour), the same for this login as `mark` to pass back as FROM=, and the seconds
            per hour since that mark;
  atomize   the wave's a3_atomize jobs that ended: seconds per tour (last attempt), the wall time from first start to
            last end, the highest number of tours running side by side;
  doubles   must all be 0: live atoms of one tour with the same day, place and action; live atoms in two Segments;
            a3_atomize jobs of one tour whose last attempts overlapped by more than a second;
  estimate  tokens a tour takes on the a3_atomize stage (ledger, last 30 days) x the catalogue price of each model, plus
            the recorded cost of the job's other calls; no provider is called.

Only counts, seconds, model names and prices are printed. Tables: AA-Ecosys docs/architecture/db-schema-reference.md.
"""
import asyncio
import json
import os
import sys
from datetime import datetime

DB_TIME_SQL = """
    SELECT r.rolname AS role, round((sum(s.total_exec_time) / 1000.0)::numeric, 1)::float AS seconds,
           r.rolname = current_user AS own, now() AS at
      FROM public.pg_stat_statements(false) s JOIN pg_roles r ON r.oid = s.userid
     WHERE s.dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
     GROUP BY 1, 3 ORDER BY 2 DESC
"""
# The jobs of the wave's tours created after the wave opened (services/waves/report.py uses the same window).
RUNS_CTE = """
    WITH runs AS (
        SELECT j.id, j.payload ->> 'tour_id' AS tour_id, j.status, j.finished_at AS ended,
               coalesce((j.progress ->> 'attempt_started_at')::timestamptz, j.started_at) AS began
          FROM shared.job j JOIN shared.rerun_wave w ON w.id = $1::uuid
         WHERE j.kind = 'a3_atomize' AND j.finished_at IS NOT NULL AND j.started_at IS NOT NULL
           AND j.created_at >= w.created_at AND j.created_at <= coalesce(w.closed_at, now())
           AND j.payload ->> 'tour_id' IN (SELECT unnest(w.expected_tour_ids)::text))
"""
ATOMIZE_SQL = RUNS_CTE + """
    SELECT count(*)::int AS jobs, count(DISTINCT tour_id)::int AS tours,
           count(*) FILTER (WHERE status <> 'succeeded')::int AS not_succeeded,
           round(avg(extract(epoch FROM ended - began))::numeric, 1)::float AS seconds_per_tour_avg,
           round(max(extract(epoch FROM ended - began))::numeric, 1)::float AS seconds_per_tour_max,
           round(extract(epoch FROM max(ended) - min(began))::numeric, 1)::float AS wall_seconds,
           (SELECT max(x.n)::int
              FROM (SELECT (SELECT count(*) FROM runs b WHERE b.began <= a.began AND b.ended > a.began) AS n
                      FROM runs a) x) AS side_by_side_max
      FROM runs
"""
DOUBLE_ATOMS_SQL = """
    SELECT count(*)::int FROM (
        SELECT 1 FROM acp_contract.tour_atoms ta JOIN shared.rerun_wave w ON w.id = $1::uuid
         WHERE ta.tour_id = ANY(w.expected_tour_ids) AND NOT ta.deleted AND NOT ta.is_empty_marker
         GROUP BY ta.tour_id, ta.itinerary_day, lower(btrim(ta.place)), lower(btrim(ta.action))
        HAVING count(*) > 1) d
"""
TWO_SEGMENTS_SQL = """
    SELECT count(*)::int FROM (
        SELECT 1 FROM acp_contract.atom_segment_member m JOIN acp_contract.tour_atoms ta ON ta.atom_id = m.atom_id
          JOIN shared.rerun_wave w ON w.id = $1::uuid
         WHERE ta.tour_id = ANY(w.expected_tour_ids) AND NOT ta.deleted
         GROUP BY m.atom_id HAVING count(*) > 1) d
"""
OVERLAP_SQL = RUNS_CTE + """
    SELECT count(*)::int FROM runs a JOIN runs b ON b.tour_id = a.tour_id AND b.id > a.id
     WHERE a.began < b.ended - interval '1 second' AND b.began < a.ended - interval '1 second'
"""
ESTIMATE_SQL = """
    WITH jobs AS (SELECT j.id, j.payload ->> 'tour_id' AS tour_id FROM shared.job j
                   WHERE j.kind = 'a3_atomize' AND j.status = 'succeeded'
                     AND j.finished_at >= now() - interval '30 days'
                     AND EXISTS (SELECT 1 FROM shared.llm_call_log l
                                  WHERE l.job_id = j.id AND l.stage = 'a3_atomize'))
    SELECT l.model, l.stage = 'a3_atomize' AS reads_days, (SELECT count(DISTINCT tour_id)::int FROM jobs) AS tours,
           count(*)::int AS calls, coalesce(sum(l.tokens_in), 0)::bigint AS tokens_in,
           coalesce(sum(l.tokens_out), 0)::bigint AS tokens_out, coalesce(sum(l.cost_usd), 0)::float AS recorded_usd,
           max(c.price_in_per_mtok)::float AS usd_in, max(c.price_out_per_mtok)::float AS usd_out
      FROM shared.llm_call_log l JOIN jobs j ON j.id = l.job_id
      LEFT JOIN shared.llm_model_catalog c ON c.model_key = l.model
     GROUP BY 1, 2 ORDER BY recorded_usd DESC
"""


KEYS = ("FROM", "WAVE", "ESTIMATE")


def given(argv, env) -> list[str]:
    """The arguments of the command line, else the same names from the environment: the root ECS exec tool hands
    ``VAR=value`` pairs over as environment variables."""
    return list(argv) or [f"{key}={env[key]}" for key in KEYS if env.get(key)]


def parse_args(argv) -> dict:
    out = {}
    for a in argv:
        key, _, value = a.partition("=")
        if key not in KEYS or not value:
            raise SystemExit(f"unknown argument {a!r}: FROM=<time>=<seconds> | WAVE=<id> | ESTIMATE=<tours>")
        out[key] = value
    return out


def per_hour(mark: str, at: datetime, seconds: float) -> dict:
    """Seconds of DB time per hour between a `mark` ("<iso time>=<seconds>") and now. Pure."""
    then, _, before = mark.rpartition("=")
    hours = (at - datetime.fromisoformat(then)).total_seconds() / 3600
    used = seconds - float(before)
    if hours <= 0 or used < 0:
        return {"error": "the mark is not older than this reading, or the statistics were reset since"}
    return {"hours": round(hours, 2), "seconds": round(used, 1), "seconds_per_hour": round(used / hours, 1)}


def estimate(rows, tours: int) -> dict:
    """USD for `tours` tours from the tokens per tour and the catalogue prices (recorded cost where no price). Pure."""
    past = rows[0]["tours"] if rows else 0
    if not past:
        return {"error": "no atomized tour with ledger rows in the last 30 days"}
    models, total = [], 0.0
    for r in rows:
        priced = r["usd_in"] is not None and r["usd_out"] is not None and (r["tokens_in"] or r["tokens_out"])
        usd = ((r["tokens_in"] * r["usd_in"] + r["tokens_out"] * r["usd_out"]) / 1e6) if priced else r["recorded_usd"]
        total += usd
        models.append({"model": r["model"], "reads_days": r["reads_days"], "from": "catalogue" if priced else "ledger",
                       "calls_per_tour": round(r["calls"] / past, 1), "usd_per_tour": round(usd / past, 5)})
    return {"past_tours": past, "tours": tours, "usd": round(total / past * tours, 3), "models": models}


async def _db_time(conn, args: dict) -> dict:
    rows = [dict(r) for r in await conn.fetch(DB_TIME_SQL)]
    own = next((r for r in rows if r["own"]), None)
    out = {"seconds_by_login": {r["role"]: r["seconds"] for r in rows}}
    if own:
        out["mark"] = f"{own['at'].isoformat()}={own['seconds']}"
        if args.get("FROM"):
            out["since_mark"] = per_hour(args["FROM"], own["at"], own["seconds"])
    return out


async def _atomize(conn, args: dict) -> dict:
    return dict(await conn.fetchrow(ATOMIZE_SQL, args["WAVE"]))


async def _doubles(conn, args: dict) -> dict:
    return {"atoms": await conn.fetchval(DOUBLE_ATOMS_SQL, args["WAVE"]),
            "atoms_in_two_segments": await conn.fetchval(TWO_SEGMENTS_SQL, args["WAVE"]),
            "overlapping_runs_of_a_tour": await conn.fetchval(OVERLAP_SQL, args["WAVE"])}


async def _estimate(conn, args: dict) -> dict:
    return estimate([dict(r) for r in await conn.fetch(ESTIMATE_SQL)], int(args["ESTIMATE"]))


SECTIONS = (("db_time", _db_time, None), ("atomize", _atomize, "WAVE"), ("doubles", _doubles, "WAVE"),
            ("estimate", _estimate, "ESTIMATE"))


async def report(conn, args: dict) -> dict:
    out = {}
    for name, fn, needs in SECTIONS:
        if needs and not args.get(needs):
            continue
        try:
            out[name] = await fn(conn, args)
        except Exception as e:  # noqa: BLE001 — one unreadable section never hides the others
            out[name] = {"error": type(e).__name__}
    return out


async def main(argv) -> None:
    import asyncpg
    args = parse_args(argv)
    conn = await asyncpg.connect(os.environ["DATABASE_URL"].strip(), ssl="require",
                                 server_settings={"default_transaction_read_only": "on"})
    try:
        for name, section in (await report(conn, args)).items():
            print(json.dumps({name: section}, default=str))
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main(given(sys.argv[1:], os.environ)))
