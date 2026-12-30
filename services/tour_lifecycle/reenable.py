"""What keeps a Master off when it is switched back on without a publish (Set Active, a restored source, a version set
active). The writes of the status columns stay in service.py; this module only decides.

- the elephant-riding policy (AA-1049, policy.py): held as ``policy_hold`` with its pending policy review;
- the internal data check (AA-1492, services/quality/internal_data_gate.py, mode ``hold``): the Master stays off, and
  Set Active then answers 409 ``internal_data_held`` with the cells.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from . import policy as _policy

POLICY_HELD = "policy_held"                      # the keys of Outcome.extra: the tour ids each rule kept off
INTERNAL_DATA_HELD = "internal_data_held"        # also the 409 code (internal_data_gate.HELD_CODE)


@dataclass(frozen=True)
class Hold:
    key: str
    reason: str                                  # published_tours.master_status_reason
    review: Optional[tuple] = None               # (tour_id, version_id, hits) of the policy review to file

    async def file_review(self, conn: Any) -> None:
        if self.review:
            await _policy.ensure_policy_review(conn, *self.review)


async def hold_of(conn: Any, tour_id: str, off_reason: str) -> Optional[Hold]:
    """The rule that keeps this Master off, or None. ``off_reason`` is the reason written for the internal data rule."""
    hits = await _policy.master_hits(conn, tour_id)
    if hits:
        version = await conn.fetchval("SELECT generated_content_id::text FROM gold_aa_internal.published_tours "
                                      "WHERE tour_id = $1::uuid", tour_id)
        if not await _policy.human_approved(conn, version):
            return Hold(POLICY_HELD, _policy.POLICY_HOLD, (tour_id, version, hits))
    from services.quality import internal_data_gate        # lazy: that module reads this package's policy.py
    if await internal_data_gate.reactivation_guard(conn, tour_id):
        return Hold(INTERNAL_DATA_HELD, off_reason)
    return None


async def internal_data_refusal(conn: Any, tour_id: str) -> Optional[str]:
    """The message of the 409 when internal data keeps this Master off, else None."""
    from services.quality import internal_data_gate
    findings = await internal_data_gate.reactivation_guard(conn, tour_id)
    return internal_data_gate.reactivation_message(findings) if findings else None


def is_held(extra: dict, tour_id: str) -> bool:
    return any(tour_id in extra.get(k, []) for k in (POLICY_HELD, INTERNAL_DATA_HELD))


__all__ = ["Hold", "INTERNAL_DATA_HELD", "POLICY_HELD", "hold_of", "internal_data_refusal", "is_held"]
