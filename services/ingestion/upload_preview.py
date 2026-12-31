"""AA-1415 (S314) — what Commit will do with each row of an uploaded file, for the Upload preview (the dry run of
POST /admin/ingest-s3). The checks run in the order of Commit (services/ingestion/handler.py ``process_file``), so the
preview and the Commit of one file report the same outcome. Four lists, and the checks:

  ready      written as a new tour. A row without a price, duration or country is written too: it stays here and is
             also named in ``warnings`` (reason ``missing_fields``). S313: a Sri Lanka file showed 49 blocked rows, 43
             of them only had no price and were all loaded.
  review     held in Duplicate Review for a person, never dropped (AA-1488): ``duplicate_tour`` (the tour is in CIS),
             ``duplicate_of_existing`` (almost the same tour), ``same_itinerary`` (the itinerary of a tour with
             another name or provider), ``similar_itinerary`` (AA-1491: a similar text, a shorter or longer copy, or the
             same route), ``match_list`` (AA-1491: the pair a person gave with the file), ``duplicate_in_file`` (another
             row of the file has the same name and provider). ``deleted_at``: the matched tour is deleted.
             ``twice_in_file``: another row of this file is, or matches, the same tour
  blocked    skipped: not written and not held (``missing_name``; ``empty_itinerary`` and ``needs_itinerary``, an
             itinerary with fewer words than the setting; a row check that blocks, ``cell_too_long`` for one;
             ``not_a_tour`` and ``thin_itinerary`` of the model gates)
  warnings   the ready rows with a missing field, and (AA-1427) the ready rows whose SKU is refused because another
             active tour or an earlier row of the file has it (reason ``sku_shared``: written without the SKU)
  checks     (AA-1490) every row, whatever its outcome, with a finding that did not skip it: net price wording, a
             contact, the supplier's name, elephant riding, ... (services/ingestion/row_checks.py)

``RowPlacer`` decides the outcome of each row for the preview and for Commit, so the two cannot differ.
"""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

from services.ingestion import match_list, row_checks
from services.ingestion.handler import normalize_group_key
from services.ingestion.import_steps import COMPARING, Steps
from services.ingestion.jev_gates import DROP_MESSAGES
from services.ingestion.near_duplicate import SAME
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
NEEDS_ITINERARY = ("Needs an itinerary: this one has {words} word(s), the least is {least}. The row is not saved; "
                   "write the day-by-day itinerary in the file and import it again.")

IN_FILE_MESSAGE = ("Another row of this file has the same name and provider. Duplicate Review will ask you to "
                   "decide.")
TWICE_IN_FILE = "Twice in this file: another row is the same tour. If you replace with both, the last one wins."


@dataclass
class UploadPreview:
    ready: list[dict] = field(default_factory=list)
    review: list[dict] = field(default_factory=list)
    blocked: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        """The preview's counts and lists as the API answers them."""
        return {"ready_count": len(self.ready), "review_count": len(self.review), "blocked_count": len(self.blocked),
                "warning_count": len(self.warnings), "tours": self.ready, "review_tours": self.review,
                "blocked_tours": self.blocked, "warning_tours": self.warnings, "check_tours": self.checks}


def _entry(row: dict, reason: str, message: Optional[str], **more: Any) -> dict:
    return {"src_name": row.get("src_name") or "(no name)", "country": row.get("country"),
            "source_tab": row.get("source_tab"), "source_row_from": row.get("source_row_from"), "sku": row.get("sku"),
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
    reason = "similar_itinerary" if d.how != SAME else "duplicate_of_existing" if d.same_tour else "same_itinerary"
    return _entry(row, reason, near.message(),
                  deleted_at=str(d.deleted_at) if d.deleted_at else None, matched_tour_id=d.tour_id,
                  matched_provider=d.provider)


def _listed_entry(row: dict, tour: dict) -> dict:
    deleted_on = tour["key_deleted_at"] if not tour["live"] else None
    return _entry(row, "match_list", match_list.message(tour),
                  deleted_at=deleted_on.isoformat() if deleted_on else None, matched_tour_id=tour["tour_id"],
                  matched_provider=tour["provider"])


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
    findings: list = field(default_factory=list)      # row_checks.Finding

    @property
    def twice_in_file(self) -> bool:
        return bool((self.entry or {}).get("twice_in_file"))


class RowPlacer:
    """Decides the rows of one file. ``near_dups``: a services/ingestion/near_duplicate.py Checker. ``listed``: the
    match list of the import (services/ingestion/match_list.py ``load``); its pairs win over every likeness test.

    Every row is compared with the tours in CIS first, then the rows that match none of them with the other rows of the
    file, the held ones included. So a renamed copy of a held row is held against the same tour wherever it stands in
    the file, and only one of two new rows is written."""

    def __init__(self, conn: Any, tenant_id: str, near_dups: Any, listed: Optional[dict[str, dict]] = None,
                 steps: Optional[Steps] = None) -> None:
        self.listed, self.steps = listed or {}, steps or Steps()
        self.conn, self.tenant_id, self.near_dups = conn, tenant_id, near_dups
        self._by_key: dict[tuple, tuple[dict, Placement]] = {}     # name + provider -> the first such row + placement
        self._by_row: dict[int, tuple[dict, Placement]] = {}       # id(row) -> the same, for an itinerary match
        self.checks: Any = None                                    # row_checks.RowChecks, read once per file
        self._matched: dict[str, dict] = {}                        # matched key -> the first entry held for it

    async def place_all(self, rows: list[dict], jev_by_row: dict[int, Any]) -> list[Placement]:
        """One Placement per row, in the order of ``rows``. ``jev_by_row``: row index -> its Jev verdict."""
        self.checks = await row_checks.load()
        findings = await asyncio.to_thread(lambda: [self.checks.run(row) for row in rows])      # text scans: seconds
        placed = []
        for row, found in zip(rows, findings):
            await self.steps.at(COMPARING, len(placed), len(rows))
            placed.append(self._not_ready(row, found) or await self._against_cis(row))
        placed = await asyncio.to_thread(lambda: [        # AA-1488: no database call in here
            self._against_file(row, p, jev_by_row.get(i)) if p.kind == "ready" else p
            for i, (row, p) in enumerate(zip(rows, placed))])
        for p, found in zip(placed, findings):
            p.findings, stop = found, [f for f in found if f.blocking]
            if stop and p.entry is not None:        # also on a row skipped for its itinerary: say everything at once
                p.entry["checks"] = [f.as_dict() for f in stop]
                if p.entry["reason"] != stop[0].check:
                    p.entry["message"] = " ".join([p.entry["message"], *(f.message for f in stop)])
        return placed

    def _not_ready(self, row: dict, findings: list) -> Optional[Placement]:
        """AA-1490: a row with too short an itinerary, or with a finding that blocks, is skipped before any likeness
        test. An empty itinerary is left to ``_against_cis``, which knows whether the row matches a tour."""
        problem = row_checks.itinerary_problem(row, self.checks.min_words)
        if not row.get("src_name") or problem == row_checks.EMPTY_ITINERARY:
            return None
        if problem:
            return Placement("blocked", _entry(row, row_checks.NEEDS_ITINERARY, NEEDS_ITINERARY.format(
                words=row_checks.itinerary_words(row), least=self.checks.min_words)))
        stop = [f for f in findings if f.blocking]
        return Placement("blocked", _entry(row, stop[0].check, " ".join(f.message for f in stop))) if stop else None

    async def _against_cis(self, row: dict) -> Placement:
        """``ready`` here means no tour in CIS matches; ``_against_file`` decides."""
        if not row.get("src_name"):
            return Placement("blocked", _entry(row, "missing_name", "The row has no tour name, so it cannot be saved."))
        # AA-1187: matched before the empty check, so a re-upload that left Itineraries empty is told it is skipped.
        match = await match_existing(self.conn, self.tenant_id, row)
        if not (row.get("src_itineraries") or "").strip():      # AA-604: S1 cannot rewrite a row without one
            return Placement("blocked", _entry(row, "empty_itinerary",
                                               EMPTY_ITINERARY if match is None else EMPTY_ITINERARY_OF_A_TOUR))
        listed = self.listed.get(match_list.sku_of(row)) if self.listed else None
        if listed is not None:
            return self._held(row, Placement("review", _listed_entry(row, listed), listed["tour_id"],
                                             listed["source_group_id"]),
                              self._twins(row, self.near_dups.in_file(row)))
        near = await self.near_dups.check(row)
        d = near.duplicate
        # AA-1491: a tour of the same name gives way to a tour of another name whose text fits the row better.
        if match is not None and (d is None or d.tour_id == str(match["tour_id"]) or d.fit <= match["fit"]):
            group = match.get("source_group_id")
            return self._held(row, Placement("review", _match_entry(row, match), str(match["tour_id"]),
                                             str(group) if group else None),
                              self._twins(row, self.near_dups.in_file(row)))
        if d is not None:
            return self._held(row, Placement("review", _near_entry(row, near), d.tour_id, d.source_group_id),
                              self._twins(row, self.near_dups.in_file(row)))
        return Placement("ready", note=near.note())

    def _against_file(self, row: dict, placed: Placement, jev: Any) -> Placement:
        near = self.near_dups.in_file(row)
        twins = self._twins(row, near)
        if twins:
            other, its = twins[0]
            entry = (_entry(row, "duplicate_in_file", IN_FILE_MESSAGE) if _key(other) == _key(row)
                     else _near_entry(row, near))
            if its.entry is not None:            # the other row is held: this one waits against the same tour
                entry.update({k: its.entry.get(k) for k in ("deleted_at", "matched_tour_id", "matched_provider")})
            return self._held(row, Placement("review", entry, its.tour_id, its.group_id,
                                             other if its.kind == "ready" else its.earlier), twins)
        if jev is not None and jev.drop_reason:
            return Placement("blocked", _entry(row, jev.drop_reason, DROP_MESSAGES[jev.drop_reason].format(
                kind=(jev.kind or "").replace("_", " "))))
        placed.note = placed.note or near.note()
        self._remember(row, placed)
        return placed

    def _twins(self, row: dict, near: Any) -> list[tuple[dict, Placement]]:
        """The other rows of the file, saved or held, that are the same tour: the one with the same name and provider,
        then the one with the same itinerary."""
        d = near.duplicate
        found = (self._by_key.get(_key(row)), self._by_row[id(d.row)] if d is not None else None)
        return [t for t in found if t is not None]

    def _held(self, row: dict, placed: Placement, twins: list[tuple[dict, Placement]]) -> Placement:
        """Mark the row and the held rows of the file that are the same tour, also when they match two CIS tours."""
        entry, target = placed.entry or {}, placed.group_id or placed.tour_id
        first = self._matched.setdefault(target, entry) if target else entry
        if twins or first is not entry:
            for e in (first, entry, *(p.entry for _row, p in twins)):
                if e is not None:
                    _mark_twice(e)
        self._remember(row, placed)
        return placed

    def _remember(self, row: dict, placed: Placement) -> None:
        self._by_key.setdefault(_key(row), (row, placed))
        self._by_row[id(row)] = (row, placed)
        self.near_dups.accept(row)


def check_entries(rows: list[dict], placed: list[Placement]) -> list[dict]:
    """The rows with a finding that did not skip them, for the preview and for the answer of a save."""
    out = []
    for row, p in zip(rows, placed):
        shown = [f.as_dict() for f in p.findings if not f.blocking]
        if shown:
            out.append(_entry(row, shown[0]["check"], None, outcome=p.kind, checks=shown))
    return out


def _key(row: dict) -> tuple:
    return normalize_group_key(row["src_name"], row.get("provider"))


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
                       near_dups: Any, listed: Optional[dict[str, dict]] = None,
                       steps: Optional[Steps] = None) -> UploadPreview:
    """Sort the parsed ``rows`` into the four lists. ``jev_by_row``: row index -> its Jev verdict (rows with an
    itinerary only); ``near_dups``: a services/ingestion/near_duplicate.py Checker of the same connection; ``listed``:
    the match list."""
    from services.content_workspace.sku import normal as sku_normal, upload_refusal

    out = UploadPreview()
    placer = RowPlacer(conn, tenant_id, near_dups, listed, steps)
    skus: dict[str, str] = {}
    placements = await placer.place_all(rows, jev_by_row)
    out.checks = check_entries(rows, placements)
    for i, (row, placed) in enumerate(zip(rows, placements)):
        jev = jev_by_row.get(i)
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
