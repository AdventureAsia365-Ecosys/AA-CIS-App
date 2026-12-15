"""AA-1425 (S313 lessons guard; lesson S283, #1551): an integration test reads one clock, so no module-level ``now()``.

A ``NOW = datetime.now(timezone.utc)`` at the top of an integration module is taken when pytest imports the file,
minutes before its tests run on a loaded shard, while the rows and the code under test use the database's ``now()``: a
window or a day boundary then falls between the two clocks (the nightly run across 00:00 UTC went red). Read the time inside
the test, best from the database (``SELECT now()``), or use a fixed date.

This parses ``tests/integration/*.py`` (AST only) and refuses a module- or class-level assignment whose value calls
``datetime.now()``, ``datetime.utcnow()``, ``datetime.today()`` or ``date.today()``. ``GRANDFATHERED`` holds the
modules that did it when the guard was written; it only shrinks.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INTEGRATION = ROOT / "tests" / "integration"
CLOCK_CALLS = {("datetime", "now"), ("datetime", "utcnow"), ("datetime", "today"), ("date", "today")}

GRANDFATHERED: frozenset[str] = frozenset({
    "test_aa1025_h1b_spend_check_db.py",
    "test_aa1173_compliance_exceptions.py",
    "test_aa1281_weekly_eval_sql.py",
    "test_aa1368_review_assignment.py",
    "test_aa1404_policy_reword.py",
    "test_aa1409_review_expire.py",
    "test_aa1410_daily_cap_ledger.py",
    "test_aa858_ops_activity.py",
    "test_aa900_eval_run_report_sql.py",
})


def _clock_call(node: ast.AST, aliases: dict[str, str]) -> bool:
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
        return False
    owner = node.func.value            # datetime.now() / dt.datetime.now() / date.today()
    name = owner.attr if isinstance(owner, ast.Attribute) else getattr(owner, "id", "")
    return (aliases.get(name, name), node.func.attr) in CLOCK_CALLS


def _eager(node: ast.AST):
    """The nodes evaluated with the statement (not the body of a lambda)."""
    if isinstance(node, ast.Lambda):
        return
    yield node
    for child in ast.iter_child_nodes(node):
        yield from _eager(child)


def findings(source: str, name: str = "test_x.py") -> list[str]:
    tree = ast.parse(source)
    aliases = {a.asname: a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "datetime"
               for a in n.names if a.asname}
    bodies = [tree.body] + [c.body for c in tree.body if isinstance(c, ast.ClassDef)]
    return [f"{name}:{s.lineno}" for body in bodies for s in body
            if isinstance(s, (ast.Assign, ast.AnnAssign)) and s.value is not None
            and any(_clock_call(n, aliases) for n in _eager(s.value))]


def test_no_integration_module_reads_the_clock_at_import():
    found = {p.name: hits for p in sorted(INTEGRATION.glob("*.py"))
             if (hits := findings(p.read_text(encoding="utf-8"), p.name))}
    new = [h for name, hits in found.items() if name not in GRANDFATHERED for h in hits]
    assert not new, f"module-level now() / today(): read the time inside the test (SELECT now()): {new}"
    stale = sorted(GRANDFATHERED - set(found))
    assert not stale, f"fixed: drop from GRANDFATHERED: {stale}"


@pytest.mark.parametrize("source", [
    "from datetime import date\nTODAY = date.today()\n",
    "from datetime import datetime, timedelta, timezone\nSINCE = datetime.now(timezone.utc) - timedelta(days=1)\n",
    "import datetime as dt\nNOW: dt.datetime = dt.datetime.utcnow()\n",
    "from datetime import datetime as D\nclass TestX:\n    NOW = D.now()\n",
])
def test_refuses_a_module_level_clock_read(source):
    assert len(findings(source)) == 1


@pytest.mark.parametrize("source", [
    "from datetime import date\ndef test_x():\n    today = date.today()\n",
    "from datetime import datetime, timezone\nNOW = datetime(2026, 10, 30, tzinfo=timezone.utc)\n",
    "async def test_x(conn):\n    now = await conn.fetchval('SELECT now()')\n",
    "from datetime import datetime\nclock = lambda: datetime.now()\n",
])
def test_passes_a_clock_read_inside_the_test_or_a_fixed_date(source):
    assert findings(source) == []
