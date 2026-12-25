"""AA-1254 (S308; root ADR 0025 decision 4.6) — the readable label registry of the staff bell (shared.notifications).

Each event type a CIS writer puts on the bell gets a sentence a person reads ("AI spending passed a budget line", not
``spend_budget_alert``) and the page that handles it. ``GET /admin/notifications`` (api/routers/admin.py) sends both
(``title``, ``href``); the bell dropdown and the "View all" page (/admin/notifications) show them. An event type not in
the registry falls back to a sentence built from its words, never the raw key with dots and underscores
(tests/unit/test_aa1254_open_items.py checks every writer's event type has an entry).

The bell stays per app: no cross-app bell (decision 4.6).
"""
from __future__ import annotations

import re
from typing import Any, Optional

from api.services import budget_health
from shared.ops_checks import EVENT_TYPE_PREFIX as OPS_CHECK_PREFIX

# event type -> (label, page). Page: the CIS admin page that handles it (the frontend hides the link for a person who
# may not open that page).
LABELS: dict[str, tuple[str, Optional[str]]] = {
    # tours (services/notifications.py EventType)
    "tour.pipeline.completed": ("A tour finished the content pipeline", "/admin/master-content"),
    "tour.pipeline.failed": ("A tour failed in the content pipeline", "/admin/jobs"),
    "tour.brand_audit.flagged": ("The brand check flagged a tour", "/admin/review"),
    "tour.brand_audit.fixed": ("A tour flagged by the brand check was fixed", "/admin/review"),
    "tour.dedup.staged": ("A possible duplicate tour waits for review", "/admin/master-content"),
    "tour.dedup.promoted": ("A duplicate tour was promoted", "/admin/master-content"),
    "tour.source.trashed": ("A source tour was moved to the trash", "/admin/master-content"),
    "tour.source.restored": ("A source tour was restored", "/admin/master-content"),
    "tour.master.activated": ("A master tour was switched on", "/admin/master-content"),
    "tour.master.deactivated": ("A master tour was switched off", "/admin/master-content"),
    "tour.master.trashed": ("A master tour was moved to the trash", "/admin/master-content"),
    "tour.master.restored": ("A master tour was restored", "/admin/master-content"),
    "tour.discontinued": ("A tour is no longer sold to agencies", "/admin/master-content"),
    "tour.reinstated": ("A tour is sold to agencies again", "/admin/master-content"),
    "tour.pages_to_put_back": ("Agency pages of a returning tour can be put back", "/admin/tenants"),
    "tour.pages_to_review": ("Agency pages of a changed tour need a review", "/admin/tenants"),
    # AA-1442: a tour's facts changed and an agency's copy was not rewritten (its own edit, or the month's cap)
    "tour.copy_kept": ("An agency kept its own edited copy of a changed tour", "/admin/tenants"),
    "tour.copy_refresh_waits": ("An agency copy of a changed tour waits for a refresh", "/admin/tenants"),
    # tenants
    "tenant.cta.review_claim": ("An agency call to action mentions reviews or ratings", "/admin/tenant-qa/compliance"),
    "tenant.addon.requested": ("An agency asked for an add-on", "/admin/tenants"),
    "tenant.billing.overdue": ("An agency invoice is overdue", "/admin/tenants/plans"),
    "tenant.billing.suspended": ("An agency was suspended for an unpaid invoice", "/admin/tenants/plans"),
    "tenant.billing.restored": ("An agency was restored after payment", "/admin/tenants/plans"),
    "account.erasure_requested": ("An agency asked for its data to be erased", "/admin/tenants/data-erasure"),
    "ai.allowance_used": ("An agency used up its AI allowance", "/admin/tenants"),
    "tripplanner.ai_allowance_used": ("An agency used up its TripPlanner AI allowance", "/admin/tenants"),
    # AI gateway and providers
    "llm_circuit_open": ("An AI connection was paused after repeated errors", "/admin/ai-gateway"),
    "provider_circuit_open": ("A data provider was paused after repeated errors", "/admin/ai-gateway"),
    "platform.provider_credit.low": ("A provider's prepaid credit is running low", "/admin/ai-gateway"),
    "platform.jev_credit.low": ("Jev credit is running low", "/admin/ai-gateway"),
    "platform.jev_credit.exhausted": ("Jev credit is used up", "/admin/ai-gateway"),
    "platform.dfs_balance.low": ("DataForSEO balance is running low", "/admin/ai-gateway"),
    "llm_model_lifecycle": ("An AI model in use reaches its end of life soon", "/admin/ai-gateway"),
    "platform.llm_route.break_glass": ("An AI route was switched by the break-glass path", "/admin/ai-gateway"),
    "platform.llm_cost_reconcile.mismatch": ("AI cost records do not match the provider bill", "/admin/spend"),
    # spend
    "spend_budget_alert": ("AI spending passed a budget line", "/admin/spend"),
    "platform.tripplanner.spend_degraded": ("The TripPlanner spending check could not run fully", "/admin/spend"),
    # jobs, waves, places, writing memory
    "recompute_jev_held": ("A recompute is held above its Jev cap", "/admin/jobs"),
    "platform.retention.held": ("A data clean-up run was held for review", "/admin/jobs"),
    "platform.rerun_wave.incomplete": ("A rerun wave ended with tours left over", "/admin/jobs"),
    "platform.rerun_wave.paused": ("A rerun wave was paused", "/admin/jobs"),
    "place_dedupe_held": ("A place merge run was held: too many changes", "/admin/places"),
    # Review Queue (AA-1368: shown only to the reviewer it names)
    "review.assignment.reminder": ("Tours wait for your review", "/admin/review?assignee=me"),
    "writing_memory_rollback": ("A writing memory release was rolled back", "/admin/lab/writing-memory"),
}

# Families whose sentence comes from the payload (an ops check's own title) and whose page is fixed.
PREFIX_PAGES: tuple[tuple[str, str, str], ...] = (
    (OPS_CHECK_PREFIX, "An ops check needs attention", "/admin/overview"),
    ("platform.ops_status.", "A platform status change", "/admin/overview"),
)


def _words(event_type: str) -> str:
    """A sentence from an unknown key's words ("some.new_event" -> "Some new event"), never the raw key."""
    words = " ".join(p for p in event_type.replace(".", " ").replace("_", " ").split() if p)
    return (words[:1].upper() + words[1:]) if words else "Notification"


def label_and_page(event_type: str, payload: Optional[dict[str, Any]] = None,
                   notice_id: Optional[int] = None) -> tuple[str, Optional[str]]:
    """The readable label and the handling page of one bell row (AA-1310: a budget bell opens its own budget line)."""
    label, page = _label_and_page(event_type, payload or {})
    return label, budget_health.bell_href(event_type, payload, notice_id) or page


def _label_and_page(event_type: str, payload: dict[str, Any]) -> tuple[str, Optional[str]]:
    for prefix, default, page in PREFIX_PAGES:
        if event_type.startswith(prefix):
            title = payload.get("title")
            return (str(title).strip() if isinstance(title, str) and title.strip() else default), page
    if event_type in LABELS:
        return LABELS[event_type]
    return _words(event_type), None


# AA-1254 (S309 UAT F5): a bell message names a threshold by its setting key ("cis.ops.reply_cut_alert_pct", the
# ops check texts of shared/ops_checks.py, read by the e-mail too); the bell shows the setting's own label instead, the
# words Platform › Settings shows for it. A key the compiled defaults do not know stays as written.
_SETTING_KEY = re.compile(r"(?<![\w.-])(?:cis|booking|crm|tripplanner)(?:\.[a-z0-9_]+){2,}(?![\w-])")


def _setting_label(match: "re.Match[str]") -> str:
    from shared import settings

    key = match.group(0)
    try:
        label = settings.definition(key).label
    except KeyError:
        return key
    return f'the setting "{label}"' if label else key


def plain_message(text: Any) -> str:
    """The bell message with each known setting key replaced by its label (Platform › Settings)."""
    if not isinstance(text, str) or not text:
        return text if isinstance(text, str) else ""
    return _SETTING_KEY.sub(_setting_label, text)
