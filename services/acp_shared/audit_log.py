"""
services.acp_shared.audit_log — shared writer for `acp_shared.audit_log` (migration 030;
`actor_type` column from migration 021).

AA-559 STEP0 finding: this table already has 5 real call sites before this issue touches it —
`agency.onboard`/`agency.offboard` (api/routers/admin.py), `hitl.gate3_social.{status}`
(api/routers/v1_social.py), `publish_mode_transition` (services/acp_produce/trust_ramp.py), and
`trip_reallocation_suggestion` (services/acp_planning/trip_reallocation.py) — NOT just the 2
(`trip_reallocation_suggestion`/`agency.onboard`) the issue's own "Bối cảnh" names; the AA-558
investigation this issue is based on apparently didn't grep exhaustively. All 5 are raw inline
`INSERT INTO acp_shared.audit_log ...` statements — no shared helper existed before this file.
Kept those 5 call sites completely untouched (per this issue's explicit "tránh phá vỡ 2 use case
hiện tại" instruction, generalized to all 5 found) — this module is used ONLY by the 6 new
call sites AA-559 adds. (AA-797 later moved the two admin.py rows onto this writer, with the
real admin as actor; see AdminTenantAuditAction.)

`actor_type` (acp_shared.audit_actor_type enum: hitl_reviewer/tenant_admin/tenant_reviewer,
migration 021) is deliberately left NULL by every writer this module has — none of those 3
enum values describe an ordinary tenant self-service action (they all name WHO reviews/approves
HITL content, not "a tenant did something on their own account"), and the one pre-existing
tenant-self-service audit row (trip_reallocation.py's confirm_trip_reallocation(), actor=
f"tenant:{tenant_id}") already leaves it NULL rather than force-fit one of the 3 values. Adding
a 4th enum value needs its own `ALTER TYPE ... ADD VALUE` migration + product sign-off on what
it should be called — out of scope here; NULL is the honest, correct value today.
"""
from __future__ import annotations

import json
from typing import Any, Optional

import structlog

logger = structlog.get_logger()


class TenantAuditAction:
    """`action` string constants for the 6 tenant-activity audit_log rows AA-559 adds. NOT an
    exhaustive registry of every audit_log action in this codebase — the 5 pre-existing call
    sites (see this module's docstring) keep their own inline action-string literals, untouched.
    AA-557 mục 21's future Activity-tab UI should import these rather than re-typing the strings."""
    TENANT_LOGIN = "tenant.login"
    SLATE_SUBJECT_PICKED = "slate.subject_picked"
    WRITE_STARTED = "write.started"
    CONTENT_PIECE_CREATED = "content_piece.created"
    CONTENT_PIECE_FINISHED = "content_piece.finished"
    TOUR_REWRITE_TRIGGERED = "tour.rewrite_triggered"
    CONTENT_PIECE_EDITED = "content_piece.edited"  # AA-569 — tenant hand-edit on My Content
    CONTENT_EXPORTED = "content_piece.exported"  # AA-613 — tenant downloaded/exported a piece
    CONTENT_PUBLISHED = "content_piece.published"  # AA-613 — tenant published a piece to a channel
    # AA-1088 (M3) — the account owner chose "Publish anyway" on a piece that needed a final check (a held piece);
    # written before the post goes out. details: channel, membership_id, studio_role, revision_key
    CONTENT_PUBLISHED_ANYWAY = "content_piece.published_anyway"
    # AA-802 — tenant downloaded a T2 tour version as DOCX (the admin "tenant has an older copy" check)
    TOUR_VERSION_EXPORTED = "tenant_tour_version.exported"
    # AA-1144 (S285 D8) — a tenant hand edit of its T2 copy (details: membership_id, new_version_id, changes: field +
    # old / new sha256) and an edit refused because it changed a tour fact (details: locked fields, no text)
    TOUR_VERSION_EDITED = "tenant_tour_version.edited"
    TOUR_VERSION_EDIT_REFUSED = "tenant_tour_version.edit_refused"
    # AA-1372 — the agency approved a T2 version ("Show on my site": publishable on its TripPlanner site, CIS 521) or
    # rejected it; details: membership_id, status
    TOUR_VERSION_APPROVED = "tenant_tour_version.approved"
    TOUR_VERSION_REJECTED = "tenant_tour_version.rejected"
    CONTENT_UNPUBLISHED = "content_piece.unpublished"  # AA-815 — tenant removed a published post
    # AA-1039 (option A) — tenant clicked "Put back online" on a page the tour retirement moved to draft; details: the
    # outcome (published / already_online / changed_on_wordpress) and the WordPress status read before acting
    CONTENT_PUT_BACK_ONLINE = "content_piece.put_back_online"
    # AA-1039 (tech lead decision S276) — tenant clicked "Move to draft" on a live WordPress page about a tour AA no
    # longer offers; details: publish_id, the WordPress outcome, the retirement flag
    CONTENT_MOVED_TO_DRAFT = "content_piece.moved_to_draft"
    # AA-1039 (S276) — the Content studio owner changed the automatic draft setting; details: before / after
    TOUR_RETIREMENT_SETTINGS_CHANGED = "tenant.tour_retirement_settings_changed"
    INTEGRATION_DISCONNECTED = "integration.disconnected"  # AA-815 — tenant removed a channel connection
    # AA-814 — a tenant wrote one of its own Facts Entries (Content studio /v1/facts); details: before/after per field
    FACT_CREATED = "fact.created"
    FACT_UPDATED = "fact.updated"
    FACT_DELETED = "fact.deleted"
    # AA-1036 R3 (root ADR 0019 d7) — the Content studio owner asked for an add-on (shared.tenant_addon_request)
    ADDON_REQUESTED = "tenant.addon_requested"


class PlatformAuditAction:
    """`action` strings for admin changes to platform data (no tenant: tenant_id is NULL)."""
    PLACE_CARD_STATUS = "place_card.status"  # AA-772 — admin verified / rejected / reset a card
    PLACE_CARD_MERGE = "place_card.merge"  # AA-772 (S234) — admin merged duplicate cards
    # AA-774 (S235) — admin re-kinded / re-worded / dropped card facts; details hold before/after per fact
    PLACE_CARD_FACTS_EDITED = "place_card.facts_edited"
    # AA-814 — staff wrote a platform Facts Entry (/admin/facts). Same strings as the tenant rows (TenantAuditAction):
    # tenant_id NULL here, the tenant's id there; resource_type "fact", resource_id the fact_id.
    FACT_CREATED = "fact.created"
    FACT_UPDATED = "fact.updated"
    FACT_DELETED = "fact.deleted"
    # AA-1091 — the structured reference price of an AA tour (/admin/reference-prices); resource_type
    # "tour_reference_price", resource_id the catalog key, details before / after (amount, currency, basis, ...).
    REFERENCE_PRICE_SAVED = "reference_price.saved"          # inline edit
    REFERENCE_PRICE_CONFIRMED = "reference_price.confirmed"  # accept (a saved price or the parser's suggestion)
    REFERENCE_PRICE_CLEARED = "reference_price.cleared"
    # "Parse source texts" (not reviewed); AA-1492: also one row per tour import, resource_id its batch, details the
    # counts and catalog keys
    REFERENCE_PRICE_PARSED = "reference_price.parsed"
    REFERENCE_PRICE_IMPORTED = "reference_price.imported"    # Excel import (applied, not the DRY RUN)
    # AA-1413 (CIS 541) — a Drive source of the photo sync (Content > Photos > Sources) added or changed (country,
    # label, kind, supplier hint, active). resource_type "drive_source", resource_id the source id; details before /
    # after of the changed columns (an add: before null, the drive_id).
    PHOTO_SOURCE_ADDED = "photo_source.added"
    PHOTO_SOURCE_CHANGED = "photo_source.changed"
    # AA-1414 (CIS 548) — a person decided which tour a Drive photo folder belongs to (a tour, a folder of places, no
    # tour, not this candidate, back to the matcher). resource_type "photo_folder", resource_id the Drive folder id;
    # details: the decision, the link before / after, photos moved and photos kept on their own tour.
    PHOTO_FOLDER_DECIDED = "photo_folder.decided"
    # AA-1414 — a person answered a photo label (its place, another country). resource_type "photo_label", resource_id
    # "<iso2>:<kind>:<label>"; details: the decision, the photos changed, the ones that left their tour, the place.
    PHOTO_PLACE_DECIDED = "photo_place.decided"
    # AA-1435 — a person chose a tour's cover photo among its Drive photos, or took the choice back (undo).
    # resource_type "tour", resource_id the tour id; details: before / after (photo ids, null = the automatic cover),
    # undo (true when the call named the choice it replaces).
    PHOTO_TOUR_COVER_CHOSEN = "photo_tour_cover.chosen"
    # AA-1452 — a person chose a place's cover photo among its photos, or took the choice back (undo).
    # resource_type "destination", resource_id the place id; details: before / after (photo ids, null = the automatic
    # cover), undo, auto_url (the stored cover before the running chain of choices), url_before / url_after.
    PHOTO_PLACE_COVER_CHOSEN = "photo_place_cover.chosen"
    # AA-1494 — a person undid one tour import. resource_type "tour_import", resource_id its batch; details: the removed
    # tour ids, the kept ones with the reason, the rows taken out of Duplicate Review (no names).
    TOUR_IMPORT_UNDONE = "tour_import.undone"
    # S279 thresholds L1 (CIS 407) — the settings registry (Platform › Settings): a value proposed, approved (details:
    # before / after, self_approved), rejected. resource_type "setting", resource_id the key (tenant rows: key@tenant).
    SETTING_PROPOSED = "settings.value_proposed"
    SETTING_APPROVED = "settings.value_approved"
    SETTING_REJECTED = "settings.value_rejected"


class AdminAuditAction:
    """AA-769 (S234) — an AA admin changed a tenant's T9 piece from the Content Quality drawer.
    Admin-only rows (tenants never read audit_log); `details` holds before/after and the offsets,
    so each edit can be reviewed or reverted by hand. Shared prefix: ADMIN_SENTENCE_PREFIX."""
    ADMIN_SENTENCE_PREFIX = "content_piece.admin_sentence_"
    SENTENCE_CUT = "content_piece.admin_sentence_cut"
    SENTENCE_REWRITTEN = "content_piece.admin_sentence_rewritten"  # the model's suggestion, unchanged
    SENTENCE_EDITED = "content_piece.admin_sentence_edited"  # the admin's own (or edited) text
    # AA-802 — the same sentence actions on a tenant's T2 tour version (silent correction: the
    # tenant's unpublished copy is fixed in place; details keep field, before/after and the whole
    # section before/after, which is the version history — the tenant never sees these rows).
    TOUR_SENTENCE_PREFIX = "tenant_tour_version.admin_sentence_"
    TOUR_SENTENCE_CUT = "tenant_tour_version.admin_sentence_cut"
    TOUR_SENTENCE_REWRITTEN = "tenant_tour_version.admin_sentence_rewritten"
    TOUR_SENTENCE_EDITED = "tenant_tour_version.admin_sentence_edited"
    # S234 — an admin re-ran T8 for a request (new 3 angles, choice reset); details keep the old ones.
    ANGLES_REGENERATED = "angle_gate_request.admin_angles_regenerated"
    # AA-916 WM-07 — an admin set / cleared "use as example" on a sentence-edit signal of this piece / version
    # (details: signal_id, exemplar_pref). Kept out of the ADMIN_SENTENCE_PREFIX / TOUR_SENTENCE_PREFIX families on
    # purpose: those prefixes feed the drawers' "Admin edits" list, and a toggle is not an edit of the text.
    EXEMPLAR_PREF_SET = "content_piece.admin_exemplar_pref"
    TOUR_EXEMPLAR_PREF_SET = "tenant_tour_version.admin_exemplar_pref"


class AdminTenantAuditAction:
    """AA-797 (S235) — every admin write to a tenant account (api/routers/admin.py tenant routes).
    Actor is `admin:{x-admin-user-id}`; `details` holds before/after where the write changes a
    value. `agency.onboard` / `agency.offboard` keep the action strings their rows already use."""
    ONBOARD = "agency.onboard"
    OFFBOARD = "agency.offboard"
    STATUS_CHANGED = "tenant.status_changed"  # suspend <-> active (PATCH is_active)
    PLAN_CHANGED = "tenant.plan_changed"  # plan_tier + plan_id + rate_limit_rpm
    RATE_LIMIT_CHANGED = "tenant.rate_limit_changed"  # AA-766: RPM override without a plan change
    DAILY_PUBLISH_LIMIT_CHANGED = "tenant.daily_publish_limit_changed"  # AA-819: publish/day override (NULL = default)
    KEY_ROTATED = "tenant.key_rotated"
    BRAND_UPDATED = "tenant.brand_updated"
    CONFIG_UPDATED = "tenant.config_updated"  # markets / channels / posts_per_week
    PLAN_ID_BACKFILL = "tenant.plan_id_backfill"  # S234 one-off data fix (script, not a route)
    RESTORED = "tenant.restored"  # offboarded -> active, new key (Nghiệp 14/10/2026)
    # AA-839 — the data_erasure job erased an offboarded tenant (details: counts, approval, snapshot; no data)
    ERASED = "tenant.erased"
    # AA-1093 part 3 — the restore drill loaded a tenant backup into temporary tables and compared it (details: the
    # backup id, counts, the mismatched table names; never a row value). Written by
    # services/tenant_backup/restore_drill.py.
    RESTORE_DRILL = "tenant.restore_drill"
    # AA-1093 lane L2 — the offboarding erasure saga (services/tenant_erasure; details: ids, hashes, counts, no data):
    # a Cognito admin approved the combined fingerprint, a drill (window 0) was started on a synthetic tenant, a new
    # DRY RUN round was started, the tech lead stopped a request (it stays failed), the saga finished (receipt;
    # tenant_id NULL, the tenant row is gone).
    ERASURE_APPROVED = "tenant.erasure_approved"
    ERASURE_DRILL = "tenant.erasure_drill"
    ERASURE_ROUND = "tenant.erasure_round"
    ERASURE_STOPPED = "tenant.erasure_stopped"
    ERASURE_DONE = "tenant.erasure_done"
    # AA-978 — Tenant 360 Members: a staff change of a CIS membership (the CIS 276 trigger also writes the
    # tenant.membership.v1 feed event the partner CRM applies). details: before/after role or status; no identity.
    MEMBER_ROLE_CHANGED = "tenant.member_role_changed"
    MEMBER_REMOVED = "tenant.member_removed"
    # AA-979 P2b — staff invited a Content studio member (row created invited; the CRM delivers the mail) and the
    # CRM's M2M activation bound the partner-pool identity (details: status + identity fingerprint, never the
    # identity or an e-mail).
    MEMBER_INVITED = "tenant.member_invited"
    MEMBER_ACTIVATED = "tenant.member_activated"
    # AA-1028 R1 slice 2 — the tenant_provision saga added or changed add-on subscriptions of an existing tenant
    # (details: the request key, the steps and the resulting subscriptions; a create logs ONBOARD instead).
    SUBSCRIPTION_CHANGED = "tenant.subscription_changed"
    # AA-1028 R1 slice 3 — Tenant 360 › Subscription: a per-tenant entitlement override set / removed (details: the
    # feature key, before / after, whether it applies, the resolved value; services/tenant_account/subscription.py)
    ENTITLEMENT_OVERRIDE_SET = "tenant.entitlement_override_set"
    ENTITLEMENT_OVERRIDE_REMOVED = "tenant.entitlement_override_removed"
    # AA-1038 R5 slice 3 follow-up (S272) — Tenant 360 › Subscription: the lead route of the tenant's TripPlanner site
    # (CIS 390 columns; services/tenant_account/tripplanner_site.py). details: before / after of the channel and its
    # targets (the agency's business URL / address, never a traveller's).
    TRIPPLANNER_LEAD_ROUTE_CHANGED = "tenant.tripplanner_lead_route_changed"
    # AA-1139 — the agency app's TripPlanner module (the CRM owner, actor crm-member:<id>): the planner's theme and
    # locale (services/tenant_account/tripplanner_site.py set_appearance). details: before / after (colours, a locale).
    TRIPPLANNER_APPEARANCE_CHANGED = "tenant.tripplanner_appearance_changed"
    # AA-1090 R8 — Tenant 360 › Subscription: a custom host of the tenant's TripPlanner site added / removed / retried
    # (CIS 428; services/tenant_account/tripplanner_domain.py). details: domain id, the host, the job id, the status
    # before a removal or the failure code before a retry (an agency's business host, never personal data).
    TRIPPLANNER_DOMAIN_ADDED = "tenant.tripplanner_domain_added"
    TRIPPLANNER_DOMAIN_REMOVED = "tenant.tripplanner_domain_removed"
    TRIPPLANNER_DOMAIN_RETRIED = "tenant.tripplanner_domain_retried"
    # AA-1035 R2 (CIS 364, root ADR 0019 d4) — who looks after the tenant: a staff assignment set (added or its kind
    # changed) / removed (details: the staff id, the kind before / after; no name, no e-mail).
    ASSIGNMENT_SET = "tenant.assignment_set"
    ASSIGNMENT_REMOVED = "tenant.assignment_removed"
    # AA-1035 R2 slice 2 (root ADR 0019 d5) — a staff member started / ended a read-only "view as tenant" session
    # (details: session id, minutes, ticket reference, end reason; never the reason text, which stays in
    # shared.staff_view_as_session). Each request made in the session is a tenant.view_as_request row
    # (api/core/view_as.py AUDIT_ACTION_REQUEST, written by api/middleware/view_as.py).
    VIEW_AS_STARTED = "tenant.view_as_started"
    VIEW_AS_ENDED = "tenant.view_as_ended"
    # AA-1036 R3 (root ADR 0019 d7): the staff decision on a tenant's add-on request (shared.tenant_addon_request, CIS
    # 374); an approval attaches the plan through the tenant_provision saga (its own tenant.subscription_changed rows)
    ADDON_REQUEST_APPROVED = "tenant.addon_request_approved"
    ADDON_REQUEST_DECLINED = "tenant.addon_request_declined"
    # AA-1086 G2 (root ADR 0019 d16): an admin ended the tenant's pilot (is_pilot / pilot_ends_at cleared, the Dev pilot
    # slot is free again; services/tenant_account/pilot.py). details: reason, the end date it had, ended_early.
    PILOT_ENDED = "tenant.pilot_ended"
    # AA-1116 (option B, CIS 435): staff set the tenant's billing details (bill-to, currency, founding offer; the
    # PII-tagged bill-to fields are audited as set / changed / cleared with a short hash, never in clear) or a
    # subscription's commercial terms (interval, agreed price, price lock). details: before / after.
    BILLING_DETAILS_SET = "tenant.billing_details_set"
    # AA-1116 (S282 G5 / G11): the tenant's CRM agency was created and / or its first owner invited through the
    # crm.ops.v1 relay with the staff member's own token (services/tenant_account/crm_onboarding.py). details: steps,
    # ticket ref, the CRM status codes, owner_invite sent / pending / owner_present / not_sent (never the address).
    CRM_ONBOARDED = "tenant.crm_onboarded"
    SUBSCRIPTION_TERMS_SET = "tenant.subscription_terms_set"


class StaffViewAsAuditAction:
    """AA-1157 (root ADR 0019 d5 as amended) — an owner started / ended a read-only "view as a lower staff role"
    session (api/core/staff_view_as.py). No tenant (tenant_id NULL), resource ``staff_view_as_session`` / the session
    id. The start's details hold the viewer's role, the target role and the target role's FULL capability list; the
    end's the end reason and cause. Never the reason text (it stays in shared.staff_view_as_session). The refused
    writes of a session are the usual ``staff.request`` rows (status 403, ``details.view_as``)."""
    STARTED = "staff.view_as_started"
    ENDED = "staff.view_as_ended"


async def write_audit_log(
    conn, *, tenant_id: Optional[str], actor: str, action: str,
    resource_type: str, resource_id: str, details: Optional[dict[str, Any]] = None,
    actor_type: Optional[str] = None, http_method: Optional[str] = None, route: Optional[str] = None,
    status: Optional[int] = None,
) -> None:
    """INSERT one `acp_shared.audit_log` row. `tenant_id=None` (platform data, e.g. place cards)
    is stored as NULL.

    `conn` may be an asyncpg Connection OR a Pool — both expose a compatible `.execute()`
    (`Pool.execute()` acquires a connection internally), so a caller already holding a
    Connection inside its own `async with pool.acquire()` block reuses it (keeping the audit
    row in the same implicit unit of work as the real state change it's logging, matching the
    5 pre-existing call sites' own "write the log next to the thing it logs" shape); a caller
    with only a `Pool` in scope passes that directly.

    Deliberately NOT best-effort/swallowed here (unlike services/acp_shared/hitl_events.py's
    EventBridge publish, which catches and returns False) — a lost audit row is a silent,
    permanent gap in the Activity feed AA-557 mục 21 is waiting on, with no retry path; a lost
    EventBridge event at least has its own separate failure signal. A caller that must not let
    an audit-log failure break its primary action (this issue's tenant-login call site is the
    one case — see api/routers/auth.py) wraps this call in its own try/except instead of relying
    on this function to swallow errors silently for every caller.

    AA-884 (CIS 248): `actor_type` ('staff' / 'machine' for the request audit; the 021 values stay unused here),
    `http_method`, `route` and `status` describe a staff HTTP request (api/middleware/staff_audit.py); every other
    caller leaves them NULL. The chain columns are set by the table's BEFORE INSERT trigger, never by a caller; the
    trigger holds a transaction-scoped lock, so a caller inside a transaction writes its audit row last (QRY-4).
    """
    if actor_type is None and http_method is None and route is None and status is None:
        await conn.execute(
            """
            INSERT INTO acp_shared.audit_log
                (tenant_id, actor, action, resource_type, resource_id, details)
            VALUES ($1, $2, $3, $4, $5, $6::jsonb)
            """,
            str(tenant_id) if tenant_id is not None else None, actor, action, resource_type, str(resource_id),
            json.dumps(details or {}),
        )
        return
    await conn.execute(
        """
        INSERT INTO acp_shared.audit_log
            (tenant_id, actor, action, resource_type, resource_id, details,
             actor_type, http_method, route, status)
        VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7::acp_shared.audit_actor_type, $8, $9, $10)
        """,
        str(tenant_id) if tenant_id is not None else None, actor, action, resource_type, str(resource_id),
        json.dumps(details or {}), actor_type, http_method, route, status,
    )
