// frontend/lib/sheetReconcile.ts
// AA-1415 — types, filters and CSV rows of AA Catalogue › Sheet reconcile (/admin/upload/reconcile). The shapes mirror
// GET /admin/sheet-reconcile (api/services/sheet_reconcile_view.py → services/ingestion/sheet_reconcile.py report()).
// Pure (no React); tested by lib/sheetReconcile.test.mjs. The words live in the page's messages.ts, keyed by the codes.

export const SHEET_RECONCILE_PATH = "/api/admin/sheet-reconcile";

export const STATUSES = ["missing", "off_sale", "cis_only", "matched"] as const;
export type ReconcileStatus = (typeof STATUSES)[number];

/** The status filter: a status, or one of the two lists that cut across the statuses. */
export const FILTERS = ["missing", "removal_active", "off_sale", "cis_only", "differs", "matched"] as const;
export type ReconcileFilter = (typeof FILTERS)[number];

export const REASONS = [
  "match", "fields_differ", "low_confidence", "removal_still_active", "removal_phasing_out", "cis_retired", "cis_trashed",
  "no_itinerary", "no_tour_in_country", "closest_taken", "similar_taken", "no_similar_tour",
  "no_sheet_row",
] as const;
export type ReconcileReason = (typeof REASONS)[number];

export interface FieldDiff {
  field: string;
  kind: "differs" | "sheet_only" | "cis_only" | "no_day_headings";
  sheet: number | null;
  cis: number | null;
}

export interface ReconcileRow {
  id: string;
  status: ReconcileStatus;
  reason: ReconcileReason;
  country: string;
  sheet_key: string | null;
  sheet_title: string | null;
  days: number | null;
  /** The matched CIS tour; on a missing row the closest one (it explains the reason). */
  cis_tour_id: string | null;
  cis_title: string | null;
  score: number | null;
  diffs: FieldDiff[];
  file: string | null;
  tab: string | null;
  row: number | null;
}

/** `matched` + `off_sale` + `missing` = `in_sheets`; `removal_active` tours are counted in `matched` too. */
export interface CountryCounts {
  in_sheets: number;
  in_cis: number;
  matched: number;
  off_sale: number;
  missing: number;
  cis_only: number;
  differing: number;
  low_confidence: number;
  removal_active: number;
  removal_phasing_out: number;
}
export type CountryRow = CountryCounts & { country: string };

export interface ReconcileReport {
  status: "ready";
  as_of: string;
  sheets: { read_at: string | null; files: number };
  min_score: number;
  high_score: number;
  per_country: CountryRow[];
  totals: Partial<CountryCounts>;
  countries_without_sheet: { country: string; cis_active: number }[];
  rows: ReconcileRow[];
}
export type ReconcileResponse = ReconcileReport | { status: "no_sheet_data"; as_of: string };

export function matchesFilter(r: ReconcileRow, filter: string): boolean {
  if (!filter) return true;
  if (filter === "removal_active") return r.reason === "removal_still_active";
  if (filter === "differs") return r.diffs.length > 0;
  return r.status === filter;
}

/** Lower case without accents, so "cafe" finds "Café". */
function plain(s: string): string {
  return s.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase();
}

export function filterRows(rows: ReconcileRow[], f: { q: string; country: string; status: string }): ReconcileRow[] {
  const q = plain(f.q.trim());
  return rows.filter((r) =>
    (!f.country || r.country === f.country)
    && matchesFilter(r, f.status)
    && (!q || plain([r.sheet_title, r.cis_title, r.sheet_key].filter(Boolean).join(" ")).includes(q)));
}

/** "File › tab › row 12"; "" for a tour that is in no sheet. */
export function sourceText(r: ReconcileRow, rowWord: (n: number) => string): string {
  return [r.file, r.tab, r.row == null ? null : rowWord(r.row)].filter(Boolean).join(" › ");
}

/** A CSV text cell a spreadsheet never runs as a formula (titles come from supplier files). */
export function csvCell(value: unknown): string {
  const s = value == null ? "" : String(value);
  return /^[=+\-@\t\r]/.test(s) ? `'${s}` : s;
}

export interface ReconcileWords {
  status: (s: ReconcileStatus) => string;
  reason: (r: ReconcileRow) => string;
  diffs: (r: ReconcileRow) => string;
  columns: Record<"status" | "country" | "sheet" | "key" | "reason" | "diffs" | "cis" | "cisId" | "score" | "file" | "tab" | "row", string>;
}

/** The CSV columns: one line per row of the table, in its order, with the reason in words. */
export function csvColumns(w: ReconcileWords): { header: string; value: (r: ReconcileRow) => unknown }[] {
  const c = w.columns;
  return [
    { header: c.status, value: (r) => w.status(r.status) },
    { header: c.country, value: (r) => r.country },
    { header: c.sheet, value: (r) => csvCell(r.sheet_title) },
    { header: c.key, value: (r) => csvCell(r.sheet_key) },
    { header: c.reason, value: (r) => csvCell(w.reason(r)) },
    { header: c.diffs, value: (r) => csvCell(w.diffs(r)) },
    { header: c.cis, value: (r) => csvCell(r.cis_title) },
    { header: c.cisId, value: (r) => r.cis_tour_id ?? "" },
    { header: c.score, value: (r) => r.score ?? "" },
    { header: c.file, value: (r) => csvCell(r.file) },
    { header: c.tab, value: (r) => csvCell(r.tab) },
    { header: c.row, value: (r) => r.row ?? "" },
  ];
}
