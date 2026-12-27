"""AA-1468 (S320) — the cheap publish gate: which approved S1 versions wait for a person instead of the auto publish.

The S1 auto publish (api/routers/admin_pipeline/_engine.py ``_route_approved``) asks :func:`decide` for each approved
version before it calls process_export. A held version moves approved -> hitl and enters the Review Queue 'pending'
(even for a live tour), with the summary below. Its tab is the page's Approve rule (services/quality/review_tabs.py):
Ready to approve when its newest evaluation left no failure code and no brand code (an approved run as a rule), where
one click publishes it through the publish gate; a run approved with a leftover non-blocking code lands on Needs a fix.

Two reasons to hold, checked in this order:

1. **Pilot tour** (``held_pilot``): the tour has a tour text of the pilot agency (``shared.tenants.is_pilot``, at most
   one tenant; ``gold_aa_internal.tenant_tour_versions`` -> ``published_tours.tour_id``). Every such tour waits,
   whatever the share below.
2. **Sample** (``held_sample``): a share of each auto-published wave, setting ``cis.content.s1.auto_publish_sample_pct``
   (default 5 %, 0 = no sample). A tour in an open rerun wave (``shared.rerun_wave``, the newest open one that lists
   it) is drawn from that wave's expected set, stratified by country: per country ``ceil(share x tours)`` tours (so at
   least one per country while the share is above 0), the first ones in the order of ``sha256(wave id : tour id)``.
   A run outside any open wave is drawn alone: its ``sha256(batch id : tour id)`` read as a fraction below the share.

Deterministic: the same wave and share always pick the same tours, so a retried run takes the same way. $0: two
reads, no model call. The pilot read fails closed (an error fails the run, which is retried, like the AA-1393 hold);
a sample read error holds nothing (logged): a spot check never stops a run that passed every check.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from typing import Iterable, Optional

import structlog

from api.services import content_publish_gate as _gate
from services.quality import publish_gate_settings

logger = structlog.get_logger()

PILOT, WAVE, RUN = "pilot", "wave_sample", "run_sample"
OUTCOME = {PILOT: "held_pilot", WAVE: "held_sample", RUN: "held_sample"}
# The Review Queue row's reason (UI text, English, no issue ids). Defined next to the staff-role hold summary
# (content_publish_gate.HELD_SUMMARIES) so every guard of a held row (dismiss, supersede, an upload Replace, the
# expiry pass, the UI flag) knows these rows too: only an approver closes them.
SUMMARY = {
    PILOT: _gate.PILOT_HELD_SUMMARY,
    WAVE: _gate.WAVE_SAMPLE_HELD_SUMMARY,
    RUN: _gate.RUN_SAMPLE_HELD_SUMMARY,
}
UNKNOWN_COUNTRY = "(no country)"

PILOT_SQL = """
    SELECT EXISTS (
        SELECT 1 FROM gold_aa_internal.tenant_tour_versions v
          JOIN gold_aa_internal.published_tours pt ON pt.id = v.published_tour_id
          JOIN shared.tenants t ON t.tenant_id = v.tenant_id
         WHERE pt.tour_id = $1::uuid AND t.is_pilot) AS pilot
"""
# The newest open wave that lists the tour, with every expected tour and its country (one row per tour).
WAVE_SQL = """
    SELECT w.id::text AS wave_id, m.tour_id::text AS tour_id, rt.country AS country
      FROM (SELECT id, expected_tour_ids FROM shared.rerun_wave
             WHERE status = 'open' AND $1::uuid = ANY (expected_tour_ids)
             ORDER BY created_at DESC LIMIT 1) w
     CROSS JOIN LATERAL unnest(w.expected_tour_ids) AS m(tour_id)
      LEFT JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = m.tour_id
"""


@dataclass(frozen=True)
class Sample:
    hold: bool
    reason: Optional[str] = None      # PILOT | WAVE | RUN
    wave_id: Optional[str] = None
    stratum: Optional[str] = None     # the country of a wave draw
    pct: Optional[float] = None

    @property
    def outcome(self) -> Optional[str]:
        return OUTCOME.get(self.reason) if self.hold else None

    @property
    def summary(self) -> Optional[str]:
        return SUMMARY.get(self.reason) if self.hold else None


PASS = Sample(hold=False)


def _rank(key: str, tour_id: str) -> str:
    return hashlib.sha256(f"{key}:{str(tour_id).lower()}".encode()).hexdigest()


def stratum_of(country: Optional[str]) -> str:
    c = (country or "").strip().casefold()
    return c or UNKNOWN_COUNTRY


def quota(n: int, pct: float) -> int:
    """Tours drawn from a stratum of ``n``: ``ceil(pct % of n)``, 0 when the share is 0."""
    if n <= 0 or pct <= 0:
        return 0
    return min(n, math.ceil(n * pct / 100.0 - 1e-9))


def wave_draw(members: Iterable[tuple[str, Optional[str]]], wave_id: str, pct: float) -> set[str]:
    """Pure: the tour ids of the stratified draw of one wave ((tour id, country) pairs, duplicates counted once)."""
    strata: dict[str, set[str]] = {}
    for tour_id, country in members:
        strata.setdefault(stratum_of(country), set()).add(str(tour_id).lower())
    picked: set[str] = set()
    for ids in strata.values():
        picked.update(sorted(ids, key=lambda t: _rank(wave_id, t))[:quota(len(ids), pct)])
    return picked


def run_drawn(batch_id: Optional[str], tour_id: str, pct: float) -> bool:
    """Pure: a run outside any open wave, drawn alone at the share."""
    if pct <= 0:
        return False
    return int(_rank(str(batch_id or ""), tour_id)[:8], 16) / float(16 ** 8) < pct / 100.0


async def decide(conn, tour_id: str, batch_id: Optional[str] = None) -> Sample:
    """Whether the approved version of ``tour_id`` (run ``batch_id``) waits for a person (see the module doc).

    The pilot read fails closed: an error there propagates, so the run fails and ``_run_tour_safe`` retries it (the
    AA-1393 hold does the same), and a pilot agency tour never goes live unread. The sample draw fails open (logged):
    a share is a spot check, and a read error there never stops a run that passed every check."""
    row = await conn.fetchrow(PILOT_SQL, tour_id)
    if row is not None and row["pilot"]:
        return Sample(hold=True, reason=PILOT)
    try:
        pct = publish_gate_settings.sample_pct()
        if pct <= 0:
            return PASS
        rows = await conn.fetch(WAVE_SQL, tour_id)
        if rows:
            wave_id = rows[0]["wave_id"]
            members = [(r["tour_id"], r["country"]) for r in rows]
            if str(tour_id).lower() in wave_draw(members, wave_id, pct):
                own = next((r["country"] for r in rows if str(r["tour_id"]).lower() == str(tour_id).lower()), None)
                return Sample(hold=True, reason=WAVE, wave_id=wave_id, stratum=stratum_of(own), pct=pct)
            return Sample(hold=False, wave_id=wave_id, pct=pct)
        if run_drawn(batch_id, tour_id, pct):
            return Sample(hold=True, reason=RUN, pct=pct)
        return Sample(hold=False, pct=pct)
    except Exception as e:  # noqa: BLE001 — a sample is a spot check: it never stops a run that passed every check
        logger.warning("publish_sample_unreadable", tour_id=str(tour_id), error=f"{type(e).__name__}: {e}"[:200])
        return PASS


__all__ = ["OUTCOME", "PASS", "PILOT", "PILOT_SQL", "RUN", "SUMMARY", "Sample", "WAVE", "WAVE_SQL", "decide",
           "quota", "run_drawn", "stratum_of", "wave_draw"]
