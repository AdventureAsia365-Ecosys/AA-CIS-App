"""CI guard: no policy value hard-coded in the staff admin frontend (AA-1449 part b, S317).

Tech lead rule S279: every threshold, limit, cap, window or retention value is an admin-editable setting (Platform >
Settings, ``shared.setting_definition``), never a code literal. The Python code has ``test_s279_settings_lint.py``;
this file is the same rule for the CIS admin Next.js app in ``frontend/``.

A finding is a ``const`` / ``let`` / ``var`` declaration of a name that reads like policy (a word of
:data:`POLICY_WORDS` in the camelCase or snake_case name: ``MAX_DAYS``, ``holdHours``, ``retryLimit``, ``TIMEOUT_MS``,
...) bound to a number or to arithmetic of numbers only (``30``, ``15_000``, ``24 * 60 * 60``). It fails unless:

- the line, or a comment line right above it, carries ``// technical-constant: <reason>`` (a layout size, a request
  timeout, a page size, a protocol bound), or
- it is in ``snapshots/aa1449_frontend_constants_baseline.json`` (``<file>:<name>`` -> count on 20/12/2026, a list
  that only shrinks).

AA-1255 (S322): the admin pages and the shared modules (``app/admin``, ``lib``) are fully classified: none of them is in
the baseline by name any more, every number there is read from the API or carries the mark with its reason
(docs/implementation-notes/AA-1255.md holds the table). In those two trees a second rule finds a policy value written
inside an expression, as ``<file>:<kind>``:

- ``reason-length``: the length of a reason, a note or any trimmed text compared with a least number (``< 3``,
  ``>= 20``), or a ``minLength`` number. A longest length is a storage bound and is no finding;
- ``rate-level``: a rate, percent, share or coverage compared with a number other than 0, 1 and 100.

The least reason length comes from ``useReasonRule()`` (``app/admin/_components/usePageLimits.ts``).

A value read from the settings API is never a finding (``const maxDays = policy.max_days ?? 30`` is not a number
alone). Fix a new finding by reading the parameter from the API, or mark a true engineering constant.
The UI kit core (``app/_kit/core/``) is scanned here: this is its canonical copy (ADR 0016). Tests, E2E specs and
config files are skipped. Rewrite the baseline only to remove entries: ``python -m
tests.unit.test_aa1449_frontend_constants_lint`` (from the repo root). CI: "Settings Lint" runs this file as part of
its check; "Unit Tests" runs it too.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FRONTEND = REPO / "frontend"
BASELINE = Path(__file__).resolve().parent / "snapshots" / "aa1449_frontend_constants_baseline.json"
SUFFIXES = (".ts", ".tsx", ".js", ".mjs", ".cjs")
SKIP_PARTS = ("node_modules", ".next", "e2e", "__tests__", "public", "coverage")
SKIP_NAME = re.compile(r"\.(test|spec)\.|\.config\.|\.d\.ts$")
# Nothing vendored: AA-CIS-App holds the canonical UI kit core (ADR 0016); Booking and AA-Partner skip their copies.
EXCLUDED: tuple[str, ...] = ()
POLICY_WORDS = frozenset(
    {
        "days", "hours", "minutes", "limit", "limits", "max", "min", "threshold", "window", "ttl", "timeout",
        "percent", "pct", "amount", "cap", "quota", "budget", "retries", "attempts", "retention", "floor", "ceiling",
    }
)  # fmt: skip
MARK = "technical-constant:"
DECL = re.compile(
    r"^\s*(?:export\s+)?(?:const|let|var)\s+(?P<name>[A-Za-z_$][\w$]*)\s*(?::\s*[\w$.<>\[\]| ]+)?=\s*"
    r"(?P<value>[-+(]*\s*\d[\d_.eE()\s*/+-]*?)\s*(?:as\s+const\s*)?[;,]?\s*(?://.*|/\*.*)?$"
)

# AA-1255: the trees where every number is classified, and the inline comparisons read there.
CLASSIFIED = ("app/admin/", "lib/")
REASON_LENGTH = re.compile(
    r"(?:\b\w*(?:reason|why|notes?|comment|evidence)\w*(?:\.\w+)*(?:\.trim\(\))?|\.trim\(\))"
    r"\.length\s*(?:<|>=)\s*(\d+)",
    re.IGNORECASE,
)
MIN_LENGTH = re.compile(r"\bminLength\s*[:=]\s*\{?\s*(\d+)")
RATE_LEVEL = re.compile(
    r"\b[\w.]*(?:rate|pct|percent|ratio|share|coverage)\w*(?:\s*\?\?\s*0\s*\))?\s*(?:<=?|>=?)\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
INLINE = (
    ("reason-length", REASON_LENGTH, (0, 1)),
    ("reason-length", MIN_LENGTH, (0, 1)),
    ("rate-level", RATE_LEVEL, (0, 1, 100)),
)


def name_words(name: str) -> set[str]:
    """``MAX_HOLD_DAYS`` / ``maxHoldDays`` / ``max_hold_days`` -> {"max", "hold", "days"}."""
    return {w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", name)}


def _number(expr: str) -> float | None:
    """The value of arithmetic over number literals (``15_000``, ``24 * 60``), or None when it is anything else."""
    try:
        tree = ast.parse(expr.replace("_", ""), mode="eval").body
    except SyntaxError:
        return None

    def ev(node: ast.AST) -> float:
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
            return -ev(node.operand) if isinstance(node.op, ast.USub) else ev(node.operand)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Sub | ast.Mult | ast.Div):
            a, b = ev(node.left), ev(node.right)
            ops = {ast.Add: a + b, ast.Sub: a - b, ast.Mult: a * b}
            return ops[type(node.op)] if type(node.op) in ops else (a / b if b else 0.0)
        raise ValueError

    try:
        return ev(tree)
    except ValueError:
        return None


def _marks_next(above: str) -> bool:
    """Does this line (the one above) mark the next one? Only a comment line of its own does."""
    return above.strip().startswith(("//", "/*", "*")) and MARK in above


def lint_source(rel: str, text: str) -> list[str]:
    """Findings of one file as ``<rel>:<name>`` (no line number: the baseline survives unrelated edits)."""
    found: list[str] = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = DECL.match(line)
        if not m or not (POLICY_WORDS & name_words(m.group("name"))):
            continue
        value = _number(m.group("value"))
        if value is None or value == 0:
            continue
        if MARK in line or (i and _marks_next(lines[i - 1])):
            continue
        found.append(f"{rel}:{m.group('name')}")
    return found


def inline_findings(rel: str, text: str) -> list[str]:
    """AA-1255: policy values written inside an expression of an admin page or a shared module (``<rel>:<kind>``)."""
    if not rel.startswith(CLASSIFIED):
        return []
    found: list[str] = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip().startswith(("//", "/*", "*")) or MARK in line or (i and _marks_next(lines[i - 1])):
            continue
        for kind, pattern, plain in INLINE:
            found += [f"{rel}:{kind}" for m in pattern.finditer(line) if float(m.group(1)) not in plain]
    return found


def frontend_files(root: Path | None = None) -> list[Path]:
    base = root or FRONTEND
    out = []
    for p in sorted(base.rglob("*")):
        rel = p.relative_to(base).as_posix()
        if (
            p.suffix in SUFFIXES
            and p.is_file()
            and not SKIP_NAME.search(p.name)
            and not set(p.relative_to(base).parts) & set(SKIP_PARTS)
            and not rel.startswith(EXCLUDED)
        ):
            out.append(p)
    return out


def findings(root: Path | None = None) -> dict[str, int]:
    base = root or FRONTEND
    counts: dict[str, int] = {}
    for p in frontend_files(base):
        rel, text = p.relative_to(base).as_posix(), p.read_text(encoding="utf-8", errors="replace")
        for f in lint_source(rel, text) + inline_findings(rel, text):
            counts[f] = counts.get(f, 0) + 1
    return dict(sorted(counts.items()))


def _baseline() -> dict[str, int]:
    return json.loads(BASELINE.read_text(encoding="utf-8"))["findings"]


def new_findings(current: dict[str, int], base: dict[str, int]) -> dict[str, int]:
    return {k: n for k, n in current.items() if n > base.get(k, 0)}


def test_no_new_policy_constant_in_the_frontend() -> None:
    new = new_findings(findings(), _baseline())
    assert not new, (
        "policy-named numbers in frontend/ with no setting (read the setting from the API, or mark the line "
        f"'// {MARK} <why>'): {new}"
    )


def test_the_frontend_baseline_only_shrinks() -> None:
    current = findings()
    stale = {k: n for k, n in _baseline().items() if current.get(k, 0) < n}
    assert not stale, (
        f"lower these in {BASELINE.name} (python -m tests.unit.test_aa1449_frontend_constants_lint): {stale}"
    )


def test_every_named_number_of_the_admin_pages_is_classified() -> None:
    named = [k for k in _baseline() if k.startswith(CLASSIFIED) and k.rsplit(":", 1)[1] not in {i[0] for i in INLINE}]
    assert named == [], f"read these from the API or mark them '// {MARK} <why>': {named}"


@pytest.mark.parametrize(
    ("planted", "kind"),
    [
        ("  const ok = reason.trim().length >= 3;\n", "reason-length"),
        ("  <Button disabled={busy || draft.note.trim().length < 20} />\n", "reason-length"),
        ("  if (whyText.length < 10) return;\n", "reason-length"),
        ("  reason: { label, required: true, minLength: 3 },\n", "reason-length"),
        ("  const tone = (totals.error_rate ?? 0) > 0.05 ? 'danger' : undefined;\n", "rate-level"),
        ("  const bar = quota_pct > 80 ? K.danger : K.body;\n", "rate-level"),
    ],
)
def test_the_lint_catches_a_value_inside_an_expression(planted: str, kind: str) -> None:
    assert inline_findings("app/admin/x/page.tsx", planted) == [f"app/admin/x/page.tsx:{kind}"]
    assert inline_findings("lib/x.ts", planted) == [f"lib/x.ts:{kind}"]
    assert inline_findings("app/login/page.tsx", planted) == []


@pytest.mark.parametrize(
    "allowed",
    [
        "  const ok = rule.ok(reason);\n",
        "  if (reason.length > 500) return 'too_long';\n",
        "  if (reason.trim().length < 1) return;\n",
        "  const failed = (w.failure_rate ?? 0) > 0;\n",
        "  const full = pct >= 100;\n",
        "  const red = rate * 100 > level;\n",
        "  if (title.trim().length < 3) return; // technical-constant: format\n",
        "// reason.trim().length < 3 was the old check\n",
    ],
)
def test_the_lint_allows_a_read_or_technical_comparison(allowed: str) -> None:
    assert inline_findings("app/admin/x/page.tsx", allowed) == []


def test_the_scan_reads_the_frontend() -> None:
    assert len(frontend_files()) > 20, "the frontend lint found almost no file: did frontend/ move?"


@pytest.mark.parametrize(
    "planted",
    [
        "export const MAX_HOLD_DAYS = 30;\n",
        "const holdHours = 48\n",
        "let retryLimit: number = 5;\n",
        "const REFRESH_TIMEOUT_MS = 15_000;\n",
        "export const CACHE_TTL = 24 * 60 * 60 * 1000 as const;\n",
        "const depositPct = 0.3; // the deposit\n",
    ],
)
def test_the_lint_catches_a_planted_value(planted: str) -> None:
    assert lint_source("app/x/page.tsx", planted)


@pytest.mark.parametrize(
    "allowed",
    [
        "export const PAGE_SIZE = 50;\n",
        "const maxDays = policy.max_days ?? 30;\n",
        "const MAX_ROWS = 0;\n",
        "const MAX_WIDTH = 720; // technical-constant: layout width of the panel\n",
        "// technical-constant: the browser's own request timeout\nconst FETCH_TIMEOUT_MS = 10_000;\n",
        "const minLabel = 'Min';\n",
    ],
)
def test_the_lint_allows_a_technical_or_read_value(allowed: str) -> None:
    assert lint_source("app/x/page.tsx", allowed) == []


def test_a_planted_file_turns_the_check_red(tmp_path: Path) -> None:
    page = tmp_path / "app" / "quotes" / "page.tsx"
    page.parent.mkdir(parents=True)
    page.write_text("export const QUOTE_EXPIRY_DAYS = 14;\n", encoding="utf-8")
    (tmp_path / "app" / "_kit" / "core").mkdir(parents=True)
    (tmp_path / "app" / "_kit" / "core" / "Kit.tsx").write_text("const MAX_ITEMS = 9;\n", encoding="utf-8")
    assert new_findings(findings(tmp_path), {}) == {
        "app/_kit/core/Kit.tsx:MAX_ITEMS": 1,
        "app/quotes/page.tsx:QUOTE_EXPIRY_DAYS": 1,
    }


if __name__ == "__main__":  # rewrite the baseline to the current findings (only to remove entries or lower counts)
    current = findings()
    if BASELINE.exists():  # never adds a finding or raises a count: a new one is fixed or marked instead
        old = _baseline()
        current = {k: min(n, old[k]) for k, n in current.items() if k in old}
    BASELINE.parent.mkdir(exist_ok=True)
    BASELINE.write_text(
        json.dumps(
            {
                "_doc": "AA-1449 part b baseline: policy-named numeric constants of frontend/ on 20/12/2026 "
                "(<file>:<name> -> count), not classified yet. Only shrinks. AA-1255: app/admin and lib are classified; what "
                "is left there are the inline colour levels (<file>:rate-level) named in its implementation note.",
                "findings": current,
            },
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"wrote {BASELINE.name} ({len(current)} entries)")
