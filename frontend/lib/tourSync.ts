// frontend/lib/tourSync.ts
// AA-1428 — the section Tour sync of Platform › Overview › Data coverage: types of GET /admin/tour-sync (backend
// api/schemas/tour_sync.py) and the pure rules of what the section shows. Every sentence, count and repair comes from
// the API in both languages; this file only picks and orders. Tested in lib/tourSync.test.mjs.

export const TOUR_SYNC_API = "/api/admin/tour-sync";
export const TOUR_SYNC_RUN_API = "/api/admin/tour-sync/run";
/** The anchor Today's row opens (api/routers/admin_my_work.py TOUR_SYNC_HREF). */
export const TOUR_SYNC_ANCHOR = "tour-sync";
/** How often the section asks again while a check is queued or running. */
export const ACTIVE_REFETCH_MS = 10_000;
/** Examples shown before "and N more". */
export const EXAMPLES_SHOWN = 3;

export type Lang = "en" | "vi";
export type CheckState = "ok" | "differs" | "skipped" | "error" | "not_run";

export interface TourSyncCheck {
  id: string;
  dataset: string;
  severity: string;
  en: string;
  vi: string;
  state: CheckState | string;
  n: number | null;
  older?: number | null;
  example_kind: string;
  examples: { id: string; name?: string | null }[];
  repair: { kind: string; how: string; en: string; vi: string };
}

export interface TourSyncRun {
  run_id: string;
  trigger: string;
  started_at: string;
  finished_at: string;
  status: string;
  queue_open: number;
  failing: number;
}

export interface TourSyncAnswer {
  run: TourSyncRun | null;
  active_job_id: string | null;
  checks: TourSyncCheck[];
  closed_with_reason?: { name: string; closed_at: string; reason: string; failing: number }[];
}

export type RowKind = "wrong" | "unproven" | "list" | "fine";
const ORDER: Record<RowKind, number> = { wrong: 0, unproven: 1, list: 2, fine: 3 };

/** What a check means for the reader: wrong (must be zero and is not), unproven (a must-be-zero check that did not
 *  run), list (information that is not zero), fine. */
export function rowKind(c: Pick<TourSyncCheck, "severity" | "state">): RowKind {
  const must = c.severity === "must_be_zero";
  if (c.state === "differs") return must ? "wrong" : "list";
  if (c.state === "ok") return "fine";
  return must ? "unproven" : "fine";
}

/** The rows of the table, most urgent first (the API's own order inside a group); `all`: also what is fine. */
export function visibleRows(checks: readonly TourSyncCheck[], all: boolean): TourSyncCheck[] {
  return checks.map((c, i) => ({ c, i, k: rowKind(c) })).filter(({ k }) => all || k !== "fine")
    .sort((a, b) => ORDER[a.k] - ORDER[b.k] || a.i - b.i).map(({ c }) => c);
}

export function countKinds(checks: readonly TourSyncCheck[]): Record<RowKind, number> {
  const out: Record<RowKind, number> = { wrong: 0, unproven: 0, list: 0, fine: 0 };
  for (const c of checks) out[rowKind(c)] += 1;
  return out;
}

/** The sentence or the repair in the page's language. */
export function say(text: { en: string; vi: string }, lang: Lang): string {
  return lang === "vi" ? text.vi : text.en;
}

/** The link of an example: a tour opens its Master Content view; anything else has no page of its own. */
export function exampleHref(kind: string, id: string): string | null {
  return kind === "tour" ? `/admin/master-content?tour=${encodeURIComponent(id)}` : null;
}

/** The example's label: the tour's title, else the first part of its id. */
export function exampleLabel(e: { id: string; name?: string | null }): string {
  return e.name?.trim() || e.id.slice(0, 8);
}

export type Verdict = "passed" | "failed" | "not_ready" | "never";
export function verdictOf(run: TourSyncRun | null | undefined): Verdict {
  if (!run) return "never";
  return run.status === "passed" || run.status === "failed" ? run.status : "not_ready";
}
