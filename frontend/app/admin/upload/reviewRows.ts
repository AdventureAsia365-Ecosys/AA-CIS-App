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
