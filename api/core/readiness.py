"""AA-884 (S241 GĐ7) — what /health and /health/ready report, and the API's own build identity.

- ``git_sha()``: the commit the running image was built from (Dockerfile ARG GIT_SHA → ENV APP_GIT_SHA, set by
  deploy-dev.yml), the same value Sentry uses as its release. ``"unknown"`` outside an image.
- ``readiness(pool)``: one ``SELECT`` that both proves the DB answers and reads the highest **numeric** CIS migration
  in ``shared.schema_versions`` (the table also holds ``bk-*``, ``tp-*`` and ``rl-*`` keys, which are never compared).
  Ready = DB answered and that number >= ``REQUIRED_CIS_SCHEMA``, the newest migration this code needs. Raise the
  constant in the same PR as code that needs a newer migration, so the deploy smoke and the Platform Apps page show a
  missing apply instead of a 500 on first use. A number used out of order (applied after a higher one, e.g. a reserved
  number) goes into ``OUT_OF_ORDER_CIS``: while it is not registered the reported version is capped just below it, so
  max() alone cannot hide a missing apply (AA-920: 297 applied after 299).

AA-993 M4a (root ADR 0017 d7): the body also lists ``registered_keys``, every numeric CIS version registered above
``LEGACY_CIS_BASELINE`` (below it the hand-applied legacy files left gaps: 1-24, 62-64, 158, 232, 252, 263), and
readiness requires every key of ``REQUIRED_CIS_KEYS`` (each number from the baseline up to ``REQUIRED_CIS_SCHEMA``),
like Booking and Partner, so a gap under the required key is ``schema_behind`` with ``missing_schema_versions``. The
Deploy Dev ``schema-gate`` (M4b) reads ``registered_keys`` from the running task. The keys are a second read; if it
fails, readiness falls back to the version rule above and the body has no ``registered_keys``.

``/health/ready`` is public (the ALB / CI probe shape), so the answer is cached in-process for
``READY_CACHE_SECONDS`` (failures too): a burst of probes reaches RDS at most once per window per task.
"""
from __future__ import annotations

import time
from typing import Any, Optional

import structlog

from shared.sentry_init import release

logger = structlog.get_logger()

# The newest CIS migration this code needs: 300 (AA-795 — the T2 job's save UPDATE names
# gold_aa_internal.tenant_tour_versions.judge_breakdown; without the column every T2 save fails). Before: 297 (AA-920
# WM-25 — the same save names tenant_tour_versions.generation_meta); 293 (AA-665
# C2 — every shared.dfs_call_log write names job_id; without the column each DFS cost row is lost, the write being
# fire-and-forget); 287 (AA-919 WM-18 — the writers resolve
# their writing-memory release from shared.writing_memory_release / writing_memory_writer on every call (failing open
# without them) and /admin/writing-memory/releases reads and writes them); 280 (AA-917 — the writing-memory jobs and
# /admin/writing-memory read and write shared.writing_rule; 277, AA-916: the admin A1 field edit and both sentence
# applies write shared.writing_signal inside their own transaction; without the table they fail).
# 301 (AA-995 — the photo route reads and the photo sync writes shared.place_photo.s3_key_medium; without it every
# GET /content/photos/{id} fails). 302 (AA-814 — /admin/facts, /v1/facts and the T9 facts read name
# acp_shared.facts.kind / valid_until / updated_by, and the tenant DELETE needs aa_app_user's DELETE grant). 303 (AA-671
# S257 — the photo sync upsert, the assign route and the photo_destination_match job write
# shared.place_photo.destination_match_source; without it the sync fails). 305 (AA-1003 — kpi_snapshot_daily,
# report_generate and /admin/reports read and write shared.kpi_daily and shared.report_run; strict prefix: 304 too).
# 313 (AA-921 WM-27 — /admin/writing-memory/exemplars and a rules draft read and write shared.writing_exemplar and
# shared.writing_memory_release_exemplar; the writers' resolver reads the links (failing open without them); strict
# prefix: 306-312 too). 314 (AA-922 WM-30 — the weekly KPI job, /admin/writing-memory/metrics, keeps and the
# disagreement queue read and write shared.writing_memory_kpi_report / _keep / _disagreement). 315 (AA-923 WM-32 — the
# T2 version and A1 rewrite label routes of /admin/content-quality read and write acp_shared.content_label).
# 319 (AA-804 ledger v2 — the readers of shared.llm_call_log name its app / is_shadow / status columns: platform apps
# and cost, the KPI and money reports, the planner, tenant 360 cost, LLM availability; strict prefix: 316-318 too).
# 322 (AA-1017 registry v2 — the catalog read names llm_model_catalog.family (320), the deployment read
# llm_model_deployment.api_style (320), the gateway reads shared.stage_model_params (320), the connection read and the
# Jev / DataForSEO / Geoapify settings read the 322 columns and rows; each read falls back without them, so a missing
# apply degrades to today's behaviour, and readiness says so; strict prefix: 320 and 321 too).
# The strict prefix stays at 322 while CIS 336 (AA-1024 D8, time-gated until about 10/11) is not applied on Dev:
# raising it past 336 would make /health/ready answer 503 schema_behind and hold every Deploy Dev at schema-gate
# (which requires every number up to REQUIRED_CIS_SCHEMA and every migration file below it). Keys this code needs
# above that gap are listed in REQUIRED_CIS_ABOVE_GAP instead. Once 336 is applied, raise REQUIRED_CIS_SCHEMA to the
# highest key below and empty REQUIRED_CIS_ABOVE_GAP.
REQUIRED_CIS_SCHEMA = 322
# Keys this code needs above the 336 gap, required one by one (missing -> schema_behind + missing_schema_versions):
# 362-364 (AA-1035 R2 — api/core/tenant_scope.py and the Tenants directory read shared.staff_tenant_assignment, the
# assignment routes write it (364); the directory writes the R2 roles (362) and the Booking grant 'finance' (363)).
# 370 (AA-1042 route control — the admin Route control tab reads / writes shared.llm_route_settings and
# shared.llm_route_config_version, sets llm_model_deployment.priority; the gateway reads the order mode from the
# settings row; each read falls back without it: the tab answers 503, the gateway uses the env var).
# Not read by Deploy Dev schema-gate (it reads only the prefix): the migration-only PR is applied before the code PR.
# 374 (AA-1036 R3 — GET /v1/account/add-ons, POST /v1/account/add-on-requests and the Tenant 360 add-on request routes
# read and write shared.tenant_addon_request; each answers 503 without it).
# 375 (AA-1035 R2 close-out — the reviewer alias is gone from the code: the A10 E2E row must be 'content', which the
# directory now writes for that address, and no row may be 'reviewer', which no role map reads any more).
# 378 (AA-1035 A10d — the directory accepts the Dev-only E2E customer_success address; without 378 its create fails the
# admin_users_email_chk CHECK).
# 393 (AA-1055 PR 2 — segment research writes acp_contract.place_keyword, search_demand.related_searches /
# paa_retrieved_on / serp_location and segment_research_log.tier with ON CONFLICT (canonical_place, market, tier)).
# 395 (AA-1039 follow-up, tech lead decision S276 — the retire fan-out and the draft job read
# tour_retirement_policy.auto_draft (each falls back to notice only without it); GET / PATCH /v1/account/tour-retirement
# answer 503 without it).
# 397 (AA-1080 — the brand-identity save writes tenant_brand_rules.custom_validators, the signature words, on the
# tenant pool; without 397 aa_app_user has no INSERT on the column and the save fails).
# 398 (AA-1049, tech lead decision S277 — the tour lifecycle service writes published_tours.master_status_reason
# 'policy_hold' (the elephant-riding policy hold, the publish / set-active guard); without 398 the CHECK refuses it).
# 402 (AA-1091 — the Reference prices routes read and write silver_aa_internal.tour_reference_price; each answers 503
# without it). 403 (the Booking contract view, contract class) is not needed by this code.
# 408 / 409 / 411 (AA-1093 lane L2 — the tenant erasure saga reads and writes shared.tenant_erasure_request / _step
# (408); the offboard / restore hooks emit account.erasure_requested, which the feed's CHECK allows only from 409; the
# saga reads its three settings (411; without it the reader serves the compiled defaults); each path skips or answers
# 503 without 408). 410 (the Booking / TripPlanner contract view) is not needed by this code.
# 420 (AA-1105 — the AA Academy learning API, /learn/v1, reads and writes schema learn and its cis.learn.* settings;
# each route answers 503 without it). 421 (the learn child-tenant triggers) is not needed by this code.
# 428 (AA-1090 R8 — the Tenant 360 custom-domain editor and the tripplanner_custom_domain job read and write
# shared.tenant_tripplanner_domain and read its six cis.tripplanner.custom_domain_* settings). 429 (the TripPlanner
# view column) is not needed by this code.
# 435 / 439 (AA-1116 option B — the Plans routes, Tenant 360 billing details / terms / quote and /v1/billing read and
# write the 435 columns of shared.plan, shared.tenant_subscription and shared.tenants; /admin/billing, /v1/billing, the
# tenant list and Tenant 360 read v_tenant_monthly_usage.plan_key (439)). 436 (settings: the readers fall back to the
# compiled defaults), 437 (the resolver body) and 438 (the Booking / TripPlanner contract views) are not needed by
# this code; they ship in the same batch, applied in order.
# 443 (AA-1116 contract 1.10 — the tenant_billing_tick and the Tenant 360 billing writes write
# shared.tenant_subscription.quote_discount_pct / _kind; each write is fail-soft without it). 444 (the Booking contract
# view) is not needed by this code.
# 454 (AA-1133 — the docs reader's page feedback reads and writes acp_shared.docs_feedback; both feedback routes answer
# 503 without it).
# 462 (AA-1155 T8 — the staff identity resolver reads shared.admin_users.custom_role on every Cognito sign-in and a
# custom holder's role from shared.staff_role / staff_role_capability; the Staff page writes custom_role and
# is_business_owner and reads the roles catalogue; without 462 every Cognito staff sign-in fails).
# 464 (AA-1168 follow-up — the publish route's claim() reads and writes acp_shared.publish_log.sent_message; every
# publish fails without it). 463 (the disclosure wording setting) is not needed: the reader serves the compiled default.
# 465 (AA-1155 T13 / T14 — the Staff page applies a people-role preset from shared.staff_role_preset and the CIS role
# editor writes shared.staff_role / staff_role_capability as cis_app; every preset apply answers 503 without it).
# 466 (AA-1170 — Platform › Compliance reads and writes schema compliance; every compliance route fails without it, and
# the readers of the cis.compliance.* settings need the compiled keys of the same file).
# 469 (AA-1171 — the alert recipients page and its reconcile read and write shared.alert_recipient.topic; every
# recipients read fails without it. Its cis.ops.* settings alone would not need it: the reader serves the defaults).
# 470 (AA-1157 — the view-as routes and sign-out read and write shared.staff_view_as_session.view_role, staff-role
# rows have no tenant; every sign-out and view-as start fails without it).
# 471 (AA-1174 — Platform › Compliance reads compliance.framework (the scored frameworks and their names),
# compliance.applicability and the law columns of compliance.requirement; every compliance route fails without it).
# 473 (AA-1176 — the Staff page accepts the A10h E2E owner address on Dev; without 473 the admin_users_email_chk refuses
# that row, so the create would fail at the database instead of answering the directory's own rules).
# 474 (AA-1160 — the Trip planner module and Tenant 360 read shared.tenant_crm_agency, and the CRM's snapshot read and
# the CRM onboarding write it; every module read fails without it. The marker write is best effort, the read is not).
# 475 (AA-1140 — the Ecosystem status sampler writes acp_shared.ops_sample / ops_event every 5 minutes and
# GET /admin/overview/status reads them; the job fails and the runtimes, events and DB tiles are empty without it).
# 478 (AA-1148 — the content workspace reads and writes raw_tours.supplier_id / entry_origin / manual_facts; every
# workspace route fails without it. The draft publish check of a hand-made tour skips itself before 478).
# 479 (AA-1173 — Platform › Compliance writes compliance.evidence.object_key / object_sha256 on every ingest and the
# Exceptions / Reviews tabs read and write compliance.exception / compliance.review; every evidence ingest fails without
# it).
# 492 (AA-1142 follow-up — the external checks read and write acp_shared.ops_external_check.source (the worker job and
# the GitHub copy); the external card and the job fail without it. 493, the settings, is not needed: the reader serves
# the compiled defaults).
# 522 (AA-1201 — the Web Vitals ingest writes acp_shared.web_vital_sample and Platform › Web Vitals reads it; every
# report answers 503 and the page fails without it).
# 527 (AA-1209 — the erasure merge of shared.llm_call_daily names the External Spend tree columns of 527; the
# closed-day roll and the tree read fall back without them, the erasure merge does not).
# 528 (AA-1367 — the photo sync writes shared.place_photo.tour_match_rule and the photo import sheet reads and writes
# the sheet facts (photo_kind .. identifiable_person); every photo_sync job and the sheet routes fail without it).
# 533 (AA-1368 — the Review Queue list, My work and the daily assignment pass read and write review_queue.assigned_to /
# due_at; the queue page fails without it).
# 541 (AA-1413 — the photo sync reads its sources from shared.drive_source and writes place_photo.drive_source_id / md5
# / gone_at and status 'gone'; /admin/photos/summary, /admin/photos/sources and the daily schedule read the registry).
# 542 (its three photo sync scale settings, contract) and 544 (its two memory settings, contract, AA-1413 follow-up) are
# not needed: the readers serve the compiled defaults.
# 545 (AA-1415 — both INSERTs into silver_aa_internal.raw_tours, the Upload commit and a staged decision, name
# raw_data / source_tab / source_row_from / source_row_to; every Upload commit fails without it. Its four settings are
# served from the compiled defaults, or the seeded value in services/ingestion/policy.py before them).
# 548 (AA-1414 — every photo_sync writes shared.place_photo.drive_folder_id and reads shared.photo_folder_link, the
# folder decision, the review list and photo_match read and write it; every sync fails without it). 549 (its six match
# settings, contract) is not needed: the readers serve the compiled defaults.
# 552 (AA-1428 — the tour sync check stores its runs in shared.tour_sync_run and the wave close reads them and writes
# shared.rerun_wave_close; a wave cannot be closed without it). 553 (its seven settings, contract) is not needed: the
# readers serve the compiled defaults.
# 567 (AA-1482 — every read of the tour SKUs also reads the old ones from silver_aa_internal.tour_sku_alias: the SKU
# field and list, the Upload, the photo sync and match; all of them fail without it). Its three settings (the next file,
# contract) are not needed: the readers serve the compiled defaults.
# 572 (AA-1480 — the reject and assign routes, the photo sync and the reject-tag step write
# shared.place_photo.cdn_in_sync; every reject and every sync fails without it).
# 580 (AA-1486: the Trip planner module reads the introduction and logo columns of shared.tenant_tripplanner_site and
# its editor writes them; every module read fails without it). The four settings of the next file are not needed: the
# reader serves the compiled defaults.
REQUIRED_CIS_ABOVE_GAP = (362, 363, 364, 370, 374, 375, 378, 393, 395, 397, 398, 402, 408, 409, 411, 420, 428, 435, 439, 443, 454, 462, 464, 465, 466, 469, 470, 471, 473, 474, 475, 478, 479, 482, 483, 485, 486, 488, 492, 522, 527, 528, 533, 541, 545, 548, 552, 567, 572, 580)  # noqa: E501
# Versions this code needs that were registered after a higher one (reserved numbers): 297 (AA-920 WM-25) was reserved
# in S255 and applied after 299. max() is already 299 without it, so the version reported is capped below the lowest
# listed version that is not registered (297 missing -> 296 -> "schema_behind").
OUT_OF_ORDER_CIS = (297,)
READY_CACHE_SECONDS = 5.0
# AA-993 M4a: every number above this one is a registered CIS migration on Dev, number for number (298 is reserved and
# not applied yet, above REQUIRED_CIS_SCHEMA). Below it are the legacy gaps; they are never listed nor required.
LEGACY_CIS_BASELINE = 263
# Every CIS key this code needs: raising REQUIRED_CIS_SCHEMA requires every number up to it (strict prefix, ADR 0017),
# plus the keys above the gap.
REQUIRED_CIS_KEYS = tuple(range(LEGACY_CIS_BASELINE + 1, REQUIRED_CIS_SCHEMA + 1)) + REQUIRED_CIS_ABOVE_GAP

# The highest numeric CIS version, capped below the lowest OUT_OF_ORDER_CIS version that is not registered ($1).
SCHEMA_VERSION_SQL = """
    SELECT CASE WHEN m.missing IS NULL THEN m.head ELSE least(m.head, m.missing - 1) END
      FROM (SELECT (SELECT max(version::int) FROM shared.schema_versions WHERE version ~ '^[0-9]+$') AS head,
                   (SELECT min(r) FROM unnest($1::int[]) AS r
                     WHERE NOT EXISTS (SELECT 1 FROM shared.schema_versions s WHERE s.version = r::text)) AS missing) m
"""

# The numeric CIS versions registered above LEGACY_CIS_BASELINE ($1), in number order.
REGISTERED_KEYS_SQL = """
    SELECT coalesce(array_agg(version::int ORDER BY version::int), '{}')
      FROM shared.schema_versions WHERE version ~ '^[0-9]+$' AND version::int > $1
"""

_cache: dict[str, Any] = {"at": None, "value": None}


def git_sha() -> str:
    return release()


async def _probe(pool: Any) -> tuple[int, dict]:
    sha = git_sha()
    if pool is None:
        return 503, {"status": "unavailable", "db": "not_ready", "schema_version": None,
                     "required_schema": str(REQUIRED_CIS_SCHEMA), "git_sha": sha}
    try:
        version: Optional[int] = await pool.fetchval(SCHEMA_VERSION_SQL, list(OUT_OF_ORDER_CIS))
    except Exception as e:  # any DB failure is "not ready", never a 500
        logger.warning("health_ready_db_failed", error=repr(e)[:200])
        return 503, {"status": "unavailable", "db": "error", "schema_version": None,
                     "required_schema": str(REQUIRED_CIS_SCHEMA), "git_sha": sha}
    ok = version is not None and version >= REQUIRED_CIS_SCHEMA
    keys = await _registered_keys(pool)
    missing = [str(k) for k in REQUIRED_CIS_KEYS if keys is not None and k not in keys]
    ok = ok and not missing
    body = {"status": "ok" if ok else "schema_behind", "db": "ok",
            "schema_version": None if version is None else str(version),
            "required_schema": str(REQUIRED_CIS_SCHEMA), "git_sha": sha}
    if keys is not None:
        body["registered_keys"] = [str(k) for k in keys]
        body["keys_baseline"] = str(LEGACY_CIS_BASELINE)
    if missing:
        body["missing_schema_versions"] = missing
    return (200 if ok else 503), body


async def _registered_keys(pool: Any) -> Optional[list[int]]:
    """The registered numeric CIS keys above LEGACY_CIS_BASELINE, or None when the read fails or answers something
    other than a list (readiness then keeps the version rule alone)."""
    try:
        keys = await pool.fetchval(REGISTERED_KEYS_SQL, LEGACY_CIS_BASELINE)
    except Exception as e:  # never a 500, never a flip to 503 on this read alone
        logger.warning("health_ready_keys_failed", error=repr(e)[:200])
        return None
    if not isinstance(keys, (list, tuple)):
        return None
    return sorted(int(k) for k in keys)


async def readiness(pool: Any, *, now: Optional[float] = None) -> tuple[int, dict]:
    """(HTTP status, body) for /health/ready; cached for READY_CACHE_SECONDS."""
    t = time.monotonic() if now is None else now
    at = _cache["at"]
    if at is not None and t - at < READY_CACHE_SECONDS and _cache["value"] is not None:
        return _cache["value"]
    value = await _probe(pool)
    _cache["at"], _cache["value"] = t, value
    return value


def reset_cache() -> None:
    _cache["at"], _cache["value"] = None, None
