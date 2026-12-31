"""AA-1488 — the import jobs of Import tours: start one, read one, and drop an old preview.

A preview or a save of a country tab takes longer than the 29 seconds of the API gateway, so it runs on the worker as a
``tour_import`` job (services/jobs/tour_import_job.py) and the page asks for its state.

One job per request. ``start`` answers the job that already runs for the same file, tabs and match list (a double
click, a reload, a second call after a timeout), and the finished save as long as its import stands. A finished preview
is never reused: CIS may have changed since. Two saves of one file under two names are refused by ``import_key``.

Where the answer lives: in ``shared.job.result``, not in S3. The save writes it in the transaction of its import, so it
exists exactly when the tours do, and no new bucket rule is needed. A preview holds the whole rows, net prices
included: only ``content.write`` reads it (as before), here and on the Jobs page (:func:`redact_job`), and it is dropped
after ``cis.content.upload.preview_keep_hours``. A row is out of reach of :func:`read` from that hour; the text itself
goes with the next import, the daily retention run, and at the latest with the job row.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Optional, Sequence

from services.ingestion import policy
from services.ingestion.import_run import file_name

KIND = "tour_import"
REFUSED = "import_refused"          # the typed code of a refusal the person can act on (registry.Refused)
RESULT_CAPABILITY = "content.write"

_LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext('aa1488.tour_import:' || $1))"
_SAME_REQUEST_SQL = """
SELECT j.id::text AS id, j.status,
       j.result ? 'answer' AND EXISTS (SELECT 1 FROM silver_aa_internal.raw_sources rs
                                        WHERE rs.batch_id = j.id AND rs.file_hash IS NOT NULL) AS stands
  FROM shared.job j
 WHERE j.kind = $1 AND j.payload ->> 'request_key' = $2
 ORDER BY j.created_at DESC
 LIMIT 1
"""
_READ_SQL = """
SELECT j.id::text AS id, j.status, j.payload, j.progress, j.error, j.created_at, j.finished_at,
       CASE WHEN COALESCE((j.payload ->> 'dry_run')::boolean, true)
                 AND j.finished_at < now() - make_interval(hours => $3) THEN NULL
            ELSE j.result -> 'answer' END AS answer
  FROM shared.job j
 WHERE j.id = $1::uuid AND j.kind = $2
"""
_KEEP_SQL = "UPDATE shared.job SET result = $2::jsonb WHERE id = $1::uuid"
_KEPT_SQL = "SELECT result FROM shared.job WHERE id = $1::uuid"
_DROP_SQL = """
UPDATE shared.job SET result = (result - 'answer') || '{"expired": true}'::jsonb
 WHERE kind = $1 AND status NOT IN ('queued', 'running') AND result ? 'answer'
   AND COALESCE((payload ->> 'dry_run')::boolean, true) AND finished_at < now() - make_interval(hours => $2)
"""


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def request_key(s3_key: str, tabs: Optional[Sequence[str]], matches: Sequence[dict], dry_run: bool) -> str:
    """Two calls with one key ask for the same thing. ``tabs`` None (the tabs CIS finds) is its own choice."""
    raw = json.dumps([s3_key, sorted(tabs) if tabs is not None else None,
                      sorted([m["sku"], m["tour_id"]] for m in matches), dry_run], ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8", "surrogatepass")).hexdigest()


async def start(pool: Any, *, s3_key: str, tabs: Optional[list[str]], matches: list[dict], dry_run: bool,
                actor: str) -> dict:
    """Queue the import, or answer the job that already does it."""
    from shared.jobs.registry import enqueue

    key = request_key(s3_key, tabs, matches, dry_run)
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(_LOCK_SQL, key)
            same = await conn.fetchrow(_SAME_REQUEST_SQL, KIND, key)
            if same is not None and (same["status"] in ("queued", "running") or (not dry_run and same["stands"])):
                return {"job_id": same["id"], "created": False}
            job_id, created = await enqueue(conn, KIND, {
                "s3_key": s3_key, "tabs": tabs, "matches": matches, "dry_run": dry_run, "imported_by": actor,
                "request_key": key}, created_by=actor)
    return {"job_id": job_id, "created": created}


def _error(status: str, error: Optional[str]) -> dict:
    """Why it failed: ``refused`` with the sentence for the person, else the runner's own words."""
    if status == "cancelled":
        return {"code": "cancelled", "message": None}
    text = error or ""
    if text.startswith(f"{REFUSED}: "):
        return {"code": "refused", "message": text[len(REFUSED) + 2:]}
    return {"code": "failed", "message": text.splitlines()[0][:300] if text else None}


async def read(pool: Any, job_id: str) -> Optional[dict]:
    """The state of one import job and, when it is done, its answer: what POST /admin/ingest-s3 answers. None: no such
    import. ``status``: queued, running, succeeded or failed; ``expired``: a preview past its hours."""
    row = await pool.fetchrow(_READ_SQL, job_id, KIND, policy.preview_keep_hours())
    if row is None:
        return None
    payload, progress, answer = _json(row["payload"]), _json(row["progress"]) or {}, _json(row["answer"])
    dry_run, status = payload.get("dry_run", True), row["status"]
    if answer is not None and not dry_run and status not in ("queued", "running"):
        status = "succeeded"         # the tours are saved, whatever stopped the job afterwards
    if status in ("cancelled", "stopped_budget"):
        status = "failed"
    return {
        "job_id": row["id"], "dry_run": dry_run, "status": status,
        "file_name": file_name(payload["s3_key"]), "tabs": payload.get("tabs"),
        "phase": progress.get("phase"), "done": progress.get("done") or 0, "total": progress.get("total") or 0,
        "created_at": row["created_at"].isoformat(),
        "finished_at": row["finished_at"].isoformat() if row["finished_at"] else None,
        "result": answer if status == "succeeded" else None,
        "expired": status == "succeeded" and answer is None,
        "error": _error(row["status"], row["error"]) if status == "failed" else None,
    }


async def keep_answer(conn: Any, job_id: str, result: dict) -> None:
    """In the transaction of a save: its result is on the job exactly when its tours are saved."""
    await conn.execute(_KEEP_SQL, job_id, json.dumps(result, default=str))


async def kept_result(pool: Any, job_id: str) -> Optional[dict]:
    """The result an earlier attempt of this job left, or None."""
    result = _json(await pool.fetchval(_KEPT_SQL, job_id))
    return result if isinstance(result, dict) and "answer" in result else None


async def drop_old_previews(db: Any) -> int:
    """Take the answers of the previews past their hours off their jobs; how many."""
    return int((await db.execute(_DROP_SQL, KIND, policy.preview_keep_hours())).split()[-1])


def redact_job(job: dict) -> dict:
    """The job as a caller without ``content.write`` sees it on the Jobs page: the counts, never a row."""
    if isinstance(job.get("result"), dict):
        job["result"] = {**{k: v for k, v in job["result"].items() if k != "answer"}, "redacted": True}
    return job
