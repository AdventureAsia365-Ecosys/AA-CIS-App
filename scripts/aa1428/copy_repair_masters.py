"""AA-1428 slice 3 — repair the flagged sentences of live catalogue tours, in three steps. Orchestrator only.

Runs in the CIS api container through ``tools/ecs/ecsx.sh`` (cwd /app, the container DATABASE_URL = cis_app). The image
has no scripts/ folder; this one file is sent, and everything it imports is in the image after the deploy. The work is
in ``services/content_generation/copy_repair.py`` (pure) and ``copy_repair_store.py`` (database).

    S=apps/AA-CIS-App/scripts/aa1428/copy_repair_masters.py
    tools/ecs/ecsx.sh $S LIMIT=10                                              # PLAN: $0, writes nothing
    tools/ecs/ecsx.sh $S GENERATE=1 LIMIT=10 PIN=<plan pin> MAX_USD=0.6        # paid calls, writes no tour
    tools/ecs/ecsx.sh $S APPLY=1 PIN=<proposals pin> PROPOSALS=s3:<key>        # $0, writes and publishes

PLAN (default): reads every active Master of the set, counts them per state, says what code solves, what the model is
asked, the estimated cost, and prints the pin of the tours due.

GENERATE=1: needs PIN of the PLAN with the same TOUR_IDS / LIMIT, and MAX_USD. One writer call per tour
(``s1_flag_fix``, the writer MODEL, 4 at a time), logged in shared.llm_call_log with the tour. No call starts that could
pass MAX_USD, every running call counted at twice its estimate; what a call really billed counts when it ends. Prints
every sentence before and after for a person to read, saves the proposals on the bronze bucket (``scripts/out/aa1428/``)
after every round, and prints their key and pin. Writes no tour.

APPLY=1: needs PROPOSALS and the PIN that GENERATE printed. No model call. Each proposal is checked again on the version
the tour serves now and must give the same page; then it becomes a new approved version and is published
(``process_export``: A3 atomize and the catalogue, TripPlanner and tenant re-checks follow). Without WAVE_ID at most 10
tours per run; more needs an open rerun wave whose expected set holds them, read again before each tour (a pause or a
close stops the run). Re-runnable with the same file and pin: a tour already applied is skipped, a version written but
not published is published.

Env:
  TOUR_IDS        comma-separated full tour ids (default: every active Master)
  LIMIT           PLAN / GENERATE: the first N tours due by tour id. APPLY: the first N proposals still to apply
  EXCLUDE         APPLY: comma-separated full tour ids of proposals the reader turned down
  MODEL           GENERATE: the writer's catalogue key (default copy_repair.MODEL)
  INCLUDE_HUMAN_EDITED=1   also repair a tour whose version a person edited
  EMIT_IDS=1      PLAN / APPLY: print the full tour ids (``DUE <tour_id>``), to make a wave

Exit code: 0 ok, 1 a tour failed on APPLY, 2 refused, 3 the pin moved, 4 stopped (wave paused or closed).
"""
from __future__ import annotations

import asyncio
import datetime
import json
import os
import re
import sys
from collections import Counter
from typing import Any, Callable, Optional

sys.path.insert(0, os.getcwd())
if os.path.isdir("/app") and "/app" not in sys.path:
    sys.path.insert(0, "/app")

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MAX_WITHOUT_WAVE = 10
S3_PREFIX = "scripts/out/aa1428"


class Refused(Exception):
    """The run stops before it does anything: ``Refused(why)``, or ``PinMoved`` for a pin that no longer holds."""

    code = 2


class PinMoved(Refused):
    code = 3


def parse_ids(raw: Optional[str]) -> list[str]:
    """Full tour ids from a comma / space separated list; anything else is refused."""
    ids = [x.strip().lower() for x in re.split(r"[,\s]+", raw or "") if x.strip()]
    bad = [x for x in ids if not UUID_RE.match(x)]
    if bad:
        raise Refused(f"not a full tour id: {bad[0][:40]}")
    return sorted(set(ids))


def number(env: dict, key: str, kind: Callable = int) -> Any:
    """A positive number of the environment, or None when it is not set."""
    raw = (env.get(key) or "").strip()
    if not raw:
        return None
    try:
        value = kind(raw)
    except ValueError:
        raise Refused(f"{key}={raw[:20]} is not a number") from None
    if not 0 < value < float("inf"):
        raise Refused(f"{key} must be more than 0")
    return value


# ── the proposals file ──────────────────────────────────────────────────────────────────────────────────────────────


def _s3() -> tuple[Any, str]:
    import boto3
    region = os.environ.get("AWS_REGION", "us-west-1")
    bucket = os.environ.get("BRONZE_BUCKET", "").strip() or (
        "aa-cis-bronze-" + boto3.client("sts", region_name=region).get_caller_identity()["Account"])
    return boto3.client("s3", region_name=region), bucket


def save_s3(key: str, body: str) -> None:
    client, bucket = _s3()
    client.put_object(Bucket=bucket, Key=key, Body=body.encode("utf-8"), ContentType="application/json")


def read_proposals(where: str) -> str:
    """The file's text: ``s3:<key>`` on the bronze bucket, else a local path."""
    if not where.startswith("s3:"):
        with open(where, encoding="utf-8") as f:
            return f.read()
    client, bucket = _s3()
    return client.get_object(Bucket=bucket, Key=where[3:].lstrip("/"))["Body"].read().decode("utf-8")


# ── PLAN and GENERATE ───────────────────────────────────────────────────────────────────────────────────────────────


async def read_rows(pool, ids: Optional[list[str]]) -> tuple[list[Any], dict]:
    from services.content_generation import copy_repair_store as store
    from services.quality.final_contract_store import brand_words_by_key
    async with pool.acquire() as conn:
        rows = await store.load(conn, ids)
        return rows, await brand_words_by_key(conn, rows)


def words_of(words: dict, row: Any) -> list[str]:
    from services.quality.final_contract_store import brand_key
    return words.get(brand_key(row)) or []


async def make_plan(pool, env: dict) -> tuple[list[dict], list[tuple[Any, dict]]]:
    """(every Master's plan, the (row, plan) pairs due after LIMIT). The plans left out by LIMIT are not returned."""
    from services.content_generation import copy_repair_store as store
    limit = number(env, "LIMIT")
    rows, words = await read_rows(pool, parse_ids(env.get("TOUR_IDS")) or None)
    edited = env.get("INCLUDE_HUMAN_EDITED") == "1"
    pairs = [(r, store.plan_one(r, words_of(words, r), include_human_edited=edited)) for r in rows]
    due = [(r, p) for r, p in pairs if p["state"] in store.DUE][:limit]
    kept = {p["tour_id"] for _r, p in due}
    return [p for _r, p in pairs if p["state"] not in store.DUE or p["tour_id"] in kept], due


async def plan(pool, env: dict, out: Callable) -> int:
    from services.content_generation import copy_repair as cr
    from services.content_generation import copy_repair_store as store
    plans, due = await make_plan(pool, env)
    rates = await asyncio.to_thread(store.prices, env.get("MODEL") or cr.MODEL)
    out("mode=PLAN" + (f" limit={env['LIMIT']}" if env.get("LIMIT") else ""))
    for line in store.plan_lines(plans, rates):
        out(line)
    if env.get("EMIT_IDS") == "1":
        for _row, p in due:
            out(f"DUE {p['tour_id']}")
    return 0


async def generate(pool, env: dict, out: Callable, *, repair=None, save: Callable[[str, str], None] = save_s3) -> int:
    from services.content_generation import copy_repair as cr
    from services.content_generation import copy_repair_store as store
    pin, max_usd = (env.get("PIN") or "").strip(), number(env, "MAX_USD", float)
    if not pin or max_usd is None:
        raise Refused("GENERATE=1 needs PIN=<count:md5> from the PLAN and MAX_USD")
    plans, due = await make_plan(pool, env)
    if store.plan_pin(plans) != pin:
        raise PinMoved(f"PIN mismatch: given {pin}, now {store.plan_pin(plans)}. No call made; run the PLAN again "
                       "(same TOUR_IDS and LIMIT).")
    model = env.get("MODEL") or cr.MODEL
    rates = await asyncio.to_thread(store.prices, model)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    key = f"{S3_PREFIX}/copy-repair-{stamp}.json"
    out(f"mode=GENERATE tours={len(due)} model={model} max_usd={max_usd:g}")

    def _on_round(done: list[dict], run) -> None:
        for line in store.result_lines(done):
            out(line)
        body = json.dumps({"kind": "aa1428-copy-repair", "model": model, "spent_usd": round(run.spend.spent, 6),
                           "tours": store.proposals(run.results)}, ensure_ascii=False)
        try:
            save(key, body)
        except Exception as e:  # noqa: BLE001 — the answers are paid: without the bucket they go to the run's output
            out(f"not saved on S3 ({type(e).__name__}); the proposals so far:")
            out("PROPOSALS_JSON " + body)

    run = await store.generate(due, max_usd=max_usd, rates=rates, model=model, repair=repair, on_round=_on_round)
    out(store.result_summary(run.results))
    if run.spend.stopped:
        out(f"stopped before MAX_USD: spent {run.spend.spent:.4f} of {max_usd:g}")
    tours = store.proposals(run.results)
    out(f"PROPOSALS=s3:{key} tours={len(tours)}")
    out(f"PIN={store.proposals_pin(tours)}")
    return 0


# ── APPLY ───────────────────────────────────────────────────────────────────────────────────────────────────────────


def chosen(env: dict, read: Callable[[str], str]) -> list[dict]:
    """The proposals of the file, checked against the pin, without EXCLUDE and outside TOUR_IDS when it is given."""
    from services.content_generation import copy_repair_store as store
    pin, where = (env.get("PIN") or "").strip(), (env.get("PROPOSALS") or "").strip()
    if not pin or not where:
        raise Refused("APPLY=1 needs PROPOSALS=<file> and the PIN that GENERATE printed")
    tours = json.loads(read(where))["tours"]
    if store.proposals_pin(tours) != pin:
        raise PinMoved(f"PIN mismatch: given {pin}, the file has {store.proposals_pin(tours)}. Nothing written.")
    only, out_ids = parse_ids(env.get("TOUR_IDS")), parse_ids(env.get("EXCLUDE"))
    return [t for t in tours if t["tour_id"] not in out_ids and (not only or t["tour_id"] in only)]


async def wave_of(pool, env: dict) -> tuple[Optional[list[str]], str]:
    """(the open wave's tour ids, ""), (None, "") without WAVE_ID, (None, why) when it is not open."""
    from services.content_generation import s1_recompose_store as st
    wave_id = (env.get("WAVE_ID") or "").strip()
    if not wave_id:
        return None, ""
    if not UUID_RE.match(wave_id):
        return None, "WAVE_ID is not a full id"
    async with pool.acquire() as conn:
        return await st.wave_set(conn, wave_id)


async def decisions_of(pool, env: dict, proposals: list[dict]) -> list[dict]:
    from services.content_generation import copy_repair_store as store
    if not proposals:
        return []
    rows, words = await read_rows(pool, [t["tour_id"] for t in proposals])
    by_id = {str(r["tour_id"]): r for r in rows}
    edited = env.get("INCLUDE_HUMAN_EDITED") == "1"
    out = []
    for t in proposals:
        row = by_id.get(t["tour_id"])
        out.append(store.decide_apply(row, words_of(words, row) if row is not None else [], t,
                                      include_human_edited=edited))
    return out


def within_limits(due: list[dict], env: dict, wave: Optional[list[str]]) -> list[dict]:
    """The decisions this run may write: LIMIT, then at most 10 without a wave, or all inside the wave's set."""
    due = due[:number(env, "LIMIT")]
    if wave is None:
        if len(due) > MAX_WITHOUT_WAVE:
            raise Refused(f"{len(due)} tours to write: at most {MAX_WITHOUT_WAVE} without WAVE_ID (set LIMIT, or open "
                          "a rerun wave)")
        return due
    outside = sorted({d["tour_id"] for d in due} - set(wave))
    if outside:
        raise Refused(f"{len(outside)} tour(s) outside the wave's expected set (first {outside[0][:8]})")
    return due


async def write_all(pool, env: dict, due: list[dict], out: Callable, publish) -> int:
    from services.content_generation import copy_repair_store as store
    done: Counter = Counter()
    for d in due:
        _wave, why = await wave_of(pool, env)        # a pause or a close since the start stops the run
        if why:
            out(f"stopped: {why}")
            out("applied: " + (", ".join(f"{k}={v}" for k, v in sorted(done.items())) or "nothing")
                + " (the rest stays due: run the same APPLY again)")
            return 4
        res = await store.apply_one(pool, d, publish=publish)
        done[res["state"]] += 1
        out(f"  {d['tour_id'][:8]} {d['state']} {res['state']} version={str(res.get('version_id') or '-')[:8]} "
            f"atomize_job={str(res.get('atomize_job_id') or '-')[:8]}"
            + (f" error={res['error']}" if res.get("error") else ""))
    out("applied: " + (", ".join(f"{k}={v}" for k, v in sorted(done.items())) or "nothing due"))
    return 0 if set(done) <= {"published"} else 1


async def apply(pool, env: dict, out: Callable, *, publish=None, read: Callable[[str], str] = read_proposals) -> int:
    from services.content_generation import copy_repair_store as store
    proposals = chosen(env, read)
    wave, why = await wave_of(pool, env)
    if why:
        raise Refused(why)
    decisions = await decisions_of(pool, env, proposals)
    states = Counter(d["state"] for d in decisions)
    out(f"mode=APPLY proposals={len(proposals)} wave={(env.get('WAVE_ID') or '-')[:8]} "
        + " ".join(f"{k}={v}" for k, v in sorted(states.items())))
    for d in decisions:
        if d["state"] not in store.APPLY_STATES:
            out(f"  {d['tour_id'][:8]} left alone: {d['state']}" + (f" {d['error']}" if d.get("error") else ""))
    due = [d for d in decisions if d["state"] in store.APPLY_STATES]
    if env.get("EMIT_IDS") == "1":
        for d in due:
            out(f"DUE {d['tour_id']}")
    return await write_all(pool, env, within_limits(due, env, wave), out, publish)


async def run(pool, env: dict, *, out: Callable = print, repair=None, publish=None, save=save_s3,
              read=read_proposals) -> int:
    """One step on ``pool``; the exit codes are in the module docstring."""
    from shared import settings
    await settings.ensure_fresh(pool)            # the modes and caps in force, not the compiled defaults
    try:
        if env.get("APPLY") == "1" and env.get("GENERATE") == "1":
            raise Refused("GENERATE=1 and APPLY=1 are two runs: a person reads the proposals in between")
        if env.get("APPLY") == "1":
            return await apply(pool, env, out, publish=publish, read=read)
        if env.get("GENERATE") == "1":
            return await generate(pool, env, out, repair=repair, save=save)
        return await plan(pool, env, out)
    except Refused as e:
        out(f"refused: {e}")
        return e.code


async def main() -> int:
    import asyncpg

    pool = await asyncpg.create_pool(os.environ["DATABASE_URL"], ssl="require", min_size=1, max_size=6)
    try:
        return await run(pool, dict(os.environ), out=lambda line: print(line, flush=True))
    finally:
        await pool.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
