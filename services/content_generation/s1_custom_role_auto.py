"""AA-1410 (S311 wave 1): the auto-publish switch of S1 runs a custom staff role starts — shipped in shadow only.

An S1 run started by a role that sends tour content for approval (AA-1393, ``TourRunRequest.hold_for_approval``) is
held in the Review Queue for an administrator or a content lead. The setting ``cis.content.s1.custom_role_auto_publish``
(CIS 538, off / shadow / on, maker_checker) decides what else happens:

- ``off``: held, nothing more.
- ``shadow`` (the shipped value): held exactly as before, and :func:`evaluate` decides what ``on`` would have done; one
  append-only ``acp_shared.audit_log`` row (:data:`ACTION`, actor :data:`ACTOR`, ``resource_type='review_queue'``,
  ``resource_id`` = the held row) records it. A ``would_publish`` row is the "would have published" marker; the held
  Review Queue row and its summary (``content_publish_gate.HELD_SUMMARY``) are unchanged.
- ``on``: publish only when every rule passes, and only through the S1 auto publish (``process_export`` with exit
  ``auto_publish``, which keeps the elephant-riding, human-lock, dead-source and hand-made guards); never a
  ``review_status='approved'`` write, never ``approve_gate.blockers``. **Locked in AA-1410**: the settings page refuses
  ``on`` (:func:`shadow_problem`) while ``s1_custom_role_settings.ON_PRECONDITIONS`` is empty, and :func:`read_mode`
  reads a stored ``on`` as ``shadow`` until then.

The rules of ``on`` (:func:`decide_rules`, pure): (a) no elephant-riding hit on the version, the live Master or the
source; (b) not a hand-made tour, whatever ``cis.content.publish_two_person`` says; (c) no source change by a person
since the last human-approved publish: the run's raw version is the one behind the live Master, and that Master's
version has a Review Queue approval by a person (a key never approved by a person counts as changed); (d) the person's
automatic publishes today are under ``cis.content.s1.custom_role_auto_publish_daily_max``; plus no hand lock, a live
source and no surviving hard block. Anything else: held, with the reasons in the audit row.

Failure handling: an evaluation error is recorded as ``would_hold`` / ``evaluation_error``; the hold never fails
because of the shadow step. The mode read fails closed (``off``).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Optional

import structlog

from services.content_generation import s1_custom_role_settings as keys

logger = structlog.get_logger()

ACTION = "s1.custom_role_auto_decision"
ACTOR = "system:auto/s1_custom_role"
RULE_VERSION = "s1cr-v1"
MASTER_TENANT = "00000000-0000-0000-0000-000000000001"

WOULD_PUBLISH, WOULD_HOLD, PUBLISHED, HELD = "would_publish", "would_hold", "published", "held"

LOCKED_MESSAGE = ("Automatic publishing stays off until the business owner signs it off, the 30-tour audit is done and "
                  "Dup Review refuses Replace/Update on live tours for this role")

# The plain result of a run on the S1 page (GET /admin/jobs/{id} outcome / outcome_detail).
OUTCOMES = {
    "published": "Published automatically, all checks passed",
    "held_for_approval": "Held: waiting for an approver",
    "held_would_publish": "Held: waiting for an approver (all checks passed, would have published)",
    "held_check": "Held: a check failed",
    "held_hand_made": "Held: hand-made tour, an approver publishes it",
    # AA-1468: the cheap publish gate (services/quality/publish_sample.py)
    "held_sample": "Held: picked for the sample check, an approver publishes it (all checks passed)",
    "held_pilot": "Held: pilot agency tour, an approver publishes it (all checks passed)",
}

_MODE_SQL = """
    SELECT value::text AS value_text FROM shared.setting_value
     WHERE key = $1 AND tenant_id IS NULL AND status = 'approved' AND effective_from <= now()
     ORDER BY effective_from DESC, version DESC LIMIT 1
"""

# Rule (c): the live Master of the run's key (raw versions sharing source_group_id) and whether a person approved its
# version in the Review Queue (a system: reviewer never counts).
_MASTER_SQL = """
    WITH me AS (SELECT coalesce(source_group_id, tour_id) AS grp FROM silver_aa_internal.raw_tours
                 WHERE tour_id = $1::uuid)
    SELECT pt.tour_id::text AS master_tour_id, pt.generated_content_id::text AS master_version_id,
           EXISTS (SELECT 1 FROM silver_aa_internal.review_queue a
                    WHERE a.generated_content_id = pt.generated_content_id AND a.review_status = 'approved'
                      AND coalesce(a.reviewed_by, '') NOT LIKE 'system:%') AS human_approved
      FROM me
      JOIN silver_aa_internal.raw_tours rt ON coalesce(rt.source_group_id, rt.tour_id) = me.grp
      JOIN gold_aa_internal.published_tours pt ON pt.tour_id = rt.tour_id AND pt.master_status <> 'trashed'
     ORDER BY pt.published_at DESC LIMIT 1
"""

# Rule (d): the person's automatic publishes today (audit rows of this action; the action index first).
_PUBLISHED_TODAY_SQL = """
    SELECT count(*)::int AS n FROM acp_shared.audit_log
     WHERE action = $1 AND created_at >= $2 AND details ->> 'decision' = 'published' AND details ->> 'started_by' = $3
"""

_HELD_ROW_SQL = """
    SELECT id::text AS id FROM silver_aa_internal.review_queue
     WHERE generated_content_id = $1::uuid AND review_status = 'pending'
     ORDER BY created_at DESC LIMIT 1
"""


@dataclass(frozen=True)
class Decision:
    mode: str
    decision: str
    reasons: tuple[str, ...] = ()
    started_by: Optional[str] = None
    tour_id: Optional[str] = None
    version_id: Optional[str] = None
    gate: dict = field(default_factory=dict)

    @property
    def publish(self) -> bool:
        return self.decision in (WOULD_PUBLISH, PUBLISHED)

    def details(self) -> dict:
        return {"mode": self.mode, "decision": self.decision, "reasons": list(self.reasons),
                "started_by": self.started_by, "tour_id": self.tour_id, "version_id": self.version_id,
                "rule_version": RULE_VERSION, "gate": self.gate}


def shadow_problem(value: Any) -> Optional[str]:
    """The settings-page check of the switch (api/services/settings_registry.shape_problem): 'on' is refused until
    the evidence of ``ON_PRECONDITIONS`` is named."""
    if value == "on" and not keys.on_unlocked():
        return LOCKED_MESSAGE
    return None


async def read_mode(conn: Any) -> str:
    """The switch in force, read in the caller's transaction. Fails closed: unreadable or unknown means 'off'; a stored
    'on' reads as 'shadow' while 'on' is locked. The definition's default when no value was ever approved."""
    try:
        async with conn.transaction():
            row = await conn.fetchrow(_MODE_SQL, keys.AUTO_PUBLISH)
        if row is None:
            from shared import settings

            value = settings.definition(keys.AUTO_PUBLISH).default_value
        else:
            value = json.loads(row["value_text"])
    except Exception as exc:  # noqa: BLE001 — fail closed
        logger.warning("s1_custom_role_auto_mode_read_failed", error=repr(exc)[:200])
        return "off"
    if value not in keys.MODES:
        return "off"
    if value == "on" and not keys.on_unlocked():
        return "shadow"
    return value


def decide_rules(gate: dict, *, daily_max: Optional[int]) -> list[str]:
    """The reasons 'on' would hold (empty = publish). Pure. ``daily_max`` None skips rule (d) (shadow publishes
    nothing, so it has no count)."""
    reasons = []
    if gate.get("hard_block_codes"):
        reasons.append("hard_block")
    if not gate.get("publishable", False):
        reasons.append("not_publishable")
    if gate.get("elephant_hits"):
        reasons.append("elephant_policy")
    if gate.get("hand_made"):
        reasons.append("hand_made")
    if gate.get("human_locked"):
        reasons.append("human_locked")
    if not gate.get("source_live", False):
        reasons.append("source_not_live")
    if gate.get("source_changed", True):
        reasons.append("source_changed_since_human_approval")
    if daily_max is not None and int(gate.get("auto_published_today") or 0) >= int(daily_max):
        reasons.append("daily_auto_publish_max")
    return reasons


async def _gate(conn: Any, *, tour_id: str, version_id: str, started_by: Optional[str], result: dict,
                since: datetime) -> dict:
    from services.content_generation import human_lock
    from services.content_workspace import store
    from services.tour_lifecycle import policy
    from shared.tour_liveness import live_source_exists_sql

    hits = [*(await policy.version_hits(conn, version_id)), *(await policy.master_hits(conn, tour_id))]
    master = await conn.fetchrow(_MASTER_SQL, str(tour_id))
    source_changed = (master is None or master["master_tour_id"] != str(tour_id) or not master["human_approved"])
    today = 0
    if started_by:
        today = int(await conn.fetchval(_PUBLISHED_TODAY_SQL, ACTION, since, started_by) or 0)
    return {
        "quality_score": result.get("quality_score"),
        "publishable": bool(result.get("publishable", True)),
        "hard_block_codes": sorted(result.get("hard_block_codes") or []),
        "elephant_hits": len(hits),
        "hand_made": await store.is_hand_made(conn, str(tour_id)),
        "human_locked": bool(await human_lock.locks_of(conn, [str(tour_id)])),
        "source_live": bool(await conn.fetchval(f"SELECT {live_source_exists_sql('$1::uuid')} AS ok", str(tour_id))),
        "source_changed": source_changed,
        "auto_published_today": today,
    }


async def evaluate(conn: Any, *, mode: str, tour_id: str, version_id: str, started_by: Optional[str],
                   result: dict, now: Optional[datetime] = None) -> Decision:
    """What 'on' does (``mode`` on) or would do (shadow) with this held run. Never raises: an error is
    ``would_hold`` / ``evaluation_error`` (shadow) or ``held`` (on). Reads in a savepoint of the caller's
    transaction."""
    now = now or datetime.now(timezone.utc)
    since = now.replace(hour=0, minute=0, second=0, microsecond=0)
    hold = HELD if mode == "on" else WOULD_HOLD
    base = dict(mode=mode, started_by=started_by, tour_id=str(tour_id), version_id=str(version_id))
    try:
        daily_max = None
        if mode == "on":
            from shared import settings

            daily_max = int(await settings.aget(keys.AUTO_PUBLISH_DAILY_MAX))
        async with conn.transaction():
            gate = await _gate(conn, tour_id=tour_id, version_id=version_id, started_by=started_by, result=result,
                               since=since)
    except Exception as exc:  # noqa: BLE001 — the hold never fails because of the switch
        logger.warning("s1_custom_role_auto_evaluation_failed", tour_id=str(tour_id), error=repr(exc)[:200])
        return Decision(decision=hold, reasons=("evaluation_error",), **base)
    reasons = decide_rules(gate, daily_max=daily_max)
    go = WOULD_PUBLISH if mode != "on" else PUBLISHED
    return Decision(decision=hold if reasons else go, reasons=tuple(reasons), gate=gate, **base)


def after_export(decision: Decision, outcome: str) -> Decision:
    """An 'on' publish that process_export still refused (a race): ``held`` with that outcome as the reason."""
    if outcome == "published":
        return decision
    return replace(decision, decision=HELD, reasons=(*decision.reasons, f"export_{outcome}"))


async def record(conn: Any, decision: Decision) -> None:
    """The one audit row of ``decision``: on the held Review Queue row when there is one, else on the version. Write
    it last in the caller's transaction (QRY-4: the audit chain trigger holds a transaction lock)."""
    from services.acp_shared.audit_log import write_audit_log

    review_id = await conn.fetchval(_HELD_ROW_SQL, decision.version_id) if decision.version_id else None
    await write_audit_log(conn, tenant_id=MASTER_TENANT, actor=ACTOR, action=ACTION,
                          resource_type="review_queue" if review_id else "generated_content",
                          resource_id=review_id or decision.version_id, details=decision.details(),
                          actor_type="machine")


def would_publish_sql(alias: str = "rq") -> str:
    """S312 follow-up: the Review Queue row ``alias`` is pending and its held run has a shadow decision
    :data:`WOULD_PUBLISH` for the row's own version, and nobody edited that version since the decision. One expression
    for the Review Queue badge and filter (``?would_publish=1``), Today's ``s1_decided_for_you`` and the batch approve
    (api/routers/admin_pipeline/review_batch.py), so the three always mean the same rows."""
    return (f"({alias}.review_status = 'pending' AND EXISTS (SELECT 1 FROM acp_shared.audit_log wp"
            f" WHERE wp.action = '{ACTION}' AND wp.resource_type = 'review_queue'"
            f" AND wp.resource_id = {alias}.id::text AND wp.details ->> 'decision' = '{WOULD_PUBLISH}'"
            f" AND wp.details ->> 'version_id' = {alias}.generated_content_id::text"
            f" AND NOT EXISTS (SELECT 1 FROM silver_aa_internal.generated_content wg"
            f" WHERE wg.id = {alias}.generated_content_id AND wg.edited_at > wp.created_at)))")


__all__ = ["ACTION", "ACTOR", "Decision", "HELD", "LOCKED_MESSAGE", "OUTCOMES", "PUBLISHED", "RULE_VERSION",
           "WOULD_HOLD", "WOULD_PUBLISH", "after_export", "decide_rules", "evaluate", "read_mode", "record",
           "shadow_problem", "would_publish_sql"]
