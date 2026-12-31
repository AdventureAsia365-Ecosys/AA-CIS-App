"""AA-1494 — what an import keeps about itself, and the report staff download.

The import writes one line per row of the chosen tabs in ``shared.pipeline_runs.ingest_details.rows`` (:func:`lines`),
in the transaction that writes the tours, beside ``tabs`` and ``imported_by``. A line holds the name, the SKU as the
sheet has it, the tab, the sheet row, the result, the reason code and the tour id: no price, no contact, no supplier,
and never the text a check found. The CSV (:func:`to_csv`) is those lines, so its counts are the ones of the result card
for good: a later decision of Duplicate Review adds the tour id, it does not move the row to another result.

An import of before AA-1494 has no lines: it can be neither downloaded nor undone (``recorded`` is false).
"""
from __future__ import annotations

import csv
import io
from collections import Counter
from typing import Any, Iterable, Mapping, Optional

from shared.repository.raw_tour_repository import stored_tab

NEW, REVIEW, SKIPPED = "new", "review", "skipped"
_RESULT_OF = {"ready": NEW, "review": REVIEW, "blocked": SKIPPED}
RESULT_LABELS = {NEW: "New tour", REVIEW: "Duplicate Review", SKIPPED: "Not saved"}
INSERT_FAILED, SKU_SHARED = "insert_failed", "sku_shared"
# Every code a line may carry: the reasons of upload_preview.py, the checks of row_checks.py, the drops of jev_gates.py.
REASON_LABELS = {
    "missing_name": "No tour name",
    "empty_itinerary": "Needs an itinerary: the cell is empty",
    "needs_itinerary": "Needs an itinerary: the text is too short",
    "thin_itinerary": "No day-by-day itinerary",
    "not_a_tour": "Not a tour",
    "unavailable": "The row says the tour is not available",
    "period_past": "The period is in the past",
    "cell_too_long": "A cell is too long",
    INSERT_FAILED: "The database refused the row",
    "duplicate_tour": "A tour with this name is already in CIS",
    "duplicate_of_existing": "The same tour is already in CIS",
    "same_itinerary": "A tour in CIS has the same itinerary",
    "similar_itinerary": "A tour in CIS has a similar itinerary",
    "duplicate_in_file": "Another row of this file is the same tour",
    "match_list": "Paired with an old tour by the match list",
    SKU_SHARED: "Saved without its SKU: another tour has it",
    "sku_format": "Check the SKU: unusual format",
    "sku_country": "Check the SKU: it names another country",
    "country_from_tab": "The country was taken from the tab",
    "net_price": "Check the price: net or agent wording",
    "contact": "Check the text: contact details",
    "supplier_name": "Check the text: supplier name",
    "web_scraps": "Check the text: web page leftovers",
    "elephant": "Elephants: a person has to look at it",
}
UNDONE = "Removed again: the import was undone"
WAITING_DROPPED = "Taken out of Duplicate Review: the import was undone"
CSV_COLUMNS = ("SKU", "Name", "Tab", "Row", "Result", "Reason", "Tour ID")
_FORMULA_LEADS = ("=", "+", "-", "@", "\t", "\r")
_TEXT = ("src_name", "sku", "source_tab", "source_row_from")


def place(row: Mapping[str, Any]) -> tuple:
    """(tab, row) as the key that joins a line of the import with its tour. The line has the tab name as the workbook
    has it, the tour has it as :func:`stored_tab` keeps it: compare the two only through here."""
    return stored_tab(row.get("source_tab")), row.get("source_row_from")


def decided_tours(ledger: Iterable[Mapping[str, Any]], tours: Iterable[Mapping[str, Any]]) -> dict[tuple, str]:
    """:func:`place` -> the tour a decision of Duplicate Review made from that row, out of the ``tours`` of the import.
    A place two lines have (tabs whose names differ only by the spaces around them) names no tour."""
    ledger = list(ledger)
    own, lines_at = {x.get("tour_id") for x in ledger}, Counter(place(x) for x in ledger)
    return {place(t): t["tour_id"] for t in tours if t["tour_id"] not in own and lines_at[place(t)] == 1}


def lines(rows: Iterable[Mapping[str, Any]], sheet_skus: Iterable[Any], placements: Iterable[Any],
          failed: Iterable[Mapping[str, Any]], sku_refused: Iterable[int]) -> list[dict]:
    """One line per parsed row, in the order of the file. ``failed``: the rows the database refused; ``sku_refused``:
    the indexes of the rows saved without their SKU. Called after the insert, when a written row carries its
    ``tour_id``."""
    failed_ids, refused, out = {id(r) for r in failed}, set(sku_refused), []
    for i, (row, sku, placed) in enumerate(zip(rows, sheet_skus, placements)):
        result, codes = _RESULT_OF[placed.kind], [(placed.entry or {}).get("reason")]
        if id(row) in failed_ids:
            result, codes = SKIPPED, [INSERT_FAILED]
        elif i in refused:
            codes.append(SKU_SHARED)
        codes += [f.check for f in placed.findings]
        out.append({**{k: row.get(k) for k in _TEXT}, "sku": sku, "result": result,
                    "reasons": list(dict.fromkeys(c for c in codes if c)),
                    "tour_id": str(row["tour_id"]) if result == NEW and row.get("tour_id") else None})
    return out


def counts(ledger: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    out = {NEW: 0, REVIEW: 0, SKIPPED: 0}
    for line in ledger:
        out[line["result"]] += 1
    return out


def _text(value: Any) -> str:
    """A cell a spreadsheet shows and never runs (CSV formula injection)."""
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(_FORMULA_LEADS) else text


def _reason(line: Mapping[str, Any], *more: Optional[str]) -> str:
    known = [REASON_LABELS.get(c, c.replace("_", " ")) for c in line.get("reasons") or []]
    return "; ".join([*known, *(m for m in more if m)])


def to_csv(ledger: Iterable[Mapping[str, Any]], *, decided: Mapping[tuple, str], removed: Iterable[str],
           dropped: Iterable[Iterable[Any]] = ()) -> str:
    """The report. ``decided``: :func:`place` -> the tour a decision of Duplicate Review made from it; ``removed``:
    the tours an undo of this import took away; ``dropped``: (tab, row) of the rows that undo took out of Duplicate
    Review (a row a person bypassed or merged before has no tour either, and is not one of them). Starts with a byte
    order mark, so Excel reads the letters of any language."""
    gone, waiting, buf = set(removed), {(stored_tab(tab), row) for tab, row in dropped}, io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(CSV_COLUMNS)
    for line in ledger:
        tour_id, note = line.get("tour_id"), None
        if line["result"] == REVIEW:
            tour_id = decided.get(place(line))
            note = WAITING_DROPPED if place(line) in waiting and tour_id is None else None
        if tour_id in gone:
            note = UNDONE
        w.writerow([_text(line.get("sku")), _text(line.get("src_name")), _text(line.get("source_tab")),
                    line.get("source_row_from") or "", RESULT_LABELS[line["result"]], _reason(line, note),
                    tour_id or ""])
    return buf.getvalue()
