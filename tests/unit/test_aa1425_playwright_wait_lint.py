"""AA-1425 (S313 lessons guard; lesson S220, AA-732): every Playwright wait of the e2e suite has its own cap.

``page.waitForFunction(fn, { timeout })`` puts the options in the place of ``arg`` (options are the THIRD parameter), so
the wait had no cap, and ``networkidle`` never comes on a page that polls: both burned the whole 60 s test timeout on
Master Content while the page was fine. This lint reads ``tests/e2e/**/*.ts`` (comments and strings are skipped by a
small scanner; no Node needed, so it runs on every pull request that touches the tests) and refuses

- ``waitForFunction`` whose second argument is an object literal with ``timeout`` or ``polling``, or that has no
  ``timeout`` in its third argument;
- ``waitForLoadState('networkidle')`` without a ``timeout`` (a ``.catch`` alone still waits for the test timeout).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
E2E = ROOT / "tests" / "e2e"
CALL = re.compile(r"\.(waitForFunction|waitForLoadState)\s*(?:<[^()]*>)?\(")
OPTION_KEY = re.compile(r"(?:^|[{,\s])(?:timeout|polling)\s*[:,}]")
TIMEOUT_KEY = re.compile(r"(?:^|[{,\s])timeout\s*[:,}]")


def _skip(src: str, i: int) -> int:
    """The index after the comment or string that starts at ``i``, else ``i``."""
    if src.startswith("//", i):
        end = src.find("\n", i)
        return len(src) if end < 0 else end
    if src.startswith("/*", i):
        end = src.find("*/", i + 2)
        return len(src) if end < 0 else end + 2
    if src[i] in "'\"`":
        j = i + 1
        while j < len(src) and src[j] != src[i]:
            j += 2 if src[j] == "\\" else 1
        return j + 1
    return i


def _arguments(src: str, start: int) -> list[str]:
    """The top-level arguments of the call whose ``(`` is just before ``start`` (comments dropped)."""
    args, current, depth, i = [], "", 0, start
    while i < len(src):
        j = _skip(src, i)
        if j > i:
            current += "" if src[i] == "/" else src[i:j]
            i = j
            continue
        c = src[i]
        if c == ")" and depth == 0:
            break
        depth += (c in "([{") - (c in ")]}")
        if c == "," and depth == 0:
            args.append(current.strip())
            current = ""
        else:
            current += c
        i += 1
    return [a for a in [*args, current.strip()] if a]


def findings(src: str, name: str = "x.ts") -> list[str]:
    out, i = [], 0
    while i < len(src):
        j = _skip(src, i)
        if j > i:
            i = j
            continue
        m = CALL.match(src, i)
        if not m:
            i += 1
            continue
        i = m.end()
        args, where = _arguments(src, i), f"{name}:{src.count(chr(10), 0, m.start()) + 1}"
        if m.group(1) == "waitForFunction":
            if len(args) > 1 and args[1].startswith("{") and OPTION_KEY.search(args[1]):
                out.append(f"{where}: waitForFunction options are the third argument: (fn, null, {{ timeout }})")
            elif len(args) < 3 or not TIMEOUT_KEY.search(args[2]):
                out.append(f"{where}: waitForFunction without its own timeout: (fn, arg ?? null, {{ timeout }})")
        elif args and args[0].strip("'\"`") == "networkidle" and not (len(args) > 1 and TIMEOUT_KEY.search(args[1])):
            out.append(f"{where}: waitForLoadState('networkidle') needs its own {{ timeout }} (a page that polls never "
                       "goes idle)")
    return out


def test_every_e2e_wait_has_its_own_cap():
    files = sorted(E2E.rglob("*.ts"))
    assert len(files) > 20
    bad = [f for p in files for f in findings(p.read_text(encoding="utf-8"), str(p.relative_to(ROOT)))]
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("src", [
    "await page.waitForFunction(() => document.title, { timeout: 5000 });",
    "await page.waitForFunction(\n  (a) => fn(a, ')'), // note, with a comma\n  { polling: 100, timeout },\n);",
    "await page.waitForFunction(() => window.ready);",
    "await page.waitForLoadState('networkidle');",
    "await page.waitForLoadState(\"networkidle\").catch(() => {});",
])
def test_refuses_a_wait_without_a_cap(src):
    assert len(findings(src)) == 1


@pytest.mark.parametrize("src", [
    "await page.waitForFunction(() => document.title, null, { timeout: 15000 });",
    "await page.waitForFunction((o) => o.timeout > 1, { limit: 3 }, { timeout: 1_000 });",
    "await page.waitForLoadState('networkidle', { timeout: 15000 }).catch(() => {});",
    "await page.waitForLoadState('domcontentloaded');",
    "// page.waitForFunction(fn, { timeout: 1 })\nconst s = \"x.waitForLoadState('networkidle')\";",
])
def test_passes_a_capped_wait(src):
    assert findings(src) == []
