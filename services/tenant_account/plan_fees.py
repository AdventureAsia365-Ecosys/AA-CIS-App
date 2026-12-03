"""AA-1370 (CIS 520) — launch pricing: whether agencies pay their plan fees.

One administrator-edited key, ``cis.billing.plan_fees_mode`` (Platform › Settings, area billing, maker-checker,
audited; business owner 02/12/2026): ``reference_only`` (the default) = every tenant that is not ``internal`` uses the
products free and the plan list stays a reference price; ``charge`` = the list is billed as before (a pilot stays free
while ``cis.billing.pilot_free`` is on). The readers:

* the quote (:mod:`services.tenant_account.quote`): the totals are 0 and ``launch_free`` is true, the lines keep the
  list (Tenant 360 and the agency's Content studio Billing card read the same quote);
* the trial end (:mod:`services.tenant_account.lifecycle`): an ended trial becomes ``active``, never ``past_due``;
* the billing tick (:mod:`services.tenant_account.billing`): a ``past_due`` subscription comes back to ``active`` when
  Booking reports ``ok`` (no overdue invoice with a balance: a zero-total period never counts);
* Booking reads the same value through ``catalog.v_tenant_billing_v1.bill_free`` / ``bill_free_reason`` (CIS 520).

AI budgets, plan limits, overrides and the trial AI share never read this key (``shared/cost_guard.py``, resolver 437).
A build whose compiled defaults do not know the key yet (CIS 520 not merged) reads ``charge``: the 444 rule, never a
silent free period.
"""
from __future__ import annotations

from typing import Any, Optional

from services.tenant_account import pricing_settings as ps
from shared import settings

CHARGE = "charge"
REFERENCE_ONLY = "reference_only"
# technical-constant: the tenant kind of AA itself (CIS 354 CHECK value), never billed and outside the launch rule
INTERNAL = "internal"


def mode() -> str:
    """The plan fees mode in force (sync: the reader's last snapshot)."""
    try:
        return str(settings.get(ps.PLAN_FEES_MODE))
    except KeyError:
        return CHARGE


async def amode() -> str:
    """The plan fees mode in force (async: refreshed when the snapshot is older than the key's cache window)."""
    try:
        return str(await settings.aget(ps.PLAN_FEES_MODE))
    except KeyError:
        return CHARGE


def reference_only(value: Optional[Any]) -> bool:
    return value == REFERENCE_ONLY


def launch_free(kind: Optional[str], value: Optional[Any]) -> bool:
    """A tenant of ``kind`` uses the products free under the mode ``value`` (pure; the CIS 520 view's launch rule)."""
    return reference_only(value) and kind is not None and kind != INTERNAL
