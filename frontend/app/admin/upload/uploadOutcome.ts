// app/admin/upload/uploadOutcome.ts — AA-1415: what Commit does with the rows of an uploaded file, as the preview API
// sorts them (services/ingestion/upload_preview.py). Pure (no React), tested by lib/aa1415UploadPreview.test.mjs.
//
//   ready     written as a new tour; a row without a price, duration or country is written too and is also in warnings
//   review    held in Duplicate Review: looks like a tour in CIS or like another row of the file; never dropped
//   blocked   skipped: not written and not held
//   warnings  the ready rows with an empty field
//   checks    (AA-1490) rows with a finding that did not skip them (services/ingestion/row_checks.py)
// The page shows the blocked rows without a usable itinerary apart (needs): they are finished in the file, then imported.

/** AA-1490: one finding of a row: the check and the columns, never the text it found. */
export interface RowCheck { check: string; blocking: boolean; cells: string[]; message: string }

/** A row the preview names with a reason (not written, held, or written with an empty field). */
export interface PreviewRow {
  src_name: string;
  country: string | null;
  source_tab?: string | null;
  source_row_from?: number | null;
  reason: string;
  missing_fields?: string[];
  message?: string | null;
  sku?: string | null;
  checks?: RowCheck[];
  outcome?: "ready" | "review" | "blocked";   // checks only: what Save does with the row
}

export interface PreviewResult {
  ready_count?: number;
  review_count?: number;
  blocked_count?: number;
  warning_count?: number;
  review_tours?: PreviewRow[];
  blocked_tours?: PreviewRow[];
  warning_tours?: PreviewRow[];
  check_tours?: PreviewRow[];
}

export interface PreviewTotals { ready: number; review: number; blocked: number; warnings: number; needs: number; checks: number }

/** Skipped because the itinerary is missing, a placeholder or too short. */
const needsItinerary = (r: PreviewRow) => r.reason === "empty_itinerary" || r.reason === "needs_itinerary";

/** The counts of several files together (a file not parsed yet counts 0). */
export function previewTotals(results: (PreviewResult | undefined)[]): PreviewTotals {
  const sum = (k: "ready_count" | "review_count" | "blocked_count" | "warning_count") =>
    results.reduce((n, r) => n + (r?.[k] ?? 0), 0);
  const rows = (pick: (r: PreviewResult) => PreviewRow[] | undefined) => results.flatMap((r) => (r && pick(r)) ?? []);
  return { ready: sum("ready_count"), review: sum("review_count"), blocked: sum("blocked_count"), warnings: sum("warning_count"),
    needs: rows((r) => r.blocked_tours).filter(needsItinerary).length, checks: rows((r) => r.check_tours).length };
}

export type OutcomeKind = "needs" | "blocked" | "review" | "warnings" | "checks";

/** Where the row is in the workbook: "Tab, row 12"; empty when the API does not say. */
export function rowPlace(row: PreviewRow, rowN: (n: number) => string): string {
  return [row.source_tab, row.source_row_from ? rowN(row.source_row_from) : null].filter(Boolean).join(", ");
}

/** The lists of one file that have rows, in the order the preview shows them. */
export function outcomeLists(r: PreviewResult | undefined): { kind: OutcomeKind; rows: PreviewRow[] }[] {
  const skipped = r?.blocked_tours ?? [];
  const lists: { kind: OutcomeKind; rows: PreviewRow[] }[] = [
    { kind: "needs", rows: skipped.filter(needsItinerary) },
    { kind: "blocked", rows: skipped.filter((x) => !needsItinerary(x)) },
    { kind: "review", rows: r?.review_tours ?? [] },
    { kind: "warnings", rows: r?.warning_tours ?? [] },
    { kind: "checks", rows: r?.check_tours ?? [] },
  ];
  return lists.filter((l) => l.rows.length > 0);
}
