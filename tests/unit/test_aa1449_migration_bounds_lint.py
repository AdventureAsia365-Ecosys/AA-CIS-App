"""CI guard: a numeric bound in a table CHECK is technical, said so, and never below its setting (AA-1449 part c, S317).

Tech lead rule S279: a business value (a notice period, a window, an amount) is an admin-editable setting (Platform >
Settings). A table CHECK that bounds such a column with a number can silently overrule the setting (AA-Booking bk-055
bounded a season range at 366 days below a longer range parameter; bk-102 made it a technical bound of ten years).
This file scans ``api/migrations/*.sql``:

1. **A bound needs its reason.** A number other than 0 in a ``CHECK (...)`` that bounds a column named like a day /
   hour / time span / amount / percent (:data:`COLUMN_WORDS`: ``notice_days``, ``hold_hours``, ``amount``, ...) or a
   date difference (``date_to - date_from <= 366``) is a finding (a lower bound of 1 and a percent bound of 1 or 100,
   the whole range, are not). It fails unless the CHECK carries ``-- technical-bound: <reason>`` (on a line of the
   CHECK or the comment line right above it), or it is in ``snapshots/aa1449_migration_bounds_baseline.json``
   (``<file>:<column> <op> <number>`` -> count of the files on 20/12/2026; applied files never change, so it only
   shrinks).
2. **The bound stays outside its setting.** When the marker names the governing setting (``-- technical-bound:
   <reason>; setting <key>``), or a setting's last key part is named like the column (``<column>``,
   ``<column>_max``, ``max_<column>``), the setting's maximum (``shared/settings/compiled_defaults.json``),
   converted to the column's unit (days, hours, ... ; a year counts 366 days, a month 31), must not be above an
   upper bound, and its minimum not below a lower bound.

No DB. Rewrite the baseline only to remove entries: ``python -m tests.unit.test_aa1449_migration_bounds_lint`` (from
the repo root). CI: "Settings Lint" runs this file as part of its check; "Unit Tests" runs it too.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
MIGRATIONS = REPO / "api" / "migrations"
DEFAULTS = REPO / "shared" / "settings" / "compiled_defaults.json"
BASELINE = Path(__file__).resolve().parent / "snapshots" / "aa1449_migration_bounds_baseline.json"
MARK = "technical-bound:"
COLUMN_WORDS = frozenset(
    {"day", "days", "hour", "hours", "minute", "minutes", "weeks", "months", "years", "amount", "pct", "percent", "usd"}
)
PERCENT_WORDS = frozenset({"pct", "percent"})
# Minutes per unit, to compare a parameter in years with a column in days (a year counts 366 days, a month 31).
MINUTES = {"minutes": 1, "hours": 60, "days": 1440, "weeks": 10080, "months": 44640, "years": 527040}
UNIT_OF_WORD = {"minute": "minutes", "hour": "hours", "day": "days"} | {u: u for u in MINUTES}
FLIP = {"<": ">", "<=": ">=", ">": "<", ">=": "<="}

NUM = r"-?\d+(?:\.\d+)?"
OPERAND = r"\(?\s*'?(?P<col>[a-z_]\w*(?:\.[a-z_]\w*)?)'?\s*\)?(?:::\w+)?"
RIGHT = re.compile(OPERAND + r"\s*(?P<op><=|<|>=|>)\s*(?P<num>" + NUM + r")(?![\w.])", re.I)
LEFT = re.compile(r"(?<![\w.])(?P<num>" + NUM + r")\s*(?P<op><=|<|>=|>)\s*" + OPERAND, re.I)
BETWEEN = re.compile(OPERAND + r"\s+BETWEEN\s+(?P<lo>" + NUM + r")\s+AND\s+(?P<hi>" + NUM + r")(?![\w.])", re.I)
DIFF = re.compile(r"\b(?P<a>[a-z_]\w*)\s*-\s*(?P<b>[a-z_]\w*)\s*(?P<op><=|<)\s*(?P<num>" + NUM + r")(?![\w.])", re.I)
SETTING = re.compile(r"\bsetting\s+(?P<key>[a-z][\w.]*[a-z0-9])", re.I)


def _blank_comments(sql: str) -> str:
    """``--`` comments replaced by spaces (positions and line breaks kept)."""
    return re.sub(r"--[^\n]*", lambda m: " " * len(m.group()), sql)


def check_spans(sql: str) -> Iterator[tuple[int, int, str]]:
    """Each ``CHECK (...)`` as (first line index, last line index, body without comments)."""
    code = _blank_comments(sql)
    for m in re.finditer(r"\bCHECK\s*\(", code, re.I):
        i, depth = m.end(), 1
        while i < len(code) and depth:
            depth += {"(": 1, ")": -1}.get(code[i], 0)
            i += 1
        yield code.count("\n", 0, m.start()), code.count("\n", 0, i), code[m.end() : i - 1]


def _words(column: str) -> set[str]:
    return set(column.split(".")[-1].lower().split("_"))


def _is_date(name: str) -> bool:
    n = name.lower()
    return "date" in n or n.endswith(("_on", "_at", "_to", "_from"))


def bounds(body: str) -> list[tuple[str, str, float]]:
    """The policy-looking bounds of one CHECK body as (column, operator with the column on the left, number)."""
    raw: list[tuple[str, str, float]] = []
    for m in BETWEEN.finditer(body):
        raw += [(m["col"], ">=", float(m["lo"])), (m["col"], "<=", float(m["hi"]))]
    for m in DIFF.finditer(body):
        if _is_date(m["a"]) or _is_date(m["b"]):
            raw.append((f"{m['a']} - {m['b']}".lower(), m["op"], float(m["num"])))
    raw += [(m["col"], m["op"], float(m["num"])) for m in RIGHT.finditer(body)]
    raw += [(m["col"], FLIP[m["op"]], float(m["num"])) for m in LEFT.finditer(body)]
    out = []
    for col, op, num in raw:
        words = _words(col) if " - " not in col else {"days"}
        if not words & COLUMN_WORDS or num == 0:
            continue
        if op in (">", ">=") and abs(num) <= 1:  # a floor of 0 or 1 is the sign check, not a policy
            continue
        if op in ("<", "<=") and words & PERCENT_WORDS and num in (1, 100):  # the whole percent range
            continue
        out.append((col.split(".")[-1].lower() if " - " not in col else col, op, num))
    return out


def _fmt(num: float) -> str:
    """A bound as text; a long one in e-notation (12 digits read like an account id to the public-repo scan)."""
    return f"{num:g}" if abs(num) < 1e9 else f"{num:.0e}"


def _column_unit(column: str) -> str | None:
    if " - " in column:
        return "days"
    units = [UNIT_OF_WORD[w] for w in column.split("_") if w in UNIT_OF_WORD]
    return units[-1] if units else None


def _convert(value: float, unit: str | None, to: str | None) -> float:
    if unit in MINUTES and to in MINUTES:
        return value * MINUTES[unit] / MINUTES[to]
    return value


def governing(column: str, named: str | None, settings: Mapping[str, tuple]) -> str | None:
    if named:
        return named
    if " - " in column:
        return None
    for key in settings:
        last = key.rsplit(".", 1)[-1]
        if last in (column, f"{column}_max", f"max_{column}"):
            return key
    return None


def lint_sql(name: str, sql: str, settings: Mapping[str, tuple]) -> tuple[list[str], list[str]]:
    """(unmarked bound findings ``<file>:<column> <op> <number>``, bound-below-setting errors) of one file."""
    lines = sql.splitlines()
    found: list[str] = []
    errors: list[str] = []
    for first, last, body in check_spans(sql):
        span = lines[first : last + 1]
        above = lines[first - 1].strip() if first else ""
        marks = [ln for ln in span if MARK in ln] + ([above] if above.startswith("--") and MARK in above else [])
        named = next((m["key"] for ln in marks if (m := SETTING.search(ln.split(MARK, 1)[1]))), None)
        for col, op, num in bounds(body):
            label = f"{name}:{col} {op} {_fmt(num)}"
            if not marks:
                found.append(label)
                continue
            key = governing(col, named, settings)
            if key is None:
                continue
            if key not in settings:
                errors.append(f"{label}: the marker names setting {key}, which does not exist")
                continue
            lo, hi, unit = settings[key]
            to = _column_unit(col)
            if op in ("<", "<=") and hi is not None:
                top = _convert(float(hi), unit, to)
                if top > num or (op == "<" and top == num):
                    errors.append(f"{label}: below the maximum of {key} ({hi:g} {unit or ''} = {top:g})")
            if op in (">", ">=") and lo is not None:
                bottom = _convert(float(lo), unit, to)
                if bottom < num or (op == ">" and bottom == num):
                    errors.append(f"{label}: above the minimum of {key} ({lo:g} {unit or ''} = {bottom:g})")
    return found, errors


def setting_bounds() -> dict[str, tuple]:
    """The governing values: every compiled setting definition as key -> (minimum, maximum, unit)."""
    definitions = json.loads(DEFAULTS.read_text(encoding="utf-8"))["definitions"]
    return {d["key"]: (d.get("min_value"), d.get("max_value"), d.get("unit")) for d in definitions}


def scan(directory: Path | None = None, settings: Mapping[str, tuple] | None = None) -> tuple[dict[str, int], list]:
    base = directory or MIGRATIONS
    known = setting_bounds() if settings is None else settings
    counts: dict[str, int] = {}
    errors: list[str] = []
    for path in sorted(base.glob("*.sql")):
        found, errs = lint_sql(path.name, path.read_text(encoding="utf-8"), known)
        errors += errs
        for f in found:
            counts[f] = counts.get(f, 0) + 1
    return dict(sorted(counts.items())), errors


def _baseline() -> dict[str, int]:
    return json.loads(BASELINE.read_text(encoding="utf-8"))["findings"]


def new_findings(current: dict[str, int], base: dict[str, int]) -> dict[str, int]:
    return {k: n for k, n in current.items() if n > base.get(k, 0)}


def test_no_new_unmarked_bound_in_a_migration_check() -> None:
    new = new_findings(scan()[0], _baseline())
    assert not new, (
        "a CHECK bounds a day / hour / amount column with a number and does not say why: make the value a setting "
        f"and keep the CHECK as a wide technical bound marked '-- {MARK} <reason>[; setting <key>]': {new}"
    )


def test_no_marked_bound_is_below_its_setting() -> None:
    errors = scan()[1]
    assert not errors, errors


def test_the_migration_baseline_only_shrinks() -> None:
    current = scan()[0]
    stale = {k: n for k, n in _baseline().items() if current.get(k, 0) < n}
    assert not stale, (
        f"lower these in {BASELINE.name} (python -m tests.unit.test_aa1449_migration_bounds_lint): {stale}"
    )


@pytest.mark.parametrize(
    "planted",
    [
        "CREATE TABLE catalog.zz (hold_days int NOT NULL CHECK (hold_days BETWEEN 0 AND 30));\n",
        "ALTER TABLE catalog.zz ADD CONSTRAINT zz_chk CHECK (\n    date_to - date_from <= 366);\n",
        "CREATE TABLE catalog.zz (fee_amount numeric CHECK (fee_amount <= 5000));\n",
        "CREATE TABLE catalog.zz (notice_hours int CHECK (72 >= notice_hours));\n",
        "CREATE TABLE catalog.zz (terms jsonb CHECK ((terms ->> 'due_days')::int <= 365));\n",
        "CREATE TABLE catalog.zz (lead_days int CHECK (lead_days >= 7));\n",
    ],
)
def test_the_lint_catches_a_planted_bound(planted: str) -> None:
    assert lint_sql("999_zz.sql", planted, {})[0]


@pytest.mark.parametrize(
    "allowed",
    [
        "CREATE TABLE catalog.zz (day_count int CHECK (day_count >= 0), pax int CHECK (pax BETWEEN 1 AND 99));\n",
        "CREATE TABLE catalog.zz (deposit_pct numeric CHECK (deposit_pct > 0 AND deposit_pct <= 1));\n",
        "CREATE TABLE catalog.zz (\n"
        "    -- technical-bound: a sanity ceiling far above any notice period\n"
        "    notice_days int CHECK (notice_days BETWEEN 0 AND 3650));\n",
        "CREATE TABLE catalog.zz (hold_days int CHECK (hold_days <= 400)); -- technical-bound: x; setting zz_hold\n",
        "-- CHECK (hold_days <= 30) in a comment is not a constraint\nSELECT 1;\n",
        "DO $$ BEGIN IF NEW.day_to <= 366 THEN RETURN; END IF; END $$;\n",
    ],
)
def test_the_lint_allows_a_marked_or_technical_bound(allowed: str) -> None:
    assert lint_sql("999_zz.sql", allowed, {"zz_hold": (1, 365, "days")}) == ([], [])


def test_a_marked_bound_below_its_setting_fails() -> None:
    settings = {"zz_range_max_years": (1, 5, "years"), "hold_days_max": (1, 90, "days")}
    years = "ALTER TABLE catalog.zz ADD CONSTRAINT c CHECK (date_to - date_from <= 1000); -- technical-bound: x; setting zz_range_max_years\n"  # noqa: E501
    assert lint_sql("999_zz.sql", years, settings)[1]  # five years are 1830 days
    auto = "CREATE TABLE catalog.zz (hold_days int CHECK (hold_days <= 60)); -- technical-bound: a ceiling\n"
    assert lint_sql("999_zz.sql", auto, settings)[1]  # hold_days_max governs it by name
    ghost = "CREATE TABLE catalog.zz (hold_days int CHECK (hold_days <= 600)); -- technical-bound: x; setting zz_gone\n"
    assert lint_sql("999_zz.sql", ghost, settings)[1]
    ok = "CREATE TABLE catalog.zz (hold_days int CHECK (hold_days <= 600)); -- technical-bound: a ceiling\n"
    assert lint_sql("999_zz.sql", ok, settings) == ([], [])


def test_a_planted_migration_turns_the_check_red(tmp_path: Path) -> None:
    (tmp_path / "999_zz.sql").write_text(
        "CREATE TABLE catalog.zz (quote_valid_days int CHECK (quote_valid_days BETWEEN 1 AND 30));\n", encoding="utf-8"
    )
    found, _ = scan(tmp_path, {})
    assert new_findings(found, {}) == {"999_zz.sql:quote_valid_days <= 30": 1}


if __name__ == "__main__":  # rewrite the baseline to the current findings (only to remove entries or lower counts)
    current = scan()[0]
    if BASELINE.exists():  # never adds a finding or raises a count: a new one is marked or made a setting instead
        old = _baseline()
        current = {k: min(n, old[k]) for k, n in current.items() if k in old}
    BASELINE.write_text(
        json.dumps(
            {
                "_doc": "AA-1449 part c baseline: numeric bounds on day / hour / amount columns in CHECKs of "
                "migrations/ on 20/12/2026 (<file>:<column> <op> <number> -> count), unmarked. Only shrinks.",
                "findings": current,
            },
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"wrote {BASELINE.name} ({len(current)} entries)")
