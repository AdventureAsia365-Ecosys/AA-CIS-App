#!/usr/bin/env python3
"""AA-1415 — reconcile the content team's sheet tours with CIS on local files (the offline form of the admin page AA
Catalogue › Sheet reconcile; both use services/ingestion/sheet_reconcile.py). Runs on a laptop: no database, no AWS, no
model call. Its JSON is what scripts/aa1415/sheets_to_cis.py turns into import files and backfill bodies.

  --sheets  sheet tour records (schema aa1415.sheets.v1)
  --cis     the CIS tours (schema aa1415.cis.v1): a JSON document, or the captured output of the read-only export, whose
            tour lines start with "TOUR_JSON=" and end with "COUNT=<n>" (a cut output is refused)

    python3 scripts/aa1415/sheets_reconcile.py --sheets S.json --cis C.json [--out-json R.json] [--out-md R.md] \
        [--out-csv R.csv] [--min-score 0.75] [--high-score 0.95]

The two limits default to the compiled defaults of the settings the page reads.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from services.ingestion import policy  # noqa: E402
from services.ingestion import sheet_reconcile as sr  # noqa: E402

COLUMNS = [("country", "Country"), ("sheet_tours", "In sheets"), ("cis_active", "CIS active"),
           ("cis_phasing_out", "CIS phasing out"), ("cis_retired", "CIS retired / inactive"),
           ("cis_trashed", "CIS trashed"), ("matched_active", "Matched (active)"),
           ("matched_retired_only", "Only in CIS retired"), ("matched_trash_only", "Only in CIS trash"),
           ("missing_in_cis", "Sheet, not in CIS"), ("cis_not_in_sheets", "CIS active, not in sheets"),
           ("differing", "Matched, differing"), ("low_confidence", "Low confidence"),
           ("removal_still_active", "Removal list, still active"), ("removal_phasing_out", "Removal list, phasing out")]
CSV_HEADER = ["status", "country", "sheet_key", "sheet_title", "cis_tour_id", "cis_title", "cis_state", "phasing_out",
              "score", "confidence", "diffs", "source_file", "source_tab", "source_row"]


def parse_cis_text(text: str) -> dict:
    """A JSON document, or the export's stdout (TOUR_JSON= lines and a COUNT= line)."""
    if text.lstrip().startswith("{"):
        return sr.prepare_cis(json.loads(text))
    tours, expected = [], None
    for line in (raw.strip() for raw in text.splitlines()):
        if line.startswith("TOUR_JSON="):
            tours.append(json.loads(line[len("TOUR_JSON="):]))
        elif line.startswith("COUNT="):
            expected = int(line[len("COUNT="):])
    if expected is None:
        raise sr.InputError("CIS export output has no COUNT= line: the run did not finish")
    if expected != len(tours):
        raise sr.InputError(f"CIS export output holds {len(tours)} tour lines, COUNT={expected}: output was cut")
    return sr.prepare_cis({"schema": sr.CIS_SCHEMA, "tours": tours})


def _removal_lines(title: str, rows: list[dict]) -> list[str]:
    return ["", f"{title}: {len(rows)}"] + [
        f"- {r['country']} {r['sheet_key']} {r['title']} (published: {'yes' if r['published'] else 'no'})"
        for r in rows]


def render_markdown(res: dict) -> str:
    lines = ["| " + " | ".join(h for _, h in COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    lines += ["| " + " | ".join(str(r[k]) for k, _ in COLUMNS) + " |" for r in res["per_country"]]
    lines.append("| **Total** | " + " | ".join(f"**{res['totals'].get(k, 0)}**" for k, _ in COLUMNS[1:]) + " |")
    lines += ["", "Field differences of matched tours (count of tours):", ""]
    lines += [f"- {name}: " + "; ".join(f"{k} {n}" for k, n in c.items()) for name, c in res["field_loss"].items()]
    lines += _removal_lines("Removal-list tours still active in CIS", res["removal_still_active"])
    lines += _removal_lines("Removal-list tours already phasing out in CIS", res["removal_phasing_out"])
    lines += ["", f"Overlap pairs with both tours live in CIS: {len(res['overlap_pairs_live'])}"]
    return "\n".join(lines) + "\n"


def _source_cells(row: dict) -> list:
    src = row.get("source") or {}
    return [src.get("file"), src.get("tab"), src.get("row")]


def render_csv(res: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_HEADER)
    for m in res["matched"]:
        w.writerow(["matched", m["country"], m["sheet_key"], m["sheet_title"], m["cis_tour_id"], m["cis_title"],
                    m["cis_state"], "yes" if m["phasing_out"] else "", m["score"], m["confidence"],
                    "; ".join(m["diffs"]), *_source_cells(m)])
    for m in res["missing_in_cis"]:
        w.writerow(["sheet_only", m["country"], m["sheet_key"], m["sheet_title"], *[""] * 7, *_source_cells(m)])
    for c in res["cis_not_in_sheets"]:
        w.writerow(["cis_only", c["cis_country"], "", "", c["cis_tour_id"], c["cis_title"], c["cis_state"],
                    "yes" if c["phasing_out"] else "", "", "", "", c.get("source_file"), "", ""])
    return buf.getvalue()


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--sheets", required=True, type=Path)
    ap.add_argument("--cis", required=True, type=Path)
    ap.add_argument("--min-score", type=float, default=policy.SEEDED[policy.RECONCILE_MIN_SCORE_KEY])
    ap.add_argument("--high-score", type=float, default=policy.SEEDED[policy.BACKFILL_MIN_SCORE_KEY])
    ap.add_argument("--out-json", type=Path)
    ap.add_argument("--out-md", type=Path)
    ap.add_argument("--out-csv", type=Path)
    a = ap.parse_args(argv)
    try:
        sheets = sr.prepare_sheets(json.loads(a.sheets.read_text(encoding="utf-8")))
        res = sr.reconcile(sheets, parse_cis_text(a.cis.read_text(encoding="utf-8")), a.min_score, a.high_score)
    except ValueError as e:   # InputError and JSONDecodeError
        print(f"error: {e}", file=sys.stderr)
        return 2
    md = render_markdown(res)
    for path, body in ((a.out_json, json.dumps(res, ensure_ascii=False, indent=1)), (a.out_csv, render_csv(res)),
                       (a.out_md, md)):
        if path:
            path.write_text(body, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
