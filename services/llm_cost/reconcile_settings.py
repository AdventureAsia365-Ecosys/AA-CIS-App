"""AA-1279 (S305; root ecosystem audit S300 section 7.1, risk 8, decision D6; CIS 524) — the policy values of the
nightly LLM cost reconciliation (services/llm_cost/reconcile.py) as settings on Platform › Settings (area "spend"; tech
lead S279: a threshold, limit or policy value is a setting, never a code literal or an env var alone).

``cis.spend.llm_reconcile_tolerance_pct``: a day is ``ok`` while the gap between the ledger and the provider's figure
is at most this percent of the provider's figure. ``cis.spend.llm_reconcile_noise_floor_usd``: a gap below this many
USD is never a mismatch by percent (Cost Explorer and vendor reports round tiny amounts). ``cis.spend.llm_reconcile_
ratio_limit`` / ``cis.spend.llm_reconcile_ratio_floor_usd``: below the noise floor a day is still a mismatch when one
figure is at least ``ratio_limit`` times the other and the gap is at least ``ratio_floor_usd`` (a small day many times
off). Before CIS 524 the rule was ``|gap| <= max(0.05 USD, 5 %)``: every small day passed, a day 1,924 % off included.
``cis.spend.llm_reconcile_nightly_days``: how many complete UTC days the nightly run re-checks (Cost Explorer revises
recent days, and a day read while an account changed payer must be read again later).
``cis.spend.llm_reconcile_billing_view_changes``: the connections whose AWS account changed payer, ``{connection_key: {"changed_on": "YYYY-MM-DD", "trust_after_days": N}}``:
a Cost Explorer fetch taken on or after ``changed_on`` is not used for a day before it, except a fetch taken
``trust_after_days`` or more days after the change (left out: never; the account's own view lost those days).

The keys equal the CIS 524 seed (tests/integration/test_aa1279_migration_524.py and the settings-lint reader check).
:func:`value_problem` is the shape check of the view-change key, named in api/services/settings_registry.shape_problem;
:func:`parse_view_changes` is the reader's parse (an entry that breaks the shape is skipped, never an error). Pure: no
settings read happens here (the reader is services/llm_cost/reconcile.py ``read_policy``).
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Optional

TOLERANCE_PCT = "cis.spend.llm_reconcile_tolerance_pct"
NOISE_FLOOR_USD = "cis.spend.llm_reconcile_noise_floor_usd"
RATIO_LIMIT = "cis.spend.llm_reconcile_ratio_limit"
RATIO_FLOOR_USD = "cis.spend.llm_reconcile_ratio_floor_usd"
NIGHTLY_DAYS = "cis.spend.llm_reconcile_nightly_days"
VIEW_CHANGES = "cis.spend.llm_reconcile_billing_view_changes"

ALL = (TOLERANCE_PCT, NOISE_FLOOR_USD, RATIO_LIMIT, RATIO_FLOOR_USD, NIGHTLY_DAYS, VIEW_CHANGES)

_KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")      # an llm_provider_connection key
_FIELDS = frozenset({"changed_on", "trust_after_days"})
MAX_ENTRIES = 20                                      # technical-constant: connections one value may name
TRUST_AFTER_DAYS_MAX = 365                            # technical-constant: the bound the seed row states


def _entry_problem(name: Any, entry: Any) -> Optional[str]:
    if not isinstance(name, str) or not _KEY.match(name):
        return f"{name!r} is not a connection key (a-z, 0-9 and -, at most 63 characters)"
    if not isinstance(entry, dict) or not set(entry) <= _FIELDS or "changed_on" not in entry:
        return f'"{name}" must be {{"changed_on": "YYYY-MM-DD"}} with an optional "trust_after_days": <days>'
    try:
        date.fromisoformat(str(entry["changed_on"]))
    except ValueError:
        return f'"{name}.changed_on" must be a date YYYY-MM-DD'
    if not isinstance(entry["changed_on"], str):
        return f'"{name}.changed_on" must be a date YYYY-MM-DD'
    days = entry.get("trust_after_days")
    if days is not None and (isinstance(days, bool) or not isinstance(days, int)
                             or not 0 <= days <= TRUST_AFTER_DAYS_MAX):
        return f'"{name}.trust_after_days" must be a whole number of days from 0 to {TRUST_AFTER_DAYS_MAX}'
    return None


def value_problem(value: Any) -> Optional[str]:
    """Why a value of the view-change key breaks its shape (None = fine)."""
    if not isinstance(value, dict):
        return "value must be a JSON object {connection key: {\"changed_on\": \"YYYY-MM-DD\"}}"
    if len(value) > MAX_ENTRIES:
        return f"at most {MAX_ENTRIES} connections"
    for name, entry in value.items():
        problem = _entry_problem(name, entry)
        if problem:
            return problem
    return None


def parse_view_changes(value: Any) -> dict[str, tuple[date, Optional[int]]]:
    """{connection_key: (changed_on, trust_after_days or None)} of a stored value; entries that break the shape are
    skipped (a bad entry never stops the reconciliation)."""
    if not isinstance(value, dict):
        return {}
    out: dict[str, tuple[date, Optional[int]]] = {}
    for name, entry in value.items():
        if _entry_problem(name, entry) is None:
            out[name] = (date.fromisoformat(entry["changed_on"]), entry.get("trust_after_days"))
    return out
