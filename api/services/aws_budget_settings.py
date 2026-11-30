"""AA-1197 item 4 (CIS 506) — the AWS budget and credit values of the Spend page and the money reports, as settings on
Platform › Settings (area "spend"). They replace the code constants and the worker env vars of api/services/cost_ops.py.

``cis.spend.aws_monthly_budgets_usd``: ``{account: USD a month}``, the AWS Budget of each ecosystem account (a mirror of
the AWS Budgets in AA-CIS-Infra; presentation only), default ``{"infra": 300, "llm_fallback": 100}``.
``cis.spend.aws_app_monthly_budgets_usd``: ``{app tag: USD a month}``, the per-App AWS Budgets on the App cost tag.
``cis.spend.aws_credits_usd``: ``{account: {"usd": remaining USD, "expires_on": "YYYY-MM-DD" (optional)}}``, the AWS
credits no API reads (set by hand), default ``{}``.

The account keys are the logical keys of the monthly bills (``shared/aws_client/cost_explorer.BILL_ACCOUNTS``: infra,
llm_fallback), never an AWS account ID; the readers return them under the Cost Explorer account keys the forecast and
the reports use (``acc2`` / ``acc3``). The registry's generic json check bounds the budget entries (0-100000);
:func:`value_problem` is the shape check named in api/services/settings_registry.shape_problem (allowed account keys,
tag names, the credit entry), and the readers skip an entry that breaks it. A settings read that fails serves the
compiled default (budgets) or no credit, never an error. The keys equal the CIS 506 seed
(tests/integration/test_aa1197_migration_506.py and the settings-lint reader check).

    def value_problem(key, value) -> str | None        why a value of one of the three keys breaks its shape
    def aws_budgets() -> dict[str, float]               {"acc2": 300.0, "acc3": 100.0} with the default
    def app_budgets() -> dict[str, float]               {"cis": 90.0, ...} with the default
    def credits() -> dict[str, dict]                    {"acc3": {"remaining_usd", "expires_on": date | None}}
"""
from __future__ import annotations

import math
import re
from datetime import date
from typing import Any, Callable, Optional

import structlog

logger = structlog.get_logger()

AWS_BUDGETS = "cis.spend.aws_monthly_budgets_usd"
APP_BUDGETS = "cis.spend.aws_app_monthly_budgets_usd"
CREDITS = "cis.spend.aws_credits_usd"
ALL = (AWS_BUDGETS, APP_BUDGETS, CREDITS)

# The logical accounts a budget or a credit may name -> the Cost Explorer account key of cost_ops / the reports
# (the same pairs as cost_explorer.BILL_ACCOUNTS). Only these two accounts have an AWS Budget and an AWS row in the
# forecast today; a new account joins here together with its forecast row.
ACCOUNT_KEYS = {"infra": "acc2", "llm_fallback": "acc3"}
MAX_APPS = 20                       # technical-constant: rows the report's per-App table prints (the seed says so)
USD_MAX = 100000.0                  # technical-constant: the bound the seed rows state for one amount
_APP_TAG = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
_CREDIT_FIELDS = frozenset({"usd", "expires_on"})
_UNTAGGED = "untagged"              # the report's row of spend with no App tag, never a budget key


def _amount_problem(label: str, value: Any) -> Optional[str]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return f'"{label}" must be a number'
    if not 0 <= float(value) <= USD_MAX:
        return f'"{label}" must be between 0 and {int(USD_MAX)}'
    return None


def _account_problem(name: Any) -> Optional[str]:
    if name not in ACCOUNT_KEYS:
        return f"account must be one of {sorted(ACCOUNT_KEYS)}"
    return None


def _app_problem(name: Any) -> Optional[str]:
    if not isinstance(name, str) or not _APP_TAG.match(name) or name == _UNTAGGED:
        return "app tag must be lower case (a-z, 0-9, _ or -, at most 40 characters) and not untagged"
    return None


def credit_problem(name: Any, entry: Any) -> Optional[str]:
    """Why one credit entry is unusable (None = fine)."""
    problem = _account_problem(name)
    if problem:
        return problem
    if not isinstance(entry, dict) or not set(entry) <= _CREDIT_FIELDS or "usd" not in entry:
        return f'"{name}" must be {{"usd": <remaining USD>}} with an optional "expires_on": "YYYY-MM-DD"'
    problem = _amount_problem(f"{name}.usd", entry["usd"])
    if problem:
        return problem
    expiry = entry.get("expires_on")
    if expiry is not None and _date(expiry) is None:
        return f'"{name}.expires_on" must be a date YYYY-MM-DD'
    return None


def _date(raw: Any) -> Optional[date]:
    if not isinstance(raw, str) or len(raw) != 10:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _budget_problem(value: Any, key_problem: Callable[[Any], Optional[str]], max_entries: int) -> Optional[str]:
    if not isinstance(value, dict):
        return "value must be an object {name: USD a month}"
    if len(value) > max_entries:
        return f"at most {max_entries} entries"
    for name, amount in value.items():
        problem = key_problem(name) or _amount_problem(str(name), amount)
        if problem:
            return problem
    return None


def value_problem(key: str, value: Any) -> Optional[str]:
    """The shape check of the three keys (settings_registry.shape_problem); None for any other key."""
    if key == AWS_BUDGETS:
        return _budget_problem(value, _account_problem, len(ACCOUNT_KEYS))
    if key == APP_BUDGETS:
        return _budget_problem(value, _app_problem, MAX_APPS)
    if key == CREDITS:
        if not isinstance(value, dict):
            return 'value must be an object {account: {"usd", "expires_on"}}'
        for name, entry in value.items():
            problem = credit_problem(name, entry)
            if problem:
                return problem
        return None
    return None


def _value(key: str) -> Any:
    """The value in force; the compiled default when the settings read fails (never raises)."""
    from shared import settings

    try:
        return settings.get(key)
    except Exception as e:  # noqa: BLE001 - a settings problem never fails the forecast or a report
        logger.warning("aws_budget_setting_unreadable", key=key, error=str(e)[:200])
        try:
            return settings.definition(key).default_value
        except Exception:  # noqa: BLE001
            return {}


def _amounts(key: str, key_problem: Callable[[Any], Optional[str]], rename: Callable[[str], str]) -> dict[str, float]:
    value = _value(key)
    if not isinstance(value, dict):
        logger.warning("aws_budget_setting_skipped", key=key, reason="not an object")
        return {}
    out: dict[str, float] = {}
    for name, amount in value.items():
        problem = key_problem(name) or _amount_problem(str(name), amount)
        if problem:
            logger.warning("aws_budget_setting_entry_skipped", key=key, reason=problem)
            continue
        out[rename(name)] = float(amount)
    return out


def aws_budgets() -> dict[str, float]:
    """The monthly AWS budget per Cost Explorer account key (``acc2`` / ``acc3``), from
    cis.spend.aws_monthly_budgets_usd. An account the setting leaves out has no budget."""
    return _amounts(AWS_BUDGETS, _account_problem, ACCOUNT_KEYS.__getitem__)


def app_budgets() -> dict[str, float]:
    """The monthly AWS budget per App tag, in the setting's order, from cis.spend.aws_app_monthly_budgets_usd."""
    return _amounts(APP_BUDGETS, _app_problem, str)


def credits() -> dict[str, dict[str, Any]]:
    """``{account key: {"remaining_usd": float, "expires_on": date | None}}`` from cis.spend.aws_credits_usd; ``{}``
    with the default. An entry that breaks the shape is skipped with a warning."""
    value = _value(CREDITS)
    if not isinstance(value, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for name, entry in value.items():
        problem = credit_problem(name, entry)
        if problem:
            logger.warning("aws_credit_setting_entry_skipped", reason=problem)
            continue
        out[ACCOUNT_KEYS[name]] = {"remaining_usd": float(entry["usd"]),
                                   "expires_on": _date(entry.get("expires_on"))}
    return out
