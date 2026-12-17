// frontend/lib/tourSku.ts
// AA-1427 step 2 — the tour SKU as staff set it: the SKU field of the tour editor and the "Tour SKUs" list (tours
// without a SKU, SKUs two tours share). Plain data and pure helpers (no React), shared by
// app/admin/content-workspace/_parts/SkuPanel.tsx, app/admin/content-workspace/skus/page.tsx and lib/tourSku.test.mjs.
//
// API (CIS BFF /api/admin → api/routers/admin_content_workspace.py, logic services/content_workspace/sku.py):
//   GET  /content-workspace/skus?view=missing|conflicts|all   the list and its counts
//   GET  /content-workspace/skus/check?sku=&tour_id=           may this tour take this SKU? (while typing)
//   POST /content-workspace/skus                               many tours at once (dry_run first, one reason)
//   PUT  /content-workspace/tours/{id}/sku                     the editor's save (409 sku_taken, 422 reason_required)

import { CW_API, CW_PAGE } from "./contentWorkspace.ts";

export const SKU_PAGE = `${CW_PAGE}/skus`;
export const SKU_MIN = 3;                // = services/photos/match.py MIN_SKU_LEN (format, not a policy value)
export const SKU_MAX = 40;               // = services/content_workspace/sku.py SKU_MAX_LEN
export const REASON_MIN = 3;
export type SkuView = "missing" | "conflicts" | "all";
export const SKU_VIEWS: readonly SkuView[] = ["missing", "conflicts", "all"];

export interface SkuHolder { tour_id: string; name: string | null; country: string | null }
export interface SkuCheck { sku: string; ok: boolean; problem: string | null; message: string | null; holders: SkuHolder[] }
export interface SkuSaved {
  tour_id: string; sku: string | null; previous_sku: string | null; changed: boolean; photo_match: string | null;
}
export interface SkuRow {
  tour_id: string; name: string | null; country: string | null; country_iso2: string | null;
  entry_origin: string | null; sku: string | null; shared_by: number;
}
export interface SkuReport {
  view: SkuView; total: number; items: SkuRow[]; active: number; with_sku: number; missing: number;
  conflict_tours: number; conflict_skus: number;
}
export type BulkOutcome = "set" | "unchanged" | "invalid_sku" | "not_found" | "sku_taken" | "sku_repeated"
  | "tour_repeated" | "changed_meanwhile";
export interface BulkRowResult {
  line: number; tour_id: string; sku: string; outcome: BulkOutcome; message: string | null; name: string | null;
  country: string | null; previous_sku: string | null; holders: SkuHolder[];
}
export interface BulkResult {
  dry_run: boolean; rows: BulkRowResult[]; summary: Partial<Record<BulkOutcome, number>>; written?: number;
}

/** The SKU as the API stores and compares it: spaces trimmed and collapsed, upper case. */
export const normalSku = (raw: string | null | undefined): string => (raw ?? "").split(/\s+/).filter(Boolean).join(" ")
  .toUpperCase();

/** A format problem the editor shows before asking the API (the API checks again): null when the format is fine. */
export function skuFormatProblem(raw: string): "too_short" | "too_long" | "bad_characters" | null {
  const key = normalSku(raw);
  if (!key) return null;
  if (key.length < SKU_MIN) return "too_short";
  if (key.length > SKU_MAX) return "too_long";
  return /^[A-Z0-9](?:[A-Z0-9._-]*[A-Z0-9])?$/.test(key) ? null : "bad_characters";
}

/** A change of a SKU the tour already had needs a reason; a first fill does not. */
export const reasonNeeded = (current: string | null | undefined, typed: string): boolean =>
  !!normalSku(current) && normalSku(current) !== normalSku(typed);

/** Whether Save may be pressed: something changed, the format is fine, the check did not refuse it, the reason given. */
export function canSaveSku(p: { current: string | null | undefined; typed: string; reason: string;
  check: SkuCheck | null | undefined }): boolean {
  const key = normalSku(p.typed);
  if (key === normalSku(p.current)) return false;
  if (skuFormatProblem(key)) return false;
  if (key && p.check && p.check.sku === key && !p.check.ok) return false;
  return !reasonNeeded(p.current, key) || p.reason.trim().length >= REASON_MIN;
}

export const skuCheckUrl = (sku: string, tourId: string | null): string => {
  const s = new URLSearchParams({ sku: normalSku(sku) });
  if (tourId) s.set("tour_id", tourId);
  return `${CW_API}/skus/check?${s.toString()}`;
};

export const skuSaveUrl = (tourId: string): string => `${CW_API}/tours/${encodeURIComponent(tourId)}/sku`;

/** The list's API URL with its filters. */
export function skuReportUrl(p: { view: SkuView; country?: string; q?: string; limit: number; offset: number }): string {
  const s = new URLSearchParams({ view: p.view });
  if (p.country) s.set("country", p.country);
  if (p.q?.trim()) s.set("q", p.q.trim());
  s.set("limit", String(p.limit));
  s.set("offset", String(p.offset));
  return `${CW_API}/skus?${s.toString()}`;
}

/** The rows the list sends to POST /skus: only the tours whose typed SKU differs from the one they have. */
export function bulkItems(rows: SkuRow[], typed: Record<string, string>): { tour_id: string; sku: string }[] {
  return rows.filter((r) => normalSku(typed[r.tour_id]) && normalSku(typed[r.tour_id]) !== normalSku(r.sku))
    .map((r) => ({ tour_id: r.tour_id, sku: normalSku(typed[r.tour_id]) }));
}
