"""AA-1428 — what a tour sync check is (pure data), and the SQL parts the checks share.

A check is ONE read-only statement that answers one row: ``n`` (what differs), ``examples`` (at most ten ids as text[])
and optionally ``older`` (the same difference on tours whose text is older than :data:`BASELINE`, information only).

Severity:

- ``must_be_zero``  provably wrong when it is not zero: the derived row contradicts the tour's text by the rule of the
  code that wrote it. It fails the run, and a wave cannot close on it.
- ``information``   a list for a person, or a count that is not zero by design. Shown, never fails anything.

``BASELINE``: the catalogue was proved by hand on 16/12/2026 for every text written since 15/12/2026. Some checks have a
known remainder on older texts (atoms read before S253, for example); for those only newer texts must be zero and the
remainder is ``older``. It is a fact about the data, not a threshold to tune.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

MUST, INFO = "must_be_zero", "information"
Severity = Literal["must_be_zero", "information"]
# what an example id is (the page links a tour, shows the others as text)
TOUR, PLACE, PHOTO, SEGMENT, VERSION, REVIEW, ARTICLE, TOPIC, JOB, KEY = (
    "tour", "place", "photo", "segment", "version", "review", "article", "topic", "job", "key")

DATASETS: tuple[str, ...] = (
    "published_text", "atoms", "segments", "scores", "routes", "places", "graph", "place_cards", "photos",
    "place_covers", "page_cache", "agency_copies", "agency_articles", "agency_topics", "reviews", "source_marks",
    "reference_prices", "search_data", "jobs")


@dataclass(frozen=True)
class Repair:
    """The supported way to put it right. ``kind``: route (an admin route), job (the system does it by itself, or a job
    an administrator retries), script (a reviewed script, dry run first) or person (a decision nobody automates)."""
    kind: Literal["route", "job", "script", "person"]
    how: str                       # the route, job kind or script
    en: str
    vi: str


@dataclass(frozen=True)
class Check:
    id: str
    dataset: str
    severity: Severity
    en: str                        # what is wrong when it is not zero, one plain sentence
    vi: str
    sql: str
    repair: Repair
    needs_empty_queue: bool = True  # only meaningful once the pipeline has finished
    example: str = TOUR


MASTER = "'00000000-0000-0000-0000-000000000001'::uuid"
BASELINE = "timestamptz '2026-12-15 00:00+00'"

# The live tours of the AA catalogue (the rule of services/places/store._LIVE_SQL) with the version each one serves.
LIVE = f"""live AS (
        SELECT pt.tour_id, pt.id AS published_id, COALESCE(rt.source_group_id, rt.tour_id)::text AS source_id,
               pt.generated_content_id AS version_id, pt.aa_name, pt.aa_summary, pt.aa_highlights, pt.aa_itineraries,
               pt.updated_at, pt.quality_score_id, rt.source_key, rt.country_iso2, rt.price_raw,
               g.created_at AS text_at, g.version_num, g.metadata
          FROM gold_aa_internal.published_tours pt
          JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
          LEFT JOIN silver_aa_internal.generated_content g ON g.id = pt.generated_content_id
         WHERE pt.tenant_id = {MASTER} AND pt.master_status = 'active' AND pt.deleted_at IS NULL
           AND rt.source_status = 'active' AND rt.deleted_at IS NULL)"""
# The atoms the pipeline works with: live, real, of a served tour.
ACTIVE = """act AS (
        SELECT a.* FROM acp_contract.v_active_tour_atoms a WHERE NOT a.deleted AND NOT a.is_empty_marker)"""


def examples(expr: str, *, order: Optional[str] = None, where: Optional[str] = None) -> str:
    """The ``examples`` column: at most ten distinct ids, in a stable order."""
    out = f"(array_agg(DISTINCT {expr}::text ORDER BY {expr}::text)" if order is None else (
        f"(array_agg({expr}::text ORDER BY {order})")
    return out + (f" FILTER (WHERE {where})" if where else "") + ")[1:10] AS examples"


def since_baseline(body: str, *, tour: str = "tour_id", text_at: str = "text_at") -> str:
    """``n`` / ``older`` of rows with a tour and its text time (``body``: a FROM ... of one row per tour)."""
    return (f"SELECT count(DISTINCT {tour}) FILTER (WHERE {text_at} >= {BASELINE})::int AS n, "
            f"count(DISTINCT {tour}) FILTER (WHERE {text_at} < {BASELINE})::int AS older, "
            + examples(tour, where=f"{text_at} >= {BASELINE}") + f" {body}")


__all__ = ["ACTIVE", "ARTICLE", "BASELINE", "Check", "DATASETS", "INFO", "JOB", "KEY", "LIVE", "MASTER", "MUST",
           "PHOTO", "PLACE", "REVIEW", "Repair", "SEGMENT", "TOPIC", "TOUR", "VERSION", "examples", "since_baseline"]
