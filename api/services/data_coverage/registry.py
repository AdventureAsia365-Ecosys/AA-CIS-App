"""AA-992 — what the data coverage page shows: the sources (one query / listing / HTTP read each) and the rows (one
number each), in page order (design §1). Pure data: :mod:`.build` runs the sources and evaluates the rows.

A row reads its numbers with ``get(source, field)``; when that source failed, timed out or is not available yet the
row is ``na`` with the source's reason, and nothing is guessed. ``polarity`` says what "missing" means (critic B11):

- ``coverage``  missing = denominator − value (``atoms.tours``: live tours without atoms);
- ``defect``    missing = value, the denominator is context only (``atoms.older_than_master``);
- ``threshold`` missing = max(0, value − limit) (``paa.demand_age_days``; the limit is a setting);
- ``equal``     missing = |denominator − value| (``tp.tours``: TripPlanner must serve exactly the live set).

``kind``: ``must`` (automatic; a gap above the expected one is a defect, red), ``backlog`` (needs a manual or paid run;
amber, names the issue), ``info`` (no target; grey). Status: ``ok`` (missing ≤ expected gap), ``gap``, ``info``, ``na``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Optional

from services.seo_intelligence.seed_builder import DFS_LOCATION_MAP
from shared import admin_limits, ops_thresholds, settings

Kind = Literal["must", "backlog", "info"]
Polarity = Literal["coverage", "defect", "threshold", "equal"]
Tier = Literal["fast", "slow", "crm"]
Pool = Literal["cis", "tenant", "s3", "crm"]
Getter = Callable[[str, str], Any]
Num = Callable[[Getter], Optional[int]]


@dataclass(frozen=True)
class Source:
    key: str
    tier: Tier
    pool: Pool
    reads: str            # what it reads, shown on hover (table / view / listing / route), never SQL text


@dataclass(frozen=True)
class Row:
    id: str
    group: str
    label: str
    value: Num
    kind: Kind
    polarity: Polarity = "coverage"
    unit: str = "tours"
    denominator: Optional[Num] = None
    denominator_label: Optional[str] = None
    expected: Optional[Num] = None
    expected_note: Optional[str] = None
    # AA-1255: the settings the row is judged by or names, read when the page is built. "limit" is the limit of a
    # threshold row; every value may appear as {name} in the label and the expected note.
    terms: Optional[Callable[[], dict[str, Any]]] = None
    issue: Optional[str] = None
    drill: Optional[str] = None
    sources: tuple[str, ...] = field(default=())   # every source the row reads (for the hover text)
    # AA-1055: a row that applies only in some contexts (a research market no tenant targets). Evaluated like
    # `value`; a 0 hides the row from the page. A failed source keeps it (na with the reason), so a failure is seen.
    shown_if: Optional[Num] = None


def _recompute_terms() -> dict:
    return {"limit": round(ops_thresholds.recompute_lag_limit_s() / 60)}


def _demand_age_terms() -> dict:
    return {"limit": admin_limits.demand_age_max_days()}


def _crm_pass_terms() -> dict:
    return {"limit": admin_limits.crm_pass_max_minutes()}


def _research_terms() -> dict:
    return {"stale_pct": f"{100 * ops_thresholds.research_stale_share():g}",
            "fresh_days": settings.get("cis.seo.research_volume_fresh_days")}


def f(src: str, name: str) -> Num:
    return lambda g: g(src, name)


def add(*parts: Num) -> Num:
    return lambda g: sum(int(p(g) or 0) for p in parts)


def sub(a: Num, b: Num) -> Num:
    return lambda g: int(a(g) or 0) - int(b(g) or 0)


GROUPS: tuple[tuple[str, str], ...] = (
    ("inputs", "Inputs (S0 uploads)"),
    ("raw", "Raw tours (A0)"),
    ("master", "S1 and Master (A1–A3)"),
    ("aseries", "Atoms, segments, ranking, routes, PAA, embeddings"),
    ("places", "Places, place cards, photos"),
    ("tenants", "T-series and tenants"),
    ("tripplanner", "TripPlanner"),
    ("booking", "Booking"),
    ("crm", "Partner CRM"),
)

GROUP_NOTES = {
    "crm": "Agency business data (trips, proposals, travellers, revenue) is never shown: the agency is the "
           "controller of it, AA the processor (ADR 0008a).",
    "inputs": "Brand files are recorded only in S3 (no table); the T0 rows below measure what reached the database.",
}

SOURCES: tuple[Source, ...] = (
    Source("in_files", "fast", "cis", "silver_aa_internal.raw_sources"),
    Source("in_batches", "fast", "cis", "shared.pipeline_runs.ingest_details, silver_aa_internal.upload_staging"),
    Source("in_drops", "fast", "cis", "shared.pipeline_runs.ingest_details.drops"),
    Source("in_staging", "fast", "cis", "silver_aa_internal.upload_staging"),
    Source("s3_raw_inbox", "slow", "s3", "S3 bronze raw-inbox/<AA master>/ listing vs raw_sources.s3_path"),
    Source("s3_brand", "slow", "s3", "S3 bronze brand-identity/ listing"),
    Source("raw", "fast", "cis", "silver_aa_internal.raw_tours"),
    Source("s1", "fast", "cis", "raw_tours, published_tours, generated_content, review_queue"),
    Source("master", "fast", "cis", "published_tours, generated_content (metadata.writer_version), shared.rerun_wave"),
    Source("review", "fast", "cis", "silver_aa_internal.review_queue"),
    Source("seo", "fast", "cis", "silver_aa_internal.seo_context"),
    Source("atoms", "fast", "cis", "acp_contract.v_active_tour_atoms"),
    Source("seg", "fast", "cis", "acp_contract.atom_segment_member, tour_atoms"),
    Source("seg_classify", "slow", "cis",
           "atoms without a segment member, classified by segment_matching.forms_segment"),
    Source("gc", "fast", "cis", "shared.job (latest succeeded platform recompute, result.segment_gc)"),
    Source("recompute_lag", "fast", "cis", "gold_aa_internal.tour_lifecycle_event x shared.job (recompute)"),
    Source("rank", "fast", "cis", "acp_contract.atom_ranking, search_demand"),
    # AA-1055: services/acp_contract/research_coverage.measure (the research run's own scope and freshness rules; the
    # ops check research_stale_share reads the same function once a day)
    Source("research", "slow", "cis", "acp_contract.v_active_tour_atoms, atom_segment(_member), segment_research_log, "
                                      "stored Jev type picks, shared.tenants x tenant_seo_config (markets)"),
    Source("route", "fast", "cis", "acp_contract.route"),
    Source("paa", "fast", "cis", "acp_contract.atom_ranking, atom_segment, search_demand"),
    Source("emb", "fast", "cis", "acp_contract.atom_embedding"),
    Source("geo", "fast", "cis", "geo.tour_build, tour_place, tour_stop, place_name, place_shape, shared.destinations"),
    Source("card", "fast", "cis", "acp_shared.atom_place_card"),
    Source("photo", "fast", "cis", "shared.v_tour_photos, v_destination_photos, place_photo"),
    Source("ten", "fast", "cis", "shared.tenants, tenant_members, tenant_brand_rules, acp_shared.tenant_config"),
    Source("t2", "fast", "cis", "gold_aa_internal.tenant_tour_versions"),
    Source("tact", "fast", "cis", "acp_shared.quarter_plan, subject, angle_gate_request"),
    Source("t9", "fast", "cis", "acp_shared.content_piece, publish_log, acp_deliver.tenant_tour_pages"),
    Source("aa_content", "fast", "cis", "gold_aa_internal.aa_content_item / aa_content_version"),
    Source("tp_totals", "fast", "cis", "tripplanner.v_ops_data_totals (tp-020)"),
    Source("tp_pins", "slow", "cis", "tripplanner.v_ops_pin_components + v_ops_component_id_map (tp-020), "
                                     "geo.component_redirect, geo.tour_place"),
    Source("tp_layers", "slow", "tenant", "catalog.v_tour, v_tour_component, v_tour_day, v_tour_stop, v_tour_leg "
                                          "(as aa_app_user)"),
    Source("tp_components", "slow", "tenant", "catalog.v_tour_component (as aa_app_user)"),
    Source("tp_retired", "slow", "tenant", "catalog.v_tour_retired x v_tour / v_tour_component / v_tour_stop / "
                                           "v_tour_day (as aa_app_user)"),
    Source("tp_purge", "slow", "tenant", "catalog.v_tour_lifecycle_outbox keys x shared.job tripplanner_purge"),
    # Last of the tenant-pool sources (they run in registry order under Ctx.catalog_lock): the slowest read waits for
    # the quick ones, never the other way round, and has its own longer statement timeout (sources.TP_PLACES_*).
    Source("tp_places", "slow", "tenant", "catalog.v_tour x v_tour_place with coordinates (as aa_app_user)"),
    Source("bk_totals", "fast", "cis", "booking.v_ops_data_totals (bk-025)"),
    Source("bk_keys", "fast", "cis", "booking.v_ops_trip_plan_keys (bk-025) x CIS live tours"),
    Source("supply", "fast", "cis", "booking.v_supply_hotels / v_supply_services (bk-023) x shared.supply_entity"),
    Source("bk_cases", "fast", "cis", "booking.v_ops_case_status (bk-017)"),
    Source("bk_funnel", "fast", "cis", "booking.v_ops_funnel_daily (bk-017, last 400 days)"),
    Source("crm", "crm", "crm", "GET /crm/ops/v1/data-coverage (crm.ops.v1 1.4, staff token)"),
)
SOURCE_BY_KEY = {s.key: s for s in SOURCES}

DFS_MARKETS = tuple(DFS_LOCATION_MAP)    # AA-1055: the research markets (one stale-share row each)
LIVE = f("atoms", "live")          # live tours (the catalog._live_tour rule); one definition, read from one source
LIVE_LABEL = "live tours"
PLACES_COVERAGE = "/admin/places?tab=coverage"   # AA-1314: /admin/places opens on its work queue, not on Coverage
BOOKING_HEALTH = "/admin/overview?appHealth=booking"   # AA-1300: App health of Booking, a drawer of the status page
DROP_ROWS = (
    ("empty_itinerary", "Rows dropped: empty itinerary"),
    ("duplicate_in_file", "Rows dropped: duplicate in the same file"),
    ("duplicate_of_existing", "Rows dropped: duplicate of an existing tour"),
    ("not_a_tour", "Rows dropped: not a tour (Jev)"),
    ("thin_itinerary", "Rows dropped: thin itinerary (Jev)"),
)

ROWS: tuple[Row, ...] = (
    # ── 1.1 Inputs ──────────────────────────────────────────────────────────────────────────────────────────────────
    Row("in.tour_files", "inputs", "Tour Excel files ingested", f("in_files", "files"), "info", unit="files",
        drill="/admin/upload", sources=("in_files",)),
    Row("in.tour_files_not_ingested", "inputs", "Tour files uploaded but never ingested",
        f("s3_raw_inbox", "not_ingested"), "info", "defect", unit="files",
        denominator=f("s3_raw_inbox", "objects"), denominator_label="files in raw-inbox/",
        expected_note="previews and exact-duplicate files blocked by hash (not separable)", drill="/admin/upload",
        sources=("s3_raw_inbox",)),
    Row("in.rows_parsed", "inputs", "Excel rows parsed", f("in_batches", "rows_parsed"), "info", unit="rows",
        drill="/admin/upload", sources=("in_batches",)),
    Row("in.rows_landed", "inputs", "Rows landed as raw tours", f("in_batches", "rows_landed"), "must", unit="rows",
        denominator=f("in_batches", "rows_parsed"), denominator_label="rows parsed",
        expected=add(f("in_drops", "by_design"), f("in_batches", "rows_staged")),
        expected_note="rows dropped by the A0 gates + near-duplicates sent to Duplicate Review", drill="/admin/upload",
        sources=("in_batches", "in_drops")),
    *(Row(f"in.drop.{reason}", "inputs", label, f("in_drops", reason), "info", "defect", unit="rows",
          denominator=f("in_batches", "rows_parsed"), denominator_label="rows parsed",
          expected_note="by design (A0 gates)", drill="/admin/upload",
          sources=("in_drops", "in_batches"))
      for reason, label in DROP_ROWS),
    Row("in.drop.insert_failed", "inputs", "Rows dropped: insert failed", f("in_drops", "insert_failed"), "must",
        "defect", unit="rows", denominator=f("in_batches", "rows_parsed"), denominator_label="rows parsed",
        drill="/admin/upload", sources=("in_drops", "in_batches")),
    Row("in.batches_without_details", "inputs", "Ingest batches with no landed / dropped record",
        f("in_batches", "batches_without_details"), "info", "defect", unit="batches",
        denominator=f("in_batches", "batches"), denominator_label="ingest batches",
        expected_note="batches older than the ingest_details column", drill="/admin/upload", sources=("in_batches",)),
    Row("in.batches_failed", "inputs", "Ingest batches failed", f("in_batches", "batches_failed"), "must", "defect",
        unit="batches", denominator=f("in_batches", "batches"), denominator_label="ingest batches",
        drill="/admin/upload", sources=("in_batches",)),
    Row("in.staged_pending", "inputs", "Near-duplicates waiting for a decision over 7 days",
        f("in_staging", "pending_over_7d"), "backlog", "defect", unit="rows",
        denominator=f("in_staging", "pending"), denominator_label="pending decisions", issue="human review",
        drill="/admin/upload", sources=("in_staging",)),
    Row("in.staged_decided", "inputs", "Near-duplicates decided (bypass / replace / update / keep both)",
        f("in_staging", "decided"), "info", unit="rows", denominator=f("in_staging", "staged"),
        denominator_label="staged rows", drill="/admin/upload", sources=("in_staging",)),
    Row("in.brand_files", "inputs", "Brand files uploaded (all tenants)", f("s3_brand", "objects"), "info",
        unit="files", drill="/admin/tenants", sources=("s3_brand",)),
    Row("in.brand_files_tenants", "inputs", "Tenants with at least one brand file", f("s3_brand", "tenant_prefixes"),
        "info", unit="tenants", denominator=f("ten", "active"), denominator_label="active tenants",
        expected_note="tenants that typed their brand by hand", drill="/admin/tenants",
        sources=("s3_brand", "ten")),
    # ── 1.2 Raw tours ───────────────────────────────────────────────────────────────────────────────────────────────
    Row("raw.rows", "raw", "Raw tour rows (all versions)", f("raw", "rows"), "info", unit="rows",
        drill="/admin/s1-rewrite", sources=("raw",)),
    Row("raw.trashed", "raw", "Deleted (trashed)", f("raw", "trashed"), "info", "defect", unit="rows",
        denominator=f("raw", "rows"), denominator_label="raw rows", drill="/admin/s1-rewrite", sources=("raw",)),
    Row("raw.superseded", "raw", "Replaced by a newer version (superseded)", f("raw", "superseded"), "info", "defect",
        unit="rows", denominator=f("raw", "rows"), denominator_label="raw rows", drill="/admin/s1-rewrite",
        sources=("raw",)),
    Row("raw.hitl_rejected", "raw", "Rejected in review", f("raw", "hitl_rejected"), "info", "defect", unit="rows",
        denominator=f("raw", "rows"), denominator_label="raw rows", drill="/admin/review", sources=("raw",)),
    Row("raw.live", "raw", "Live raw sources", f("raw", "live"), "info", unit="rows",
        denominator=f("raw", "rows"), denominator_label="raw rows", drill="/admin/s1-rewrite", sources=("raw",)),
    Row("raw.live_no_itinerary", "raw", "Live sources with an empty itinerary", f("raw", "live_no_itinerary"),
        "must", "defect", unit="rows", denominator=f("raw", "live"), denominator_label="live sources",
        expected_note="the ingest skips them", drill="/admin/s1-rewrite", sources=("raw",)),
    Row("raw.live_country_unresolved", "raw", "Live sources with no resolved country",
        f("raw", "live_country_unresolved"), "must", "defect", unit="rows", denominator=f("raw", "live"),
        denominator_label="live sources", drill="/admin/s1-rewrite", sources=("raw",)),
    Row("raw.live_phasing_out", "raw", "Live sources phasing out / retired lifecycle",
        f("raw", "live_lifecycle_not_active"), "info", "defect", unit="rows", denominator=f("raw", "live"),
        denominator_label="live sources", drill="/admin/master-content", sources=("raw",)),
    # ── 1.3 S1 and Master ───────────────────────────────────────────────────────────────────────────────────────────
    Row("s1.eligible", "master", "Live sources ready for S1 (itinerary present)", f("s1", "eligible"), "must",
        denominator=f("raw", "live"), denominator_label="live sources", expected=f("raw", "live_no_itinerary"),
        expected_note="live sources with an empty itinerary (row above)", drill="/admin/s1-rewrite",
        sources=("s1", "raw")),
    Row("s1.never_written", "master", "Ready for S1, never written", f("s1", "never_written"), "backlog", "defect",
        denominator=f("s1", "eligible"), denominator_label="ready for S1",
        expected_note="a new upload waits here until an admin runs S1", issue="paid S1 run",
        drill="/admin/s1-rewrite", sources=("s1",)),
    Row("s1.in_review", "master", "Written, waiting in Review Queue, no Master yet", f("s1", "in_review_no_master"),
        "backlog", "defect", denominator=f("s1", "eligible"), denominator_label="ready for S1",
        issue="human review", drill="/admin/review", sources=("s1",)),
    Row("s1.written_failed", "master", "Written, no Master, not in review (failed / rejected)",
        f("s1", "written_no_master_other"), "backlog", "defect", denominator=f("s1", "eligible"),
        denominator_label="ready for S1", issue="rerun or reject", drill="/admin/s1-rewrite", sources=("s1",)),
    # critic item 1: the expected gap is the review queue only, so a failed / never-written tour turns the row red.
    Row("master.active", "master", "Live tours (active Master)", f("s1", "with_master"), "must",
        denominator=f("s1", "eligible"), denominator_label="ready for S1", expected=f("s1", "in_review_no_master"),
        expected_note="tours waiting in the Review Queue", drill="/admin/master-content", sources=("s1",)),
    Row("master.writer_v2", "master", "Live tours whose Master is on the current S1 writer (v2)",
        f("master", "writer_v2"), "must", denominator=f("master", "live"), denominator_label=LIVE_LABEL,
        expected=f("master", "kept_live"),
        expected_note="the kept set (golden fixtures + elephant riding, shared.rerun_wave 'aa645-kept-on-v1')",
        drill="/admin/master-content", sources=("master",)),
    Row("master.quality_score", "master", "Masters with a quality score", f("master", "with_quality_score"), "must",
        denominator=f("master", "live"), denominator_label=LIVE_LABEL, drill="/admin/master-content",
        sources=("master",)),
    Row("master.newer_waiting", "master", "Masters with a newer version waiting (pending / hitl)",
        f("master", "newer_waiting_review"), "backlog", "defect", denominator=f("master", "live"),
        denominator_label=LIVE_LABEL, issue="human review", drill="/admin/review", sources=("master",)),
    Row("master.newer_rejected", "master", "Masters whose newer version was rejected / failed",
        f("master", "newer_rejected"), "info", "defect", denominator=f("master", "live"),
        denominator_label=LIVE_LABEL, drill="/admin/review", sources=("master",)),
    Row("master.content_embedding", "master", "Masters with a content embedding", f("master", "content_embedding"),
        "info", denominator=f("master", "live"), denominator_label=LIVE_LABEL,
        expected_note="dead column", sources=("master",)),
    Row("review.pending", "master", "Review Queue rows pending", f("review", "pending"), "info", unit="rows",
        drill="/admin/review", sources=("review",)),
    Row("seo.with_row", "master", "Live tours with SEO context", f("seo", "with_row"), "must",
        denominator=f("seo", "live"), denominator_label=LIVE_LABEL, drill="/admin/seo-intelligence",
        sources=("seo",)),
    Row("seo.fresh", "master", "SEO context fresh (ideas v3, under 180 days)", f("seo", "fresh_ideas_v3"), "must",
        denominator=f("seo", "live"), denominator_label=LIVE_LABEL, drill="/admin/seo-intelligence",
        sources=("seo",)),
    Row("seo.with_paa", "master", "Live tours with PAA questions in SEO", f("seo", "with_paa"), "info",
        denominator=f("seo", "live"), denominator_label=LIVE_LABEL,
        expected_note="the search data has no PAA for every keyword", drill="/admin/seo-intelligence",
        sources=("seo",)),
    # ── 1.4 A-series ────────────────────────────────────────────────────────────────────────────────────────────────
    Row("atoms.tours", "aseries", "Live tours with atoms", f("atoms", "with_atoms"), "must",
        denominator=LIVE, denominator_label=LIVE_LABEL, expected=f("atoms", "empty_marker_only"),
        expected_note="tours whose itinerary yields only empty-day markers",
        drill="/admin/atom-curation?section=atomize", sources=("atoms",)),
    Row("atoms.older_than_master", "aseries", "Tours whose atoms are older than the Master",
        f("atoms", "atoms_older_than_master"), "must", "defect", denominator=LIVE, denominator_label=LIVE_LABEL,
        drill="/admin/atom-curation?section=atomize", sources=("atoms",)),
    Row("atoms.active", "aseries", "Active atoms", f("atoms", "atoms"), "info", unit="atoms",
        drill="/admin/atom-curation?section=atomize", sources=("atoms",)),
    Row("atoms.place", "aseries", "Active place atoms", f("atoms", "place_atoms"), "info", unit="atoms",
        denominator=f("atoms", "atoms"), denominator_label="active atoms",
        drill="/admin/atom-curation?section=atomize", sources=("atoms",)),
    Row("seg.tours", "aseries", "Live tours with at least one segment", f("seg", "with_segment"), "must",
        denominator=f("seg", "with_place_atoms"), denominator_label="live tours with place atoms",
        expected=f("seg_classify", "all_excluded_tours"),
        expected_note="tours whose every atom is excluded by rule (transit / unnamed)",
        drill="/admin/atom-curation?section=segment", sources=("seg", "seg_classify")),
    Row("seg.unexplained_atoms", "aseries", "Atoms with no segment and no rule reason",
        f("seg_classify", "unexplained"), "must", "defect", unit="atoms",
        denominator=f("seg_classify", "atoms_without_member"), denominator_label="atoms without a segment member",
        drill="/admin/atom-curation?section=segment", sources=("seg_classify",)),
    Row("seg.excluded_atoms", "aseries", "Atoms excluded from segments by rule (transit / unnamed)",
        f("seg_classify", "excluded_by_rule"), "info", "defect", unit="atoms",
        denominator=f("seg_classify", "atoms_without_member"), denominator_label="atoms without a segment member",
        expected_note="by design", drill="/admin/atom-curation?section=segment",
        sources=("seg_classify",)),
    Row("seg.dead_member_rows", "aseries", "Segment member rows on dead atoms", f("seg", "rows_on_dead_atoms"),
        "must", "defect", unit="rows", denominator=f("seg", "member_rows"), denominator_label="member rows",
        drill="/admin/atom-curation?section=segment", sources=("seg",)),
    Row("seg.orphans_deletable", "aseries", "Orphan segments the GC would delete (last platform recompute)",
        f("gc", "deletable"), "must", "defect", unit="segments", denominator=f("gc", "orphans"),
        denominator_label="orphan segments", drill="/admin/atom-curation?section=segment", sources=("gc",)),
    Row("seg.orphans_kept", "aseries", "Orphan segments kept by a reference", f("gc", "kept"), "info", "defect",
        unit="segments", denominator=f("gc", "orphans"), denominator_label="orphan segments",
        expected_note="alias / Subject / brand-fit / angle request keeps them",
        drill="/admin/atom-curation?section=segment", sources=("gc",)),
    Row("recompute.lifecycle_waiting", "aseries",
        "Tour on/off events waiting over {limit} minutes for a finished recompute",
        f("recompute_lag", "waiting_over_limit"),
        "must", "defect", unit="events", denominator=f("recompute_lag", "events"),
        denominator_label="tour on/off events, last 30 days",
        expected_note="the 2-hourly sweep queues a recompute; the ops alert fires at {limit} minutes",
        drill="/admin/jobs", terms=_recompute_terms, sources=("recompute_lag",)),
    Row("recompute.lifecycle_lag_max", "aseries",
        "Slowest tour on/off event to a finished recompute, last 30 days", f("recompute_lag", "lag_max_min"), "info",
        "threshold", unit="minutes", terms=_recompute_terms, expected_note="target at most {limit} minutes",
        drill="/admin/jobs", sources=("recompute_lag",)),
    Row("recompute.lifecycle_late", "aseries",
        "Tour on/off events whose recompute finished over {limit} minutes later, last 30 days",
        f("recompute_lag", "late"),
        "info", "defect", unit="events", denominator=f("recompute_lag", "followed"),
        denominator_label="events followed by a finished recompute", drill="/admin/jobs", terms=_recompute_terms,
        sources=("recompute_lag",)),
    # AA-1055: per targeted market, the share of the research scope with no research or research older than the
    # volume window (AA-1120: setting cis.seo.research_volume_fresh_days)
    # (services/acp_contract/research_coverage; a market no active tenant targets is hidden)
    *(Row(f"research.stale_share.{mk.lower()}", "aseries",
          f"Places with no fresh search demand research, {mk} market",
          f("research", f"stale_{mk}"), "backlog", "defect", unit="places",
          denominator=f("research", "in_scope"), denominator_label="places in the research scope",
          expected=f("research", "allowed"),
          expected_note="up to {stale_pct} % of the scope (no research, or older than {fresh_days} days; "
                        "the US also counts the SERP); above it the daily ops check research_stale_share alerts",
          issue="paid research run (POST /admin/segment-research/preview, then /run)",
          drill="/admin/seo-intelligence", sources=("research",),
          terms=_research_terms, shown_if=f("research", f"targeted_{mk}"))
      for mk in DFS_MARKETS),
    Row("research.waiting_after_reatomize", "aseries",
        "Places atomized since their last research and stale in a targeted market",
        f("research", "waiting_after_reatomize"), "backlog", "defect", unit="places",
        denominator=f("research", "in_scope"), denominator_label="places in the research scope",
        expected_note="a new or re-atomized tour's places wait here until an approved research run "
                      "(scope reatomized)",
        issue="paid research run, scope reatomized", drill="/admin/seo-intelligence", sources=("research",)),
    Row("rank.tours", "aseries", "Segmented tours with ranking", f("rank", "with_ranking"), "must",
        denominator=f("rank", "with_segment"), denominator_label="live tours with a segment",
        drill="/admin/atom-curation?section=score", sources=("rank",)),
    Row("rank.markets", "aseries", "Markets with current ranking rows", f("rank", "markets"), "must", unit="markets",
        denominator=f("rank", "markets_researched"), denominator_label="ranking markets with search demand",
        drill="/admin/atom-curation?section=score", sources=("rank",)),
    Row("route.tours", "aseries", "Live tours with a route", f("route", "with_route"), "info",
        denominator=f("route", "live"), denominator_label=LIVE_LABEL,
        expected_note="no qualifying run (2+ consecutive days with 2+ places); parity checked nightly",
        drill="/admin/atom-curation?section=route_hub", sources=("route",)),
    Row("route.with_hub", "aseries", "Current routes with a hub", f("route", "current_routes_with_hub"), "backlog",
        unit="routes", denominator=f("route", "current_routes"), denominator_label="current routes",
        issue="hub rule to confirm", drill="/admin/atom-curation?section=route_hub", sources=("route",)),
    Row("paa.computed", "aseries", "Ranked segments with landing questions computed", f("paa", "computed"), "must",
        unit="segments", denominator=f("paa", "ranked_segments"), denominator_label="ranked segments",
        drill="/admin/seo-intelligence", sources=("paa",)),
    Row("paa.with_questions", "aseries", "Ranked segments with at least one question", f("paa", "with_questions"),
        "info", unit="segments", denominator=f("paa", "ranked_segments"), denominator_label="ranked segments",
        expected_note="no PAA exists for that place / market", drill="/admin/seo-intelligence", sources=("paa",)),
    Row("paa.demand_age_days", "aseries", "Search demand age, oldest ranking market",
        f("paa", "oldest_market_age_days"),
        "backlog", "threshold", unit="days", terms=_demand_age_terms, expected_note="at most {limit} days",
        issue="paid research refresh", drill="/admin/seo-intelligence", sources=("paa",)),
    Row("emb.landing_atoms", "aseries", "Landing-scope atoms with both vectors", f("emb", "with_both_views"),
        "backlog", unit="atoms", denominator=f("emb", "landing_scope_atoms"),
        denominator_label="landing-scope atoms", expected_note="rebuilt on demand by the landing",
        issue="landing rebuild", drill="/admin/seo-intelligence", sources=("emb",)),
    Row("emb.inactive_rows", "aseries", "Atom vectors on inactive atoms (cache)", f("emb", "rows_on_inactive_atoms"),
        "info", "defect", unit="rows", denominator=f("emb", "vector_rows"), denominator_label="vector rows",
        expected_note="cache, optional GC", sources=("emb",)),
    # ── 1.5 Places, cards, photos ───────────────────────────────────────────────────────────────────────────────────
    Row("geo.built", "places", "Live tours with a place build", f("geo", "built"), "backlog",
        denominator=LIVE, denominator_label=LIVE_LABEL, issue="place pipeline off (PLACE_PIPELINE_AUTO, paid)",
        drill=PLACES_COVERAGE, sources=("geo", "atoms")),
    Row("geo.served", "places", "Live tours with at least one served component", f("geo", "with_served_component"),
        "backlog", denominator=LIVE, denominator_label=LIVE_LABEL, expected_note="follows the place builds",
        issue="place pipeline off (paid)", drill=PLACES_COVERAGE, sources=("geo", "atoms")),
    Row("geo.built_not_served", "places", "Built tours with no served component", f("geo", "built_not_served"),
        "must", "defect", denominator=f("geo", "built"), denominator_label="built tours", drill=PLACES_COVERAGE,
        sources=("geo",)),
    Row("geo.no_destination", "places", "Components with no destination", f("geo", "components_no_destination"),
        "backlog", "defect", unit="components", denominator=f("geo", "components"), denominator_label="components",
        issue="geocode", drill="/admin/places", sources=("geo",)),
    Row("geo.inactive_atoms", "places", "Components on inactive atoms", f("geo", "components_on_inactive_atoms"),
        "must", "defect", unit="components", denominator=f("geo", "components"), denominator_label="components",
        drill="/admin/places", sources=("geo",)),
    Row("geo.graph", "places", "Built tours in the current tour graph", f("geo", "in_current_graph"), "must",
        denominator=f("geo", "built"), denominator_label="built tours", drill=PLACES_COVERAGE, sources=("geo",)),
    Row("geo.names_waiting", "places", "Place names unknown / pending", f("geo", "names_waiting"), "backlog",
        "defect", unit="names", denominator=f("geo", "names_total"), denominator_label="place names",
        issue="name resolution", drill="/admin/places", sources=("geo",)),
    # AA-990: place_geocode runs whenever names are due (place_extract enqueues it, it continues itself, and after the
    # Geoapify daily credit stop it queues itself for the reset), so a name due for more than a day means geocoding
    # stalled (no job, a failing job, geocoder unavailable) or the backlog is bigger than the daily credits.
    Row("geo.names_stalled", "places", "Place names due for geocoding for more than 24 h",
        f("geo", "names_due_over_24h"), "must", "defect", unit="names", denominator=f("geo", "names_total"),
        denominator_label="place names", issue="place_geocode stalled", drill="/admin/jobs",
        sources=("geo",)),
    Row("geo.shapes", "places", "Line places with a usable shape", f("geo", "shapes_usable"), "backlog",
        unit="shapes", denominator=f("geo", "line_shapes"), denominator_label="line places",
        expected=f("geo", "shapes_not_found"), expected_note="no geometry exists (not_found)", issue="shape fetch",
        drill="/admin/places", sources=("geo",)),
    Row("card.linked", "places", "Place atoms linked to a place card", f("card", "linked"), "info", unit="atoms",
        denominator=f("card", "place_atoms"), denominator_label="place atoms",
        expected_note="place cards are optional, built on request (paid)", drill="/admin/tenant-qa/quality",
        sources=("card",)),
    Row("card.no_row", "places", "Place atoms with no card link and no recorded miss", f("card", "no_row"), "info",
        "defect", unit="atoms", denominator=f("card", "place_atoms"), denominator_label="place atoms",
        expected_note="optional enrichment", drill="/admin/tenant-qa/quality", sources=("card",)),
    # S262: the atoms the $0 relink after atomize (or a build over its 40-place cap) left for a paid draft carry a
    # 'needs_draft' row (place_cards.NEEDS_DRAFT); counted apart from the other recorded misses.
    Row("card.awaiting_draft", "places", "Place atoms waiting for a paid card draft", f("card", "awaiting_draft"),
        "info", "defect", unit="atoms", denominator=f("card", "place_atoms"), denominator_label="place atoms",
        expected_note="drafted by the place card build or on request (paid)", drill="/admin/tenant-qa/quality",
        sources=("card",)),
    Row("card.tours", "places", "Live tours with at least one place card", f("card", "tours_with_a_card"), "info",
        denominator=LIVE, denominator_label=LIVE_LABEL, expected_note="optional enrichment",
        drill="/admin/tenant-qa/quality", sources=("card", "atoms")),
    Row("photo.tours", "places", "Live tours with at least one photo", f("photo", "with_photo"), "backlog",
        denominator=f("photo", "live"), denominator_label=LIVE_LABEL,
        expected_note="tours with no Drive folder are not knowable", issue="Drive photo sync",
        drill="/admin/photos", sources=("photo",)),
    Row("photo.destinations", "places", "Served destinations with at least one photo", f("photo", "dest_with_photo"),
        "backlog", unit="destinations", denominator=f("photo", "served_destinations"),
        denominator_label="served destinations", issue="Drive photo sync", drill="/admin/photos",
        sources=("photo",)),
    Row("photo.unmatched", "places", "Photos not matched to a tour", f("photo", "unmatched"), "backlog", "defect",
        unit="photos", denominator=f("photo", "photos"), denominator_label="photos", issue="assign photos",
        drill="/admin/photos", sources=("photo",)),
    # ── 1.6 T-series and tenants ────────────────────────────────────────────────────────────────────────────────────
    Row("ten.active", "tenants", "Active tenants (Content studio)", f("ten", "active"), "info", unit="tenants",
        drill="/admin/tenants", sources=("ten",)),
    Row("ten.canary", "tenants", "Canary (E2E / synthetic) tenants", f("ten", "canary"), "info", "defect",
        unit="tenants", denominator=f("ten", "active"), denominator_label="active tenants", drill="/admin/tenants",
        sources=("ten",)),
    Row("ten.members", "tenants", "Active tenant members", f("ten", "members_active"), "info", unit="members",
        drill="/admin/tenants", sources=("ten",)),
    Row("t0.brand", "tenants", "T0: tenants with a filled active brand", f("ten", "with_filled_brand"), "must",
        unit="tenants", denominator=f("ten", "active_real"), denominator_label="active tenants (no canary)",
        drill="/admin/tenants", sources=("ten",)),
    Row("t0.markets", "tenants", "T0: tenants with markets and channels configured", f("ten", "with_config"),
        "must", unit="tenants", denominator=f("ten", "active_real"), denominator_label="active tenants (no canary)",
        drill="/admin/tenants", sources=("ten",)),
    Row("t2.tours", "tenants", "T2 tenant tours (latest version per tour)", f("t2", "tenant_tours"), "info",
        drill="/admin/tenant-qa/quality", sources=("t2",)),
    Row("t2.older", "tenants", "Tenant tours older than their Master", f("t2", "older_than_master"), "info", "defect",
        denominator=f("t2", "tenant_tours"), denominator_label="tenant tours", expected_note="the tenant decides",
        drill="/admin/tenant-qa/quality", sources=("t2",)),
    Row("t2.inactive_master", "tenants", "Tenant tours on an inactive Master", f("t2", "on_inactive_master"), "must",
        "defect", denominator=f("t2", "tenant_tours"), denominator_label="tenant tours",
        drill="/admin/tenant-qa/quality", sources=("t2",)),
    Row("t3.qa_open", "tenants", "Tenant versions with QA failed / escalated", f("t2", "qa_failed_or_escalated"),
        "backlog", "defect", denominator=f("t2", "tenant_tours"), denominator_label="tenant tours",
        issue="tenant review", drill="/admin/tenant-qa/quality", sources=("t2",)),
    Row("t4.pool", "tenants", "T4 pool: tenant tours whose latest version is approved", f("t2", "pool"), "info",
        denominator=f("t2", "tenant_tours"), denominator_label="tenant tours", expected_note="the tenant decides",
        drill="/admin/tenant-qa/quality", sources=("t2",)),
    Row("plan.quarters", "tenants", "Quarter plans", f("tact", "quarter_plans"), "info", unit="plans",
        drill="/admin/tenant-qa/quality", sources=("tact",)),
    Row("t7.proposed", "tenants", "T7 Subjects proposed", f("tact", "subjects_proposed"), "info", unit="subjects",
        drill="/admin/tenant-qa/slate", sources=("tact",)),
    Row("t7.picked", "tenants", "T7 Subjects picked", f("tact", "subjects_picked"), "info", unit="subjects",
        drill="/admin/tenant-qa/slate", sources=("tact",)),
    Row("t7.used", "tenants", "T7 Subjects used", f("tact", "subjects_used"), "info", unit="subjects",
        drill="/admin/tenant-qa/slate", sources=("tact",)),
    Row("t7.cut", "tenants", "T7 Subjects cut", f("tact", "subjects_cut"), "info", unit="subjects",
        drill="/admin/tenant-qa/slate", sources=("tact",)),
    Row("t7.stale", "tenants", "Open Subjects on a segment with no active member",
        f("tact", "subjects_on_dead_segment"),
        "must", "defect", unit="subjects", denominator=f("tact", "subjects_open"), denominator_label="open subjects",
        drill="/admin/tenant-qa/slate", sources=("tact",)),
    Row("t8.requests", "tenants", "T8 angle requests", f("tact", "angle_requests"), "info", unit="requests",
        drill="/admin/tenant-qa/quality", sources=("tact",)),
    Row("t8.inactive_atoms", "tenants", "Angle requests on replaced atoms",
        f("tact", "angle_requests_on_inactive_atom"),
        "must", "defect", unit="requests", denominator=f("tact", "angle_requests"),
        denominator_label="angle requests", issue="follow-up open", drill="/admin/tenant-qa/quality",
        sources=("tact",)),
    Row("t9.approved", "tenants", "T9 content pieces approved", f("t9", "approved"), "info", unit="pieces",
        denominator=f("t9", "pieces"), denominator_label="pieces", drill="/admin/tenant-qa/quality", sources=("t9",)),
    Row("t9.held", "tenants", "T9 content pieces held", f("t9", "held"), "info", "defect", unit="pieces",
        denominator=f("t9", "pieces"), denominator_label="pieces", drill="/admin/tenant-qa/quality", sources=("t9",)),
    Row("t9.embedded", "tenants", "Pieces with a content vector", f("t9", "embedded"), "must", unit="pieces",
        denominator=f("t9", "pieces"), denominator_label="pieces", drill="/admin/tenant-qa/quality", sources=("t9",)),
    Row("pub.published", "tenants", "Pieces published (latest publish status)", f("t9", "pieces_published"), "info",
        unit="pieces", denominator=f("t9", "approved"), denominator_label="approved pieces",
        drill="/admin/tenant-qa/quality", sources=("t9",)),
    Row("pub.failed", "tenants", "Publish attempts failed (latest status per piece and channel)",
        f("t9", "publish_failed"), "must", "defect", unit="rows", denominator=f("t9", "publish_rows"),
        denominator_label="piece x channel", drill="/admin/tenant-qa/quality", sources=("t9",)),
    Row("deliver.pages", "tenants", "Tenant trip pages tracked", f("t9", "trip_pages"), "info", unit="pages",
        drill="/admin/tenant-qa/quality", sources=("t9",)),
    # ── 1.7 TripPlanner ─────────────────────────────────────────────────────────────────────────────────────────────
    Row("tp.tours", "tripplanner", "Tours served to TripPlanner (catalog.v_tour)", f("tp_layers", "served_tours"),
        "must", "equal", denominator=LIVE, denominator_label="live tours (CIS)", drill="/admin/master-content",
        sources=("tp_layers", "atoms")),
    Row("tp.day_list", "tripplanner", "Served tours with a day list", f("tp_layers", "with_day_list"), "must",
        denominator=f("tp_layers", "served_tours"), denominator_label="served tours", drill="/admin/master-content",
        sources=("tp_layers",)),
    Row("tp.located", "tripplanner", "Served tours with a located place on the tour page",
        f("tp_places", "with_located_places"), "backlog", denominator=f("tp_places", "served_tours"),
        denominator_label="served tours", expected_note="follows places and place cards",
        issue="place pipeline off (paid)",
        drill=PLACES_COVERAGE, sources=("tp_places",)),
    Row("tp.components", "tripplanner", "Served tours with planner stops (components)",
        f("tp_layers", "with_components"), "backlog", denominator=f("tp_layers", "served_tours"),
        denominator_label="served tours", expected_note="follows the place builds", issue="place pipeline off (paid)",
        drill=PLACES_COVERAGE, sources=("tp_layers",)),
    Row("tp.stale_components", "tripplanner", "Tours with stale components", f("tp_layers", "with_stale_components"),
        "must", "defect", denominator=f("tp_layers", "with_components"), denominator_label="tours with components",
        drill="/admin/places", sources=("tp_layers",)),
    Row("tp.unembedded", "tripplanner", "Served components without a vector",
        f("tp_components", "unembedded_components"), "must", "defect", unit="components",
        denominator=f("tp_components", "served_components"), denominator_label="served components",
        drill="/admin/places", sources=("tp_components",)),
    Row("tp.route_stops", "tripplanner", "Served tours with route stops", f("tp_layers", "with_route_stops"),
        "backlog", denominator=f("tp_layers", "served_tours"), denominator_label="served tours",
        issue="place pipeline off (paid)", drill=PLACES_COVERAGE, sources=("tp_layers",)),
    Row("tp.route_legs", "tripplanner", "Served tours with route legs", f("tp_layers", "with_route_legs"), "info",
        denominator=f("tp_layers", "with_route_stops"), denominator_label="tours with route stops",
        expected_note="a 1-day tour has no leg", drill=PLACES_COVERAGE, sources=("tp_layers",)),
    Row("tp.retired_served", "tripplanner", "Retired / paused keys still served (tours + components + stops + days)",
        f("tp_retired", "retired_served"), "must", "defect", unit="rows", denominator=f("tp_retired", "gone_keys"),
        denominator_label="retired / paused keys", drill="/admin/master-content", sources=("tp_retired",)),
    Row("tp.purge_no_job", "tripplanner", "Lifecycle events with no purge job", f("tp_purge", "events_without_job"),
        "must", "defect", unit="events", denominator=f("tp_purge", "events"), denominator_label="lifecycle events",
        drill="/admin/jobs", sources=("tp_purge",)),
    Row("tp.trips", "tripplanner", "Saved trips (drafts)", f("tp_totals", "trip_drafts"), "info", unit="trips",
        sources=("tp_totals",)),
    Row("tp.trips_sent", "tripplanner", "Trips sent to an advisor", f("tp_totals", "trip_drafts_sent"), "info",
        unit="trips", denominator=f("tp_totals", "trip_drafts"), denominator_label="saved trips",
        sources=("tp_totals",)),
    # critic item 2: pins served is context (info); the defect is the dangling count.
    Row("tp.pins_served", "tripplanner", "Pinned stops still served (pins ever added)", f("tp_pins", "served"),
        "info", unit="pins", denominator=f("tp_pins", "pins"), denominator_label="pins", drill="/admin/places",
        sources=("tp_pins",)),
    Row("tp.pins_dangling", "tripplanner", "Pinned stops with no component row", f("tp_pins", "no_component_row"),
        "must", "defect", unit="pins", denominator=f("tp_pins", "pins"), denominator_label="pins",
        issue="dangling pins clean-up", drill="/admin/places", sources=("tp_pins",)),
    Row("tp.pins_not_served", "tripplanner", "Pinned stops on a component that is not served (retired / paused tour)",
        f("tp_pins", "not_served"), "info", "defect", unit="pins", denominator=f("tp_pins", "pins"),
        denominator_label="pins", expected_note="kept by design: listed as an unavailable stop",
        drill="/admin/places", sources=("tp_pins",)),
    # tp-020 fix round 2: an add_component whose component_id is not a UUID (the assembly Lambda stores the request's
    # value unchecked) is left out of the pin view and only counted here.
    Row("tp.pins_invalid_id", "tripplanner", "Pin events whose component id is not a catalog id",
        f("tp_totals", "pin_events_invalid_id"), "info", "defect", unit="events",
        denominator=f("tp_totals", "pin_events"), denominator_label="pin events",
        expected_note="never listed: the id may be traveller text", sources=("tp_totals",)),
    Row("tp.id_map", "tripplanner", "Component id map rows", f("tp_totals", "component_id_map_rows"), "info",
        unit="rows", sources=("tp_totals",)),
    Row("tp.sessions", "tripplanner", "Planner sessions", f("tp_totals", "sessions"), "info", unit="sessions",
        sources=("tp_totals",)),
    Row("tp.accounts", "tripplanner", "Traveller accounts (signed in)", f("tp_totals", "traveller_accounts"), "info",
        unit="accounts", sources=("tp_totals",)),
    Row("tp.customers", "tripplanner", "TripPlanner customers", f("tp_totals", "customers"), "info", unit="customers",
        sources=("tp_totals",)),
    Row("tp.narration", "tripplanner", "Narration cache rows", f("tp_totals", "narration_cache_rows"), "info",
        unit="rows", sources=("tp_totals",)),
    # ── 1.8 Booking ─────────────────────────────────────────────────────────────────────────────────────────────────
    Row("bk.plans", "booking", "Trip plans", f("bk_keys", "plans"), "info", unit="plans",
        denominator=LIVE, denominator_label=LIVE_LABEL,
        expected_note="a plan exists only for tours staff sell", drill=BOOKING_HEALTH,
        sources=("bk_keys", "atoms")),
    Row("bk.plans_sellable", "booking", "Trip plans sellable", f("bk_keys", "sellable"), "info", unit="plans",
        denominator=f("bk_keys", "plans"), denominator_label="trip plans", drill=BOOKING_HEALTH,
        sources=("bk_keys",)),
    Row("bk.plans_orphaned", "booking", "Trip plans whose tour is no longer live", f("bk_keys", "orphaned"), "must",
        "defect", unit="plans", denominator=f("bk_keys", "plans"), denominator_label="trip plans",
        drill=BOOKING_HEALTH, sources=("bk_keys",)),
    Row("bk.departures", "booking", "Departures open (scheduled / guaranteed, from today)",
        f("bk_totals", "departures_open"), "info", unit="departures", drill=BOOKING_HEALTH,
        sources=("bk_totals",)),
    Row("bk.suppliers", "booking", "Active suppliers", f("bk_totals", "suppliers_active"), "info", unit="suppliers",
        drill=BOOKING_HEALTH, sources=("bk_totals",)),
    Row("bk.contracts", "booking", "Supplier contracts published and valid today",
        f("bk_totals", "contracts_published"),
        "info", unit="contracts", drill=BOOKING_HEALTH, sources=("bk_totals",)),
    Row("bk.rates", "booking", "Supplier rates valid today", f("bk_totals", "rates_current"), "info", unit="rates",
        drill=BOOKING_HEALTH, sources=("bk_totals",)),
    Row("bk.supply_active", "booking", "Active hotels + services (Booking)", f("supply", "bk_active"), "info",
        unit="entities", drill="/admin/supply-content", sources=("supply",)),
    Row("bk.supply_mirrored", "booking", "Active Booking supply known to CIS", f("supply", "mirrored_active"), "must",
        unit="entities", denominator=f("supply", "bk_active"), denominator_label="active Booking supply",
        drill="/admin/supply-content", sources=("supply",)),
    Row("bk.supply_published", "booking", "Active supply with AA content published", f("supply", "published_active"),
        "backlog", unit="entities", denominator=f("supply", "bk_active"), denominator_label="active Booking supply",
        expected_note="drafts in review", issue="supply content review", drill="/admin/supply-content",
        sources=("supply",)),
    Row("bk.hotels_no_destination", "booking", "Active hotels with no destination",
        f("supply", "hotels_no_destination"), "must", "defect", unit="hotels",
        denominator=f("supply", "hotels_active"), denominator_label="active hotels", drill="/admin/supply-content",
        sources=("supply",)),
    Row("bk.media_rights", "booking", "Supplier photos with usage rights", f("bk_totals", "media_active_with_rights"),
        "info", unit="photos", denominator=f("bk_totals", "media_active"), denominator_label="active supplier photos",
        drill="/admin/supply-content", sources=("bk_totals",)),
    Row("bk.cases_open", "booking", "Open trip cases", f("bk_cases", "open_cases"), "info", unit="cases",
        drill="/admin/overview", sources=("bk_cases",)),
    Row("bk.inquiries_stuck", "booking", "Inquiries parked / failed (last 400 days)", f("bk_funnel", "stuck"),
        "must", "defect", unit="inquiries", denominator=f("bk_funnel", "received"),
        denominator_label="inquiries received (same window)", drill="/admin/overview", sources=("bk_funnel",)),
    # bk.customers (metric 'customers' of booking.v_ops_data_totals) is gone: the B2C customer table is retired and
    # the view loses the metric with it (Booking bk-045, root ADR 0019: agencies are the only customers).
    Row("bk.b2b_partners", "booking", "B2B partners active", f("bk_totals", "b2b_partners_active"), "info",
        unit="partners", drill=BOOKING_HEALTH, sources=("bk_totals",)),
    Row("bk.b2b_holds", "booking", "B2B holds active", f("bk_totals", "b2b_holds_active"), "info", unit="holds",
        drill=BOOKING_HEALTH, sources=("bk_totals",)),
    # ── 1.9 CRM (over HTTP) ─────────────────────────────────────────────────────────────────────────────────────────
    Row("crm.agencies_active", "crm", "Agencies active", f("crm", "agencies_active"), "info", unit="agencies",
        drill="/admin/tenants/agencies", sources=("crm",)),
    Row("crm.agencies_locked", "crm", "Agencies locked", f("crm", "agencies_locked"), "info", unit="agencies",
        drill="/admin/tenants/agencies", sources=("crm",)),
    Row("crm.agencies_offboarding", "crm", "Agencies offboarding / offboarded",
        add(f("crm", "agencies_offboarding"), f("crm", "agencies_offboarded")), "info", unit="agencies",
        drill="/admin/tenants/agencies", sources=("crm",)),
    Row("crm.agencies_synthetic", "crm", "Synthetic agencies (any status)", f("crm", "agencies_synthetic"), "info",
        unit="agencies", drill="/admin/tenants/agencies", sources=("crm",)),
    Row("crm.members", "crm", "Agency members active", f("crm", "members_active"), "info", unit="members",
        drill="/admin/tenants/agencies", sources=("crm",)),
    Row("crm.members_invited", "crm", "Agency members invited", f("crm", "members_invited"), "info", unit="members",
        drill="/admin/tenants/agencies", sources=("crm",)),
    Row("crm.cache_served", "crm", "AA tours cached in the CRM (served)", f("crm", "cache_served"), "must", "equal",
        denominator=f("crm", "live_at_pass"), denominator_label="live tours (CIS)",
        expected=f("crm", "published_after_pass"),
        expected_note="tours published since the CRM's last full pass (picked up by the next one)",
        drill="/admin/tenants/agencies", sources=("crm",)),
    Row("crm.cache_paused_retired", "crm", "Cached tours paused / retired",
        add(f("crm", "cache_paused"), f("crm", "cache_retired")), "info", drill="/admin/tenants/agencies",
        sources=("crm",)),
    Row("crm.cache_age_min", "crm", "Minutes since the CRM's last full catalog pass", f("crm", "cache_age_min"), "must",
        "threshold", unit="minutes", terms=_crm_pass_terms, expected_note="at most {limit} minutes",
        drill="/admin/tenants/agencies", sources=("crm",)),
    Row("crm.cache_failures", "crm", "CRM catalog sync failures in a row", f("crm", "cache_failures"), "must", "defect",
        unit="failures", drill="/admin/tenants/agencies", sources=("crm",)),
    Row("crm.aa_content", "crm", "AA content items published (served to the CRM)", f("aa_content", "published_items"),
        "info", unit="items", denominator=f("aa_content", "items"), denominator_label="content items",
        expected_note="retired items", drill="/admin/aa-content", sources=("aa_content",)),
)

# AA-1436 / AA-1316: the rows whose unit is one live tour and whose sources are fast-tier statements over the live set
# (why the others are left out: :mod:`.tour`). The page links them to "Tours missing data", filtered by the row.
TOUR_ROW_IDS: tuple[str, ...] = (
    "master.writer_v2", "master.quality_score", "master.newer_waiting", "master.newer_rejected",
    "seo.with_row", "seo.fresh", "seo.with_paa",
    "atoms.tours", "atoms.older_than_master", "rank.tours", "route.tours",
    "geo.built", "geo.served", "geo.built_not_served", "geo.graph", "card.tours", "photo.tours",
)
