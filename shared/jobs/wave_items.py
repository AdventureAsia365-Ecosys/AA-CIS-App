"""AA-1474 — which queued jobs are items of an open rerun wave, and how a held one is marked. Pure."""
from __future__ import annotations

from typing import Iterable, Mapping

WAVE_SLOT_KINDS = frozenset({"s1_rewrite", "a3_atomize"})   # the two long wave kinds (leave_a_slot)
WAVE_SLOT_RESERVE = 1  # technical-constant: main slots of a worker the wave kinds never take (a tenant's draft finds one)

# AA-1474: an item of an open rerun wave (alias `j` = shared.job): a rewrite or atomize of a tour the wave expects.
# A publish one person asked for (the `atomize_created_by` of the approve / review / draft / promote routes) is not one,
# nor is a `revalidate`: only a person starts it, after a hand edit, and the version cannot go live before it ran.
# The progress key belongs to the cap alone: `waiting_for` is written by other kinds (the research lane, the tenant
# erasure saga), whose jobs must never look held.
WAITING_KEY = "wave_db_hold"     # progress key: why a queued wave item waits (shared/jobs/db_budget.py)
HELD_SQL = f"(j.kind IN ('s1_rewrite', 'a3_atomize') AND coalesce(j.progress ? '{WAITING_KEY}', false))"
PERSON_PUBLISH_ACTORS = ("admin:review_approve", "admin:review_publish", "admin:publish_draft", "admin:promote_version")
WAVE_ITEM_SQL = f"""(
                          j.kind IN ('s1_rewrite', 'a3_atomize')
                          AND coalesce(j.created_by, '') NOT IN ({", ".join(f"'{a}'" for a in PERSON_PUBLISH_ACTORS)})
                          AND j.payload ->> 'tour_id' IN (SELECT unnest(w.expected_tour_ids)::text
                                                            FROM shared.rerun_wave w WHERE w.status = 'open'))"""
HOLD_WAVE_ITEMS_SQL = f"""AND NOT ({HELD_SQL}
                               OR {WAVE_ITEM_SQL})"""


def leave_a_slot(caps: Mapping[str, int], max_parallel: int, running_kinds: Iterable[str]) -> dict[str, int]:
    """``caps`` of a claim without the two wave kinds when they already run in all of a worker's main slots but
    WAVE_SLOT_RESERVE: a tenant's draft must find a slot whatever the atomize setting is. With atomize at 1 their own
    caps (6 + 1 of 8 slots) already do this. Used by the worker and by the backlog sample, so the two cannot drift."""
    running = sum(1 for kind in running_kinds if kind in WAVE_SLOT_KINDS)
    if running < max(1, max_parallel - WAVE_SLOT_RESERVE):
        return dict(caps)
    return {name: cap for name, cap in caps.items() if name not in WAVE_SLOT_KINDS}
