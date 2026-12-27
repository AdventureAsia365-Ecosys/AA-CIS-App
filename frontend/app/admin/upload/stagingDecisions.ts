// app/admin/upload/stagingDecisions.ts — the Duplicate Review decisions of a staged re-import (moved out of page.tsx,
// AA-1146): their labels, the request body of each, and whether every chosen merge is ready to send.

import type { MergeChoice } from "./MergePanel";

export type Decision = "bypass" | "replace" | "keep_both" | "restore" | "create_new" | "merge";

// One staged row of GET /admin/upload-staging/{batch_id} (moved out of page.tsx, AA-1187).
export interface StagingItem {
  staging_id: string;
  matched_tour_id: string | null;
  decision: string;
  // AA-986 L2 (Q6): the matched tour was deleted at S0/A0 (no live version left).
  matched_deleted?: boolean;
  matched_deleted_at?: string | null;
  // AA-1181: the matched tour was made by hand in the content workspace (Bypass or Create a new tour only).
  matched_hand_made?: boolean;
  // AA-1187: the row names another Provider than the matched tour (matched on Name + country): Create a new tour too.
  matched_other_provider?: boolean;
  // AA-1401: some version of the matched tour was published.
  matched_published?: boolean;
  // AA-1401: the server says this caller's Replace would be refused (a staff role that sends tour content for
  // approval, on a published tour): Replace is left out and the row explains Merge / Keep both. Display only.
  replace_needs_approver?: boolean;
  incoming: Record<string, string | null>;
  existing: {
    src_name: string | null;
    src_summary: string | null;
    country: string | null;
    price_raw: string | null;
    provider: string | null;
    ingest_at: string | null;
    source_status?: string | null;
    deleted_at?: string | null;
  };
}

type DecisionLabel = "decBypass" | "decMerge" | "decReplace" | "decKeepBoth" | "decRestore" | "decCreateNew";

// Message keys (messages.ts). AA-1146 T1: "merge" keeps the tour and its hand edits, taking the untouched fields from
// the sheet (MergePanel).
const DECISION_LABELS: Record<"bypass" | "merge" | "replace" | "keep_both", DecisionLabel> = {
  bypass:    "decBypass",
  merge:     "decMerge",
  replace:   "decReplace",
  keep_both: "decKeepBoth",
};

// AA-986 L2 (Q6, ADR 0015) — a re-upload of a tour deleted at S0/A0 never revives it silently: staff choose to
// restore the deleted tour (tenants that were warned are told it is back) or to start a new tour from the row.
const DELETED_DECISION_LABELS: Record<"bypass" | "restore" | "create_new", DecisionLabel> = {
  bypass:     "decBypass",
  restore:    "decRestore",
  create_new: "decCreateNew",
};

// AA-1181 — a tour made by hand in the content workspace never takes a supplier sheet (no merge, replace or keep
// both; the API refuses them): skip the row, or keep the sheet's tour as a separate new tour.
const HAND_MADE_DECISION_LABELS: Record<"bypass" | "create_new", DecisionLabel> = {
  bypass:     "decBypass",
  create_new: "decCreateNew",
};

// AA-1187 — a row that matched a live supplier tour on Name + country but names another Provider may be another
// operator's tour of the same name: Create a new tour keeps both, the matched tour untouched (a Merge asks before it
// changes the Provider).
const OTHER_PROVIDER_DECISION_LABELS: Record<Exclude<Decision, "restore">, DecisionLabel> = {
  bypass:     "decBypass",
  merge:      "decMerge",
  create_new: "decCreateNew",
  replace:    "decReplace",
  keep_both:  "decKeepBoth",
};

// AA-1401 — a published tour is replaced by an administrator or a content lead: for a staff role that sends tour
// content for approval (the server's replace_needs_approver), Replace is not offered. Merge sends the changes for
// approval as one draft; Keep both keeps the sheet as an extra version.
function withoutReplace<K extends string>(labels: Record<K, DecisionLabel>): Record<string, DecisionLabel> {
  return Object.fromEntries(Object.entries(labels).filter(([k]) => k !== "replace")) as Record<string, DecisionLabel>;
}
const APPROVER_REPLACE_DECISION_LABELS = withoutReplace(DECISION_LABELS);
const APPROVER_REPLACE_OTHER_PROVIDER_DECISION_LABELS = withoutReplace(OTHER_PROVIDER_DECISION_LABELS);

export function decisionLabels(
  item: {
    matched_deleted?: boolean; matched_hand_made?: boolean; matched_other_provider?: boolean;
    replace_needs_approver?: boolean;
  },
): Record<string, DecisionLabel> {
  if (item.matched_deleted) return DELETED_DECISION_LABELS;
  if (item.matched_hand_made) return HAND_MADE_DECISION_LABELS;
  if (item.replace_needs_approver) {
    return item.matched_other_provider ? APPROVER_REPLACE_OTHER_PROVIDER_DECISION_LABELS
      : APPROVER_REPLACE_DECISION_LABELS;
  }
  return item.matched_other_provider ? OTHER_PROVIDER_DECISION_LABELS : DECISION_LABELS;
}

/** The POST body of one decision: a merge carries the person's choices and reason. */
export function decisionBody(decision: Decision, merge: MergeChoice | undefined): Record<string, unknown> {
  if (decision !== "merge") return { decision };
  return { decision, resolutions: merge?.resolutions ?? {}, reason: merge?.reason ?? "" };
}

/** The decisions that make the sheet's row a tour to rewrite: a new tour, or the new live version of the matched one. Keep
 * both adds an older version, a merge a draft of facts, and a restored tour keeps the state it had. */
export function bringsTour(decision: Decision): boolean {
  return decision === "replace" || decision === "create_new";
}

/** Confirm is enabled when nothing is being sent or still read and every row set to merge has its reason. */
export function canConfirm(
  submitting: boolean, items: { staging_id: string }[], decisions: Record<string, Decision>,
  merges: Record<string, MergeChoice>,
): boolean {
  if (submitting) return false;
  return items.every(it => decisions[it.staging_id] !== "merge" || merges[it.staging_id]?.ready === true);
}
