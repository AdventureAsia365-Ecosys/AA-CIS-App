// app/admin/upload/reviewRows.ts — AA-1491: the rules of the Duplicate Review table without React: which selected rows a
// bulk decision takes, what the confirm must warn about, and the lines of a match list. Tested by
// lib/aa1491DuplicateReview.test.mjs.

import { decisionLabels, type Decision, type StagingItem } from "./stagingDecisions.ts";

export type BulkDecision = "replace" | "merge" | "create_new";
export const BULK_DECISIONS: BulkDecision[] = ["replace", "merge", "create_new"];

export interface BulkPlan {
  rows: StagingItem[];
  left: number;        // selected rows that cannot take the decision
  shorter: number;     // the new itinerary is much shorter
  low: number;         // probably another tour
  same: number;        // rows whose tour another selected row replaces too
}

const count = <T>(rows: T[], test: (row: T) => unknown) => rows.filter((r) => test(r)).length;
const target = (i: StagingItem) => i.matched_source_group_id ?? i.matched_tour_id;

/** What one bulk decision does with the selected rows: only the rows that offer it (`decisionLabels`) are sent. */
export function bulkPlan(selected: StagingItem[], decision: BulkDecision, sent: Record<string, boolean> = {}): BulkPlan {
  const open = selected.filter((i) => !sent[i.staging_id]);
  const rows = open.filter((i) => decision in decisionLabels(i));
  const touchesTheTour = decision !== "create_new";
  return {
    rows,
    left: open.length - rows.length,
    shorter: touchesTheTour ? count(rows, (r) => r.much_shorter) : 0,
    low: touchesTheTour ? count(rows, (r) => r.low_likeness) : 0,
    same: decision === "replace" ? count(rows, (r) => count(rows, (o) => target(o) === target(r)) > 1) : 0,
  };
}

/** What happened to a sent row; `text` is the server's reason of a refusal. */
export interface RowResult { ok: boolean; decision: Decision; text?: string }

/** AA-1493: a refusal of the server, "code: sentence". `code` is never shown. */
export function refusalParts(detail: string): { code: string; text: string } {
  const m = /^([a-z][a-z0-9]*(?:_[a-z0-9]+)+): (\S[\s\S]*)$/.exec(detail);
  return m ? { code: m[1], text: m[2][0].toUpperCase() + m[2].slice(1) } : { code: "", text: detail };
}

/** The refusals that say the tour of the row changed since the page read it: the row is read again, so its choices are
 * the ones the sentence asks for. */
export const STALE_CODES = ["source_deleted", "not_deleted", "source_not_live"] as const;
export type StaleCode = (typeof STALE_CODES)[number];
export const isStale = (code: string): code is StaleCode => (STALE_CODES as readonly string[]).includes(code);

/** The list with the rows of `ids` as they were just read; a row the server no longer has stays as it was. */
export function withFresh(items: StagingItem[], fresh: StagingItem[], ids: string[]): StagingItem[] {
  const byId = new Map(fresh.map((i) => [i.staging_id, i]));
  return items.map((i) => (ids.includes(i.staging_id) ? byId.get(i.staging_id) ?? i : i));
}

export interface MatchPair { sku: string; tour_id: string }

/** The pairs of a pasted match list ("SKU, tour id" per line; a comma, a semicolon, a tab or spaces between them, so two
 * columns copied from a sheet work). `bad`: the first line (from 1) that is not a pair. The API checks the ids. */
export function parseMatchList(text: string): { pairs: MatchPair[]; bad: number | null } {
  const pairs: MatchPair[] = [];
  for (const [i, raw] of text.split(/\r?\n/).entries()) {
    const line = raw.trim();
    if (!line) continue;
    const parts = line.split(/[\s,;]+/).filter(Boolean);
    if (parts.length !== 2) return { pairs, bad: i + 1 };
    pairs.push({ sku: parts[0], tour_id: parts[1] });
  }
  return { pairs, bad: null };
}
