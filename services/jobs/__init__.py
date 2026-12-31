"""AA-650 — job kinds. Importing this package registers every kind with shared.jobs.registry."""
from . import segment_research_job  # noqa: F401
from . import tour_paa_job  # noqa: F401  AA-1122 (tour People Also Ask backfill: store first, capped SERPs)
from . import t2_rewrite_job  # noqa: F401
from . import t9_write_job  # noqa: F401
from . import a3_atomize_job  # noqa: F401
from . import s1_seo_prefetch_job  # noqa: F401
from . import photo_sync_job  # noqa: F401
from . import photo_medium_backfill_job  # noqa: F401  AA-995 (960 w rendition of the stored photos)
from . import photo_destination_match_job  # noqa: F401  AA-671 S257 (photo -> destination of its tour)
from . import photo_match_job  # noqa: F401  AA-1414 (photo folder -> tour, by score)
from . import s1_rewrite_job  # noqa: F401  AA-723
from . import revalidate_job  # noqa: F401  AA-723
from . import s1_batch_ingest_job  # noqa: F401  AA-723
from . import recompute_job  # noqa: F401  AA-723 PR2
from . import t8_angles_job  # noqa: F401  AA-764
from . import t7_slate_job  # noqa: F401  AA-764
from . import place_cards_job  # noqa: F401  AA-772
from . import place_extract_job  # noqa: F401  AA-712
from . import place_geocode_job  # noqa: F401  AA-712
from . import place_shape_job  # noqa: F401  AA-847
from . import tour_graph_job  # noqa: F401  AA-712
from . import place_dedupe_job  # noqa: F401  AA-847 (duplicate-place merge)
from . import place_relocate_job  # noqa: F401  AA-997 (re-locate model-placed destinations)
from . import place_embed_fill_job  # noqa: F401  AA-1263 (fill missing place embeddings; DRY RUN $0, fill capped)
from . import retention_job  # noqa: F401  AA-825
from . import ops_alert_email_job  # noqa: F401  AA-828
from . import staff_reconcile_job  # noqa: F401  AA-816 (C7)
from . import staff_invite_email_job  # noqa: F401  AA-816 (S242 invitation e-mail)
from . import staff_security_notice_email_job  # noqa: F401  AA-1373 (sign-in reset notice e-mail)
from . import erasure_job  # noqa: F401  AA-839 (data erasure DRY RUN / approved apply)
from . import tripplanner_purge_job  # noqa: F401  AA-987 (TripPlanner cache purge on a lifecycle event)
from . import tour_place_read_job  # noqa: F401  AA-1461 (stored places of TripPlanner country browse, per tour)
from . import tour_retirement_jobs  # noqa: F401  AA-1039 R6 (retired tour fan-out, WordPress draft, tenant e-mail)
from . import supply_content_draft_job  # noqa: F401  AA-835 (LLM draft of Booking supply content)
from . import supply_media_purge_job  # noqa: F401  AA-835 (CIS copies of a withdrawn Booking photo)
from . import writing_memory_job  # noqa: F401  AA-917 (writing-memory backfill, fact filter, mining)
from . import report_jobs  # noqa: F401  AA-1003 (kpi_snapshot_daily, report_generate)
from . import report_ops_jobs  # noqa: F401  AA-1003 R2 (inquiry_handoff_check, report_email)
from . import llm_cost_reconcile_job  # noqa: F401  AA-1002 S10 (LLM cost ledger vs the provider, nightly)
from . import cost_explorer_refresh_job  # noqa: F401  AA-1127 (daily Cost Explorer read of both snapshots, ~$0.03)
from . import aws_bill_refresh_job  # noqa: F401  AA-1197 (daily monthly AWS bill per account, ~$0.04)
from . import llm_probe_job  # noqa: F401  AA-1018 (daily LLM connection probe; off unless LLM_DAILY_PROBE=on)
from . import llm_model_lifecycle_job  # noqa: F401  AA-1024 D2 (nightly Bedrock model lifecycle sync, $0)
from . import llm_route_watch_job  # noqa: F401  AA-1042 (route alerts every 15 min + daily digest, $0)
from . import quality_funnel_watch_job  # noqa: F401  AA-900 (nightly quality funnel watchdog alerts, $0)
from . import embedding_reembed_job  # noqa: F401  AA-1026 D5 (re-embed a vector column into another space)
from . import llm_contract_smoke_job  # noqa: F401  AA-1026 I6 (acc2 fallback contract smoke; dry run $0)
from . import tenant_provision_job  # noqa: F401  AA-1028 R1 slice 2 (one-action tenant create / add-ons)
from . import tenant_account_tick_job  # noqa: F401  AA-1028 R1 slice 3 (hourly trial end, expired overrides)
from . import tenant_billing_tick_job  # noqa: F401  AA-1037 R4 (hourly: Booking billing status -> account state)
from . import ai_usage_rollup_job  # noqa: F401  AA-1045 (hourly usage rollup of the paid-call ledgers, $0)
from . import llm_batch_job  # noqa: F401  AA-1076 (gateway batch lane: one provider batch, prepare to hand-off)
from . import source_fanout_job  # noqa: F401  AA-1052 W6 (source-change fan-out: mark dependent writer objects, $0)
from . import tenant_backup_job  # noqa: F401  AA-1093 part 3 (per-tenant CIS backup to the gold bucket, $0)
from . import tenant_erasure_saga_job  # noqa: F401  AA-1093 L2 (tenant offboarding erasure saga across the apps, $0)
from . import tripplanner_custom_domain_job  # noqa: F401  AA-1090 R8 (TripPlanner custom host: ACM + CloudFront, $0)
from . import ops_status_sample_job  # noqa: F401  AA-1140 (Ecosystem status sampler, every 5 min, $0)
from . import compliance_db_checks_job  # noqa: F401  AA-1173 (daily read-only DB checks of Platform > Compliance, $0)
from . import ops_external_check_job  # noqa: F401  AA-1142 (external checks of the public hosts from the worker, $0)
from . import golden_weekly_job  # noqa: F401  AA-1281 (weekly golden-subset eval of the writers, paid, weekly cap)
from . import review_assignment_tick_job  # noqa: F401  AA-1368 (daily Review Queue auto-assign + reminders, $0)
from . import tour_sync_check_job  # noqa: F401  AA-1428 (is everything made from the live tours in step, $0)
from . import tour_import_job  # noqa: F401  AA-1488 (the preview and the save of Import tours)
from . import tour_sku_proposal_job  # noqa: F401  AA-1482 (dry run of the new tour SKUs, $0)
from . import place_card_sample_job  # noqa: F401  AA-1402 (weekly stratified place card sample, $0)
from . import noop_sleep_job  # noqa: F401  AA-993 G1 (test-only kind, registered only when JOB_TEST_KINDS=1)
