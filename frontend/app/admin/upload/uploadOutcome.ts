// app/admin/upload/uploadOutcome.ts — AA-1415: what Commit does with the rows of an uploaded file, as the preview API
// sorts them (services/ingestion/upload_preview.py). Pure (no React), tested by lib/aa1415UploadPreview.test.mjs.
//
//   ready     written as a new tour; a row without a price, duration or country is written too and is also in warnings
//   review    held in Duplicate Review
//   blocked   skipped: not written and not held
//   warnings  the ready rows with an empty field

/** A row the preview names with a reason (not written, held, or written with an empty field). */
export interface PreviewRow {
  src_name: string;
  country: string | null;
  source_tab?: string | null;
  reason: string;
  missing_fields?: string[];
  message?: string | null;
}

export interface PreviewResult {
  ready_count?: number;
  review_count?: number;
  blocked_count?: number;
  warning_count?: number;
  review_tours?: PreviewRow[];
  blocked_tours?: PreviewRow[];
  warning_tours?: PreviewRow[];
}

export interface PreviewTotals { ready: number; review: number; blocked: number; warnings: number }

/** The counts of several files together (a file not parsed yet counts 0). */
export function previewTotals(results: (PreviewResult | undefined)[]): PreviewTotals {
  const sum = (k: "ready_count" | "review_count" | "blocked_count" | "warning_count") =>
    results.reduce((n, r) => n + (r?.[k] ?? 0), 0);
  return { ready: sum("ready_count"), review: sum("review_count"), blocked: sum("blocked_count"), warnings: sum("warning_count") };
}

export type OutcomeKind = "warnings" | "review" | "blocked";

/** The lists of one file that have rows, in the order the preview shows them. */
export function outcomeLists(r: PreviewResult | undefined): { kind: OutcomeKind; rows: PreviewRow[] }[] {
  const lists: { kind: OutcomeKind; rows: PreviewRow[] }[] = [
    { kind: "warnings", rows: r?.warning_tours ?? [] },
    { kind: "review", rows: r?.review_tours ?? [] },
    { kind: "blocked", rows: r?.blocked_tours ?? [] },
  ];
  return lists.filter((l) => l.rows.length > 0);
}
