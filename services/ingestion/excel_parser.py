"""The S0 Upload parser: an uploaded supplier workbook -> one record per tour (raw_tours fields).

AA-1415 (S313, root audit docs/audits/2026-12-15-S313-aa1415-sheets-reconcile/ sections 4 and 5): every tab is read,
not only the first one. Each tab is classified by its header row and content (``TabReport.kind``):

    template    one row per tour (the 19-column template)                       imported by default
    block       one header row per tour (with NAME), then a row per itinerary day imported by default
    copy        a tour tab whose tours all appear in an earlier tour tab         imported only when chosen
    prices      net rates (hotels, transfers)                                    never imported as tours
    suppliers   suppliers or contacts                                            never imported as tours
    duplicates  pairs of overlapping tours, removal lists                        never imported as tours
    reference   anything else (flights, halal places, statistics, no header)     never imported as tours

The header row is the row with the most known column names in the first rows of the tab (admin setting
cis.content.upload.header_scan_rows, CIS 546). A column the mapping leaves out is listed in ``TabReport.unmatched`` (the
Upload preview shows it) and its cells are kept in the tour's ``raw_data``; nothing is dropped silently. A block tour's
continuation rows add every column (text columns are appended, a single-value column fills only when still empty),
and each tour records its tab and rows (``source_tab``, ``source_row_from``, ``source_row_to``).
"""
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Optional

import structlog

from shared.country_resolver import country_from_tab, resolve_country
from shared.llm_client.column_mapper import map_columns, normalize_header

logger = structlog.get_logger()

# AA-1415: the combined "INCLUSIONS & EXCLUSIONS" column of the Laos block tabs, split into the two fields on finish.
INCL_EXCL = "inclusions_exclusions"

COLUMN_MAP = {
    "tour id":            "tour_id_external",
    "sku":                "sku",
    "country":            "country",
    "region":             "region",
    "name":               "src_name",
    "subtitle":           "src_subtitle",
    "duration":           "duration",
    "group size":         "group_size",
    "period":             "period",
    "summary":            "src_summary",
    "description":        "src_description",
    "highlights":         "src_highlights",
    "itineraries":        "src_itineraries",
    "itinerary":          "src_itineraries",
    "itinerary_summary":  "src_itineraries",
    "trip_type":          "trip_type",
    "price_usd":          "price_raw",
    "tour_id":            "tour_id_external",
    "inclusions":         "inclusions",
    "exclusions":         "exclusions",
    "includes":           "inclusions",
    "excludes":           "exclusions",
    "provider":           "provider",
    "price":              "price_raw",
    "links":              "links",
    "activities":         "activities",
    "feature":            "feature",
    "best time to go":    "best_time_to_go",
    "source_name":        "src_name",
    "source_subtitle":    "src_subtitle",
    "source_summary":     "src_summary",
    "source_highlights":  "src_highlights",
    "source_itineraries": "src_itineraries",
    "aa_name":            "src_name",
    "aa_subtitle":        "src_subtitle",
    "aa_summary":         "src_summary",
    "aa_highlights":      "src_highlights",
    "aa_itineraries":     "src_itineraries",
    "seo_title":          "seo_title",
    "seo_meta":           "seo_meta",
    # AA-1415: spellings the content team's sheets use (root audit section 4a).
    "type":                     "trip_type",
    "tour type":                "trip_type",
    "link":                     "links",
    "link to website":          "links",
    "link to wedsite":          "links",
    "link / website":           "links",
    "inclusions & exclusions":  INCL_EXCL,
    "inclusions and exclusions": INCL_EXCL,
    "includes & excludes":      INCL_EXCL,
}

# AA_* columns are AI-rewritten OUTPUT, never a source of truth for src_* fields — they must never
# win over (or silently stand in for) a real source column, regardless of column order in the file.
_AA_ALIAS_COLUMNS = {"aa_name", "aa_subtitle", "aa_summary", "aa_highlights", "aa_itineraries"}

# Columns that only ever appear in an exported/reviewed file (never a raw supplier upload). Presence
# of any of these means this is not a file we should ingest as new source data. AA_ITINERARIES is
# deliberately NOT in this set — it's handled by _AA_ALIAS_COLUMNS priority resolution below instead,
# so a legitimate raw file carrying both SOURCE_ITINERARIES and AA_ITINERARIES still ingests correctly
# (Nghiep decision, AA-343: reject-on-AA_ITINERARIES would make it impossible to ever ingest that
# combination, whereas the priority fix alone already fully closes the corruption vector).
_EXPORT_FILE_MARKERS = {"audit_status", "publish_ready", "fields_updated"}
_EXPORT_FILE_PREFIX = "dfs_"
# The first row of a reviewed export names column groups; the real header is the row below it.
_GROUP_LABELS = {"identity", "source", "final content", "seo", "audit", "dfs context"}

TEMPLATE, BLOCK, COPY = "template", "block", "copy"
PRICES, SUPPLIERS, DUPLICATES, REFERENCE = "prices", "suppliers", "duplicates", "reference"
TOUR_KINDS = frozenset({TEMPLATE, BLOCK})            # imported when the caller names no tab
IMPORTABLE_KINDS = frozenset({TEMPLATE, BLOCK, COPY})  # may be chosen; the rest never becomes a tour

# Header words of the tabs that are not tours (root audit section 1): matched as whole words of the normalised header.
_DUPLICATE_WORDS = ("overlap", "overlapping", "duplicate", "duplicates", "similar", "tour 1", "tour 2", "remove",
                    "removal", "delete")
_SUPPLIER_WORDS = ("email", "e mail", "phone", "tel", "telephone", "mobile", "contact", "whatsapp", "address",
                   "hotline", "person in charge")
_PRICE_WORDS = ("rate", "rates", "net", "single", "double", "twin", "triple", "room", "room type", "hotel", "vehicle",
                "sedan", "van", "per pax")
# A cell of these columns is never copied into raw_data (business contact details stay in the supplier tab).
_CONTACT_WORDS = ("email", "e mail", "phone", "tel", "telephone", "mobile", "whatsapp", "contact", "hotline")
# Fields a block tour's continuation rows append to (multi-line text); any other field only fills when still empty.
_APPEND_FIELDS = frozenset({"src_itineraries", "src_highlights", "src_summary", "src_description", "inclusions",
                            "exclusions", INCL_EXCL, "activities", "links", "feature", "period", "best_time_to_go"})
_TOUR_CONTENT = frozenset({"src_itineraries", "src_summary", "src_highlights", "src_description", "inclusions",
                           "exclusions", INCL_EXCL, "duration"})
_RAW_EXTRA_FIELDS = ("region", "trip_type", "seo_title", "seo_meta")
_INCL_HEAD = re.compile(r"^\s*(inclusions?|included|includes|what'?s included)\b\s*[:\-]?\s*", re.I)
_EXCL_HEAD = re.compile(r"^\s*(exclusions?|excluded|excludes|not included|what'?s not included)\b\s*[:\-]?\s*", re.I)


def group_size_from_cell(value: Any) -> Any:
    """AA-690 (S206): Excel turns a group-size range typed as "2-10" into a date (2026-02-10), and the
    cell then reaches us as a datetime. Measured: 87 of 177 group_size values in 6 supplier files were
    dates. Both parts of such a range are <= 12 (else Excel keeps it as text), so the range is the
    month and the day, smaller first: 2026-02-10 → "2-10", 2026-12-01 → "1-12". Anything else is
    returned unchanged."""
    if isinstance(value, (datetime, date)):
        low, high = sorted((value.month, value.day))
        return f"{low}-{high}"
    return value


def split_inclusions_exclusions(text: Optional[str]) -> tuple[Optional[str], Optional[str], bool]:
    """(inclusions, exclusions, split) of an "INCLUSIONS & EXCLUSIONS" cell. The block is cut at its INCLUSIONS /
    EXCLUSIONS heading lines (the content team's sub-rows); without an exclusions heading nothing can be told apart:
    the whole block stays the inclusions and ``split`` is False (the Upload flags it in raw_data)."""
    if not text:
        return None, None, False
    incl: list[str] = []
    excl: list[str] = []
    target: Optional[list[str]] = None
    lead: list[str] = []
    seen_excl = False
    for line in text.splitlines():
        if _EXCL_HEAD.match(line):
            target, seen_excl = excl, True
            rest = _EXCL_HEAD.sub("", line, count=1).strip()
        elif _INCL_HEAD.match(line):
            target = incl
            rest = _INCL_HEAD.sub("", line, count=1).strip()
        else:
            rest = line
            (target if target is not None else lead).append(rest)
            continue
        if rest:
            target.append(rest)
    if not seen_excl:
        return text.strip() or None, None, False
    incl = lead + incl

    def _join(lines: list[str]) -> Optional[str]:
        out = "\n".join(lines).strip()
        return out or None
    return _join(incl), _join(excl), True


def _has_word(header: str, words: tuple[str, ...]) -> bool:
    padded = f" {header} "
    return any(f" {w} " in padded for w in words)


def _cell_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    cleaned = str(value).strip()
    return cleaned if cleaned and cleaned.lower() != "nan" else None


@dataclass
class TabReport:
    """What the Upload found in one tab (the preview lists every tab)."""
    name: str
    kind: str
    header_row: Optional[int] = None      # 1-based sheet row; None = no header found
    rows: int = 0                         # data rows with any text below the header
    tours: int = 0                        # rows that start a tour (a NAME)
    selected: bool = False                # its tours are imported
    mapped: dict = field(default_factory=dict)       # column as written -> raw_tours field
    unmatched: list = field(default_factory=list)    # columns the import leaves out (kept in raw_data)
    no_itinerary: list = field(default_factory=list)  # [{src_name, row}] tours without itinerary text
    llm_used: bool = False
    note: Optional[str] = None

    @property
    def importable(self) -> bool:
        return self.kind in IMPORTABLE_KINDS

    def as_dict(self) -> dict:
        return {"name": self.name, "kind": self.kind, "header_row": self.header_row, "rows": self.rows,
                "tours": self.tours, "selected": self.selected, "importable": self.importable,
                "mapped": dict(self.mapped), "unmatched": list(self.unmatched),
                "no_itinerary": list(self.no_itinerary), "no_itinerary_count": len(self.no_itinerary),
                "llm_used": self.llm_used, "note": self.note}


def preview_tabs(tabs) -> dict:
    """The Upload preview's tab part: every tab (``TabReport.as_dict``), the columns the selected tabs leave out and
    their tours without an itinerary."""
    out = [t.as_dict() for t in list(tabs or []) if isinstance(t, TabReport)]
    chosen = [t for t in out if t["selected"]]
    return {"tabs": out,
            "dropped_columns": [{"tab": t["name"], "column": c} for t in chosen for c in t["unmatched"]],
            "no_itinerary": [{"tab": t["name"], **n} for t in chosen for n in t["no_itinerary"]]}


@dataclass
class _Sheet:
    name: str
    rows: list            # list of tuples of cell values, index 0 = sheet row 1
    header_row: Optional[int] = None
    headers: list = field(default_factory=list)   # (column index, header as written)
    report: Optional[TabReport] = None
    columns: Any = None   # ColumnMap


class ExcelParser:
    def __init__(self, file_path: str, source_file: str = None, tabs: Optional[list] = None):
        self.file_path = file_path
        self.source_file = source_file
        # None = the tour tabs (template and block); a list = exactly these tab names (unknown names refused).
        self.requested_tabs = list(tabs) if tabs is not None else None
        self.tabs: list[TabReport] = []

    # ── workbook ─────────────────────────────────────────────────────────────────────────────────────────────────
    def _load(self) -> list[_Sheet]:
        from openpyxl import load_workbook

        wb = load_workbook(self.file_path, data_only=True)
        try:
            return [_Sheet(ws.title, [tuple(r) for r in ws.iter_rows(values_only=True)]) for ws in wb.worksheets]
        finally:
            wb.close()

    @staticmethod
    def _header_score(row: tuple, known: set) -> int:
        score = 0
        for v in row:
            h = normalize_header(_cell_text(v) or "")
            if not h or h in _GROUP_LABELS:
                continue
            if h in known or _has_word(h, _DUPLICATE_WORDS + _SUPPLIER_WORDS + _PRICE_WORDS):
                score += 1
        return score

    def _find_header(self, sheet: _Sheet, scan_rows: int, single: bool) -> None:
        known = {normalize_header(k) for k in COLUMN_MAP}
        best, best_score = None, 0
        for i, row in enumerate(sheet.rows[:scan_rows]):
            s = self._header_score(row, known)
            if s > best_score:
                best, best_score = i, s
        if best is None and single and sheet.rows:
            # A one-tab file with no known column name: the first row (the row below a group-label row) is the header,
            # and the column mapper may ask the LLM (the behaviour before AA-1415).
            first = [normalize_header(_cell_text(v) or "") for v in sheet.rows[0]]
            best = 1 if any(c in _GROUP_LABELS for c in first) and len(sheet.rows) > 1 else 0
        if best is None:
            return
        sheet.header_row = best + 1
        width = max((len(r) for r in sheet.rows), default=0)
        hdr = list(sheet.rows[best]) + [None] * (width - len(sheet.rows[best]))
        sheet.headers = [(i, _cell_text(v) or "") for i, v in enumerate(hdr)]

    def _data_rows(self, sheet: _Sheet):
        """(sheet row number, cells) of every row below the header that holds any text."""
        for offset, row in enumerate(sheet.rows[sheet.header_row:]):
            if any(_cell_text(v) for v in row):
                yield sheet.header_row + offset + 1, row

    def _classify(self, sheet: _Sheet, allow_llm: bool, single: bool = False) -> TabReport:
        rep = TabReport(name=sheet.name, kind=REFERENCE)
        if not sheet.rows or not any(any(_cell_text(v) for v in r) for r in sheet.rows):
            rep.note = "empty tab"
            return rep
        if sheet.header_row is None:
            rep.note = "no header row in the first rows of the tab"
            rep.rows = sum(1 for r in sheet.rows if any(_cell_text(v) for v in r))
            return rep
        rep.header_row = sheet.header_row
        named = [h for _, h in sheet.headers if h]
        norm = [normalize_header(h) for h in named]
        if allow_llm and any(_has_word(h, _DUPLICATE_WORDS + _SUPPLIER_WORDS + _PRICE_WORDS) for h in norm):
            # A tab whose headers already say supplier / price / overlap list never costs a model call.
            allow_llm = False
        cm = map_columns(named, COLUMN_MAP, allow_llm=allow_llm)
        sheet.columns = cm
        rep.llm_used = cm.llm_used
        rep.mapped = {h: cm.mapping[h.strip().lower()] for h in named if h.strip().lower() in cm.mapping}
        rep.unmatched = list(cm.unmatched)
        # Data in a column without a header is never dropped silently either.
        for idx, h in sheet.headers:
            if not h and any(_cell_text(r[idx]) for r in sheet.rows[sheet.header_row:] if idx < len(r)):
                rep.unmatched.append(self._blank_header(idx))
        fields = set(rep.mapped.values())
        data = list(self._data_rows(sheet))
        rep.rows = len(data)
        name_idx = self._first_col(sheet, rep.mapped, "src_name")
        rep.tours = sum(1 for _, r in data if name_idx is not None and _cell_text(self._at(r, name_idx)))
        has_itin = "src_itineraries" in fields
        if any(_has_word(h, _DUPLICATE_WORDS) for h in norm) and not has_itin:
            rep.kind = DUPLICATES
        elif "src_name" in fields and (fields & _TOUR_CONTENT or single):
            # A one-tab file with a NAME column is a tour list, as before AA-1415; in a workbook a tour tab also
            # needs a tour content column (itinerary, summary, highlights, ...), so a supplier list is not one.
            continuation = rep.rows - rep.tours
            rep.kind = BLOCK if continuation > rep.tours else TEMPLATE
        elif any(_has_word(h, _SUPPLIER_WORDS) for h in norm):
            rep.kind = SUPPLIERS
        elif any(_has_word(h, _PRICE_WORDS) for h in norm):
            rep.kind = PRICES
        return rep

    @staticmethod
    def _blank_header(idx: int) -> str:
        from openpyxl.utils import get_column_letter
        return f"(no header, column {get_column_letter(idx + 1)})"

    @staticmethod
    def _at(row: tuple, idx: int) -> Any:
        return row[idx] if idx < len(row) else None

    @staticmethod
    def _first_col(sheet: _Sheet, mapped: dict, db_field: str) -> Optional[int]:
        for idx, h in sheet.headers:
            if h and mapped.get(h) == db_field and h.strip().lower() not in _AA_ALIAS_COLUMNS:
                return idx
        return None

    def parse_workbook(self) -> tuple[list[dict], list[TabReport]]:
        """(records of the selected tabs, a report per tab)."""
        from services.ingestion import policy

        sheets = self._load()
        names = [s.name for s in sheets]
        if self.requested_tabs is not None:
            unknown = [t for t in self.requested_tabs if t not in names]
            if unknown:
                raise ValueError(f"Tab(s) {unknown} are not in this workbook (its tabs: {names})")
        single = len(sheets) == 1
        scan = policy.header_scan_rows()
        seen_names: set[str] = set()
        records: list[dict] = []
        for sheet in sheets:
            chosen = self.requested_tabs is not None and sheet.name in self.requested_tabs
            self._find_header(sheet, scan, single)
            rep = self._classify(sheet, allow_llm=single or chosen, single=single)
            sheet.report = rep
            tab_records: list[dict] = []
            if rep.kind in TOUR_KINDS or (chosen and rep.kind in IMPORTABLE_KINDS):
                self._refuse_export(sheet)
                tab_records = self._records(sheet, rep)
                tab_names = {(r.get("src_name") or "").strip().lower() for r in tab_records}
                if rep.kind in TOUR_KINDS and tab_names and tab_names <= seen_names:
                    rep.kind, rep.note = COPY, "every tour of this tab is in an earlier tab"
                if rep.kind in TOUR_KINDS:
                    seen_names |= tab_names
            if self.requested_tabs is None:
                rep.selected = rep.kind in TOUR_KINDS
            else:
                rep.selected = chosen and rep.kind in IMPORTABLE_KINDS
                if chosen and not rep.selected:
                    rep.note = f"a {rep.kind} tab is never imported as tours"
            if rep.selected:
                records.extend(tab_records)
            self.tabs.append(rep)
            logger.info("excel_tab_read", file=self.source_file, tab=sheet.name, kind=rep.kind,
                        header_row=rep.header_row, tours=rep.tours, selected=rep.selected,
                        unmatched=len(rep.unmatched), llm_used=rep.llm_used)
        logger.info("excel_parse_complete", file=self.source_file, records=len(records), tabs=len(self.tabs),
                    llm_used=any(t.llm_used for t in self.tabs))
        return records, self.tabs

    def parse(self) -> list[dict]:
        return self.parse_workbook()[0]

    def _refuse_export(self, sheet: _Sheet) -> None:
        # Reject exported/reviewed files outright — they carry AA_* + audit columns that must
        # never be re-ingested as new source data (would re-corrupt src_* with AI output).
        lower_cols = {h.strip().lower() for _, h in sheet.headers if h}
        export_hits = sorted(c for c in lower_cols if c in _EXPORT_FILE_MARKERS or c.startswith(_EXPORT_FILE_PREFIX))
        if export_hits:
            raise ValueError(
                f"Refusing to ingest '{self.source_file}': this looks like an exported/reviewed "
                f"file, not a raw supplier file (found export-only column(s): {export_hits}). "
                "Upload the original source file instead."
            )

    # ── tours of one tab ─────────────────────────────────────────────────────────────────────────────────────────
    def _records(self, sheet: _Sheet, rep: TabReport) -> list[dict]:
        mapped = rep.mapped
        cols = [(idx, h, mapped.get(h)) for idx, h in sheet.headers]
        name_idx = self._first_col(sheet, mapped, "src_name")
        if name_idx is None:
            return []
        block = rep.kind == BLOCK
        records: list[dict] = []
        current: Optional[dict] = None
        raw: Optional[dict] = None

        def _close():
            if current is not None and current.get("src_name"):
                records.append(self._finish(current, raw, sheet, rep))

        for row_no, row in self._data_rows(sheet):
            if _cell_text(self._at(row, name_idx)):
                _close()
                current, raw = self._start(row, row_no, cols)
                continue
            if current is not None:
                raw["cells"].append(self._cells(row, row_no, sheet))
                current["source_row_to"] = row_no
                self._continue(current, raw, row, row_no, cols, block)
        _close()
        rep.no_itinerary = [{"src_name": r["src_name"], "row": r["source_row_from"]} for r in records
                            if not (r.get("src_itineraries") or "").strip()]
        return records

    def _continue(self, current: dict, raw: dict, row: tuple, row_no: int, cols: list, block: bool) -> None:
        """A continuation row (no NAME) of the tour above: the itinerary always continues; in a block tab every text
        field appends, a single-value field fills when still empty and a different value is kept as a conflict."""
        for idx, h, db_field in cols:
            if db_field is None or h.strip().lower() in _AA_ALIAS_COLUMNS:
                continue
            extra = _cell_text(self._at(row, idx))
            if not extra:
                continue
            if db_field == "src_itineraries" or (block and db_field in _APPEND_FIELDS):
                existing = current.get(db_field)
                current[db_field] = (existing + "\n" + extra).strip() if existing else extra
            elif block and current.get(db_field) is None:
                current[db_field] = extra
            elif block and current.get(db_field) != extra:
                raw.setdefault("conflicts", []).append({"field": db_field, "row": row_no, "value": extra})

    def _cells(self, row: tuple, row_no: int, sheet: _Sheet) -> dict:
        out = {"row": row_no}
        for idx, h in sheet.headers:
            v = _cell_text(self._at(row, idx))
            if v is None:
                continue
            label = h or self._blank_header(idx)
            if h and _has_word(normalize_header(h), _CONTACT_WORDS):
                continue
            out[label] = v
        return out

    def _start(self, row: tuple, row_no: int, cols: list) -> tuple[dict, dict]:
        current: dict = {}
        # Real/source columns always win — written first, order-independent; the first column with text wins.
        for idx, h, db_field in cols:
            if db_field is None or h.strip().lower() in _AA_ALIAS_COLUMNS:
                continue
            value = self._at(row, idx)
            if db_field == "group_size":
                value = group_size_from_cell(value)
            cleaned = self._clean(value)
            if current.get(db_field) is None:
                current[db_field] = cleaned
        # AA_* columns never seed src_* fields, even when they're the only column
        # present for that field — flag it instead of silently borrowing AI output.
        for idx, h, db_field in cols:
            if db_field is None or h.strip().lower() not in _AA_ALIAS_COLUMNS:
                continue
            if current.get(db_field) is not None:
                continue
            if self._clean(self._at(row, idx)) is not None:
                logger.warning("aa_alias_column_ignored",
                               file=self.source_file, column=h, db_field=db_field)
            current.setdefault(db_field, None)
        current["source_row_from"] = current["source_row_to"] = row_no
        return current, {"cells": []}

    def _finish(self, current: dict, raw: dict, sheet: _Sheet, rep: TabReport) -> dict:
        first_cells = self._cells_of_first_row(sheet, current["source_row_from"])
        raw["cells"].insert(0, first_cells)
        current["source_file"] = self.source_file
        current["source_tab"] = sheet.name
        # The "INCLUSIONS & EXCLUSIONS" column fills inclusions / exclusions unless their own columns did.
        block_text = current.pop(INCL_EXCL, None)
        if block_text:
            incl, excl, split = split_inclusions_exclusions(block_text)
            raw["inclusions_exclusions"] = "split" if split else "unsplit"
            if not current.get("inclusions"):
                current["inclusions"] = incl
            if not current.get("exclusions") and excl:
                current["exclusions"] = excl
        _raw_country = current.get("country")
        _tab_country = country_from_tab(_raw_country, sheet.name)
        _resolved_country = _tab_country or resolve_country(_raw_country, self.source_file)
        if _tab_country:        # AA-1490: several countries in the cell; the tab's is saved, the full text kept
            current["country_raw_unresolved"] = _raw_country
        if _raw_country and not _resolved_country:
            # AA-571 Việc 2B (Cách A, Nghiep confirmed): does NOT block ingestion --
            # the tour still comes in normally, country still ends up NULL (unchanged)
            # -- but the raw value is preserved in country_raw_unresolved (migration
            # 151) so these rows are directly queryable later, plus a log line so it's
            # visible at ingest time too, not just via a later query.
            logger.warning("country_unresolved_null",
                           file=self.source_file, raw_country=_raw_country,
                           tour_name=current.get("src_name"))
            current["country_raw_unresolved"] = _raw_country
        current["country"] = _resolved_country
        extra = {f: current[f] for f in _RAW_EXTRA_FIELDS if current.get(f)}
        current["raw_data"] = {"tab": sheet.name, "header_row": sheet.header_row,
                               "rows": [current["source_row_from"], current["source_row_to"]],
                               "unmatched": list(rep.unmatched), "extra": extra, **raw}
        return current

    def _cells_of_first_row(self, sheet: _Sheet, row_no: int) -> dict:
        return self._cells(sheet.rows[row_no - 1], row_no, sheet)

    def _clean(self, value: Any) -> str | None:
        return _cell_text(value)
