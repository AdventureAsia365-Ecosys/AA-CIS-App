"""AA-1197 slice 3 (CIS 503, 507) — the settings of the monthly cost statement on Platform › Settings (area "spend").

``cis.spend.fixed_plan_costs_usd``: the fixed monthly subscriptions no call ledger records, ``{plan name: {"usd": USD
per month, "from": "YYYY-MM", "to": "YYYY-MM" (optional, inclusive)}}``, default ``{}``. The statement
(api/services/cost_statement.py) adds each plan as a row with basis "Fixed plan" in the months of its window only.
The registry's generic json check accepts any object for this key (its entries are objects, so it has no min / max);
:func:`value_problem` is its shape check, named in api/services/settings_registry.shape_problem (a proposal and an
approval are refused with its reason), and the reader skips an entry that breaks it. The key equals the CIS 503 seed
(tests/integration/test_aa1197_migration_503.py and the settings-lint reader check).

``cis.spend.statement_cover_tolerance_usd`` (0-100, default 1) and ``cis.spend.statement_cover_tolerance_share`` (0-1,
default 0.2), CIS 507: an account's stored AWS bill covers the Bedrock spend the ledger says it served unless the ledger
exceeds the bill by more than max(USD, share x bill) (cost_statement.covered_by_bill). ``COVER_TOLERANCE_USD`` /
``COVER_TOLERANCE_SHARE`` are only their compiled fallback, served while the registry cannot answer or holds a value
outside the bounds.

    def value_problem(value) -> str | None                        why a value breaks the shape (None = fine)
    def fixed_plans(month) -> tuple[list[(name, usd)], list[str]] the plans of a month, and the entries skipped
    def cover_tolerance() -> tuple[Decimal, Decimal]              the coverage tolerance in force (USD, share)
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

FIXED_PLANS = "cis.spend.fixed_plan_costs_usd"
COVER_USD = "cis.spend.statement_cover_tolerance_usd"
COVER_SHARE = "cis.spend.statement_cover_tolerance_share"
ALL = (FIXED_PLANS, COVER_USD, COVER_SHARE)
KEY = FIXED_PLANS

# Compiled fallbacks of the two coverage settings (the CIS 507 seed; the S299 live-check constants they replace).
COVER_TOLERANCE_USD = Decimal("1")       # technical-constant: compiled fallback of the USD setting
COVER_TOLERANCE_SHARE = Decimal("0.2")   # technical-constant: compiled fallback of the share setting
_COVER_BOUNDS = {COVER_USD: (Decimal(0), Decimal(100)), COVER_SHARE: (Decimal(0), Decimal(1))}
_COVER_FALLBACK = {COVER_USD: COVER_TOLERANCE_USD, COVER_SHARE: COVER_TOLERANCE_SHARE}

MAX_PLANS = 50          # technical-constant: rows a statement prints (the seed's description says so)
NAME_MAX_CHARS = 80     # technical-constant: the longest plan name a statement row prints
USD_MAX = Decimal("100000")  # technical-constant: the bound the seed's description states for one plan a month
_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_FIELDS = frozenset({"usd", "from", "to"})


def _name(raw: Any) -> str:
    return " ".join(str(raw).split())


def entry_problem(name: Any, entry: Any) -> Optional[str]:
    """Why one plan entry is unusable (None = fine)."""
    label = _name(name)
    if not label or len(label) > NAME_MAX_CHARS:
        return f"plan name must be 1-{NAME_MAX_CHARS} characters"
    if not isinstance(entry, dict) or not set(entry) <= _FIELDS or "usd" not in entry or "from" not in entry:
        return f'"{label}" must be {{"usd": <USD per month>, "from": "YYYY-MM"}} with an optional "to"'
    usd = entry["usd"]
    if isinstance(usd, bool) or not isinstance(usd, (int, float)):
        return f'"{label}": usd must be a number'
    try:
        amount = Decimal(str(usd))
    except InvalidOperation:
        return f'"{label}": usd must be a number'
    if not amount.is_finite() or not Decimal(0) <= amount <= USD_MAX:
        return f'"{label}": usd must be between 0 and {USD_MAX}'
    first, last = entry["from"], entry.get("to")
    if not isinstance(first, str) or not _MONTH.match(first):
        return f'"{label}": from must be a month YYYY-MM'
    if last is not None and (not isinstance(last, str) or not _MONTH.match(last) or last < first):
        return f'"{label}": to must be a month YYYY-MM, not before from'
    return None


def value_problem(value: Any) -> Optional[str]:
    """The shape check of the setting (settings_registry.shape_problem): an object of at most ``MAX_PLANS`` valid
    entries with distinct names."""
    if not isinstance(value, dict):
        return "value must be an object {plan name: {usd, from, to}}"
    if len(value) > MAX_PLANS:
        return f"at most {MAX_PLANS} plans"
    names = [_name(n).lower() for n in value]
    if len(set(names)) != len(names):
        return "plan names must differ"
    for name, entry in value.items():
        problem = entry_problem(name, entry)
        if problem:
            return problem
    return None


def _value() -> Any:
    try:
        from shared import settings
        return settings.get(FIXED_PLANS)
    except Exception:  # noqa: BLE001 — a settings problem never fails the statement: no fixed plan row
        return {}


def _cover(key: str) -> Decimal:
    """One coverage setting in force as a Decimal; its compiled fallback when the registry cannot answer or the value
    is not a number within the seed's bounds."""
    try:
        from shared import settings
        v = settings.get(key)
    except Exception:  # noqa: BLE001 — a settings problem never fails the statement: the seeded default applies
        return _COVER_FALLBACK[key]
    if isinstance(v, bool) or not isinstance(v, (int, float, Decimal)):
        return _COVER_FALLBACK[key]
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        return _COVER_FALLBACK[key]
    lo, hi = _COVER_BOUNDS[key]
    return d if d.is_finite() and lo <= d <= hi else _COVER_FALLBACK[key]


def cover_tolerance() -> tuple[Decimal, Decimal]:
    """(USD, share of the bill) of the bill coverage rule in force (cost_statement.covered_by_bill)."""
    return _cover(COVER_USD), _cover(COVER_SHARE)


def fixed_plans(month: date) -> tuple[list[tuple[str, Decimal]], list[str]]:
    """The plans whose window holds ``month`` as ``[(name, usd per month)]`` in name order, and the reasons of the
    entries skipped because they break the shape (the registry refuses them; this is the reader's own guard)."""
    value = _value()
    if not isinstance(value, dict):
        return [], ([] if value in (None, {}) else ["the fixed plans setting is not an object"])
    wanted = month.strftime("%Y-%m")
    plans: list[tuple[str, Decimal]] = []
    skipped: list[str] = []
    for name, entry in list(value.items())[:MAX_PLANS]:
        problem = entry_problem(name, entry)
        if problem:
            skipped.append(problem)
            continue
        if entry["from"] <= wanted and (entry.get("to") is None or wanted <= entry["to"]):
            plans.append((_name(name), Decimal(str(entry["usd"]))))
    return sorted(plans, key=lambda p: p[0].lower()), skipped
