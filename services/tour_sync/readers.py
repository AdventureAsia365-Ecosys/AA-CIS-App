"""AA-1428 — who reads tour data, and which check proves what it makes from it.

The tech lead's rule (16/12/2026): what changes a tour spreads to many places, so nothing new may hang on a tour without
the system being able to prove it is in step. A CI test (tests/unit/test_aa1428_tour_sync_readers.py) finds every module
of api/, services/, shared/ and worker/ whose SQL reads one of :data:`TABLES` and fails when it is not listed here.

Adding a module to the list is a decision, one of two:

- it STORES something made from tour data (a row, a file, a cache that outlives the request): name the checks that find
  it lagging (``CHECKED``). When none does, write the check first (services/tour_sync/checks/).
- it does not, or what it stores is meant to stay as it was: say why in one line (``EXEMPT``).
"""
from __future__ import annotations

import re

# The tables and views a tour's text and what is made from it live in. A new derived dataset is added here too.
TABLES: tuple[str, ...] = (
    "gold_aa_internal.published_tours", "acp_contract.tour_atoms", "acp_contract.v_active_tour_atoms",
    "acp_contract.atom_segment", "acp_contract.atom_segment_member", "acp_contract.atom_ranking", "acp_contract.route",
    "geo.tour_build", "geo.tour_day", "geo.tour_place", "geo.tour_stop", "geo.graph_build", "shared.destinations",
    "shared.place_photo", "shared.v_tour_photos", "shared.v_destination_photos",
    "gold_aa_internal.tour_place_read")
READ_RE = re.compile(r"\b(?:FROM|JOIN|USING)\s+(?:ONLY\s+)?(" + "|".join(re.escape(t) for t in TABLES) + r")\b", re.I)

# module -> the checks that find what it stores lagging
CHECKED: dict[str, tuple[str, ...]] = {
    # the text and its atoms
    "services/acp_contract/a3_atomize.py": ("atoms_of_served_text", "day_read_for_served_version", "days_match_atoms"),
    "services/acp_contract/served_version.py": ("atoms_of_served_text", "staff_deleted_atom_back"),
    "services/llm_batch/consumers.py": ("atoms_of_served_text", "day_read_for_served_version"),
    "api/routers/admin_atoms.py": ("staff_deleted_atom_back", "tour_without_atoms", "segment_on_dead_atoms"),
    "services/content_generation/s1_recompose_store.py": ("master_equals_version", "source_mark_on_repaired_text"),
    "services/export/handler.py": ("master_equals_version", "atomize_steps_incomplete", "review_of_replaced_version"),
    "services/tour_lifecycle/service.py": ("master_equals_version", "live_tour_on_dead_source"),
    # Segments, scores, routes
    "services/acp_contract/segment_matching.py": ("atom_in_two_segments", "segment_spans_countries"),
    "services/acp_contract/segment_members.py": ("atom_in_two_segments", "segment_on_dead_atoms"),
    "services/acp_contract/segment_gc.py": ("segment_on_dead_atoms",),
    "services/recompute/segment_catchup.py": ("tour_without_segment",),
    "services/recompute/stages.py": ("scores_of_todays_moments", "routes_of_todays_moments"),
    "services/recompute/jev_scope.py": ("recompute_not_finished",),
    "services/acp_contract/atom_ranking.py": ("scores_of_todays_moments", "score_values_of_todays_atoms"),
    "services/acp_contract/landing_sweep.py": ("questions_not_matched",),
    "services/acp_contract/route_detection.py": ("routes_of_todays_moments",),
    "services/tour_lifecycle/derivatives.py": ("scores_of_todays_moments", "routes_of_todays_moments"),
    # places and the graph
    "services/places/store.py": ("places_of_served_text", "place_on_removed_fact", "graph_of_todays_places"),
    "services/places/enqueue.py": ("tour_without_places", "places_of_served_text", "graph_of_todays_places"),
    "services/places/backfill.py": ("tour_without_places", "places_of_served_text"),
    "services/places/embed_fill.py": ("places_of_served_text",),
    "services/places/merges.py": ("pointer_to_merged_place",),
    "services/places/relocate.py": ("graph_of_todays_places",),
    "services/places/known_join.py": ("graph_of_todays_places",),
    "services/places/relookup.py": ("graph_of_todays_places",),
    "services/places/hint_recheck.py": ("graph_of_todays_places",),
    "services/places/validity_fix.py": ("pointer_to_merged_place", "graph_of_todays_places"),
    "services/acp_shared/place_cards.py": ("fact_without_card_link",),
    "services/jobs/place_cards_job.py": ("fact_without_card_link",),
    "services/places/read_model.py": ("place_read_model_stale",),   # AA-1461: the browse places of each tour
    # photos
    "services/photos/sync.py": ("photo_follows_its_folder", "place_cover_of_its_photo"),
    "services/photos/folder_links.py": ("photo_follows_its_folder",),
    "services/tour_lifecycle/carry.py": ("photo_follows_its_folder",),
    "services/photos/photo_places.py": ("photo_place_left_the_tour", "flagged_photo_on_show"),
    "services/photos/place_decisions.py": ("flagged_photo_on_show",),
    "services/photos/destinations.py": ("photo_place_left_the_tour",),
    "services/jobs/photo_destination_match_job.py": ("photo_place_left_the_tour", "place_cover_of_its_photo"),
    "services/jobs/photo_match_job.py": ("photo_follows_its_folder",),
    "api/routers/admin_photos.py": ("photo_on_replaced_tour", "place_cover_of_its_photo"),
    "services/photos/place_cover.py": ("place_cover_of_its_photo",),   # AA-1452: a person's place cover choice
    # what agencies hold
    "services/jobs/t2_rewrite_job.py": ("agency_copy_not_marked", "agency_copy_older_than_tour"),
    "api/routers/v1_tours.py": ("agency_copy_not_marked", "agency_copy_older_than_tour"),
    "services/quality/source_fanout.py": ("agency_copy_not_marked", "article_not_marked"),
    "services/quality/t2_follow.py": ("agency_copy_not_followed", "agency_copy_refresh_failed"),
    "services/acp_content_writing/service.py": ("article_not_marked",),
    "services/acp_angle_gate/service.py": ("topic_without_moment",),
    "services/acp_shared/slate.py": ("topic_without_moment",),
    "services/acp_shared/retarget.py": ("topic_without_moment",),
    "services/acp_shared/atom_repoint.py": ("topic_without_moment",),
    "services/acp_shared/debate.py": ("brand_fit_older_than_moment",),
    # reviews, drafts, prices, search data
    "api/routers/admin_pipeline/_shared.py": ("review_of_replaced_version",),
    "services/quality/review_expire.py": ("review_of_replaced_version",),
    "services/tour_lifecycle/policy.py": ("review_of_replaced_version",),
    "api/routers/admin_pipeline/drafts.py": ("draft_of_replaced_text",),
    "services/content_workspace/store.py": ("draft_of_replaced_text",),
    "api/routers/admin_pipeline/tour_detail.py": ("source_facts_newer_than_page", "draft_of_replaced_text"),
    "services/reference_price/store.py": ("reference_price_missing", "reference_price_of_old_text"),
    "services/seo_intelligence/tour_paa.py": ("tour_without_search_data",),
    "services/seo_intelligence/s1_prefetch.py": ("tour_without_search_data",),
}

_LIVE = "reads at request time and stores nothing made from a tour"
_REPORT = "counts of the moment for a page or a report, kept as a snapshot of that moment"
_DEMAND = "stores search demand per place, not per tour text: a place keeps it whatever tour names it"
_STATE = "stores the state of people's work on a tour, not anything copied from its text"
_FROZEN = "keeps what a person or a model judged then, on purpose (evaluation history)"
_SELF = "the check itself"

# module -> why no check is needed
EXEMPT: dict[str, str] = {}


def _exempt(reason: str, *modules: str) -> None:
    EXEMPT.update({m: reason for m in modules})


_exempt(_LIVE,
        "api/routers/admin_place_cover.py",
        "api/routers/admin_a4.py", "api/routers/admin_dashboard.py", "api/routers/admin_photo_folders.py",
        "api/routers/admin_pipeline/tours.py", "api/routers/admin_places.py", "api/routers/admin_search.py",
        "api/routers/admin_seo.py", "api/routers/v1_marketplace.py", "api/services/llm_route_trace.py",
        "api/services/open_items.py", "api/services/sheet_reconcile_view.py", "api/services/slate_audit.py",
        "api/services/tenant360_lists.py", "api/services/tour_workspace.py",
        "services/acp_planning/tenant_pool.py", "services/acp_shared/atom_replaced.py",
        "services/acp_shared/atom_seed.py", "services/acp_shared/blog_seed.py", "services/acp_shared/real_questions.py",
        "services/acp_shared/route_guard.py", "services/acp_shared/seed_audit.py",
        "services/acp_shared/subject_seed.py",
        "services/catalog_http/reader.py", "services/catalog_http/tenant_text.py",
        "services/content_generation/s1_custom_role_auto.py",
        "services/content_generation/t2_fact_lock.py", "services/content_workspace/images.py",
        "services/content_workspace/impact.py", "services/content_workspace/places.py",
        "services/content_workspace/preview.py", "services/photos/cdn_state.py", "services/photos/coverage.py",
        "services/photos/covers.py", "services/photos/reject_tag.py", "services/photos/urls.py",
        "services/photos/sku_report.py", "services/photos/sources.py", "services/places/graph.py",
        "services/places/validity.py", "services/tenant_account/publishable_text.py",
        "services/tenant_account/site_state.py", "shared/booking_assortment.py",
        "shared/jobs/queue.py", "shared/tour_liveness.py")
_exempt(_REPORT,
        "api/routers/admin_overview.py", "api/routers/admin_pipeline/billing.py",
        "api/routers/admin_pipeline/metrics.py",
        "api/services/data_coverage/defs.py", "api/services/data_coverage/queries.py",
        "api/services/tours_missing.py",
        "api/services/ops_status/sections.py", "services/quality/funnel.py", "services/reports/money_sources.py",
        "services/reports/quality.py", "services/waves/quality.py", "services/waves/report.py")
_exempt(_DEMAND, "services/acp_contract/segment_research.py", "services/acp_contract/segment_research_batch.py",
        "services/acp_shared/question_topup.py")
_exempt(_STATE,
        "api/routers/admin.py", "api/routers/admin_content_quality.py", "api/routers/admin_pipeline/review.py",
        "api/routers/admin_pipeline/uploads.py", "api/routers/admin_tenant360.py",
        "api/routers/admin_tenant_compliance.py", "services/acp_shared/subject_gate.py",
        "services/quality/internal_data_gate.py", "services/content_generation/human_lock.py",
        "services/content_generation/to_publish.py",
        "services/content_workspace/facts_draft.py", "services/photos/sheet.py", "services/quality/publish_sample.py",
        "services/tour_lifecycle/fanout.py", "services/tour_lifecycle/reenable.py")
_exempt("stores a person's cover choice on the photo itself (photo_kind); the served cover is read live through "
        "shared.v_tour_photos, so nothing derived from the tour is copied (AA-1435)", "services/photos/tour_cover.py")
_exempt(_FROZEN, "services/ground_truth/review.py", "services/ground_truth/split_plan.py",
        "services/writing_memory/fact_filter.py")
_exempt("an agency's saved plan is the plan of its day; the next plan reads today's atoms",
        "services/acp_planning/quarter.py")
_exempt("the weekly place card sample is a snapshot of the week it was drawn (card ids, strata, weights from the live "
        "atoms of that day); a later tour change is picked up by the next week's draw (AA-1402)",
        "services/acp_shared/place_card_sample.py")
_exempt("stores the address of a trip page and whether it answers; the page is drawn from the tour at request time",
        "api/routers/v1_trip_page.py")
_exempt("the id of an atom is the hash of its place and action, so a stored vector always fits its atom",
        "services/embeddings/sources.py")
_exempt("makes smaller renditions of a stored photo; the photo's bytes do not depend on a tour",
        "services/jobs/photo_medium_backfill_job.py")
_exempt(_SELF, "api/routers/admin_tour_sync.py", "services/tour_sync/defs.py", "services/tour_sync/checks/people.py",
        "services/tour_sync/checks/photos.py", "services/tour_sync/checks/places.py",
        "services/tour_sync/checks/text.py")
_exempt("reads the published version and the photos only to decide which new tours an import undo may take away",
        "services/ingestion/import_undo.py", "services/tour_lifecycle/withdraw.py")


def tables_read(source: str) -> set[str]:
    """The tour tables the SQL of this source text reads."""
    return {m.group(1).lower() for m in READ_RE.finditer(source)}


__all__ = ["CHECKED", "EXEMPT", "READ_RE", "TABLES", "tables_read"]
