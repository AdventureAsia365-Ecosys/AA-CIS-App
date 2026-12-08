"""AA-1367 (S308, business owner D13 = A) — the photo import sheet: which synced photo is the country cover, the tour
cover or an in-article photo, in which order, with its caption, place, source, author, licence, validity and whether a
person can be recognised in it.

The photos themselves still come from Google Drive (services/photos/sync.py: a tour folder named after the tour SKU).
The sheet only describes photos the sync already stored; a row names a photo by its country, its tour SKU and its file
name. Flow (Content › Photos › Import sheet):

1. ``template_bytes`` — the .xlsx template of one country, prefilled with one row per stored photo of that country
   (tour SKU, file name, author from the file's own credit, any fact a previous import set), a "Read me" sheet and
   dropdowns. A row with an empty Photo type is skipped, so the prefilled file imports as is (nothing changes).
2. ``read_rows`` — the first sheet named "Photos" (or the first sheet), columns found by header (case and spaces
   ignored, any order, unknown columns ignored).
3. ``plan_rows`` — the DRY RUN: every row checked against the synced photos, the active tours' SKUs and the settings
   (services/photos/policy.py); per row the action (update / unchanged / skipped / error) with its reasons. Pure.
4. ``apply_plan`` — the import: refused while any row has an error; otherwise one transaction writes the changed rows
   only, so a second run of the same sheet writes nothing (idempotent). A new tour / country cover first clears the
   previous one (one cover per tour and per country, CIS 528's unique indexes).

The read side (the catalogue showing the tour cover first, the in-article order, and the owner's rules: a recognisable
person or a no-reuse licence keeps a photo off the agency channels, an expired photo is hidden) is a later slice: the
facts are stored here and not yet read by the photo views.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Iterable, Optional

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from services.photos.match import SkuIndex, build_sku_index, sku_key
from services.photos.policy import ImportPolicy

SHEET = "Photos"
README = "Read me"
MAX_FILE_BYTES = 5 * 1024 * 1024   # technical-constant: base64 adds ~33 %, the request stays under API Gateway's 10 MB
TEXT_MAX = {"caption": 300, "place": 200, "source": 200, "author": 200}   # = CIS 528's CHECK lengths
ORDER_MIN, ORDER_MAX = 1, 999                                              # = CIS 528's CHECK on sort_order
IMAGE_EXTENSIONS = ("jpg", "jpeg", "png", "webp", "heic", "tif", "tiff")  # what the sync can render (Pillow)

KINDS = {"country cover": "country_cover", "tour cover": "tour_cover", "in article": "body"}
KIND_LABEL = {v: k.capitalize() for k, v in KINDS.items()}
LICENCES = {"aa owned": "aa_owned", "reuse allowed": "reuse_allowed", "no reuse": "no_reuse"}
LICENCE_LABEL = {v: k.capitalize().replace("Aa ", "AA ") for k, v in LICENCES.items()}
YES, NO = ("yes", "y", "true", "1", "có"), ("no", "n", "false", "0", "không")

# (header, field, width). Fields with a None key are for reading only (ignored by the import).
COLUMNS: tuple[tuple[str, Optional[str], int], ...] = (
    ("Country", "country", 16), ("Photo type", "kind", 14), ("Tour SKU", "sku", 16), ("File name", "file_name", 36),
    ("Order", "order", 8), ("Place", "place", 24), ("Caption", "caption", 40), ("Source", "source", 20),
    ("Author", "author", 22), ("Licence", "licence", 16), ("Valid until", "valid_until", 13),
    ("Identifiable person", "identifiable", 12), ("Tour (for reading)", None, 44),
    ("Drive folder (for reading)", None, 44),
)
REQUIRED_HEADERS = ("country", "kind", "file_name")
FACTS = ("photo_kind", "sort_order", "caption", "place_name", "photo_source", "author", "licence", "valid_until",
         "identifiable_person")


class SheetError(ValueError):
    """The file as a whole cannot be read (not an .xlsx, no header row, a required column missing, too many rows)."""


def _norm_header(text: Any) -> str:
    return re.sub(r"[^a-z]+", "", str(text or "").lower())


_HEADER_FIELD = {_norm_header(h): f for h, f, _w in COLUMNS if f}


def _cell(value: Any) -> Any:
    if isinstance(value, str):
        value = " ".join(value.split())
        return value or None
    return value


@dataclass
class SheetRow:
    line: int
    values: dict

    def get(self, name: str) -> Any:
        return self.values.get(name)


def read_rows(content: bytes, max_rows: int) -> list[SheetRow]:
    """The photo rows of the sheet (blank rows dropped). SheetError when the file cannot be used at all."""
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception:
        raise SheetError("The file is not an Excel .xlsx workbook") from None
    ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    header = next(rows, None)
    if not header:
        raise SheetError("The sheet has no header row")
    cols = {i: _HEADER_FIELD[_norm_header(h)] for i, h in enumerate(header) if _norm_header(h) in _HEADER_FIELD}
    missing = [h for h, f, _w in COLUMNS if f in REQUIRED_HEADERS and f not in cols.values()]
    if missing:
        raise SheetError("Missing column(s): " + ", ".join(missing))
    out: list[SheetRow] = []
    for n, raw in enumerate(rows, start=2):
        values = {f: _cell(raw[i]) for i, f in cols.items() if i < len(raw)}
        if not any(v not in (None, "") for v in values.values()):
            continue
        if len(out) >= max_rows:
            raise SheetError(f"The sheet has more than {max_rows} photo rows: split it (for example by country)")
        out.append(SheetRow(n, values))
    wb.close()
    return out


# ── the DRY RUN ─────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Photo:
    """A synced photo the sheet may name (shared.place_photo, not rejected)."""
    id: str
    country: str
    file_name: str
    tour_id: Optional[str]
    folder: Optional[str]
    stored: bool
    width: Optional[int]
    facts: dict   # FACTS -> current value


@dataclass
class Context:
    photos: list[Photo]
    skus: SkuIndex
    policy: ImportPolicy
    today: date

    def __post_init__(self):
        self.countries = {p.country.lower(): p.country for p in self.photos}
        self.by_file: dict[tuple[str, str], list[Photo]] = {}
        for p in self.photos:
            self.by_file.setdefault((p.country.lower(), p.file_name.casefold()), []).append(p)
        self.covers = {(p.facts.get("photo_kind"), (p.tour_id if p.facts.get("photo_kind") == "tour_cover"
                                                     else p.country)): p.id
                       for p in self.photos if p.facts.get("photo_kind") in ("tour_cover", "country_cover")}


@dataclass
class RowResult:
    line: int
    country: Optional[str] = None
    kind: Optional[str] = None
    sku: Optional[str] = None
    file_name: Optional[str] = None
    action: str = "update"             # update | unchanged | skipped | error
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    photo_id: Optional[str] = None
    replaces: Optional[str] = None     # the photo whose cover role this row takes over
    facts: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"line": self.line, "country": self.country, "kind": self.kind, "sku": self.sku,
                "file_name": self.file_name, "action": self.action, "errors": self.errors,
                "warnings": self.warnings, "photo_id": self.photo_id, "replaces": self.replaces}


@dataclass
class Plan:
    rows: list[RowResult]

    def summary(self) -> dict:
        count = {a: sum(1 for r in self.rows if r.action == a) for a in ("update", "unchanged", "skipped", "error")}
        return {"rows": len(self.rows), "changes": count["update"], "unchanged": count["unchanged"],
                "skipped": count["skipped"], "errors": count["error"],
                "warnings": sum(len(r.warnings) for r in self.rows)}


def _text(row: SheetRow, name: str) -> Optional[str]:
    v = row.get(name)
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip() or None


def _choice(res: RowResult, raw: Optional[str], options: dict, column: str) -> Optional[str]:
    if raw is None:
        return None
    found = options.get(" ".join(raw.lower().replace("-", " ").split()))
    if not found:
        labels = ", ".join(k.capitalize() for k in options)
        res.errors.append(f"{column} '{raw}' is not one of: {labels}")
    return found


def _order(res: RowResult, row: SheetRow) -> Optional[int]:
    raw = row.get("order")
    if raw in (None, ""):
        return None
    try:
        x = float(str(raw).strip())
    except ValueError:
        x = None
    n = int(x) if x is not None and x.is_integer() else None
    if n is None or not ORDER_MIN <= n <= ORDER_MAX:
        res.errors.append(f"Order '{raw}' must be a whole number from {ORDER_MIN} to {ORDER_MAX}")
        return None
    if res.kind != "body":
        res.warnings.append("Order is used for in-article photos only; ignored on a cover")
        return None
    return n


def _valid_until(res: RowResult, row: SheetRow, today: date) -> Optional[date]:
    raw = row.get("valid_until")
    if raw in (None, ""):
        return None
    if isinstance(raw, datetime):
        d = raw.date()
    elif isinstance(raw, date):
        d = raw
    else:
        d = None
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
            try:
                d = datetime.strptime(str(raw).strip(), fmt).date()
                break
            except ValueError:
                continue
    if d is None:
        res.errors.append(f"Valid until '{raw}' is not a date (use YYYY-MM-DD or DD/MM/YYYY)")
    elif d < today:
        res.warnings.append(f"The licence ended on {d.isoformat()}: the photo will be hidden")
    return d


def _identifiable(res: RowResult, row: SheetRow) -> Optional[bool]:
    raw = _text(row, "identifiable")
    if raw is None:
        return None
    low = raw.lower()
    if low in YES:
        return True
    if low in NO:
        return False
    res.errors.append(f"Identifiable person '{raw}' must be Yes or No")
    return None


def _texts(res: RowResult, row: SheetRow) -> dict:
    out = {}
    for name, column in (("caption", "Caption"), ("place", "Place"), ("source", "Source"), ("author", "Author")):
        v = _text(row, name)
        if v and len(v) > TEXT_MAX[name]:
            res.errors.append(f"{column} is longer than {TEXT_MAX[name]} characters")
        out[name] = v
    return out


def _tour_of(res: RowResult, ctx: Context) -> Optional[str]:
    """The tour the row's SKU names (tour kinds), None with an error when it names none or several."""
    if res.kind == "country_cover":
        if res.sku:
            res.warnings.append("A country cover belongs to no tour: the Tour SKU is ignored")
            res.sku = None
        return None
    key = sku_key(res.sku)
    if not key:
        res.errors.append("Tour SKU is required for a tour cover or an in-article photo")
        return None
    if key in ctx.skus.duplicates:
        res.errors.append(f"SKU {key} is used by {len(ctx.skus.duplicates[key])} active tours: fix the SKU first")
        return None
    tid = ctx.skus.tours.get(key)
    if not tid:
        res.errors.append(f"No active tour has the SKU {key}")
    return tid


def _photo_of(res: RowResult, ctx: Context, country: str, tour_id: Optional[str]) -> Optional[Photo]:
    same_name = ctx.by_file.get((country.lower(), (res.file_name or "").casefold()), [])
    cands = [p for p in same_name if p.tour_id == tour_id] if res.kind != "country_cover" else same_name
    if len(cands) == 1:
        return cands[0]
    if len(cands) > 1:
        res.errors.append(f"{len(cands)} synced photos are named {res.file_name}: rename one in Drive and sync again")
    elif same_name:
        where = ", ".join(sorted({p.folder or "the country folder" for p in same_name}))
        res.errors.append(f"{res.file_name} is in {where}, which is not matched to tour {res.sku}: name the folder "
                          "after the SKU and run the sync")
    else:
        res.errors.append(f"No synced photo named {res.file_name} in {country}: put it in the Drive folder and run the "
                          "sync")
    return None


def _check_photo(res: RowResult, ctx: Context, photo: Photo) -> None:
    if not photo.stored:
        res.errors.append("The photo is not stored yet (its last sync failed): run the sync again")
        return
    need = ctx.policy.min_body_width if res.kind == "body" else ctx.policy.min_cover_width
    if photo.width is not None and photo.width < need:
        res.errors.append(f"The photo is {photo.width} pixels wide; a {KIND_LABEL[res.kind].lower()} needs at least "
                          f"{need}")


def _check_row(row: SheetRow, ctx: Context) -> RowResult:
    res = RowResult(row.line, country=_text(row, "country"), sku=_text(row, "sku"), file_name=_text(row, "file_name"))
    res.kind = _choice(res, _text(row, "kind"), KINDS, "Photo type")
    if _text(row, "kind") is None:
        res.action = "skipped"
        return res
    country = ctx.countries.get((res.country or "").lower())
    if not res.country:
        res.errors.append("Country is required")
    elif not country:
        res.errors.append(f"No synced photos in {res.country}: check the country name")
    if not res.file_name:
        res.errors.append("File name is required")
    elif res.file_name.rsplit(".", 1)[-1].lower() not in IMAGE_EXTENSIONS:
        res.errors.append("File name must end in one of: ." + ", .".join(IMAGE_EXTENSIONS))
    texts = _texts(res, row)
    facts = {"photo_kind": res.kind, "sort_order": _order(res, row) if res.kind else None,
             "caption": texts["caption"], "place_name": texts["place"], "photo_source": texts["source"],
             "author": texts["author"], "licence": _choice(res, _text(row, "licence"), LICENCES, "Licence"),
             "valid_until": _valid_until(res, row, ctx.today), "identifiable_person": _identifiable(res, row)}
    tour_id = _tour_of(res, ctx) if res.kind else None
    if res.kind and country and res.file_name and not res.errors:
        photo = _photo_of(res, ctx, country, tour_id)
        if photo:
            res.photo_id, res.country = photo.id, country
            _check_photo(res, ctx, photo)
            res.facts = facts
            res.action = "update" if any(photo.facts.get(k) != facts[k] for k in FACTS) else "unchanged"
            res.replaces = _replaced(ctx, res.kind, tour_id, country, photo.id)
    if res.errors:
        res.action = "error"
    res.facts = facts if not res.errors else {}
    return res


def _replaced(ctx: Context, kind: str, tour_id: Optional[str], country: str, photo_id: str) -> Optional[str]:
    if kind not in ("tour_cover", "country_cover"):
        return None
    old = ctx.covers.get((kind, tour_id if kind == "tour_cover" else country))
    return old if old and old != photo_id else None


def _one_per_photo_and_cover(results: list[RowResult], ctx: Context) -> None:
    """A photo named twice, or two covers of one tour / one country: the later row is an error."""
    photos: dict[str, int] = {}
    covers: dict[tuple, int] = {}
    tour_of = {p.id: p.tour_id for p in ctx.photos}
    for r in results:
        if r.action == "error" or not r.photo_id:
            continue
        if r.photo_id in photos:
            r.errors.append(f"The same photo is already on line {photos[r.photo_id]}")
        photos.setdefault(r.photo_id, r.line)
        if r.kind in ("tour_cover", "country_cover"):
            key = (r.kind, tour_of[r.photo_id] if r.kind == "tour_cover" else r.country)
            if key in covers:
                r.errors.append(f"Line {covers[key]} already names the {KIND_LABEL[r.kind].lower()}")
            covers.setdefault(key, r.line)
        if r.errors:
            r.action, r.facts = "error", {}


def plan_rows(rows: Iterable[SheetRow], ctx: Context) -> Plan:
    """The DRY RUN of a sheet (writes nothing)."""
    results = [_check_row(r, ctx) for r in rows]
    _one_per_photo_and_cover(results, ctx)
    return Plan(results)


# ── reading the context and applying ──────────────────────────────────────────────────────────────────────────────

PHOTOS_SQL = f"""
    SELECT p.id::text AS id, p.country, p.file_name, p.tour_id::text AS tour_id, p.tour_folder,
           (p.s3_key_small IS NOT NULL AND p.status <> 'error') AS stored, p.width, {", ".join("p." + f for f in FACTS)}
      FROM shared.place_photo p
     WHERE p.status <> 'rejected' AND ($1::text[] IS NULL OR lower(p.country) = ANY($1::text[]))"""
SKU_SQL = """SELECT rt.tour_id::text AS tour_id, rt.sku FROM silver_aa_internal.raw_tours rt
              WHERE rt.source_status = 'active' AND rt.deleted_at IS NULL AND btrim(coalesce(rt.sku, '')) <> ''"""
CLEAR_COVER_SQL = """UPDATE shared.place_photo SET photo_kind = NULL, sort_order = NULL, sheet_imported_at = now(),
                            updated_at = now()
                      WHERE id = $1::uuid AND photo_kind = $2"""
SET_FACTS_SQL = """UPDATE shared.place_photo
                      SET photo_kind = $2, sort_order = $3, caption = $4, place_name = $5, photo_source = $6,
                          author = $7, licence = $8, valid_until = $9, identifiable_person = $10,
                          sheet_imported_at = now(), updated_at = now()
                    WHERE id = $1::uuid"""


def photo_from_row(r) -> Photo:
    return Photo(id=r["id"], country=r["country"], file_name=r["file_name"], tour_id=r["tour_id"],
                 folder=r["tour_folder"], stored=bool(r["stored"]), width=r["width"],
                 facts={f: r[f] for f in FACTS})


async def load_context(conn, countries: Optional[list[str]], policy: ImportPolicy, today: date) -> Context:
    photos = [photo_from_row(r) for r in await conn.fetch(PHOTOS_SQL, countries)]
    skus = build_sku_index((r["tour_id"], r["sku"]) for r in await conn.fetch(SKU_SQL))
    return Context(photos=photos, skus=skus, policy=policy, today=today)


async def apply_plan(conn, plan: Plan) -> int:
    """Write the changed rows (call inside a transaction, only with 0 errors). Returns the photos written."""
    changed = [r for r in plan.rows if r.action == "update"]
    named = {r.photo_id for r in plan.rows if r.photo_id}
    for r in changed:   # clear the previous covers first: one cover per tour / country (CIS 528)
        if r.replaces and r.replaces not in named:
            await conn.execute(CLEAR_COVER_SQL, r.replaces, r.kind)
    # A photo the sheet moves away from a cover role is written before the photo that takes the role over.
    for r in sorted(changed, key=lambda x: x.kind in ("tour_cover", "country_cover")):
        f = r.facts
        await conn.execute(SET_FACTS_SQL, r.photo_id, f["photo_kind"], f["sort_order"], f["caption"],
                           f["place_name"], f["photo_source"], f["author"], f["licence"], f["valid_until"],
                           f["identifiable_person"])
    return len(changed)


# ── the template ────────────────────────────────────────────────────────────────────────────────────────────────────

TEMPLATE_SQL = """
    SELECT p.country, p.file_name, p.tour_folder, p.folder_path, p.credit, rt.sku, rt.src_name,
           p.photo_kind, p.sort_order, p.caption, p.place_name, p.place_label, p.photo_source, p.author, p.licence,
           p.valid_until, p.identifiable_person
      FROM shared.place_photo p
      LEFT JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = p.tour_id
     WHERE p.country = $1 AND p.status <> 'rejected' AND p.s3_key_small IS NOT NULL
     ORDER BY p.tour_folder NULLS FIRST, p.photo_kind NULLS LAST, p.sort_order NULLS LAST, p.file_name"""


def _readme(policy: ImportPolicy) -> list[str]:
    return [
        "Photo import sheet — how to fill it",
        "",
        "The photos come from Google Drive: name each tour folder after the tour SKU (for example 'BT-09' or "
        "'BT-09 Best of Bhutan'), put the photos in it and run the photo sync. This sheet then says what each "
        "synced photo is for.",
        "",
        "One row per photo. The rows of this country's synced photos are filled in already: fill Photo type for the "
        "photos you want to use and leave it empty for the others (an empty Photo type is skipped).",
        "Country: as in CIS (the template fills it).",
        "Photo type: Country cover (one per country), Tour cover (one per tour) or In article (photos in the tour "
        "article, ordered by Order).",
        "Tour SKU: the SKU of the tour (required for Tour cover and In article, empty for Country cover).",
        "File name: the file name in Drive, with its extension (" + ", ".join(IMAGE_EXTENSIONS) + ").",
        f"Order: {ORDER_MIN} to {ORDER_MAX}, In article only (1 is shown first).",
        f"Place, Caption, Source, Author: free text (Caption up to {TEXT_MAX['caption']} characters, the others up "
        f"to {TEXT_MAX['place']}).",
        "Licence: AA owned, Reuse allowed or No reuse (a No reuse photo is kept off the agency channels).",
        "Valid until: the date the licence ends (YYYY-MM-DD or DD/MM/YYYY); an expired photo is hidden.",
        "Identifiable person: Yes when a person can be recognised (such a photo is not handed to agencies by "
        "default), else No.",
        "",
        f"Size rules: a cover is at least {policy.min_cover_width} pixels wide, an in-article photo at least "
        f"{policy.min_body_width} (the administrator sets them in Platform > Settings). One file holds at most "
        f"{policy.max_rows} photo rows.",
        "",
        "In CIS admin > Content > Photos > Import sheet, choose the file and run the check (DRY RUN): it lists every "
        "row with an error and changes nothing. Fix the file and check again; Import is possible once there is no "
        "error. Importing the same file again changes nothing.",
        "The columns ending in '(for reading)' help you find the photo; the import ignores them.",
    ]


def _template_row(r) -> list:
    return [r["country"], KIND_LABEL.get(r["photo_kind"], ""), r["sku"] or "", r["file_name"], r["sort_order"],
            r["place_name"] or r["place_label"] or "", r["caption"] or "", r["photo_source"] or "",
            r["author"] or r["credit"] or "", LICENCE_LABEL.get(r["licence"], ""),
            r["valid_until"].isoformat() if r["valid_until"] else "",
            {True: "Yes", False: "No"}.get(r["identifiable_person"], ""), r["src_name"] or "", r["folder_path"] or ""]


def template_bytes(rows: list, policy: ImportPolicy) -> bytes:
    """The .xlsx template: "Photos" (headers, prefilled rows, dropdowns) and "Read me". Every text cell is written as
    a string, never a formula (a text starting with "=" stays text: no formula injection)."""
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    ws.append([h for h, _f, _w in COLUMNS])
    for i, (_h, f, w) in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=1, column=i)
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="E8EEF4" if f else "F2F2F2")
        ws.column_dimensions[cell.column_letter].width = w
    for r in rows:
        ws.append(_template_row(r))
        for cell in ws[ws.max_row]:
            if cell.data_type == "f":     # openpyxl reads a str starting with "=" as a formula: keep it as text
                cell.data_type = "s"
    last = max(2, ws.max_row) + 500
    for col, options in (("B", list(KIND_LABEL.values())), ("J", list(LICENCE_LABEL.values())), ("L", ["Yes", "No"])):
        dv = DataValidation(type="list", formula1='"' + ",".join(options) + '"', allow_blank=True)
        dv.add(f"{col}2:{col}{last}")
        ws.add_data_validation(dv)
    ws.freeze_panes = "A2"
    rd = wb.create_sheet(README)
    rd.column_dimensions["A"].width = 120
    for line in _readme(policy):
        rd.append([line])
    rd["A1"].font = Font(bold=True, size=13)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def template_filename(country: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", country.lower()).strip("-") or "country"
    return f"aa-photo-import-{slug}.xlsx"
