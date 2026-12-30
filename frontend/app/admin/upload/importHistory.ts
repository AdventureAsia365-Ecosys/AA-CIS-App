// app/admin/upload/importHistory.ts — AA-1494: the shapes of the import history (GET /admin/upload-history), of its undo,
// and the rules of the page. Pure, so node --test can load it.

export type UndoState = "open" | "undone" | "expired" | "off" | "not_recorded" | "unfinished";
export const KEPT_REASONS = ["replaced", "superseded", "deleted", "published", "rewritten", "edited", "waiting"] as const;
export type KeptReason = (typeof KEPT_REASONS)[number];

export interface ImportRow {
  id: string;
  filename: string;
  file_size_kb: number | null;
  // AA-344: row_count is the PARSED count; rows_landed is what reached raw_tours (rows_dropped = parsed - landed). Both
  // are null for a source ingested before migration 091.
  row_count: number | null;
  rows_landed: number | null;
  rows_dropped: number | null;
  parsed_at: string | null;
  parse_error_count: number;
  batch_id: string | null;
  /** null: an import of before the history kept them. */
  tabs: string[] | null;
  imported_by: string | null;
  /** The CSV can be downloaded. */
  report: boolean;
  undo: { state: UndoState; until: string | null; at: string | null; removed: number | null; kept: number | null };
}
export interface ImportHistory { sources: ImportRow[]; total: number; page: number; page_size: number }

export interface KeptTour {
  tour_id: string; src_name: string; sku: string | null; source_tab: string | null; source_row_from: number | null;
  reason: KeptReason; previous_tour_id: string | null;
}
export interface UndoPreview { batch_id: string; remove: number; kept: KeptTour[]; waiting: number }
export interface UndoResult { batch_id: string; removed: number; kept: KeptTour[]; waiting_dropped: number }

export function historyUrl(o: { index: number; size: number; search: string; since: string | null }): string {
  const p = new URLSearchParams({ page: String(o.index + 1), page_size: String(o.size) });
  if (o.search.trim()) p.set("q", o.search.trim());
  if (o.since) p.set("since", o.since);
  return `/api/admin/upload-history?${p}`;
}

export const reportUrl = (batchId: string) => `/api/admin/upload-history/${batchId}/report.csv`;
export const undoPreviewUrl = (batchId: string) => `/api/admin/upload-history/${batchId}/undo-preview`;
export const undoUrl = (batchId: string) => `/api/admin/upload-history/${batchId}/undo`;

/** Undo is offered only while the server would take it. */
export const canUndo = (row: ImportRow): boolean => !!row.batch_id && row.undo?.state === "open";

/** Something is left to undo: a tour to remove, or a row to take out of Duplicate Review. */
export const undoDoes = (p: UndoPreview): boolean => p.remove > 0 || p.waiting > 0;

/** The old version of a tour that this import replaced; an undo does not bring it back. */
export const oldVersionHref = (k: KeptTour): string | null =>
  k.reason === "replaced" && k.previous_tour_id ? `/admin/master-content?tour=${encodeURIComponent(k.previous_tour_id)}` : null;
