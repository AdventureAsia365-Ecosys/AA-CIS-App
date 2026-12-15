#!/usr/bin/env python3
"""AA-1415 items 7, 8 and 10 (S313, S314) — turn the reconcile of the content team's sheets with CIS into what CIS
takes in. Runs on a laptop on local files only: no database, no AWS, no model call, nothing written to CIS.

Inputs (root repo, not committed: the sheets hold supplier data):
  --reconcile  the JSON of scripts/aa1415/sheets_reconcile.py (schema aa1415.reconcile.v1: ``matched``,
               ``missing_in_cis``)
  --sheets     the normalised sheet tours (schema aa1415.sheets.v1, ``tours`` keyed by ``key``), with the content
               fields when the extract has them: summary / overview, highlights, inclusions, exclusions, price_text,
               group_size, best_time_to_go, activities, links, sku, duration_text, itinerary_text, subtitle,
               description, period, feature, supplier

Commands:
  missing-xlsx   the sheet tours not in CIS as one import file per country in the CIS template (tab "Tour Data", the
                 19 template columns plus SOURCE FILE / SOURCE TAB / SOURCE ROW, which the Upload keeps as source
                 cells),
                 to go through Upload > Dup Review as usual (item 7: nothing is written to tours without review).
  backfill-body  the body of POST /admin/raw-tours/sheet-backfill for the matched pairs whose CIS tour is active: per
                 pair the tour id, the score, the sheet key and source, and the sheet's values of the fields the
                 backfill may fill. The route decides what is empty in CIS (item 10); its dry run is the review.
                 The route refuses a body larger than cis.content.sheet_backfill.max_items (default 200): build
                 one body per country with --country (the largest country of the reconcile has 125 pairs).
  snapshot       the sheet tours as the admin page Sheet reconcile reads them (bronze bucket,
                 content-sheets/latest.json): titles, countries, day counts, which fields have text, the
                 removal flag, file name / tab / row. File ids, suppliers and source text are left out, a web
                 address in a file name too; the command refuses to write when an e-mail address, a phone number or a file id is left anywhere.

    python3 scripts/aa1415/sheets_to_cis.py missing-xlsx --reconcile R.json --sheets S.json --out-dir DIR [--country X]
    python3 scripts/aa1415/sheets_to_cis.py backfill-body --reconcile R.json --sheets S.json --out body.json \
        [--country X]
    python3 scripts/aa1415/sheets_to_cis.py snapshot --sheets S.json --read-at 2026-12-12 --out latest.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any, Optional

TEMPLATE_COLUMNS = ("COUNTRY", "NAME", "SUBTITLE", "DURATION", "SUMMARY", "HIGHLIGHTS", "ITINERARIES", "PROVIDER",
                    "ACTIVITIES", "INCLUDES", "EXCLUDES", "SKU", "DESCRIPTION", "PERIOD", "PRICE", "LINKS",
                    "GROUP_SIZE", "FEATURE", "BEST_TIME_TO_GO")
SOURCE_COLUMNS = ("SOURCE FILE", "SOURCE TAB", "SOURCE ROW")
# backfill field (raw_tours) -> sheet keys, first non-empty wins
BACKFILL_MAP: dict[str, tuple[str, ...]] = {
    "src_summary": ("summary", "overview"),
    "src_highlights": ("highlights",),
    "inclusions": ("inclusions",),
    "exclusions": ("exclusions",),
    "price_raw": ("price_text",),
    "group_size": ("group_size",),
    "best_time_to_go": ("best_time_to_go",),
    "activities": ("activities",),
    "links": ("links",),
    "sku": ("sku",),
    "duration": ("duration_text",),
}
TEMPLATE_MAP: dict[str, tuple[str, ...]] = {
    "COUNTRY": ("country",), "NAME": ("title",), "SUBTITLE": ("subtitle",), "DURATION": ("duration_text",),
    "SUMMARY": ("summary", "overview"), "HIGHLIGHTS": ("highlights",), "ITINERARIES": ("itinerary_text",),
    "PROVIDER": ("supplier",), "ACTIVITIES": ("activities",), "INCLUDES": ("inclusions",),
    "EXCLUDES": ("exclusions",), "SKU": ("sku",), "DESCRIPTION": ("description",), "PERIOD": ("period",),
    "PRICE": ("price_text",), "LINKS": ("links",), "GROUP_SIZE": ("group_size",), "FEATURE": ("feature",),
    "BEST_TIME_TO_GO": ("best_time_to_go",),
}


def text(value: Any) -> Optional[str]:
    """A sheet value as cell text: lists one item per line, the literal 'None' and empty text as None; a dict or a bool
    (an extract's inferred note, a "filled" flag) is not source text."""
    if value is None or isinstance(value, (dict, bool)):
        return None
    if isinstance(value, (list, tuple)):
        items = [t for t in (text(v) for v in value) if t]
        return "\n".join(items) if items else None
    out = str(value).strip()
    return None if not out or out == "None" else out


def pick(tour: dict, keys: tuple[str, ...]) -> Optional[str]:
    for k in keys:
        v = text(tour.get(k))
        if v:
            return v
    return None


def load(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sheets_by_key(sheets: dict) -> dict[str, dict]:
    return {t["key"]: t for t in sheets.get("tours", []) if t.get("key")}


def backfill_body(reconcile: dict, sheets: dict, country: Optional[str] = None) -> dict:
    """{items: [...]} for the active matched pairs (low-confidence pairs included: the route lists them)."""
    by_key = sheets_by_key(sheets)
    items = []
    for m in reconcile.get("matched", []):
        if m.get("cis_state") != "active" or (country and m.get("country") != country):
            continue
        tour = by_key.get(m.get("sheet_key"))
        if tour is None:
            continue
        fields = {f: v for f, keys in BACKFILL_MAP.items() if (v := pick(tour, keys))}
        if not fields:
            continue
        items.append({"tour_id": m["cis_tour_id"], "score": float(m.get("score") or 0), "sheet_key": m["sheet_key"],
                      "source": m.get("source") or tour.get("source"), "fields": fields})
    return {"items": items, "apply": False}


def missing_rows(reconcile: dict, sheets: dict, country: Optional[str] = None) -> dict[str, list[list]]:
    """{country: [row, ...]} of the sheet tours not in CIS, in the template's column order."""
    by_key = sheets_by_key(sheets)
    out: dict[str, list[list]] = {}
    for m in reconcile.get("missing_in_cis", []):
        if country and m.get("country") != country:
            continue
        tour = dict(by_key.get(m.get("sheet_key")) or {})
        tour.setdefault("title", m.get("sheet_title"))
        tour.setdefault("country", m.get("country"))
        src = m.get("source") or tour.get("source") or {}
        row = [pick(tour, TEMPLATE_MAP[c]) for c in TEMPLATE_COLUMNS]
        row += [src.get("file"), src.get("tab"), src.get("row")]
        out.setdefault(m.get("country") or "Unknown", []).append(row)
    return out


def write_xlsx(rows_by_country: dict[str, list[list]], out_dir: str) -> list[Path]:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    Path(out_dir).mkdir(parents=True, exist_ok=True)
    written = []
    for country, rows in sorted(rows_by_country.items()):
        wb = Workbook()
        ws = wb.active
        ws.title = "Tour Data"
        ws.append(list(TEMPLATE_COLUMNS + SOURCE_COLUMNS))
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in rows:
            ws.append(row)
        path = Path(out_dir) / f"{country.upper().replace(' ', '_')}_missing_in_cis.xlsx"
        wb.save(path)
        written.append(path)
    return written


SNAPSHOT_FIELDS = ("highlights", "inclusions", "exclusions", "best_time_to_go", "price_text")
_WEB_ADDRESS = re.compile(
    r"(?:https?://)?(?:[\w-]+\.)+(?:com|net|org|info|travel|asia|[a-z]{2})(?:/\S*)?(?![\w.])", re.I)
_NOT_ALLOWED = {
    "an e-mail address": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "a phone number": re.compile(r"(?<![\w-])\+?\d[\d\s().-]{8,}\d(?![\w-])"),
    "a file id": re.compile(r"(?<![\w-])(?=[\w-]*\d)(?=[\w-]*[A-Z])(?=[\w-]*[a-z])[\w-]{25,}(?![\w-])"),
}


def _file_name(name: Any) -> str:
    """The file's name without a web address in it (a supplier's site is contact data)."""
    return " ".join(_WEB_ADDRESS.sub("supplier website", str(name or "")).split())


def snapshot(sheets: dict, read_at: str) -> dict:
    """The sheet tours with the keys the Sheet reconcile page needs, and nothing else; ValueError when a contact detail
    or a file id would be left in."""
    tours = []
    for t in sheets.get("tours", []):
        src = t.get("source") or {}
        flags = t.get("fields") or {}
        tours.append({
            "key": t["key"], "country": t["country"], "countries": t.get("countries") or [t["country"]],
            "title": t["title"], "aliases": t.get("aliases") or [], "days": t.get("days"),
            "itinerary_day_count": t.get("itinerary_day_count"), "removal": bool(t.get("removal")),
            "fields": {f: bool(flags.get(f) or text(t.get(f))) for f in SNAPSHOT_FIELDS},
            "source": {"file": _file_name(src.get("file")), "tab": src.get("tab"), "row": src.get("row")}})
    for t in tours:
        words = [t["key"], t["title"], *t["aliases"], t["source"]["file"], str(t["source"]["tab"] or "")]
        for what, pattern in _NOT_ALLOWED.items():
            if any(pattern.search(w) for w in words):
                raise ValueError(f"tour {t['key']}: its title, file or tab name holds {what}; clean the record first")
    return {"schema": "aa1415.sheets.v1", "read_at": date.fromisoformat(read_at).isoformat(), "tours": tours}


def write_snapshot(args: argparse.Namespace) -> int:
    doc = snapshot(load(args.sheets), args.read_at)
    Path(args.out).write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {args.out}: {len(doc['tours'])} tours, read {doc['read_at']}")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("missing-xlsx", "backfill-body"):
        p = sub.add_parser(name)
        p.add_argument("--reconcile", required=True)
        p.add_argument("--sheets", required=True)
        p.add_argument("--country")
        if name == "missing-xlsx":
            p.add_argument("--out-dir", required=True)
        else:
            p.add_argument("--out", required=True)
    p = sub.add_parser("snapshot")
    p.add_argument("--sheets", required=True)
    p.add_argument("--read-at", required=True, help="the day the sheets were read (YYYY-MM-DD)")
    p.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "snapshot":
        return write_snapshot(args)
    reconcile, sheets = load(args.reconcile), load(args.sheets)
    if args.cmd == "missing-xlsx":
        rows = missing_rows(reconcile, sheets, args.country)
        for path in write_xlsx(rows, args.out_dir):
            print(f"wrote {path}")
        print("tours: " + ", ".join(f"{c} {len(r)}" for c, r in sorted(rows.items())))
        return 0
    body = backfill_body(reconcile, sheets, args.country)
    Path(args.out).write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    counts: dict[str, int] = {}
    for it in body["items"]:
        for f in it["fields"]:
            counts[f] = counts.get(f, 0) + 1
    print(f"wrote {args.out}: {len(body['items'])} pairs; sheet values per field: {json.dumps(counts)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
