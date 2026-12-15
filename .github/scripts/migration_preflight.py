#!/usr/bin/env python3
"""CI "Migration preflight" (AA-993 M4b, root ADR 0017 decision 1; design D2.1; critic points 7, 17).

Tells the author of a PR that adds a migration whether the file will be auto-applied (expand) or needs a person
(contract / destructive), and fails the PR on the cases that would leave Dev stuck:

  1. an edit, delete or rename of a migration file already copied to AA-CIS-Infra (copied = immutable; a revert is
     code-only, skill aa-ship);
  2. a new file whose number is not the owner ``main`` max + 1 (then + 2, … for several files). The merge queue
     re-runs this check on the latest ``main``. A deliberate lower number (a reserved one) needs the PR label
     ``migration:out-of-order``: it is copied with that label and never auto-applied;
  3. a readiness raise to a key whose file is not expand: contract and destructive files keep the MIG-4 order
     (migration-only PR -> manual DB Migrate apply -> code PR), otherwise every Deploy Dev of this app waits at
     ``schema-gate`` until a person applies the file;
  4. a readiness raise to a key with no migration file in the PR head;
  5. a lint error of the pinned AA-CIS-Infra runner (``run_migration.py --inspect``: directives, the expand static
     lint, the X1 role lint) or of its ownership lint, and an expand file the classify replay finds changing an
     existing object (exit 14 of ``db/expand_check.py --classify``, the evidence the Infra copy PR's required
     "Expand classify" check would also refuse);
  6. an added line (any file) naming a migration by an old number after a renumber, or a migration file the PR
     removes (``migration_refs.py``, AA-1024 l22; a history note carries ``old-mig-ok``).

AA-1425 (S313 lessons guards) sharpens two refusals so the author is not sent to re-run a job that cannot pass:
  - a number refusal (2.) also compares the base this run tested on with the remote ``main`` tip (``git ls-remote``):
    when ``main`` moved, it says so, since a re-run of a pull_request job reuses the old merge ref (lesson S202);
  - an added file with ``CREATE SCHEMA`` that the pinned AA-CIS-Infra ownership lint refuses, while the lint of
    AA-CIS-Infra ``main`` (``--infra-main-tools``) accepts it, is refused with "bump INFRA_TOOLS_SHA to the Infra
    commit that adds <schema>" instead of the generic ownership error (lesson S280, AA-1105 #1508).

  python3 .github/scripts/migration_preflight.py --app booking --migrations-dir migrations \\
      --readiness-file backend/app/db.py --base "$BASE_SHA" [--infra-tools infra] [--infra-copies DIR] \\
      [--classify-json classify.json --classify-status 0] [--allow-out-of-order]

Readiness keys use the same reading as ``schema_gate.py`` (booking / crm: ``REQUIRED_SCHEMA_VERSIONS``; cis:
``LEGACY_CIS_BASELINE`` + 1 … ``REQUIRED_CIS_SCHEMA``). Without ``--infra-tools`` only the header is read (no lint);
without ``--infra-copies`` every file on the base commit counts as copied (fail closed). Without classify evidence a
file is expand when its header says so and the lint passes; the copy PR's classify and Migration Apply's re-classify
stay the authority, and ``schema-gate`` is the backstop; such a file is reported "expected expand (unverified)".
With ``--ready-url`` (Dev ``/health/ready``, public) a lower file of the owner that Dev has not registered and that is
not expand is a warning: the strict-prefix apply (ADR 0017 d5) stops there, so the added file waits for a person.
Exit 1 on any refusal, 0 otherwise. Standard library only (+ ``migration_refs.py`` beside it);
identical file in AA-CIS-App, AA-Booking and AA-Partner; tests: the repo's unit test ``test_migration_preflight.py``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import migration_refs as mr  # noqa: E402  (dangling references after a renumber, AA-1024 l22)
import schema_gate as sg  # noqa: E402  (same readiness reading as the deploy gate)

FILE_RE = re.compile(r"^([0-9]{3})_[^/]*\.sql$")
DIRECTIVE_RE = re.compile(r"^\s*--\s*migrate:\s*(.+?)\s*$", re.IGNORECASE)
INFRA_DIR = {"cis": "cis", "booking": "booking", "crm": "crm"}     # db/migrations/<dir>/ in AA-CIS-Infra


@dataclass
class FileReport:
    name: str
    key: str
    header: str = "none"                # expand | destructive | none
    lint_errors: list = field(default_factory=list)
    lint_warnings: list = field(default_factory=list)
    classify: str = ""                  # expand | contract | "" (no evidence)
    findings: list = field(default_factory=list)
    blocked_by: list = field(default_factory=list)  # lower keys of this owner not on Dev that a person must apply

    @property
    def klass(self) -> str:
        if self.header == "destructive":
            return "destructive"
        if self.header == "expand" and not self.lint_errors and self.classify != "contract":
            return "expand"
        return "contract"


@dataclass
class Result:
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    files: list = field(default_factory=list)
    raised: list = field(default_factory=list)


# ── pure parts ──────────────────────────────────────────────────────────────────────────────────────────────────────


def header_of(sql: str) -> str:
    """Light reading of the leading ``-- migrate:`` block (the pinned runner is the authority when present)."""
    flags = set()
    for line in sql.splitlines():
        s = line.strip()
        if s and not s.startswith("--"):
            break
        m = DIRECTIVE_RE.match(line)
        if m:
            flags.add(re.split(r"\s+--", m.group(1), maxsplit=1)[0].strip().lower())
    if "destructive" in flags:
        return "destructive"
    return "expand" if "expand" in flags else "none"


def parse_name_status(text: str) -> dict:
    """``git diff --name-status --no-renames`` lines -> {"A": [base names], "M": [...], "D": [...]} (file names)."""
    out: dict = {"A": [], "M": [], "D": []}
    for line in text.splitlines():
        if not line.strip():
            continue
        status, _, path = line.partition("\t")
        name = Path(path.strip()).name
        if not FILE_RE.match(name):
            continue
        kind = status.strip()[:1]
        out.setdefault("M" if kind in ("M", "T") else kind, []).append(name)
    return out


def number_errors(base_names: list, added: list, allow_out_of_order: bool) -> tuple:
    """(errors, notes) for the numbers of the added files against the base max."""
    errors, notes = [], []
    base_numbers = [int(FILE_RE.match(n).group(1)) for n in base_names if FILE_RE.match(n)]
    expected = max(base_numbers, default=0) + 1
    seen: set = set()
    for name in sorted(added):
        n = int(FILE_RE.match(name).group(1))
        if n in seen or n in base_numbers:
            errors.append(f"`{name}`: number {n:03d} is already taken on main")
        elif n == expected:
            expected += 1
        elif n < expected and allow_out_of_order:
            notes.append(f"`{name}`: out of order (label migration:out-of-order); it is copied with that label and "
                         "never auto-applied: a person applies it with DB Migrate")
        else:
            errors.append(f"`{name}`: number {n:03d} is not the next one ({expected:03d} = main max + 1). Renumber "
                          "it on the latest main; a deliberate lower (reserved) number needs the PR label "
                          "migration:out-of-order")
        seen.add(n)
    return errors, notes


def immutable_errors(changes: dict, copies: set | None) -> tuple:
    errors, notes = [], []
    for kind, verb in (("M", "edits"), ("D", "deletes or renames")):
        for name in changes.get(kind, []):
            if copies is None or name in copies:
                where = "already copied to AA-CIS-Infra" if copies is not None else "on main (the Infra copy list " \
                    "was not readable, so it counts as copied)"
                errors.append(f"this PR {verb} `{name}`, {where}: a copied migration is immutable. Undo the change; "
                              "fix forward with a new file, and revert code without touching the file (skill aa-ship)")
            else:
                notes.append(f"this PR {verb} `{name}`, which is on main but not copied to AA-CIS-Infra yet; the "
                             "migration-sync bot copies main within 10 min, so expect the Copy Guard to refuse it")
    return errors, notes


def prefix_waits(app: str, added: list, head_names: list, dev_keys: set | None, headers: dict, floor: int) -> tuple:
    """(expand keys, other keys) of this owner below the lowest added file that Dev has not registered yet.

    The strict-prefix apply (ADR 0017 d5) applies an owner's files in number order and stops at the first one a person
    must apply, so an added expand file waits behind every unregistered lower file, and stays stuck behind a contract
    or destructive one. ``dev_keys`` None = Dev's registered_keys not readable (nothing reported)."""
    if dev_keys is None or not added:
        return [], []
    lowest = min(int(FILE_RE.match(x).group(1)) for x in added)
    expand, other = [], []
    for name in head_names:
        m = FILE_RE.match(name)
        if not m or name in added or not floor < int(m.group(1)) < lowest:
            continue
        key = sg.norm_key(app, m.group(1))
        if key not in dev_keys:
            (expand if headers.get(name) == "expand" else other).append(key)
    return expand, other


def assess(app: str, base_names: list, head_names: list, changes: dict, base_required: set, head_required: set,
           reports: dict, copies: set | None, allow_out_of_order: bool = False, dev_keys: set | None = None,
           headers: dict | None = None, floor: int = 0) -> Result:
    r = Result()
    r.errors, r.notes = immutable_errors(changes, copies)
    e, n = number_errors(base_names, changes.get("A", []), allow_out_of_order)
    r.errors += e
    r.notes += n
    r.raised = sorted(head_required - base_required, key=sg.key_number)
    head_keys = {sg.norm_key(app, FILE_RE.match(x).group(1)): x for x in head_names if FILE_RE.match(x)}
    added_keys = {sg.norm_key(app, FILE_RE.match(x).group(1)) for x in changes.get("A", [])}
    for key in r.raised:
        if key not in head_keys:
            r.errors.append(f"readiness now requires {key}, but this PR has no migration file for it")
    for name in sorted(changes.get("A", [])):
        rep = reports[name]
        r.files.append(rep)
        for err in rep.lint_errors:
            r.errors.append(f"`{name}`: {err}")
        if rep.header == "expand" and rep.classify == "contract":
            r.errors.append(f"`{name}` has the expand header but the classify replay found it changing an existing "
                            f"object: {'; '.join(rep.findings[:5]) or 'see the classify log'}. Change it, or drop the "
                            "header and ship it as a contract file (MIG-4)")
        if rep.key in r.raised and rep.klass != "expand":
            r.errors.append(f"`{name}` is {rep.klass} and this PR also raises readiness to {rep.key}: a "
                            f"{rep.klass} file keeps the MIG-4 order. Ship the migration alone, let a person apply it "
                            "with DB Migrate, then raise readiness in the code PR")
        if rep.key not in head_required:
            r.notes.append(f"`{name}` ({rep.key}) is not required by readiness: Deploy Dev does not wait for it, so "
                           "code must not depend on it until a PR raises readiness")
    wait_expand, wait_other = prefix_waits(app, list(changes.get("A", [])), head_names, dev_keys, headers or {}, floor)
    if wait_expand:
        r.notes.append(f"not on Dev yet, applied first (expand): {', '.join(wait_expand)}")
    if wait_other:
        for rep in r.files:
            rep.blocked_by = list(wait_other)
        r.warnings.append(f"{', '.join(wait_other)} (contract, destructive or no expand header) is not registered on "
                          "Dev: the strict-prefix auto-apply stops there, so the added file(s) wait until a person "
                          "applies it with DB Migrate" + (f"; Deploy Dev of this PR (readiness {', '.join(r.raised)}) "
                                                          "stays red until then" if r.raised else ""))
    stale = [k for k in r.raised if k in head_keys and k not in added_keys]
    if stale:
        r.notes.append(f"readiness raised to {', '.join(stale)} (files already on main): Deploy Dev waits until "
                       "they are registered on Dev")
    return r


def verdict_line(rep: FileReport) -> str:
    if rep.klass != "expand":
        return "copied by the bot, never auto-applied: a person applies it with DB Migrate (MIG-4)"
    if rep.blocked_by:
        return (f"expand, but waits behind {', '.join(rep.blocked_by)} (not on Dev, a person applies it first): not "
                "auto-applied until then")
    if not rep.classify:
        return ("expected expand (unverified: no classify evidence here; the copy PR's Expand classify decides). "
                "Auto-applied after the bot's copy PR merges when DB_AUTO_APPLY is true; otherwise one manual DB "
                "Migrate apply")
    return ("auto-applied by AA-CIS-Infra Migration Apply after the bot's copy PR merges (when DB_AUTO_APPLY is "
            "true; otherwise one manual DB Migrate apply)")


def summary_markdown(r: Result) -> str:
    out = ["### Migration preflight", ""]
    if r.files:
        out += ["| file | key | header | lint | classify | class | apply |", "|---|---|---|---|---|---|---|"]
        for f in r.files:
            lint = "errors" if f.lint_errors else ("warnings" if f.lint_warnings else "ok")
            out.append(f"| `{f.name}` | {f.key} | {f.header} | {lint} | {f.classify or 'no evidence'} | "
                       f"**{f.klass}** | {verdict_line(f)} |")
        out.append("")
    if r.raised:
        out.append(f"- readiness raised to: {', '.join(r.raised)}")
    out += [f"- **warning:** {w}" for w in r.warnings]
    out += [f"- note: {n}" for n in r.notes]
    out += [f"- **refused:** {e}" for e in r.errors]
    if not r.files and not r.raised and not r.errors:
        out.append("- no migration added and no readiness change: nothing to check")
    return "\n".join(out) + "\n"


CREATE_SCHEMA_RE = re.compile(r"\bCREATE\s+SCHEMA\s+(?:IF\s+NOT\s+EXISTS\s+)?\"?([A-Za-z_][A-Za-z0-9_]*)",
                              re.IGNORECASE)


def created_schemas(sql: str) -> list:
    """Schema names a migration creates (``CREATE SCHEMA [IF NOT EXISTS] x``), SQL comments left out."""
    body = "\n".join(line.split("--", 1)[0] for line in sql.splitlines())
    return sorted({m.group(1).lower() for m in CREATE_SCHEMA_RE.finditer(body)})


def pin_bump_errors(name: str, sql: str, pinned_errors: list, main_errors: list | None) -> list | None:
    """The replacement for the pinned tools' ownership errors of ``name`` when only the pin is behind: the file creates
    a schema, the pinned ownership lint refuses it and the lint of AA-CIS-Infra main does not (``main_errors`` is its
    ownership errors; None = main tools not available). None = keep the pinned errors as they are."""
    schemas = created_schemas(sql)
    own = [e for e in pinned_errors if e.startswith("ownership:")]
    if not schemas or not own or main_errors is None or any(e.startswith("ownership:") for e in main_errors):
        return None
    rest = [e for e in pinned_errors if not e.startswith("ownership:")]
    return rest + [f"creates schema {', '.join(schemas)}, which the pinned AA-CIS-Infra tools (INFRA_TOOLS_SHA in "
                   ".github/workflows/ci.yml) do not know but AA-CIS-Infra main does: bump INFRA_TOOLS_SHA to the "
                   f"Infra commit that adds {', '.join(schemas)} to db/owners.yaml, in this PR (a re-run changes "
                   "nothing)"]


def main_moved_hint(base: str, tip: str | None) -> str:
    """The hint added to a number refusal when the remote main tip is not the base this run tested on."""
    if not tip or not base or tip.startswith(base) or base.startswith(tip):
        return ""
    return (f" main moved since this merge ref (tested on {base[:12]}, main is now {tip[:12]}): push or update the "
            "branch, a re-run reuses the old merge ref")


# ── I/O ─────────────────────────────────────────────────────────────────────────────────────────────────────────────


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def remote_main_tip() -> str | None:
    """The SHA of origin's main (``git ls-remote``); None when it cannot be read (no remote, no network)."""
    try:
        out = subprocess.run(["git", "ls-remote", "origin", "refs/heads/main"], capture_output=True, text=True,
                             timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    first = out.stdout.split()
    return first[0] if out.returncode == 0 and first else None


def inspect_with_infra(app: str, name: str, sql: str, tools: Path) -> tuple:
    """(header, errors, warnings) from the pinned Infra runner and ownership lint, on a copy at db/migrations/<dir>/."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "db" / "migrations" / INFRA_DIR[app] / name
        path.parent.mkdir(parents=True)
        path.write_text(sql, encoding="utf-8")
        p = subprocess.run([sys.executable, str(tools / "db" / "run_migration.py"), "--inspect", str(path)],
                           capture_output=True, text=True)
        try:
            data = json.loads(p.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return header_of(sql), [f"Infra --inspect gave no result: {(p.stderr or p.stdout).strip()[:300]}"], []
        header = "destructive" if data.get("destructive") else ("expand" if data.get("expand") else "none")
        errors, warnings = list(data.get("errors") or []), list(data.get("warnings") or [])
        o = subprocess.run([sys.executable, str(tools / "db" / "check_migration_ownership.py"), str(path)],
                           capture_output=True, text=True)
        for line in o.stdout.splitlines():
            if line.startswith("FAIL"):
                errors.append("ownership: " + line.split(": ", 1)[-1])
        if o.returncode not in (0, 1):
            errors.append(f"ownership lint crashed: {o.stderr.strip()[:300]}")
    return header, errors, warnings


def tools_dir(path: str, script: str) -> Path | None:
    """The AA-CIS-Infra checkout at ``path`` when its ``db/<script>`` is there."""
    return Path(path) if path and (Path(path) / "db" / script).is_file() else None


def inspect_file(app: str, rep: FileReport, sql: str, tools: Path | None, main_tools: Path | None) -> None:
    """Header and lint of one added file into ``rep`` (the header alone without the pinned tools)."""
    if tools is None:
        rep.header = header_of(sql)
        return
    rep.header, rep.lint_errors, rep.lint_warnings = inspect_with_infra(app, rep.name, sql, tools)
    if main_tools is not None and created_schemas(sql) and rep.lint_errors:
        main_errors = inspect_with_infra(app, rep.name, sql, main_tools)[1]
        rep.lint_errors = pin_bump_errors(rep.name, sql, rep.lint_errors, main_errors) or rep.lint_errors


def with_main_moved_hint(errors: list, base: str) -> list:
    """``errors`` with the "main moved" hint on each number refusal (the remote is read only when there is one)."""
    if not any("is not the next one" in e for e in errors):
        return errors
    hint = main_moved_hint(base, remote_main_tip())
    return [e + hint if "is not the next one" in e else e for e in errors]


def classify_entries(path: str, status: int | None, app: str) -> tuple:
    """({file name: (verdict, findings)}, note) from db/expand_check.py --out JSON."""
    if not path or not Path(path).is_file():
        return {}, "no classify evidence (replay not run or no result): header + lint decide here, the copy PR's " \
                   "Expand classify decides in AA-CIS-Infra"
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = data.get("files") if isinstance(data, dict) else data
    out = {}
    for e in entries or []:
        owner, _, name = str(e.get("file", "")).partition("/")
        if owner != INFRA_DIR[app]:
            continue
        ok = (e.get("header") == "expand" and not e.get("lint_errors") and not e.get("findings")
              and not e.get("error"))
        if e.get("error") and not e.get("findings"):
            continue                    # a replay error is no evidence either way
        out[name] = ("expand" if ok else "contract", list(e.get("findings") or []) + list(e.get("lint_errors") or []))
    note = "" if status in (0, 14, None) else f"classify exited {status}: files it could not rehearse have no evidence"
    return out, note


def read_dev_keys(app: str, url: str, fetch=None) -> tuple:
    """(registered keys on Dev | None, note). Public readiness; any failure = no prefix check, with a note."""
    if not url:
        return None, ""
    status, body = (fetch or sg.http_json)(url)
    keys = body.get("registered_keys") if isinstance(body, dict) else None
    if not isinstance(keys, list):
        return None, (f"Dev registered_keys not readable (HTTP {status}; scaled to 0?): lower files still waiting on "
                      "Dev were not checked")
    out = set()
    for k in keys:
        try:
            out.add(sg.norm_key(app, k))
        except ValueError:
            continue
    return out, ""


def main(argv: list | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--app", required=True, choices=sorted(INFRA_DIR))
    p.add_argument("--migrations-dir", required=True)
    p.add_argument("--readiness-file", required=True)
    p.add_argument("--base", required=True, help="base commit (PR base or merge-group base)")
    p.add_argument("--infra-tools", default="", help="AA-CIS-Infra checkout at the pinned SHA")
    p.add_argument("--infra-main-tools", default="",
                   help="AA-CIS-Infra main db/ tools (a new schema the pin does not know: the bump hint)")
    p.add_argument("--infra-copies", default="", help="AA-CIS-Infra main db/migrations/<owner>/ (a directory)")
    p.add_argument("--classify-json", default="")
    p.add_argument("--classify-status", type=int, default=None)
    p.add_argument("--allow-out-of-order", action="store_true")
    p.add_argument("--ready-url", default="", help="Dev /health/ready (public): registered_keys for the prefix check")
    p.add_argument("--summary", default=os.environ.get("GITHUB_STEP_SUMMARY", ""))
    a = p.parse_args(argv)

    mig = a.migrations_dir.rstrip("/")
    base_names = [Path(x).name for x in git("ls-tree", "--name-only", f"{a.base}:{mig}").split()]
    head_names = sorted(f.name for f in Path(mig).glob("*.sql"))
    changes = parse_name_status(git("diff", "--name-status", "--no-renames", a.base, "HEAD", "--", mig))
    try:
        base_src = git("show", f"{a.base}:{a.readiness_file}")
        base_required = sg.readiness_keys(a.app, base_src)
    except (subprocess.CalledProcessError, ValueError):
        base_required = set()
    head_required = sg.readiness_keys(a.app, Path(a.readiness_file).read_text(encoding="utf-8"))
    copies = None
    if a.infra_copies and Path(a.infra_copies).is_dir():
        copies = {f.name for f in Path(a.infra_copies).glob("*.sql")}
    tools = tools_dir(a.infra_tools, "run_migration.py")
    main_tools = tools_dir(a.infra_main_tools, "check_migration_ownership.py")
    verdicts, classify_note = classify_entries(a.classify_json, a.classify_status, a.app)

    reports = {}
    for name in changes.get("A", []):
        sql = (Path(mig) / name).read_text(encoding="utf-8")
        rep = FileReport(name, sg.norm_key(a.app, FILE_RE.match(name).group(1)))
        inspect_file(a.app, rep, sql, tools, main_tools)
        if name in verdicts:
            rep.classify, rep.findings = verdicts[name]
        reports[name] = rep

    dev_keys, dev_note = read_dev_keys(a.app, a.ready_url) if changes.get("A") else (None, "")
    headers = {n: header_of((Path(mig) / n).read_text(encoding="utf-8")) for n in head_names}
    floor = sg.cis_baseline(Path(a.readiness_file).read_text(encoding="utf-8")) if a.app == "cis" else 0
    r = assess(a.app, base_names, head_names, changes, base_required, head_required, reports, copies,
               a.allow_out_of_order, dev_keys=dev_keys, headers=headers, floor=floor)
    if dev_note:
        r.notes.append(dev_note)
    r.errors = with_main_moved_hint(r.errors, a.base)
    r.errors += [f"dangling migration reference: {e}" for e in mr.check(mig, a.base)]
    if changes.get("A"):
        if tools is None:
            r.notes.append("the pinned AA-CIS-Infra tools were not available: header only, no runner lint")
        if classify_note:
            r.notes.append(classify_note)
    if (changes.get("M") or changes.get("D")) and copies is None:
        r.notes.append("the AA-CIS-Infra copy list was not readable: every file on main counts as copied")
    md = summary_markdown(r)
    print(md)
    if a.summary:
        with open(a.summary, "a", encoding="utf-8") as fh:
            fh.write(md)
    for w in r.warnings:
        print(f"::warning::Migration preflight: {w}")
    for e in r.errors:
        print(f"::error::Migration preflight: {e}")
    return 1 if r.errors else 0


if __name__ == "__main__":
    if shutil.which("git") is None:
        print("::error::git is needed")
        sys.exit(2)
    sys.exit(main())
