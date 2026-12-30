"""AA-1492 — the publish check for internal data (services/quality/internal_data.py) on the database.

``process_export`` runs :func:`export_guard` on every exit. The mode is a setting (services/quality/
internal_data_policy.py): ``off`` does nothing, ``count`` logs the cells and publishes, ``hold`` refuses: the version
leaves 'approved' for 'hitl', a pending Review Queue row names each cell and kind, and :class:`InternalDataHeldError`
tells the caller. The person cleans the cell or the text; when a finding is a false alarm (a park with the supplier's
name), approving that row publishes the version, and the approval counts for exactly those findings (``fp``): anything
else found later holds again.

:func:`refuse_new_on_live` is the same rule for a write of the public source cells of a tour that was published: they
are served at once, or as soon as the Master is switched back on, with no publish in between. :func:`reactivation_guard`
checks a Master that is switched back on (Set Active, a restored source): text accepted before ``hold`` stays off sale.

``python -m services.quality.internal_data_gate`` counts the live tours against the check (read-only, codes and catalog
keys only, never the text): run it before ``hold`` is switched on.
"""
from __future__ import annotations

import asyncio
import json
from collections import Counter
from typing import Any, Iterable, Mapping, Optional

import structlog

from services.quality import internal_data as idata, internal_data_policy as policy
from services.tour_lifecycle import policy as lifecycle_policy
from services.quality.policy_review import row_is_policy_sql

logger = structlog.get_logger()

CHECK_ID = "internal_data"
HELD_CODE = "internal_data_held"
LIVE_CODE = "internal_data_in_public_cell"
SUMMARY_PREFIX = "Internal data check"
AA_TENANT = lifecycle_policy.AA_TENANT

_PAGE = ", ".join(f"gc.{c}" for c in idata.PAGE_CELLS)
_SOURCE = ", ".join(f"rt.{c}" for c in idata.SOURCE_CELLS)
_VERSION_SQL = f"""
    SELECT {_PAGE}, {_SOURCE}, rt.provider
      FROM silver_aa_internal.generated_content gc
      JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = gc.tour_id
     WHERE gc.id = $1::uuid
"""  # noqa: S608 — constants only
_ACCEPTED_SQL = f"""
    SELECT EXISTS (SELECT 1 FROM silver_aa_internal.review_queue rq
                    WHERE rq.generated_content_id = $1::uuid AND rq.review_status = 'approved'
                      AND {lifecycle_policy.not_system_reviewer_sql('rq')}
                      AND COALESCE(rq.escalate_detail @> $2::jsonb, false)) AS ok
"""  # noqa: S608
_HITL_SQL = """
    UPDATE silver_aa_internal.generated_content SET status = 'hitl' WHERE id = $1::uuid AND status = 'approved'
"""
# The row to carry the findings: the version's pending one, or on an approve the row that approve just claimed.
_OPEN_ROW_SQL = """
    SELECT id::text AS id, failure_summary, escalate_detail::text AS detail
      FROM silver_aa_internal.review_queue
     WHERE generated_content_id = $1::uuid AND (review_status = 'pending' OR ($2::bool AND review_status = 'approved'))
     ORDER BY (review_status = 'pending') DESC, reviewed_at DESC NULLS LAST, id LIMIT 1
"""
_REOPEN_SQL = """
    UPDATE silver_aa_internal.review_queue
       SET review_status = 'pending', reviewed_at = NULL, failure_summary = $2, escalate_detail = $3::jsonb
     WHERE id = $1::uuid
"""
_INSERT_SQL = """
    INSERT INTO silver_aa_internal.review_queue (
        tour_id, generated_content_id, tenant_id, failure_summary, score_overall, review_status, escalate_detail)
    SELECT $1::uuid, $2::uuid, $3::uuid, $4,
           (SELECT q.score_overall FROM silver_aa_internal.quality_scores q
             WHERE q.generated_content_id = $2::uuid ORDER BY q.evaluated_at DESC, q.id DESC LIMIT 1),
           'pending'::review_status_enum, $5::jsonb
    RETURNING id::text
"""
# One pending S1 review per tour (AA-653); a pending elephant-riding review and an agency's own row stay.
_SUPERSEDE_SQL = f"""
    UPDATE silver_aa_internal.review_queue rq
       SET review_status = 'superseded'::review_status_enum, reviewed_at = NOW()
     WHERE rq.tour_id = $1::uuid AND rq.review_status = 'pending' AND rq.id <> $2::uuid
       AND rq.generated_content_id IS NOT NULL AND rq.tenant_id = $3::uuid AND NOT {row_is_policy_sql('rq')}
"""  # noqa: S608


class InternalDataHeldError(lifecycle_policy.PolicyReviewRequiredError):
    """process_export refused a version whose page or public source cells hold internal data: it went back to 'hitl' and
    waits in the Review Queue (``review_id``). A kind of policy review, so every caller that handles one handles it."""

    code = HELD_CODE

    def __init__(self, version_id: str, review_id: Optional[str], findings: list):  # noqa: B042
        super().__init__(version_id, review_id)
        self.findings = findings

    def __str__(self) -> str:
        return (f"This tour holds data that must stay internal: {idata.describe(self.findings)}. Remove it, or approve "
                "it in the Review Queue when it is a false alarm")

    def detail(self) -> dict:
        return {"code": self.code, "message": str(self), "review_id": self.review_id,
                "items": [{"where": w, "cell": c, "kind": k} for w, c, k in idata.places(self.findings)]}


def summary(findings: list, base: Optional[str] = None) -> str:
    """The Review Queue summary; ``base`` is the row's reason until now (an older internal data part is replaced)."""
    own = f"{SUMMARY_PREFIX}: {idata.describe(findings)}. Remove it, or approve to publish it as it is."
    rest = (base or "").strip()
    if rest.startswith(SUMMARY_PREFIX):
        rest = rest.split("\n", 1)[1].strip() if "\n" in rest else ""
    return f"{own}\n{rest}" if rest else own


def review_detail(findings: list, base: Any = None) -> list[dict]:
    """``escalate_detail`` items, codes only: where, cell, kind, and the fingerprint the approval is for."""
    kept = base if isinstance(base, list) else []
    fp = idata.fingerprint(findings)
    return [i for i in kept if not (isinstance(i, dict) and i.get("check_id") == CHECK_ID)] + [
        {"check_id": CHECK_ID, "where": w, "field": c, "kind": k, "fp": fp,
         "description": idata.describe([idata.Finding(w, c, k, "")]), "source_span": None, "suggested_fix": None}
        for w, c, k in idata.places(findings)]


async def version_findings(conn: Any, version_id: str) -> list:
    return [f for row in await conn.fetch(_VERSION_SQL, str(version_id))
            for f in idata.scan(row, provider=row["provider"], short_min=policy.short_name_min_chars())]


async def accepted(conn: Any, version_id: str, findings: list) -> bool:
    """Did a person approve this version with exactly these findings named on the row?"""
    marker = json.dumps([{"check_id": CHECK_ID, "fp": idata.fingerprint(findings)}])
    return (await conn.fetchval(_ACCEPTED_SQL, str(version_id), marker)) is True


async def _file_review(conn: Any, version_id: str, tour_id: str, findings: list, contract_exit: Optional[str]) -> str:
    row = await conn.fetchrow(_OPEN_ROW_SQL, version_id, contract_exit == "approve")
    if row is not None:
        base = json.loads(row["detail"]) if row["detail"] else None
        await conn.execute(_REOPEN_SQL, row["id"], summary(findings, row["failure_summary"]),
                           json.dumps(review_detail(findings, base)))
        review_id = row["id"]
    else:
        review_id = await conn.fetchval(_INSERT_SQL, tour_id, version_id, AA_TENANT, summary(findings),
                                        json.dumps(review_detail(findings)))
    await conn.execute(_SUPERSEDE_SQL, tour_id, review_id, AA_TENANT)
    return review_id


async def export_guard(conn: Any, version_id: str, tour_id: str, contract_exit: Optional[str] = None) -> None:
    """The check of one publish (module docstring). A version that waits for its elephant-riding review is left to that
    refusal: an approval of this check's row must never count as the person's answer about the riding."""
    mode = await policy.publish_check_mode(conn)
    if mode == policy.OFF:
        return
    try:
        findings = await version_findings(conn, version_id)
    except Exception as exc:  # noqa: BLE001 — counting never stops a publish; holding fails closed
        if mode == policy.HOLD:
            raise
        logger.warning("internal_data_check_failed", version_id=version_id, error=str(exc)[:200])
        return
    if not findings:
        return
    cells = [f"{w}.{c}:{k}" for w, c, k in idata.places(findings)]
    if mode == policy.COUNT:
        logger.warning("internal_data_publish_counted", version_id=version_id, tour_id=tour_id, exit=contract_exit,
                       cells=cells)
        return
    if await accepted(conn, version_id, findings):
        logger.info("internal_data_publish_accepted", version_id=version_id, tour_id=tour_id, cells=cells)
        return
    if (await lifecycle_policy.version_hits(conn, version_id)
            and not await lifecycle_policy.human_approved(conn, version_id)):
        return
    async with conn.transaction():
        await conn.execute(_HITL_SQL, version_id)
        review_id = await _file_review(conn, version_id, tour_id, findings, contract_exit)
    logger.warning("export_refused_internal_data", version_id=version_id, tour_id=tour_id, exit=contract_exit,
                   review_id=review_id, cells=cells)
    raise InternalDataHeldError(version_id, review_id, findings)


# ── a Master switched back on (no publish runs) ──────────────────────────────────────────────────────────────────

_MASTER_SQL = f"""
    SELECT pt.generated_content_id::text AS version_id, {", ".join(f"pt.{c}" for c in idata.PAGE_CELLS)}, {_SOURCE},
           rt.provider
      FROM gold_aa_internal.published_tours pt
      JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
     WHERE pt.tour_id = $1::uuid
"""  # noqa: S608


async def reactivation_guard(conn: Any, tour_id: str) -> list:
    """What keeps this Master from going back on sale: its findings in mode ``hold`` unless a person approved exactly
    those on its version. Empty in the other modes (``count`` logs the cells)."""
    mode = await policy.publish_check_mode(conn)
    if mode == policy.OFF:
        return []
    try:
        async with conn.transaction():          # the caller's transaction survives a failed count
            row = await conn.fetchrow(_MASTER_SQL, str(tour_id))
        findings = (idata.scan(row, provider=row["provider"], short_min=policy.short_name_min_chars())
                    if row is not None else [])
    except Exception as exc:  # noqa: BLE001 — as export_guard: counting never stops, holding fails closed
        if mode == policy.HOLD:
            raise
        logger.warning("internal_data_check_failed", tour_id=str(tour_id), error=str(exc)[:200])
        return []
    if not findings:
        return []
    held = mode == policy.HOLD and not (row["version_id"] and await accepted(conn, row["version_id"], findings))
    logger.warning("internal_data_reactivation_held" if held else "internal_data_reactivation_counted",
                   tour_id=str(tour_id), cells=[f"{w}.{c}:{k}" for w, c, k in idata.places(findings)])
    return findings if held else []


def reactivation_message(findings: list) -> str:
    return (f"this tour holds data that must stay internal: {idata.describe(findings)}. Remove it, or when it is a "
            "false alarm make this version current again, approve it in the Review Queue, then set the tour active.")


# ── a write of the public source cells of a published tour ───────────────────────────────────────────────────────

_LIVE_CELLS_SQL = f"""
    SELECT {_SOURCE}, rt.provider
      FROM silver_aa_internal.raw_tours rt
      JOIN gold_aa_internal.published_tours pt ON pt.tour_id = rt.tour_id AND pt.tenant_id = rt.tenant_id
     WHERE rt.tour_id = $1::uuid
"""  # noqa: S608


class InternalDataWriteError(Exception):
    """A write puts new internal data into a public cell of a published tour (mode ``hold``); the caller answers 422."""

    code = LIVE_CODE

    def __init__(self, findings: list):
        super().__init__(findings)
        self.findings = findings

    def detail(self) -> dict:
        return {"code": self.code,
                "message": ("This tour was published and agencies read these cells as they are. Remove first: "
                            f"{idata.describe(self.findings)}"),
                "items": [{"where": w, "cell": c, "kind": k} for w, c, k in idata.places(self.findings)]}


async def refuse_new_on_live(conn: Any, tour_id: str, fields: Iterable[str], before: Mapping[str, Any]) -> None:
    """After the UPDATE, in its transaction: refuse what ``before`` (the old values of ``fields``) did not hold already.
    Only a tour that was never published passes: its publish runs :func:`export_guard`. A paused or trashed Master, or
    one whose source is off, comes back without a publish, so it is checked like a live one."""
    cells = [f for f in fields if f in idata.SOURCE_CELLS]
    if not cells or await policy.publish_check_mode(conn) != policy.HOLD:
        return
    row = await conn.fetchrow(_LIVE_CELLS_SQL, str(tour_id))
    if row is None:
        return
    short_min = policy.short_name_min_chars()
    old = set(idata.scan(dict(before), provider=row["provider"], short_min=short_min, cells=cells))
    new = [f for f in idata.scan(row, provider=row["provider"], short_min=short_min, cells=cells) if f not in old]
    if new:
        raise InternalDataWriteError(new)


# ── the count of the tours that are live today ───────────────────────────────────────────────────────────────────

_LIVE_SQL = f"""
    SELECT rt.source_key, rt.country, {", ".join(f"pt.{c}" for c in idata.PAGE_CELLS)}, {_SOURCE}, rt.provider
      FROM gold_aa_internal.published_tours pt
      JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
     WHERE pt.tenant_id = '{AA_TENANT}'::uuid AND pt.master_status = 'active' AND pt.deleted_at IS NULL
       AND rt.source_status = 'active' AND rt.deleted_at IS NULL
     ORDER BY rt.source_key
"""  # noqa: S608


async def live_count(conn: Any) -> dict:
    """How many live tours the check would hold, by cell and kind, with their catalog keys. Codes only."""
    rows = await conn.fetch(_LIVE_SQL)
    by_place: Counter = Counter()
    tours = []
    for row in rows:
        found = idata.places(idata.scan(row, provider=row["provider"], short_min=policy.short_name_min_chars()))
        by_place.update(f"{w}.{c}:{k}" for w, c, k in found)
        if found:
            tours.append({"source_key": row["source_key"], "country": row["country"],
                          "cells": [f"{w}.{c}:{k}" for w, c, k in found]})
    return {"short_name_min_chars": policy.short_name_min_chars(),
            "live": len(rows), "with_findings": len(tours), "by_cell": dict(by_place.most_common()), "tours": tours}


async def _main() -> None:
    import asyncpg

    from shared import settings
    from shared.secrets import get_database_url
    pool = await asyncpg.create_pool(get_database_url(), min_size=1, max_size=1)
    try:
        if not await settings.ensure_fresh(pool):      # a count with the compiled default would not be the gate's
            raise SystemExit(f"stopped: the settings could not be read ({settings.READER.last_error})")
        async with pool.acquire() as conn, conn.transaction(readonly=True):
            print(json.dumps(await live_count(conn), ensure_ascii=False, indent=1))
    finally:
        await pool.close()


if __name__ == "__main__":
    asyncio.run(_main())
