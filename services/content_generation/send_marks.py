"""AA-1407 PR 3 (S313) — "Send for approval" on the other content drafts: a tour's fact draft, a hotel or service's
supply copy draft and an AA content draft. The tour wording draft keeps its mark in ``generated_content.metadata``
(services/content_generation/to_publish.py); these three tables have no metadata column, so their mark is the audit
trail itself, as the shadow decision of AA-1410 is (``s1_custom_role_auto.would_publish_sql``). No migration.

The mark of a draft is its newest audit row among :data:`SENT` and :data:`WITHDRAWN` (resource ``content_draft``,
resource id ``<kind>:<draft id>``):

- the newest row is :data:`SENT` and its ``details.stamp`` equals the draft's :data:`STAMP` now: **current**, the draft
  waits on an approver's Today (``content_to_publish``);
- the newest row is :data:`SENT` but the draft changed since (another stamp): **changed since sent**; it does not
  count, the writer reads "Changed since you sent it", and an approver who opens it is warned before publishing;
- the newest row is :data:`WITHDRAWN` (the writer took it back) or there is none: not sent.

The stamp is computed by the database in one expression per kind (:data:`STAMP`), at the send and in the counter, so
the two can never disagree: a fact draft's ``after`` (a workspace save rewrites it; a sheet draft never changes), a
supply copy version's text and photos with its id (a version never changes; an edit is a new version), an AA content
draft's version, title, body and applies-to (a save rewrites them). A publish or a discard ends the draft (its status
is no longer ``draft``), so the counter drops it without a row here.

Send is refused while the draft's checks do not pass (409 ``checks_not_passed``, :func:`checks_refusal`): the routes
give the reason. Every send and withdraw is one audit row, written in the caller's transaction under
:func:`lock`. Never publishes, never notifies, no LLM.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from services.acp_shared.audit_log import write_audit_log

SENT = "content_draft.sent_for_approval"
WITHDRAWN = "content_draft.send_withdrawn"
RESOURCE = "content_draft"
FACTS, SUPPLY, AA_CONTENT = "facts", "supply", "aa_content"
KINDS = (FACTS, SUPPLY, AA_CONTENT)
CHECKS_NOT_PASSED = "checks_not_passed"
NOT_SENT = "not_sent"

# The draft's stamp, by kind: the alias is ``d`` (raw_tour_fact_draft) or ``v`` (supply_content_version,
# aa_content_version). One expression for the send and the counter.
STAMP = {
    FACTS: "md5(d.after::text)",
    SUPPLY: ("md5(concat_ws('|', v.id::text, v.description, v.highlights::text, v.good_to_know::text, "
             "v.photos::text))"),
    AA_CONTENT: "md5(concat_ws('|', v.version::text, v.title, v.body_markdown, v.applies_to::text))",
}
_FROM = {
    FACTS: "silver_aa_internal.raw_tour_fact_draft d WHERE d.id = ($1::text)::bigint AND d.status = 'draft'",
    SUPPLY: "shared.supply_content_version v WHERE v.id = ($1::text)::uuid AND v.status = 'draft'",
    AA_CONTENT: "gold_aa_internal.aa_content_version v WHERE v.content_id = ($1::text)::uuid AND v.status = 'draft'",
}


def resource_id(kind: str, item_id: Any) -> str:
    if kind not in KINDS:
        raise ValueError(f"unknown draft kind {kind!r}")
    return f"{kind}:{item_id}"


def latest_sql(kind: str, id_expr: str, alias: str = "m") -> str:
    """A LATERAL subquery: the newest send / withdraw row of the draft whose id is ``id_expr`` (``action``,
    ``actor``, ``created_at``, ``stamp``)."""
    return (f"LATERAL (SELECT a.action, a.actor, a.created_at, a.details ->> 'stamp' AS stamp"
            f" FROM acp_shared.audit_log a"
            f" WHERE a.action IN ('{SENT}', '{WITHDRAWN}') AND a.resource_type = '{RESOURCE}'"
            f" AND a.resource_id = '{kind}:' || ({id_expr})::text"
            f" ORDER BY a.created_at DESC, a.chain_seq DESC NULLS LAST LIMIT 1) {alias}")


def current_sql(kind: str, alias: str = "m") -> str:
    """SQL boolean over :func:`latest_sql` ``alias`` and the draft's row: the mark covers the draft as it is now."""
    return f"({alias}.action = '{SENT}' AND {alias}.stamp = {STAMP[kind]})"


_LATEST_ROW_SQL = f"""
    SELECT a.action, a.actor, a.created_at, a.details ->> 'stamp' AS stamp
      FROM acp_shared.audit_log a
     WHERE a.action IN ('{SENT}', '{WITHDRAWN}') AND a.resource_type = '{RESOURCE}' AND a.resource_id = $1
     ORDER BY a.created_at DESC, a.chain_seq DESC NULLS LAST LIMIT 1
"""


async def lock(conn: Any, kind: str, item_id: Any) -> None:
    """Serialise the sends and withdraws of one draft (the caller's transaction)."""
    await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 1407))", resource_id(kind, item_id))


async def stamp_of(conn: Any, kind: str, item_id: Any) -> Optional[str]:
    """The open draft's stamp now (None: no such open draft)."""
    return await conn.fetchval(f"SELECT {STAMP[kind]} AS stamp FROM {_FROM[kind]}", str(item_id))


def _view(row: Any, stamp: Optional[str]) -> Optional[dict]:
    if row is None or row["action"] != SENT:
        return None
    at = row["created_at"]
    return {"by": row["actor"], "at": at.isoformat() if hasattr(at, "isoformat") else at,
            "current": stamp is not None and row["stamp"] == stamp}


async def view(conn: Any, kind: str, item_id: Any) -> Optional[dict]:
    """The draft payload's ``sent_for_approval``: ``{by, at, current}`` while the newest row is a send (``current``:
    the draft has not changed since), None when never sent or withdrawn."""
    row = await conn.fetchrow(_LATEST_ROW_SQL, resource_id(kind, item_id))
    if row is None or row["action"] != SENT:
        return None
    return _view(row, await stamp_of(conn, kind, item_id))


def checks_refusal(message: str, problems: Optional[list] = None) -> dict:
    """The 409 body of a send whose draft's checks do not pass."""
    return {"code": CHECKS_NOT_PASSED, "message": message, **({"problems": problems} if problems else {})}


async def send(conn: Any, *, kind: str, item_id: Any, actor: str, details: dict) -> dict:
    """Mark the open draft as sent (one :data:`SENT` row). Under :func:`lock`, in the caller's transaction. Returns
    ``{already_sent, stamp}``: a draft whose current mark already covers it writes nothing (``already_sent``)."""
    await lock(conn, kind, item_id)
    stamp = await stamp_of(conn, kind, item_id)
    if stamp is None:
        raise LookupError("no open draft")
    row = await conn.fetchrow(_LATEST_ROW_SQL, resource_id(kind, item_id))
    if row is not None and row["action"] == SENT and row["stamp"] == stamp:
        return {"already_sent": True, "stamp": stamp}
    await write_audit_log(conn, tenant_id=None, actor=actor, action=SENT, resource_type=RESOURCE,
                          resource_id=resource_id(kind, item_id),
                          details={"kind": kind, "item_id": str(item_id), "stamp": stamp, **details})
    return {"already_sent": False, "stamp": stamp}


async def withdraw(conn: Any, *, kind: str, item_id: Any, actor: str, details: dict) -> bool:
    """Take the send back (one :data:`WITHDRAWN` row): False when the draft is not sent (its newest row is no send)."""
    await lock(conn, kind, item_id)
    row = await conn.fetchrow(_LATEST_ROW_SQL, resource_id(kind, item_id))
    if row is None or row["action"] != SENT:
        return False
    await write_audit_log(conn, tenant_id=None, actor=actor, action=WITHDRAWN, resource_type=RESOURCE,
                          resource_id=resource_id(kind, item_id),
                          details={"kind": kind, "item_id": str(item_id), "sent_at": _iso(row["created_at"]),
                                   "sent_by": row["actor"], **details})
    return True


async def publish_note(conn: Any, kind: str, item_id: Any) -> Optional[dict]:
    """For a publish audit row: ``{sent_by, sent_at, matches_sent}`` of the draft's mark (None when never sent), read
    before the publish ends the draft. ``matches_sent`` false = the approver published a text other than the one
    that was sent (the editor warned them)."""
    v = await view(conn, kind, item_id)
    if v is None:
        return None
    return {"sent_by": v["by"], "sent_at": v["at"], "matches_sent": v["current"]}


def _iso(v: Any) -> Any:
    return v.isoformat() if hasattr(v, "isoformat") else v


def dumps(value: Any) -> str:
    return json.dumps(value, default=str)


__all__ = ["AA_CONTENT", "CHECKS_NOT_PASSED", "FACTS", "KINDS", "NOT_SENT", "RESOURCE", "SENT", "STAMP", "SUPPLY",
           "WITHDRAWN", "checks_refusal", "current_sql", "latest_sql", "lock", "publish_note", "resource_id", "send",
           "stamp_of", "view", "withdraw"]
