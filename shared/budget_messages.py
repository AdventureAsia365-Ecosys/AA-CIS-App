"""Texts of the budget bells of ``shared/cost_guard.py`` (AA-1310: split out of it). Pure: figures in, text out."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from shared.cost_guard import ConnectionBudget


def connection_budget_message(b: ConnectionBudget, now: Optional[datetime] = None) -> str:
    """The bell text. It names the month (UTC): the bell is read after the month rolled over too (AA-1310)."""
    pct = b.used_pct
    month = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%B %Y")
    pct_text = f"{pct:.0f}%" if pct is not None else "all"
    if b.stops:
        return (f"LLM connection {b.connection_key}: spend in {month} (UTC) ${b.month_spent_usd:.2f} reached the "
                f"${b.monthly_budget_usd:.2f} monthly budget; the gateway leaves it out of every route until the "
                "budget is raised or the month ends.")
    return (f"LLM connection {b.connection_key}: spend in {month} (UTC) ${b.month_spent_usd:.2f} is {pct_text} of the "
            f"${b.monthly_budget_usd:.2f} monthly budget"
            + (" (alert only: calls go on)." if b.reached else "."))
