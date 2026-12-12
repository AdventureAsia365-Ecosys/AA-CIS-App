#!/usr/bin/env python3
"""AA-1401 — live probe on Dev: the content writer's Replace / Update of a published tour is refused, nothing changes.

Runs inside the CIS api container (S3-mediated ECS exec, root runbook docs/ops/runbooks/ecs-exec-s3-mediated.md) with
the container's ``DATABASE_URL`` (role ``cis_app``) and the deployed route code (``/app``). Everything happens in ONE
transaction that is always rolled back (``try/finally``), so the probe commits nothing:

1. read one published tour whose Master is active (``gold_aa_internal.published_tours``, ``master_status 'active'``)
   and record its Master status, its lifecycle-event count and its pending review count;
2. insert one pending ``silver_aa_internal.upload_staging`` row that matches it (rolled back with the rest);
3. the staging list as the content writer says ``replace_needs_approver: true``; as a content lead, ``false``;
4. ``decide_staging`` as the content writer with ``replace`` and with ``update``: each must answer 403
   ``approval_required`` before any write; afterwards the staging row is still pending and the Master status, the
   lifecycle-event count and the pending review count equal the values of step 1.

Only refused calls run: no approver Replace (it would switch a real published tour off, even inside the rollback).
Prints one JSON object with booleans and counts only (no tour id, name or text).

    cd /app && python3 /tmp/aa1401_replace_probe.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace

sys.path.insert(0, os.environ.get("APP_ROOT", "/app"))

PICK_SQL = """
    SELECT pt.tour_id::text AS tour_id, rt.tenant_id::text AS tenant_id, rt.source_group_id::text AS grp,
           (COALESCE(rt.source_group_id, rt.tour_id))::text AS key
      FROM gold_aa_internal.published_tours pt
      JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
     WHERE pt.master_status = 'active' AND rt.source_status = 'active' AND rt.deleted_at IS NULL
     ORDER BY pt.updated_at DESC LIMIT 1
"""
SNAPSHOT_SQL = """
    SELECT (SELECT master_status::text FROM gold_aa_internal.published_tours WHERE tour_id = $1::uuid) AS master,
           (SELECT count(*) FROM gold_aa_internal.tour_lifecycle_event WHERE source_id = $2) AS events,
           (SELECT count(*) FROM silver_aa_internal.review_queue rq
              JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = rq.tour_id
             WHERE (COALESCE(rt.source_group_id, rt.tour_id))::text = $2
               AND rq.review_status = 'pending') AS pending_reviews
"""
STAGE_SQL = """
    INSERT INTO silver_aa_internal.upload_staging (batch_id, tenant_id, parsed_payload, matched_tour_id,
                                                   matched_source_group_id, decision)
    VALUES (gen_random_uuid(), $1::uuid, '{"src_name": "AA-1401 probe row"}'::jsonb, $2::uuid, $3::uuid, 'pending')
    RETURNING id::text AS id, batch_id::text AS batch_id
"""
WRITER_PERMS = frozenset({"content.read", "content.write", "review.act"})


class _OneConnPool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self, timeout=None):
        yield self.conn


async def main() -> dict:
    import asyncpg

    from api.core.staff_authz import ROLE_PERMS, StaffPrincipal
    from api.routers.admin_pipeline import _publish, uploads

    uploads.verify_admin_secret = lambda _s: None       # an in-process call; the probe never goes through HTTP

    def as_role(role, perms):
        _publish._principal = lambda _r: StaffPrincipal(kind="staff", role=role, auth="cognito", perms=perms)

    out: dict = {"rolled_back": False}
    conn = await asyncpg.connect(os.environ["DATABASE_URL"])
    tr = conn.transaction()
    await tr.start()
    try:
        pick = await conn.fetchrow(PICK_SQL)
        if pick is None:
            out["error"] = "no published tour with an active Master"
            return out
        before = dict(await conn.fetchrow(SNAPSHOT_SQL, pick["tour_id"], pick["key"]))
        staged = await conn.fetchrow(STAGE_SQL, pick["tenant_id"], pick["tour_id"], pick["grp"])
        request = SimpleNamespace(headers={"x-admin-role": "custom_content_writer"}, state=SimpleNamespace(),
                                  app=SimpleNamespace(state=SimpleNamespace(pool=_OneConnPool(conn))))

        as_role("custom_content_writer", WRITER_PERMS)
        listed = await uploads.list_upload_staging(staged["batch_id"], request, x_admin_secret=None)
        out["writer_hint"] = listed["items"][0]["replace_needs_approver"] if listed["items"] else None
        out["matched_published"] = listed["items"][0]["matched_published"] if listed["items"] else None
        as_role("content_lead", frozenset(ROLE_PERMS["content_lead"]))
        listed = await uploads.list_upload_staging(staged["batch_id"], request, x_admin_secret=None)
        out["lead_hint"] = listed["items"][0]["replace_needs_approver"] if listed["items"] else None

        as_role("custom_content_writer", WRITER_PERMS)
        from fastapi import HTTPException
        for decision in ("replace", "update"):
            try:
                await uploads.decide_staging(staged["id"], uploads.DecideRequest(decision=decision), request,
                                             x_admin_secret=None, x_admin_user_id=None)
                out[f"writer_{decision}"] = "NOT REFUSED"
            except HTTPException as e:
                code = e.detail.get("code") if isinstance(e.detail, dict) else str(e.detail)[:40]
                out[f"writer_{decision}"] = f"{e.status_code} {code}"
        out["staging_pending"] = await conn.fetchval(
            "SELECT decision::text = 'pending' FROM silver_aa_internal.upload_staging WHERE id = $1::uuid",
            staged["id"])
        after = dict(await conn.fetchrow(SNAPSHOT_SQL, pick["tour_id"], pick["key"]))
        out["unchanged"] = after == before
        out["before"] = {k: (int(v) if isinstance(v, int) else v) for k, v in before.items()}
        return out
    finally:
        await tr.rollback()
        out["rolled_back"] = True
        await conn.close()


if __name__ == "__main__":
    result = asyncio.run(main())
    print(json.dumps(result, default=str))
    ok = (result.get("writer_replace") == "403 approval_required" and result.get("writer_update")
          == "403 approval_required" and result.get("staging_pending") and result.get("unchanged")
          and result.get("writer_hint") is True and result.get("lead_hint") is False and result.get("rolled_back"))
    sys.exit(0 if ok else 1)
