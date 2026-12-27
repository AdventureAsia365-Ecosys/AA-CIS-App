// app/admin/s1-rewrite/rewriteRun.ts — AA-1305: a tour rewrite run as the server tells it (GET /admin/s1/runs, POST
// /admin/s1/runs, .../stop). The page keeps no queue of its own: closing the tab changes nothing. Pure, unit tested.

export type TourRunStatus = "queued" | "running" | "done" | "failed" | "stopped" | "skipped";
export type RefusalReason = "in_progress" | "locked" | "not_available";

export interface RunTour {
  tour_id: string; job_id: string; name: string | null; country: string | null;
  status: TourRunStatus; stage: string | null; retrying: boolean;
  failure: "budget" | "ai_refused" | "error" | null;
  quality_score: number | null; version_id: string | null; outcome: string | null;
}

export interface RewriteRun {
  run_id: string; active: boolean; mine: boolean; started_by: string | null; started_at: string;
  finished_at: string | null; seo_mode: string; seo_data: string | null; can_stop: boolean; total: number;
  counts: Record<TourRunStatus, number>; tours: RunTour[];
}

export interface RunsAnswer { limits: { max_tours: number; parallel: number }; runs: RewriteRun[] }
export interface RefusedTour { tour_id: string; name: string | null; reason: RefusalReason }

const GOING_POLL_MS = 5_000;       // while a run is going
const IDLE_POLL_MS = 60_000;       // a colleague may start one

/** How long until the page asks again. */
export const pollEvery = (runs: RewriteRun[] | undefined) => (runs?.some((r) => r.active) ? GOING_POLL_MS : IDLE_POLL_MS);

/** The tours at work now (waiting or running), by tour id: the list marks them and does not offer them again. */
export function toursAtWork(runs: RewriteRun[]): Map<string, RunTour> {
  const tours = runs.filter((r) => r.active).flatMap((r) => r.tours);
  return new Map(tours.filter((x) => x.status === "queued" || x.status === "running").map((x) => [x.tour_id, x]));
}

/** Tours that ended (any way): the number the progress line shows, and the page reads its tour list again when it moves. */
export const endedCount = (run: RewriteRun) => run.total - run.counts.queued - run.counts.running;

/** The runs that were going in `before` and have ended in `now`: each is told once. */
export function justEnded(before: RewriteRun[] | undefined, now: RewriteRun[]): RewriteRun[] {
  const going = new Set((before ?? []).filter((r) => r.active).map((r) => r.run_id));
  return now.filter((r) => !r.active && going.has(r.run_id));
}

/** What became of a finished tour's text, from the job's outcome code. */
export function outcomeKey(outcome: string | null): "outLive" | "outCheck" | "outApproval" | null {
  if (!outcome) return null;
  if (outcome === "published") return "outLive";
  return outcome === "held_check" ? "outCheck" : "outApproval";
}

/** The refused tours of a start (`detail.tours` of 409 tours_refused), else none. */
export function refusedTours(detail: unknown): RefusedTour[] {
  const tours = detail && typeof detail === "object" ? (detail as { tours?: unknown }).tours : null;
  return Array.isArray(tours) ? (tours as RefusedTour[]) : [];
}
