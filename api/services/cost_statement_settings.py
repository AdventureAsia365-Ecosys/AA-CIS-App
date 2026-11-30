"""AA-1197 slice 3 (CIS 503) — the setting of the monthly cost statement on Platform › Settings (area "spend").

``cis.spend.fixed_plan_costs_usd``: the fixed monthly subscriptions no call ledger records, ``{plan name: {"usd": USD
per month, "from": "YYYY-MM", "to": "YYYY-MM" (optional, inclusive)}}``, default ``{}``. The statement
(api/services/cost_statement.py) adds each plan as a row with basis "Fixed plan" in the months of its window only.
The registry's generic json check accepts any object for this key (its entries are objects, so it has no min / max);
:func:`value_problem` is its shape check, named in api/services/settings_registry.shape_problem (a proposal and an
approval are refused with its reason), and the reader skips an entry that breaks it. The key equals the CIS 503 seed
(tests/integration/test_aa1197_migration_503.py and the settings-lint reader check).

    def value_problem(value) -> str | None                        why a value breaks the shape (None = fine)
    def fixed_plans(month) -> tuple[list[(name, usd)], list[str]] the plans of a month, and the entries skipped
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

FIXED_PLANS = "cis.spend.fixed_plan_costs_usd"
ALL = (FIXED_PLANS,)
KEY = FIXED_PLANS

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
