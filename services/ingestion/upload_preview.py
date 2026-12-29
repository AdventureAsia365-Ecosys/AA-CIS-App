"""AA-1415 (S314) — what Commit will do with each row of an uploaded file, for the Upload preview (the dry run of
POST /admin/ingest-s3). The checks run in the order of Commit (services/ingestion/handler.py ``process_file``), so the
preview and the Commit of one file report the same outcome. Four lists:

  ready      written as a new tour. A row without a price, duration or country is written too: it stays here and is
             also named in ``warnings`` (reason ``missing_fields``). S313: a Sri Lanka file showed 49 blocked rows, 43
             of them only had no price and were all loaded.
  review     held in Duplicate Review for a person, never dropped (AA-1488): ``duplicate_tour`` (the tour is in CIS),
             ``duplicate_of_existing`` (almost the same tour), ``same_itinerary`` (the itinerary of a tour with
             another name or provider), ``duplicate_in_file`` (an earlier row of the file has the same name and
             provider). ``deleted_at``: the matched tour is deleted. ``twice_in_file``: another row of this file is, or
             matches, the same tour
  blocked    skipped: not written and not held (``empty_itinerary``, ``not_a_tour``, ``thin_itinerary``,
             ``missing_name``)
  warnings   the ready rows with a missing field, and (AA-1427) the ready rows whose SKU is refused because another
             active tour or an earlier row of the file has it (reason ``sku_shared``: written without the SKU)

``RowPlacer`` decides the outcome of each row for the preview and for Commit, so the two cannot differ.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

from services.ingestion.handler import normalize_group_key
from services.ingestion.jev_gates import DROP_MESSAGES
from services.ingestion.tour_match import match_existing, preview_message

# Fields a tour should have; a row without one is written all the same (a warning, never a skip).
EXPECTED_FIELDS = ("country", "duration", "price_raw")
# What the preview shows of a row that will be written.
READY_FIELDS = ("country", "duration", "price_raw", "group_size", "period", "src_subtitle", "src_summary",
                "src_highlights", "src_itineraries", "provider", "activities", "inclusions", "exclusions", "sku",
                "src_description", "links", "feature", "best_time_to_go", "source_tab", "source_row_from",
                "source_row_to")
EMPTY_ITINERARY = ("No itinerary content — this looks like a point of interest or activity, not a multi-day tour. It "
                   "cannot be rewritten and will be skipped on Commit.")
EMPTY_ITINERARY_OF_A_TOUR = ("Itineraries is empty — this row matches an existing tour but will be skipped on Commit; "
                             "copy the tour's Itineraries into the row to update it.")

IN_FILE_MESSAGE = ("An earlier row of this file has the same name and provider. Duplicate Review will ask you to "
                   "decide.")
TWICE_IN_FILE = "Twice in this file: another row is the same tour, so the last one you replace with wins."


@dataclass
class UploadPreview:
    ready: list[dict] = field(default_factory=list)
    review: list[dict] = field(default_factory=list)
    blocked: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        """The preview's counts and lists as the API answers them."""
        return {"ready_count": len(self.ready), "review_count": len(self.review), "blocked_count": len(self.blocked),
                "warning_count": len(self.warnings), "tours": self.ready, "review_tours": self.review,
                "blocked_tours": self.blocked, "warning_tours": self.warnings}


def _entry(row: dict, reason: str, message: Optional[str], **more: Any) -> dict:
    return {"src_name": row.get("src_name") or "(no name)", "country": row.get("country"),
            "source_tab": row.get("source_tab"), "source_row_from": row.get("source_row_from"),
            "reason": reason, "message": message, **more}


def _ready_tour(row: dict, missing: list[str], notes: list[str]) -> dict:
    return {"tour_id": str(uuid.uuid4()), "src_name": row.get("src_name"), "pipeline_status": "preview",
            "ingest_at": "", "jev_notes": notes, "missing_fields": missing, **{f: row.get(f) for f in READY_FIELDS}}


def _jev_notes(row: dict, jev: Any) -> list[str]:
    """Jev's observations of the row. AA-990: its country guess is only a note, Commit never writes it, so the row
    reports its missing country as Commit would store it."""
    if jev is None:
        return []
    notes = list(jev.notes)
    if jev.country and not row.get("country"):
        notes.append(f"Jev suggests {jev.country}; not written: the source row and file name state no country")
    return notes


def _match_entry(row: dict, match: Any) -> dict:
    deleted_on = match["key_deleted_at"] if not match["live"] else None
    return _entry(row, "duplicate_tour", preview_message(match, row),
                  deleted_at=deleted_on.isoformat() if deleted_on else None, matched_tour_id=str(match["tour_id"]),
                  matched_provider=match["provider"])


def _near_entry(row: dict, near: Any) -> dict:
    d = near.duplicate
    return _entry(row, "duplicate_of_existing" if d.same_tour else "same_itinerary", near.message(),
                  deleted_at=str(d.deleted_at) if d.deleted_at else None, matched_tour_id=d.tour_id,
                  matched_provider=d.provider)


def insert_failed_entry(row: dict, error: str) -> dict:
    """AA-1488: a row the database refused at Commit, in the shape of the preview's rows."""
    return _entry(row, "insert_failed", f"The database refused this row: {error}")


def _mark_twice(entry: dict) -> None:
    if not entry.get("twice_in_file"):
        entry["twice_in_file"] = True
        entry["message"] = f"{entry['message'] or ''} {TWICE_IN_FILE}".strip()


@dataclass
class Placement:
    """What Commit does with one row. ``earlier``: the row of this file whose new tour the row matches (its tour id
    exists only once it is written)."""
    kind: str                              # ready | review | blocked
    entry: Optional[dict] = None           # review and blocked
    tour_id: Optional[str] = None          # review: the matched tour and its key
    group_id: Optional[str] = None
    earlier: Optional[dict] = None
    note: Optional[str] = None             # ready: a similar tour exists


class RowPlacer:
    """Decides the rows of one file in order. ``near_dups``: a services/ingestion/near_duplicate.py Checker."""

    def __init__(self, conn: Any, tenant_id: str, near_dups: Any) -> None:
        self.conn, self.tenant_id, self.near_dups = conn, tenant_id, near_dups
        self._new: dict[tuple, dict] = {}        # name + provider -> the row written as a new tour
        self._matched: dict[str, dict] = {}      # matched key -> the first entry held for it

    async def place(self, row: dict, jev: Any = None) -> Placement:
        if not row.get("src_name"):
            return Placement("blocked", _entry(row, "missing_name", "The row has no tour name, so it cannot be saved."))
        # AA-1187: matched before the empty check, so a re-upload that left Itineraries empty is told it is skipped.
        match = await match_existing(self.conn, self.tenant_id, row)
        if not (row.get("src_itineraries") or "").strip():      # AA-604: S1 cannot rewrite a row without one
            return Placement("blocked", _entry(row, "empty_itinerary",
                                               EMPTY_ITINERARY if match is None else EMPTY_ITINERARY_OF_A_TOUR))
        if match is not None:
            group = match.get("source_group_id")
            return self._held(_match_entry(row, match), str(match["tour_id"]), str(group) if group else None)
        key = normalize_group_key(row["src_name"], row.get("provider"))
        if key in self._new:
            return self._held(_entry(row, "duplicate_in_file", IN_FILE_MESSAGE), earlier=self._new[key])
        near = await self.near_dups.check(row)
        if near.duplicate is not None:
            d = near.duplicate
            return self._held(_near_entry(row, near), d.tour_id, d.source_group_id, d.row)
        if jev is not None and jev.drop_reason:
            return Placement("blocked", _entry(row, jev.drop_reason, DROP_MESSAGES[jev.drop_reason].format(
                kind=(jev.kind or "").replace("_", " "))))
        self._new[key] = row
        self.near_dups.accept(row)
        return Placement("ready", note=near.note())

    def _held(self, entry: dict, tour_id: Optional[str] = None, group_id: Optional[str] = None,
              earlier: Optional[dict] = None) -> Placement:
        first = self._matched.setdefault(group_id or tour_id, entry) if tour_id else entry
        if earlier is not None or first is not entry:
            _mark_twice(first)
            _mark_twice(entry)
        return Placement("review", entry, tour_id, group_id, earlier)


def refused_label(row: dict) -> str:
    from services.content_workspace.sku import row_label

    return f"another row of this file, {row_label(row)}"


class FileSkus:
    """AA-1427: the SKUs a Commit writes, by the preview's rule: a new tour never takes a SKU another active tour or an
    earlier row of the file has. A refused row is written without its SKU (the refusal kept in ``refused``); a kept
    SKU is normalised and remembered for the later rows."""

    def __init__(self, conn: Any) -> None:
        self.conn = conn
        self.taken: dict[str, str] = {}
        self.refused: list[dict] = []

    async def admit(self, row: dict) -> None:
        from services.content_workspace.sku import normal, upload_refusal

        refused = await upload_refusal(self.conn, row, self.taken)
        if refused:
            row["sku"] = None
            self.refused.append(refused)
        elif normal(row.get("sku")):
            row["sku"] = normal(row.get("sku"))
            self.taken[row["sku"]] = refused_label(row)


async def preview_rows(conn: Any, tenant_id: str, rows: list[dict], jev_by_row: dict[int, Any],
                       near_dups: Any) -> UploadPreview:
    """Sort the parsed ``rows`` into the four lists. ``jev_by_row``: row index -> its Jev verdict (rows with an
    itinerary only); ``near_dups``: a services/ingestion/near_duplicate.py Checker of the same connection."""
    from services.content_workspace.sku import normal as sku_normal, upload_refusal

    out = UploadPreview()
    placer = RowPlacer(conn, tenant_id, near_dups)
    skus: dict[str, str] = {}
    for i, row in enumerate(rows):
        jev = jev_by_row.get(i)
        placed = await placer.place(row, jev)
        if placed.kind != "ready":
            getattr(out, placed.kind).append(placed.entry)
            continue
        missing = [f for f in EXPECTED_FIELDS if not row.get(f)]
        notes = _jev_notes(row, jev)
        refused = await upload_refusal(conn, row, skus)
        if refused is None and sku_normal(row.get("sku")):
            skus[sku_normal(row.get("sku"))] = refused_label(row)
        shown = {**row, "sku": None} if refused else row
        out.ready.append(_ready_tour(shown, missing, notes + ([placed.note] if placed.note else [])))
        if refused:
            out.warnings.append(_entry(row, "sku_shared", refused["message"], sku=refused["sku"],
                                       holder=refused["holder"]))
        if missing:
            out.warnings.append(_entry(row, "missing_fields", f"Missing fields: {', '.join(missing)}",
                                       missing_fields=missing, jev_notes=notes))
    return out
