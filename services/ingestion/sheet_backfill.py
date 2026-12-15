"""AA-1415 item 10 (S313, tech lead 15/12/2026: the data is in the content team's sheets, CIS has not loaded it yet) —
the sheet backfill: fill the EMPTY source fields of tours already in CIS from their matched supplier sheet rows.

Input: one item per reconciled pair (root tool scripts/aa1415/sheets_reconcile.py ``matched``; the body builder is
scripts/aa1415_sheet_backfill_payload.py): the CIS ``tour_id``, the match ``score`` and the sheet's values of the fields
below. Rules (this module plans; POST /admin/raw-tours/sheet-backfill dry-runs or applies the plan):

  - a pair whose score is below cis.content.sheet_backfill.min_match_score (admin setting, CIS 546) is listed as low
    confidence and nothing is written; the score is the caller's (the reconcile file's), so this gate is advisory and
    each written tour's audit row records the score and the threshold in force (the route's module doc);
  - only a field CIS holds EMPTY is filled; a field both hold with different text is listed as ``differs`` for the
    content staff, never overwritten; the same text is ``same``;
  - a field a person edited by hand (the tour's history, services/ingestion/excel_merge.hand_edited_fields) is never
    filled, even when empty (a person may have cleared it); the price text is filled only for a caller with
    reference_price.write (AA-1146 D5), else it is listed as withheld;
  - the country is never touched (a tour's country is what its source row says).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional

# raw_tours source fields the backfill may fill, in display order (db-schema-reference.md: src_highlights, activities
# and links are jsonb lists; the rest text; best_time_to_go is varchar(500)).
BACKFILL_FIELDS: tuple[str, ...] = (
    "src_summary", "src_highlights", "inclusions", "exclusions", "price_raw", "group_size", "best_time_to_go",
    "activities", "links", "sku", "duration",
)
LIST_FIELDS = frozenset({"src_highlights", "activities", "links"})
PRICE_FIELDS = frozenset({"price_raw"})
# The column's declared width (varchar(500)); a longer sheet value is listed as too_long, never cut.
TEXT_WIDTH = {"best_time_to_go": 500}  # technical-constant: the column type, not a policy value
_BULLET = re.compile(r"^\s*(?:[-*•●▪–]|\d+[.)])\s*")


def _blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        v = value.strip()
        if v[:1] == "[":
            try:
                return _blank(json.loads(v))
            except ValueError:
                return not v
        return not v
    if isinstance(value, (list, tuple)):
        return not any(not _blank(x) for x in value)
    if isinstance(value, dict):
        return not value
    return False


def as_list(value: Any, field_name: str) -> list[str]:
    """A sheet value as the jsonb list CIS stores: highlights one per line (bullets dropped), activities split on commas
    and lines, links on whitespace."""
    if value is None or isinstance(value, (dict, bool)):
        return []
    if isinstance(value, str) and value.strip()[:1] == "[":
        try:
            value = json.loads(value)
        except ValueError:
            pass
    if isinstance(value, (list, tuple)):
        parts = [str(x) for x in value]
    elif field_name == "links":
        parts = str(value).split()
    elif field_name == "activities":
        parts = re.split(r"[,\n;]", str(value))
    else:
        parts = str(value).splitlines()
    out: list[str] = []
    for p in parts:
        p = _BULLET.sub("", p).strip() if field_name == "src_highlights" else p.strip()
        if p and p not in out:
            out.append(p)
    return out


def sheet_value(field_name: str, value: Any) -> Any:
    """The value the backfill would write: a list for a jsonb list field, stripped text otherwise; None when empty."""
    if field_name in LIST_FIELDS:
        lst = as_list(value, field_name)
        return lst or None
    if isinstance(value, (list, tuple)):
        value = "\n".join(str(x).strip() for x in value if str(x).strip())
    if value is None or isinstance(value, (dict, bool)):
        return None
    text = str(value).strip()
    return text or None


def _norm(value: Any, field_name: str) -> str:
    if field_name in LIST_FIELDS:
        value = " ".join(as_list(value, field_name))
    return " ".join(str(value or "").lower().split())


@dataclass
class TourPlan:
    tour_id: str
    fills: dict = field(default_factory=dict)        # field -> value to write
    differs: list = field(default_factory=list)      # [{field, cis, sheet}]
    same: list = field(default_factory=list)         # fields both hold with the same text
    # [{field, reason}]: hand_edited | price_withheld | too_long | unknown
    skipped: list = field(default_factory=list)


def plan_tour(tour_id: str, current: Mapping[str, Any], sheet: Mapping[str, Any], *,
              hand_edited: Iterable[str] = (), may_edit_price: bool = False) -> TourPlan:
    """What the backfill does to one matched tour (pure; the caller reads ``current`` and the history)."""
    owned = set(hand_edited)
    out = TourPlan(tour_id)
    for f, raw in sheet.items():
        if f not in BACKFILL_FIELDS:
            out.skipped.append({"field": f, "reason": "unknown"})
            continue
        incoming = sheet_value(f, raw)
        if incoming is None:
            continue
        cur = current.get(f)
        if not _blank(cur):
            if _norm(cur, f) == _norm(incoming, f):
                out.same.append(f)
            else:
                out.differs.append({"field": f, "cis": cur, "sheet": incoming})
            continue
        if f in owned:
            out.skipped.append({"field": f, "reason": "hand_edited"})
        elif f in PRICE_FIELDS and not may_edit_price:
            out.skipped.append({"field": f, "reason": "price_withheld"})
        elif f in TEXT_WIDTH and len(incoming) > TEXT_WIDTH[f]:
            out.skipped.append({"field": f, "reason": "too_long"})
        else:
            out.fills[f] = incoming
    return out


def db_value(field_name: str, value: Any) -> Any:
    """The bind value of a fill (jsonb list fields as JSON text)."""
    return json.dumps(value) if field_name in LIST_FIELDS else value


def reason_of(item_source: Optional[Mapping[str, Any]], score: float, sheet_key: Optional[str]) -> str:
    """The history row's reason (3..500 characters, CIS 457): where the values came from."""
    src = item_source or {}
    where = " / ".join(str(x) for x in (src.get("file"), src.get("tab")) if x)
    row = f" row {src.get('row')}" if src.get("row") else ""
    key = f" ({sheet_key})" if sheet_key else ""
    text = f"Sheet backfill: empty fields filled from {where or 'the supplier sheet'}{row}{key}, match {score:.3f}"
    return text[:500]


@dataclass
class Summary:
    """The counts of a run, per country and field (the dry run's report)."""
    min_score: float
    items: int = 0
    tours_filled: int = 0
    fields_filled: int = 0
    per_country: dict = field(default_factory=dict)
    per_field: dict = field(default_factory=dict)
    differs: list = field(default_factory=list)
    low_confidence: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    written: list = field(default_factory=list)

    def add(self, country: Optional[str], plan: TourPlan, ident: dict) -> None:
        c = self.per_country.setdefault(country or "(no country)", {"tours": 0, "fields": {}, "differs": 0})
        if plan.fills:
            self.tours_filled += 1
            c["tours"] += 1
        for f in plan.fills:
            self.fields_filled += 1
            c["fields"][f] = c["fields"].get(f, 0) + 1
            self.per_field[f] = self.per_field.get(f, 0) + 1
        for d in plan.differs:
            c["differs"] += 1
            self.differs.append({**ident, "field": d["field"], "cis": _short(d["cis"]), "sheet": _short(d["sheet"])})
        for s in plan.skipped:
            self.skipped.append({**ident, **s})

    def as_dict(self, *, dry_run: bool) -> dict:
        return {"dry_run": dry_run, "min_score": self.min_score, "items": self.items,
                "totals": {"tours_filled": self.tours_filled, "fields_filled": self.fields_filled,
                           "differs": len(self.differs), "low_confidence": len(self.low_confidence),
                           "skipped": len(self.skipped)},
                "per_country": self.per_country, "per_field": self.per_field, "differs": self.differs,
                "low_confidence": self.low_confidence, "skipped": self.skipped, "written": self.written}


def _short(value: Any) -> str:
    text = " | ".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value)
    if text[:1] == "[":
        try:
            text = " | ".join(map(str, json.loads(text)))
        except ValueError:
            pass
    return text if len(text) <= 300 else text[:297] + "..."
