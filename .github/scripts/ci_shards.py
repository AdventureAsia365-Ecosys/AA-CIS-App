#!/usr/bin/env python3
"""AA-1032 (faster CI): split a pytest suite into N shards by test FILE, balanced on recorded durations.

The CI matrix jobs ("Unit shard i/N", "Integration shard i/N") each run one shard; the aggregate jobs keep the
required check names ("Unit Tests", "Integration Tests"). Every shard computes its own list from the same checkout,
so the split is a pure function of (files on disk, durations file, N): no shard can drift from another.

    python3 .github/scripts/ci_shards.py files --shards 4 --index 1 \
        --durations .github/test-durations/integration.json --exclude tests/integration/test_007_rls_isolation.py \
        tests/integration
    python3 .github/scripts/ci_shards.py plan --shards 4 --durations ... tests/integration      # every shard
    python3 .github/scripts/ci_shards.py durations --out new.json junit-1.xml junit-2.xml ...    # refresh weights
    python3 .github/scripts/ci_shards.py durations --prefix tests/integration/ --out new.json ...  # suite's own rootdir
    python3 .github/scripts/ci_shards.py files --shards 1 --index 1 --shuffle 1234 tests/integration  # nightly order
    python3 .github/scripts/ci_shards.py failures --title "unit failure" --summary summary.md junit-unit-1.xml

Rules:
- Files are those pytest collects by default (``test_*.py`` / ``*_test.py``) under the given roots, minus
  ``--exclude``. Every file lands in exactly one shard (``plan`` checks it), so nothing is skipped by the split.
- Greedy longest-first: files sorted by (weight desc, path), each to the shard with the least load (ties: lower
  index). A file not in the durations file (a new test) weighs the median of the known ones.
- Weight of a file = its recorded seconds / ``--workers`` + ``--file-overhead``. With pytest-xdist every worker of a
  shard collects (imports) all of the shard's files while the tests themselves are spread over the workers, so a shard
  of many small files is slower than its test seconds say (unit suite: ~0.07 s of collection per file on a CI runner).
- Shard cost (``plan``, AA-1084) = files x ``--file-overhead`` + max(recorded seconds / ``--workers``, the longest
  file): xdist ``--dist loadfile`` keeps a file on one worker, so a long file is a floor its shard cannot go under
  (the summed weights called a 145 s file's shard ~36 s of it). With one worker it is the plain sum.
- A shard lists its files in path order, so within a shard pytest runs them in the same relative order as the
  unsharded run did. ``files --longest-first`` prints them longest first instead: with pytest-xdist
  ``--no-loadscope-reorder`` the workers then start on the long files (xdist's default order is by test COUNT,
  which can leave a two-minute file for last on a busy worker). ``--contiguous`` goes further for a suite whose
  files are not independent: each shard is one consecutive range of the path order (an exact linear partition on
  the same weights), so a file keeps every neighbour of the unsharded run except at the start of a shard.
- The durations file is advisory: a stale one only unbalances the shards, never drops a file. Refresh it from the
  shards' junit reports (``durations``; the aggregate job uploads the merged file as an artifact); the nightly
  Test Durations workflow does that from the merge-queue runs (.github/scripts/test_durations_bot.py, AA-1084).
- ``files --shuffle SEED`` (AA-1024 l22, G8) prints the shard's files in a random order fixed by SEED, for the nightly
  random-order integration run (.github/workflows/nightly-integration.yml): pytest runs files in the order given, so
  a module that leans on an earlier module's leftovers fails there, with the seed to replay it.
- junit paths are relative to pytest's rootdir, which is the nearest ini file above the test files: a suite with its
  own ``pytest.ini`` (CIS ``tests/integration``) writes ``file="test_x.py"``. ``durations --prefix tests/integration/``
  puts such paths back under the cwd-relative names ``discover`` returns (a path that already has it is kept).

- ``failures`` (AA-1425, lessons S311 / S313: a red shard whose log GitHub cut at "0%" was rerun as "runner died"
  while the real failure sat in its junit artifact) prints one ``::error`` annotation per failed / errored test case
  of the junit reports (``<classname>::<name>: <first line of the message>``) and appends the same list to the step
  summary; annotations and the summary survive any log truncation (``gh run view`` shows them). A green report prints
  nothing; a missing report says so.

Standard library only (runs before any install).
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def discover(roots: list[str], exclude: list[str]) -> list[str]:
    """Test files under ``roots`` (pytest's default ``python_files``), POSIX paths relative to the cwd, sorted."""
    skip = {Path(e).as_posix() for e in exclude}
    found: set[str] = set()
    for root in roots:
        base = Path(root)
        if base.is_file():
            found.add(base.as_posix())
            continue
        if not base.is_dir():
            raise SystemExit(f"test root not found: {root}")
        for path in base.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            if path.name.startswith("test_") or path.name.endswith("_test.py"):
                found.add(path.as_posix())
    return sorted(f for f in found if f not in skip)


def load_durations(path: str | None) -> dict[str, float]:
    if not path or not Path(path).is_file():
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {str(k): float(v) for k, v in data.items() if not str(k).startswith("_")}


def weights(files: list[str], durations: dict[str, float], workers: int = 1, overhead: float = 0.0) -> dict[str, float]:
    """Expected wall seconds a file adds to its shard (see the module docstring)."""
    if workers < 1 or overhead < 0:
        raise ValueError("workers must be >= 1 and the file overhead >= 0")
    return {f: secs / workers + overhead for f, secs in seconds(files, durations).items()}


def seconds(files: list[str], durations: dict[str, float]) -> dict[str, float]:
    """Recorded seconds per file; a file without a record weighs the median of the known ones (1.0 when none is)."""
    known = [durations[f] for f in files if f in durations]
    default = statistics.median(known) if known else 1.0
    return {f: durations.get(f, default) for f in files}


def shard_cost(total: float, longest: float, count: int, workers: int = 1, overhead: float = 0.0) -> float:
    """Expected wall seconds of one shard: its files spread over ``workers`` (xdist ``--dist loadfile`` keeps a file
    on one worker, so the longest file is a floor) plus the collection overhead of every file. With one worker this
    is the plain sum of the weights."""
    return count * overhead + max(total / workers, longest)


def plan(
    files: list[str], durations: dict[str, float], shards: int, workers: int = 1, overhead: float = 0.0
) -> list[list[str]]:
    """Greedy longest-processing-time split on ``shard_cost``. Returns ``shards`` lists of files, each in path order.

    Each file (longest first, then path) goes to the shard that is cheapest once it holds the file (ties: the
    cheaper shard now, then the lower index). With one worker that is the classic split on summed weights; with
    several, a shard is never priced under its longest file, which xdist runs on one worker (AA-1084)."""
    if shards < 1:
        raise ValueError("shards must be >= 1")
    weights(files, durations, workers, overhead)  # validates workers and overhead
    secs = seconds(files, durations)
    totals, longest, counts = [0.0] * shards, [0.0] * shards, [0] * shards
    buckets: list[list[str]] = [[] for _ in range(shards)]

    def cost(k: int, extra: float = 0.0, n: int = 0) -> float:
        return shard_cost(totals[k] + extra, max(longest[k], extra), counts[k] + n, workers, overhead)

    for f in sorted(files, key=lambda f: (-secs[f], f)):
        i = min(range(shards), key=lambda k: (round(cost(k, secs[f], 1), 9), round(cost(k), 9), k))
        buckets[i].append(f)
        totals[i] += secs[f]
        longest[i] = max(longest[i], secs[f])
        counts[i] += 1
    return [sorted(b) for b in buckets]


def longest_first(bucket: list[str], durations: dict[str, float], files: list[str] | None = None) -> list[str]:
    """A shard's files, longest recorded first (ties: path). Given to pytest with ``--no-loadscope-reorder``, xdist
    hands the files to its workers in this order, as each worker frees up: the long files start first instead of
    landing last on a busy worker (the default orders files by test COUNT, AA-1084)."""
    secs = seconds(files or bucket, durations)
    return sorted(bucket, key=lambda f: (-secs[f], f))


def plan_contiguous(
    files: list[str], durations: dict[str, float], shards: int, workers: int = 1, overhead: float = 0.0
) -> list[list[str]]:
    """Cut the path-ordered list into ``shards`` consecutive ranges with the smallest possible largest range (linear
    partition, exact). For a suite whose files are not independent (the CIS integration suite: a migration module
    drops and re-creates a schema that the next module relies on), each shard then runs a stretch of the unsharded
    order, so a file keeps its neighbours and only the first file of a shard starts from the fresh replay."""
    if shards < 1:
        raise ValueError("shards must be >= 1")
    ordered = sorted(files)
    weight = weights(ordered, durations, workers, overhead)
    n = len(ordered)
    k_max = min(shards, n)
    prefix = [0.0]
    for f in ordered:
        prefix.append(prefix[-1] + weight[f])
    inf = float("inf")
    # best[k][i]: the smallest largest range of the first i files cut into k non-empty ranges;
    # cut[k][i]: where the k-th range starts.
    best = [[inf] * (n + 1) for _ in range(k_max + 1)]
    cut = [[0] * (n + 1) for _ in range(k_max + 1)]
    best[0][0] = 0.0
    for k in range(1, k_max + 1):
        for i in range(k, n + 1):
            for j in range(k - 1, i):
                cost = max(best[k - 1][j], prefix[i] - prefix[j])
                if cost < best[k][i] - 1e-9:
                    best[k][i], cut[k][i] = cost, j
    buckets: list[list[str]] = []
    i = n
    for k in range(k_max, 0, -1):
        j = cut[k][i]
        buckets.append(ordered[j:i])
        i = j
    buckets.reverse()
    return buckets + [[] for _ in range(shards - k_max)]


def estimate(bucket: list[str], weight: dict[str, float]) -> float:
    """Sum of the additive weights (the ``--contiguous`` split's measure)."""
    return sum(weight[f] for f in bucket)


def bucket_cost(bucket: list[str], secs: dict[str, float], workers: int = 1, overhead: float = 0.0) -> float:
    """``shard_cost`` of a list of files (``secs`` from ``seconds``)."""
    return shard_cost(sum(secs[f] for f in bucket), max((secs[f] for f in bucket), default=0.0), len(bucket),
                      workers, overhead)


def check_partition(files: list[str], buckets: list[list[str]]) -> None:
    seen = [f for b in buckets for f in b]
    if sorted(seen) != sorted(files) or len(seen) != len(set(seen)):
        raise SystemExit("shard split is not a partition of the test files")


def junit_durations(reports: list[str], prefix: str = "") -> dict[str, float]:
    """Seconds per test file from pytest junit XML (``-o junit_family=xunit1`` writes the ``file`` attribute).

    ``prefix`` is prepended to a path that does not already start with it (a suite whose rootdir is its own folder)."""
    if prefix and not prefix.endswith("/"):
        prefix += "/"
    out: dict[str, float] = {}
    for report in reports:
        for case in ET.parse(report).getroot().iter("testcase"):
            path = case.get("file")
            if not path:
                # xunit2 fallback: classname "tests.integration.test_x" or "tests.integration.test_x.TestClass".
                parts = (case.get("classname") or "").split(".")
                while parts and not parts[-1].startswith("test_") and not parts[-1].endswith("_test"):
                    parts.pop()
                if not parts:
                    continue
                path = "/".join(parts) + ".py"
            if prefix and not path.startswith(prefix):
                path = prefix + path
            out[path] = round(out.get(path, 0.0) + float(case.get("time") or 0.0), 2)
    return dict(sorted(out.items()))


def junit_failures(reports: list[str]) -> list[tuple[str, str, str]]:
    """(test id, kind "failure" | "error", first line of the message) per failed or errored junit test case."""
    out = []
    for report in reports:
        for case in ET.parse(report).getroot().iter("testcase"):
            for kind in ("failure", "error"):
                el = case.find(kind)
                if el is None:
                    continue
                msg = (el.get("message") or el.text or "").strip().splitlines()
                test_id = "::".join(x for x in (case.get("classname"), case.get("name")) if x)
                out.append((test_id or "?", kind, (msg[0] if msg else "")[:300]))
    return out


def _annotation(text: str) -> str:
    """GitHub workflow-command escaping of an annotation message."""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _cmd_failures(args: argparse.Namespace) -> int:
    reports = [r for r in args.reports if Path(r).is_file()]
    if not reports:
        print(f"::warning title={args.title}::no junit report ({', '.join(args.reports)}): pytest stopped before "
              "writing one; read the step log")
        return 0
    failed = junit_failures(reports)
    for test_id, kind, msg in failed:
        print(f"::error title={args.title}::{_annotation(f'{test_id} ({kind}): {msg}')}")
    if failed and args.summary:
        with open(args.summary, "a", encoding="utf-8") as fh:
            fh.write(f"### {args.title}: {len(failed)} test(s)\n\n")
            fh.writelines(f"- `{t}` ({k}): {m}\n" for t, k, m in failed)
    return 0


def _cmd_durations(args: argparse.Namespace) -> int:
    reports = [r for r in args.reports if Path(r).is_file()]
    if not reports:
        print("no junit report found (a shard failed before writing one)")
        return 0
    for report in reports:
        per_file = junit_durations([report], args.prefix)
        print(f"- {Path(report).name}: {len(per_file)} files, {sum(per_file.values()):.0f}s of tests")
    merged = junit_durations(reports, args.prefix)
    Path(args.out).write_text(json.dumps(merged, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"- all: {len(merged)} files, {sum(merged.values()):.0f}s -> {args.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("files", "plan"):
        p = sub.add_parser(name)
        p.add_argument("--shards", type=int, required=True)
        p.add_argument("--durations")
        p.add_argument("--exclude", action="append", default=[])
        p.add_argument("--workers", type=int, default=1, help="pytest-xdist workers per shard (-n)")
        p.add_argument("--file-overhead", type=float, default=0.0, help="seconds of collection per file and worker")
        p.add_argument("--contiguous", action="store_true",
                       help="consecutive ranges of the path order (suites whose files depend on their predecessors)")
        p.add_argument("roots", nargs="+")
        if name == "files":
            p.add_argument("--index", type=int, required=True, help="1-based shard index")
            p.add_argument("--shuffle", type=int, default=None, metavar="SEED",
                           help="print the shard's files in a random order fixed by SEED (nightly random-order run)")
            p.add_argument("--longest-first", action="store_true",
                           help="print the shard's files longest first (for pytest-xdist --no-loadscope-reorder)")
    d = sub.add_parser("durations")
    d.add_argument("--out", required=True)
    d.add_argument("--prefix", default="",
                   help="folder prepended to junit paths that lack it (the suite's pytest rootdir, e.g. tests/integration/)")
    d.add_argument("reports", nargs="+")
    f = sub.add_parser("failures")
    f.add_argument("--title", default="test failure", help="annotation title")
    f.add_argument("--summary", default="", help="file to append the markdown list to ($GITHUB_STEP_SUMMARY)")
    f.add_argument("reports", nargs="+")
    args = ap.parse_args(argv)

    if args.cmd in ("failures", "durations"):
        return (_cmd_failures if args.cmd == "failures" else _cmd_durations)(args)

    files = discover(args.roots, args.exclude)
    if not files:
        raise SystemExit("no test files found")
    durations = load_durations(args.durations)
    split = plan_contiguous if args.contiguous else plan
    buckets = split(files, durations, args.shards, args.workers, args.file_overhead)
    check_partition(files, buckets)
    if args.cmd == "files":
        if not 1 <= args.index <= args.shards:
            raise SystemExit(f"--index must be 1..{args.shards}")
        bucket = buckets[args.index - 1]
        if not bucket:
            raise SystemExit(f"shard {args.index}/{args.shards} is empty: lower the shard count")
        if args.shuffle is not None and args.longest_first:
            raise SystemExit("--shuffle and --longest-first are two different orders: pick one")
        if args.shuffle is not None:
            bucket = list(bucket)
            random.Random(args.shuffle).shuffle(bucket)
        elif args.longest_first:
            bucket = longest_first(bucket, durations, files)
        print("\n".join(bucket))
        return 0
    weight = weights(files, durations, args.workers, args.file_overhead)
    secs = seconds(files, durations)
    unknown = [f for f in files if f not in durations]
    print(f"{len(files)} files in {args.shards} shards ({len(unknown)} without a recorded duration)")
    for i, bucket in enumerate(buckets, 1):
        est = (estimate(bucket, weight) if args.contiguous
               else bucket_cost(bucket, secs, args.workers, args.file_overhead))
        print(f"shard {i}/{args.shards}: {len(bucket)} files, ~{est:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
