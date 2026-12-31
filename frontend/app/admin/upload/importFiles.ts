// app/admin/upload/importFiles.ts — AA-1307: the rules of the import flow without React: which files are taken, which
// step the flow is on, the counts of a file's card, which files Save sends. Tested by lib/aa1307ImportFlow.test.mjs.

import { previewTotals, type PreviewResult, type PreviewRow } from "./uploadOutcome.ts";
import type { JobProgress } from "./importJob";
import type { MatchPair } from "./reviewRows";
import type { WorkbookTab } from "./WorkbookTabsPanel";

/** GET /admin/upload-limits: the settings cis.content.upload.*, the only source of these numbers on the page. */
export interface UploadLimits { max_file_mb: number; max_tours: number }

export interface TourPreview {
  tour_id: string;
  src_name: string;
  jev_notes?: string[];   // AA-690 — Jev ingest observations (shadow/grey), never a block
  country: string;
  duration: string | null;
  price_raw: string | null;
  group_size: string | null;
  period: string | null;
  src_subtitle: string | null;
  src_summary: string | null;
  src_highlights: string | null;
  src_itineraries: string | null;
  provider: string | null;
  activities: string | null;
  inclusions: string | null;
  exclusions: string | null;
  sku: string | null;
  src_description: string | null;
  links: string | null;
  feature: string | null;
  best_time_to_go: string | null;
}

/** The answer of a preview (AA-1415: the counts and the rows that need a look are PreviewResult). */
export interface DryRunResponse extends PreviewResult {
  status: "parsed" | "blocked";
  tours?: TourPreview[];
  message?: string;
  tabs?: WorkbookTab[];
  match_list_unused?: string[];   // AA-1491: SKUs of the match list that the chosen tabs do not hold
  tours_found?: number;     // every tour of the chosen tabs
}

export interface CommitResponse {
  status: string;
  batch_id?: string | null;
  tour_count?: number;
  tours_written?: number;
  tours_staged?: number;
  rows_parsed?: number | null;
  rows_dropped?: number | null;
  rows_failed?: number | null;
  skipped_rows?: PreviewRow[];   // every row that was not saved, with its reason (AA-1488)
  check_rows?: PreviewRow[];     // AA-1490: the preview's check_tours, as saved
}

export type FileStatus = "pending" | "uploading" | "parsing" | "parsed" | "blocked-file" | "committing" | "done" | "error";

export interface ImportFile {
  id: string;
  file: { name: string; size: number };   // the chosen File, or its name and size after a reload (AA-1488)
  status: FileStatus;
  progress?: JobProgress; // AA-1488: where the running preview or save is
  rechecking?: boolean;   // AA-1488: read again with other tabs or a match list; the shown preview is not the choice any more
  s3Key?: string;
  parseResult?: DryRunResponse;
  parseError?: string;
  commitResult?: CommitResponse;
  commitError?: string;
  expanded: boolean;
  tabs?: string[];        // AA-1415: the tabs chosen in the preview (undefined = the tour tabs the API finds)
  matches?: MatchPair[];  // AA-1491: the match list the preview was read with
}

const MB = 1024 * 1024;

/** The chosen files the page takes, and the names it does not take with the reason. */
export function sortChosen<F extends { name: string; size: number }>(files: F[], maxFileMb: number) {
  const wrongType = files.filter((f) => !/\.xlsx$/i.test(f.name));
  const xlsx = files.filter((f) => /\.xlsx$/i.test(f.name));
  return {
    taken: xlsx.filter((f) => f.size <= maxFileMb * MB),
    tooLarge: xlsx.filter((f) => f.size > maxFileMb * MB).map((f) => f.name),
    wrongType: wrongType.map((f) => f.name),
  };
}

const has = (files: ImportFile[], ...s: FileStatus[]) => files.some((f) => s.includes(f.status));

export const isBusy = (files: ImportFile[]) => has(files, "uploading", "parsing", "committing");

/** The files with more tours than one file may save: the API refuses to save them, so the page does not send them. */
export function overTourLimit(f: ImportFile, maxTours: number): boolean {
  return (f.parseResult?.tours_found ?? 0) > maxTours;
}

/** The files Save sends, never one that is read again: its save would take the last choice, not the one on the page.
 *  A file with 0 tours to save is sent too: the server decides (AA-312). */
export function filesToSave(files: ImportFile[], maxTours: number): ImportFile[] {
  return files.filter((f) => f.status === "parsed" && !f.rechecking && !overTourLimit(f, maxTours));
}

export type FlowStep = 1 | 2 | 3 | 4 | 5;

/** The step the flow is on, read from the files: a retry of one file moves only that file, the others keep theirs. */
export function flowStep(files: ImportFile[], started: boolean, duplicatesOpen: boolean): FlowStep {
  if (!started) return 1;
  if (has(files, "committing")) return 4;
  if (has(files, "uploading", "parsing", "pending")) return 2;
  if (duplicatesOpen) return 5;
  if (has(files, "parsed")) return 3;
  return has(files, "done") ? 4 : 3;
}

/** The result shows when something was saved and nothing is still running or waiting for a decision. */
export function showResult(files: ImportFile[], duplicatesOpen: boolean): boolean {
  return has(files, "done") && !duplicatesOpen && !isBusy(files);
}

export interface CardCounts { parsed: number; landed: number; review: number; dropped: number; failed: number }

function savedCounts(r: CommitResponse, found: number): CardCounts {
  const failed = r.rows_failed ?? 0;
  return {
    parsed: r.rows_parsed ?? found,
    landed: r.tours_written ?? r.tour_count ?? 0,
    review: r.tours_staged ?? 0,
    dropped: Math.max(0, (r.rows_dropped ?? 0) - failed),
    failed,
  };
}

/** The counts of one file's card: what Save will do after the preview, what it did after the save. */
export function cardCounts(f: ImportFile): CardCounts | null {
  const p = f.parseResult;
  if (f.commitResult) return savedCounts(f.commitResult, p?.tours_found ?? 0);
  if (p?.status !== "parsed") return null;
  const plan = previewTotals([p]);
  return { parsed: p.tours_found ?? 0, landed: plan.ready, review: plan.review, dropped: plan.blocked, failed: 0 };
}

/** A saved file that brought nothing new (every row is already in CIS) is neither a success nor a failure (AA-488). */
export function nothingNew(f: ImportFile): boolean {
  const c = f.status === "done" ? cardCounts(f) : null;
  return c !== null && c.landed === 0 && c.review === 0;
}

/** What Duplicate Review left: how many decisions brought a tour, and how many rows were skipped for later. */
export interface ReviewOutcome { brought: number; waiting: number }

export type ResultKind = "ready" | "waiting" | "decided" | "nothing";

/** What the result may say: "ready for rewrite" only when a tour landed or a decision brought one. */
export function resultKind(files: ImportFile[], review: ReviewOutcome): ResultKind {
  const done = files.filter((f) => f.status === "done");
  if (review.brought > 0 || done.some((f) => (cardCounts(f)?.landed ?? 0) > 0)) return "ready";
  if (review.waiting > 0) return "waiting";
  return done.every(nothingNew) ? "nothing" : "decided";
}

/** Where the result sends a person: the ready list of Rewrite, on the one file that brought tours when there is one (a
 * decision's tour may come from another file, so then the whole list). */
export function readyListLink(files: ImportFile[], brought = 0): string {
  const landed = files.filter((f) => f.status === "done" && (cardCounts(f)?.landed ?? 0) > 0);
  const name = landed.length === 1 && brought === 0 ? landed[0].s3Key?.split("/").pop() : undefined;
  return `/admin/s1-rewrite${name ? `?ready_file=${encodeURIComponent(name)}` : ""}#tours-ready`;
}
