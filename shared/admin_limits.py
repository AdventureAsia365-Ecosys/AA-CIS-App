"""AA-1255 — the policy limits the CIS admin pages share, in one place: the settings, their readers and the checks.

A page never carries a number of its own: it reads the values in force from ``GET /admin/page-limits``
(api/routers/admin_page_limits.py) or from the answer of its own API, and the API refuses with the same value. The
settings are the CIS NEXT_cis seed (Platform › Settings), with the numbers that were in the code as defaults.

Two reason lengths for every form, never one per form:

- ``cis.platform.reason_min_chars``: an ordinary reason (a tour edit, a SKU change, a rejection, a view-as session);
- ``cis.platform.reason_high_impact_min_chars``: a change with a wide or security effect (a setting, a connection
  budget, a staff sign-in reset, a break-glass route change, a compliance exception or review).

Neither can go under what the tables accept (3 and 20): that floor is the setting's ``min_value``, checked when a value
is saved and again when it is read (``shared.settings``: a stored value out of bounds is ignored). The longest reason
stays with each column's CHECK.

``settings.get`` serves the last snapshot (the API refreshes it in the background) and the compiled default without
one, so the checks run inside a request model too: :data:`OrdinaryReason` and :data:`HighImpactReason` are strings that
refuse a shorter text with a sentence naming the limit.
"""
from __future__ import annotations

from typing import Annotated, Any, Optional

from pydantic import AfterValidator

from shared import settings

REASON_MIN_KEY = "cis.platform.reason_min_chars"
REASON_HIGH_IMPACT_MIN_KEY = "cis.platform.reason_high_impact_min_chars"
VIEW_AS_MAX_MINUTES_KEY = "cis.tenant.view_as_max_minutes"
VIEW_AS_DEFAULT_MINUTES_KEY = "cis.tenant.view_as_default_minutes"
ALERT_RECIPIENTS_MAX_KEY = "cis.ops.alert_recipients_max"
ALERT_ADDS_PER_DAY_KEY = "cis.ops.alert_recipient_adds_per_day"
USAGE_ERROR_RED_PCT_KEY = "cis.ops.usage_error_rate_red_pct"
CRM_PASS_MAX_MINUTES_KEY = "cis.ops.crm_catalog_pass_max_minutes"
DEMAND_AGE_MAX_DAYS_KEY = "cis.seo.demand_age_max_days"
BATCH_CAP_MAX_USD_KEY = "cis.spend.batch_cap_max_usd"
CONNECTION_ALERT_PCT_KEY = "cis.spend.connection_alert_pct_default"
PROVIDER_ERROR_WARN_PCT_KEY = "cis.ops.provider_error_rate_warn_pct"
PROVIDER_ERROR_RED_PCT_KEY = "cis.ops.provider_error_rate_red_pct"
QUOTA_WARN_PCT_KEY = "cis.tenant.api_quota_warn_pct"
QUOTA_RED_PCT_KEY = "cis.tenant.api_quota_red_pct"

KEYS: tuple[str, ...] = (REASON_MIN_KEY, REASON_HIGH_IMPACT_MIN_KEY, VIEW_AS_MAX_MINUTES_KEY,
                         VIEW_AS_DEFAULT_MINUTES_KEY, ALERT_RECIPIENTS_MAX_KEY, ALERT_ADDS_PER_DAY_KEY,
                         USAGE_ERROR_RED_PCT_KEY, CRM_PASS_MAX_MINUTES_KEY, DEMAND_AGE_MAX_DAYS_KEY,
                         BATCH_CAP_MAX_USD_KEY, CONNECTION_ALERT_PCT_KEY, PROVIDER_ERROR_WARN_PCT_KEY,
                         PROVIDER_ERROR_RED_PCT_KEY, QUOTA_WARN_PCT_KEY, QUOTA_RED_PCT_KEY)

SETTING_REASON_FLOOR = 20  # technical-constant: CHECK setting_value_reason_chk (CIS 407)


# ── reasons ──────────────────────────────────────────────────────────────────────────────────────────────────────

def reason_min() -> int:
    """The fewest characters of an ordinary reason."""
    return int(settings.get(REASON_MIN_KEY))


def high_impact_reason_min() -> int:
    """The fewest characters of a high-impact reason, never fewer than an ordinary one asks for."""
    return max(reason_min(), int(settings.get(REASON_HIGH_IMPACT_MIN_KEY)))


def setting_reason_min(by_system: bool) -> int:
    """The fewest characters of the reason of a setting change: a person's follows the high-impact setting, a sentence
    the code writes itself (nobody could make it longer) only the CHECK of shared.setting_value.reason."""
    return SETTING_REASON_FLOOR if by_system else high_impact_reason_min()


def reason_too_short(reason: Any) -> bool:
    """Is this ordinary reason (spaces around it not counted) missing or under the limit?"""
    return not isinstance(reason, str) or len(reason.strip()) < reason_min()


def _check(reason: Optional[str], least: int) -> Optional[str]:
    if reason is not None and len(reason.strip()) < least:
        raise ValueError(f"Give a reason of at least {least} characters")
    return reason


OrdinaryReason = Annotated[str, AfterValidator(lambda v: _check(v, reason_min()))]
HighImpactReason = Annotated[str, AfterValidator(lambda v: _check(v, high_impact_reason_min()))]


# ── view-as ──────────────────────────────────────────────────────────────────────────────────────────────────────

def view_as_max_minutes() -> int:
    """The longest view-as session a person may start (the table's own CHECK stays 60 minutes)."""
    return int(settings.get(VIEW_AS_MAX_MINUTES_KEY))


def view_as_default_minutes() -> int:
    """The length of a view-as session when nobody picks one, never above the longest."""
    return min(view_as_max_minutes(), int(settings.get(VIEW_AS_DEFAULT_MINUTES_KEY)))


# ── Platform › Alerts, Usage, Data coverage ──────────────────────────────────────────────────────────────────────

def alert_recipients_max() -> int:
    """The most alert recipients (pending and confirmed) kept on Platform › Alerts."""
    return int(settings.get(ALERT_RECIPIENTS_MAX_KEY))


def alert_adds_per_day() -> int:
    """The most recipients added in 24 hours, all addresses together."""
    return int(settings.get(ALERT_ADDS_PER_DAY_KEY))


def usage_error_red_pct() -> float:
    """The error rate, in percent, above which Usage shows it red."""
    return float(settings.get(USAGE_ERROR_RED_PCT_KEY))


def crm_pass_max_minutes() -> int:
    """The oldest the partner CRM's last full catalogue pass may be."""
    return int(settings.get(CRM_PASS_MAX_MINUTES_KEY))


def demand_age_max_days() -> int:
    """The oldest the search demand of a ranking market may be."""
    return int(settings.get(DEMAND_AGE_MAX_DAYS_KEY))


# ── AI gateway, partner quota ────────────────────────────────────────────────────────────────────────────────────

def batch_cap_max_usd() -> float:
    """The highest cost cap one gateway batch may carry (checked at the request and again before the batch is sent)."""
    return float(settings.get(BATCH_CAP_MAX_USD_KEY))


def _check_batch_cap(cap: float) -> float:
    if cap > (most := batch_cap_max_usd()):
        raise ValueError(f"The cost cap of one batch is at most {most:g} USD: send two batches")
    return cap


BatchCapUsd = Annotated[float, AfterValidator(_check_batch_cap)]


def connection_alert_pct_default() -> int:
    """The share of its monthly budget at which an LLM connection without a policy row of its own alerts."""
    return int(settings.get(CONNECTION_ALERT_PCT_KEY))


def provider_error_levels() -> dict[str, float]:
    """The error rates, in percent, from which AI gateway › Providers marks a provider amber and red."""
    red = float(settings.get(PROVIDER_ERROR_RED_PCT_KEY))
    return {"warn_pct": min(red, float(settings.get(PROVIDER_ERROR_WARN_PCT_KEY))), "red_pct": red}


def api_quota_levels() -> dict[str, float]:
    """The shares of its monthly API calls, in percent, above which a partner's quota is shown amber and red."""
    red = float(settings.get(QUOTA_RED_PCT_KEY))
    return {"warn_pct": min(red, float(settings.get(QUOTA_WARN_PCT_KEY))), "red_pct": red}
