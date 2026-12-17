"""AA-1146 D1 (tech lead S285) — the two-person rule of tour content publishing.

Who may publish a tour version (Review Queue approve, promote, publish of a draft version): the route capability is
``content.publish`` or ``review.act``, and this gate lets only a ``content.publish`` holder through (AA-1429, below).
Whether the person who wrote a draft may also publish it is the setting ``cis.content.publish_two_person`` (CIS 458,
Platform › Settings, admin only, maker_checker): a policy value, never a code literal or an env var (tech lead S279).

- :func:`refusal` is the pure decision: a staff caller without ``content.publish`` gets ``approval_required``
  (AA-1429); with the switch on, the machine (no role) gets ``two_person_required`` and the author of the draft gets
  ``same_person``; with it off, nothing else is refused here (the route capability and the re-check gate still
  apply).
- AA-1393 (S308) made a CUSTOM role (``custom_<name>``) without ``content.publish`` send for approval; AA-1429 (S314,
  owner meeting 17/12) extends it to EVERY staff role: a person publishes only when her role holds ``content.publish``
  (admin, content_lead, a custom role granted it), whatever the switch. Anyone else (the built-in ``content`` role
  "Content Team" with ``review.act``, the "Content writer" custom role of the Content + B2B desk preset) gets
  ``approval_required``: her drafts wait for an administrator or a content lead (the business owner approves tour
  content). An S1 run such a role starts is held (:data:`HELD_SUMMARY` names its Review Queue row) and the role never
  dismisses or supersedes a held row (``held_for_approval``): only an approver closes it; the writer withdraws her own
  submission with a reject. The machine (the secret session without a role: scheduled jobs, ops scripts) is not a
  person and is never routed to approval here (``machine=True``); the switch still applies to it.
- :func:`switch_on` reads the switch inside the caller's transaction (never the 30 s process cache, the rule of
  ``settings_registry.two_person_on``), failing closed: an unreadable row or a value that is not a boolean counts as
  on. Before CIS 458 is applied the row cannot exist and the definition's default (off) applies.

Same file in the migration PR (CIS 457-458, which seeds the key) and the code PR that wires it.
"""
from __future__ import annotations

import json
from typing import Any, Iterable, Optional

import structlog

logger = structlog.get_logger()

PUBLISH_TWO_PERSON_KEY = "cis.content.publish_two_person"
CONTENT_PUBLISH = "content.publish"     # api/core/staff_authz.CONTENT_PUBLISH (kept literal: no import cycle)
TWO_PERSON_REQUIRED = "two_person_required"
SAME_PERSON = "same_person"
APPROVAL_REQUIRED = "approval_required"   # AA-1393/AA-1429: any staff role without content.publish, whatever the switch
HELD_FOR_APPROVAL = "held_for_approval"   # AA-1393: that role dismissing or superseding a held Review Queue row
# AA-1393: the Review Queue summary of an S1 run held for approval (the version passed every gate). The row is known by
# this text (a policy review may prefix it), so it is a contract: change it only with a data fix of the pending rows.
HELD_SUMMARY = ("Waiting for approval: this rewrite passed every check. The staff role that started it "
                "sends tour content for approval, so an administrator or a content lead publishes it.")

_SWITCH_SQL = """
    SELECT value::text AS value_text FROM shared.setting_value
     WHERE key = $1 AND tenant_id IS NULL AND status = 'approved' AND effective_from <= now()
     ORDER BY effective_from DESC, version DESC LIMIT 1
"""

MESSAGES = {
    TWO_PERSON_REQUIRED: ("Two-person publishing is on: a content lead or an administrator publishes this version. "
                          "Ask one of them to publish it."),
    SAME_PERSON: ("Two-person publishing is on: you wrote this version, so someone else must publish it."),
    # AA-1406: a tour's wording draft is handed over with Send for approval; a fact draft or a supply draft waits for
    # them as soon as it is saved
    APPROVAL_REQUIRED: ("Your staff role sends tour content for approval: an administrator or a content lead publishes "
                        "it. Save your draft (for a tour's wording, also press Send for approval); it then waits "
                        "for them on Today."),
    HELD_FOR_APPROVAL: ("This version waits for an administrator or a content lead, who publish or close it. To "
                        "withdraw your own submission, reject it with a reason."),
}


def _default() -> bool:
    """The definition's default (off on Dev); True when the definition is unknown or unreadable (fail closed)."""
    try:
        from shared import settings

        return settings.definition(PUBLISH_TWO_PERSON_KEY).default_value is not False
    except Exception:  # noqa: BLE001 — no definition yet (CIS 458 not compiled in): the platform default is off
        return False


async def switch_on(conn: Any) -> bool:
    """Is two-person publishing on, read in the caller's transaction. Fails closed (True) on a read error or a value
    that is not a boolean; the definition's default when no value was ever approved."""
    try:
        async with conn.transaction():       # a savepoint: a failed read leaves the caller's transaction usable
            row = await conn.fetchrow(_SWITCH_SQL, PUBLISH_TWO_PERSON_KEY)
    except Exception as exc:  # noqa: BLE001 — fail closed
        if type(exc).__name__ == "UndefinedTableError":   # the registry is not migrated (a fresh test DB): default
            return _default()
        logger.warning("content_publish_switch_read_failed", error=repr(exc)[:200])
        return True
    if row is None:
        return _default()
    try:
        value = json.loads(row["value_text"])
    except (TypeError, ValueError):
        return True
    return value is not False


def needs_approval(perms: Iterable[str], *, machine: bool = False) -> bool:
    """AA-1429: a staff person without ``content.publish`` never publishes (switch on or off), whether her role is
    built-in or custom (AA-1393 applied it to custom roles only). ``machine``: the secret session without a role, not
    a person, is never routed to approval. Keyword-only on purpose: the old second argument was ``custom``. Pure."""
    return not machine and CONTENT_PUBLISH not in set(perms)


def refusal(*, switch: bool, perms: Iterable[str], actor: Optional[str],
            author: Optional[str], machine: bool = False) -> Optional[str]:
    """The refusal code for a publish, or None. Pure.

    ``perms`` are the caller's role capabilities; ``actor`` the publisher (admin:<id> or admin), ``author`` the
    draft's author (None when unknown: a writer run, a version from before CIS 457); ``machine`` the caller is the
    secret session without a role (AA-1429: every staff caller needs content.publish whatever the switch)."""
    if needs_approval(perms, machine=machine):
        return APPROVAL_REQUIRED
    if not switch:
        return None
    if CONTENT_PUBLISH not in set(perms):
        return TWO_PERSON_REQUIRED
    if actor and author and actor == author:
        return SAME_PERSON
    return None


__all__ = ["APPROVAL_REQUIRED", "CONTENT_PUBLISH", "HELD_FOR_APPROVAL", "HELD_SUMMARY", "MESSAGES",
           "PUBLISH_TWO_PERSON_KEY", "SAME_PERSON", "TWO_PERSON_REQUIRED", "needs_approval", "refusal", "switch_on"]
