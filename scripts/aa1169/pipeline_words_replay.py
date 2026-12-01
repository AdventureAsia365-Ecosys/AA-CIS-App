#!/usr/bin/env python3
"""AA-1169 r4 (S300) — $0 offline replay of the pipeline-word check over stored blog outputs. No model call, no DB, no
network, no write: it reads local JSON only.

The input is a path given on the command line: a JSON file or a directory of JSON files, each holding one of
  - a Writing Lab eval-run item export (`{"item": {"sample_id": ...}, "results": [{"arm", "output_fields": [{"field",
    "text"}]}]}`, the shape of the S300 panel packets' source),
  - one output (`{"seo_title", "meta_description", "content_text", ...}`),
  - a list of either.
Outputs are tenant text: keep them in the gitignored session scratch, never in the repository.

For every reader field (title, meta, body) it prints the sample, arm, field, the F13_leak rule that fires
(`source_notes` for hygiene.LEAK_RE, else the pipeline kind) and the matched phrase; `--quote` adds the sentence (local
reading only). The summary counts outputs with a hit, per kind, which is what the r4 report compares with the panel's
contract-text count. The kill switch is not read (the replay pins it on).

    python3 scripts/aa1169/pipeline_words_replay.py <path> [--arm candidate] [--quote] [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Iterator

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

READER_FIELDS = {"seo_title": "title", "title": "title", "meta_description": "meta", "seo_meta": "meta",
                 "content_text": "body"}


def _files(path: Path) -> list[Path]:
    return sorted(path.glob("*.json")) if path.is_dir() else [path]


def outputs(doc, name: str) -> Iterator[tuple[str, str, dict[str, str]]]:
    """(sample, arm, {field: text}) of every output in one loaded JSON document. A result with no stored text (a
    control arm scored from another run: `output_fields: []`) yields empty fields, so the summary can count it."""
    if isinstance(doc, list):
        for i, d in enumerate(doc):
            yield from outputs(d, f"{name}[{i}]")
        return
    if not isinstance(doc, dict):
        return
    if isinstance(doc.get("results"), list):
        sample = (doc.get("item") or {}).get("sample_id") or name
        for r in doc["results"]:
            fields = {f.get("field"): f.get("text") or "" for f in r.get("output_fields") or [] if isinstance(f, dict)}
            yield sample, r.get("arm") or "?", fields
        return
    fields = {k: v for k, v in doc.items() if k in READER_FIELDS and isinstance(v, str)}
    if fields:
        yield doc.get("sample_id") or name, doc.get("arm") or "-", fields


def findings(fields: dict[str, str]) -> list[dict]:
    """One row per hit: {field, rule, phrase, sentence}. The F13_leak order: LEAK_RE first, else the pipeline kinds."""
    from services.acp_content_writing import pipeline_words as pw
    from services.acp_content_writing.hygiene import LEAK_RE, sentence_spans
    rows = []
    for key, text in fields.items():
        where = READER_FIELDS.get(key)
        if not where:
            continue
        for s in sentence_spans(text or ""):
            m = LEAK_RE.search(s["clean"])
            hits = [("source_notes", m.group(0))] if m else pw.hits(s["clean"])
            rows += [{"field": where, "rule": rule, "phrase": phrase, "sentence": s["clean"]} for rule, phrase in hits]
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("path", help="a JSON file or a directory of JSON files (local scratch)")
    ap.add_argument("--arm", default=None, help="only this arm (e.g. candidate)")
    ap.add_argument("--quote", action="store_true", help="print the sentence too (local reading only)")
    ap.add_argument("--json", action="store_true", help="print the summary as JSON")
    a = ap.parse_args(argv)
    os.environ.setdefault("ENVIRONMENT", "test")
    path = Path(a.path)
    if not path.exists():
        print(f"no such path: {path}", file=sys.stderr)
        return 2
    n = flagged = skipped = 0
    by_rule: Counter = Counter()
    for f in _files(path):
        for sample, arm, fields in outputs(json.loads(f.read_text(encoding="utf-8")), f.stem):
            if a.arm and arm != a.arm:
                continue
            if not fields:
                skipped += 1
                continue
            n += 1
            rows = findings(fields)
            flagged += bool(rows)
            by_rule.update({r["rule"] for r in rows})
            for r in rows:
                line = f"{sample}\t{arm}\t{r['field']}\t{r['rule']}\t'{r['phrase']}'"
                print(line + (f"\t{r['sentence'][:240]}" if a.quote else ""))
    summary = {"outputs": n, "with_a_hit": flagged, "outputs_by_rule": dict(by_rule.most_common()),
               "skipped_no_output_fields": skipped}
    print(json.dumps(summary) if a.json else f"outputs {n}, with a hit {flagged}, by rule {dict(by_rule)}\n"
                                             f"skipped (no output_fields): {skipped}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
