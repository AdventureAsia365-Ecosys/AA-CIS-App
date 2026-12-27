// frontend/lib/tourReview.ts — AA-1304: which decision the tour workspace offers for a version that waits for review.
// It never adds a rule: the Review Queue's own Approve rule (review/RowActions canApproveRow), its publish steps
// (lib/reviewWorkspace publishBlock) and the API's publish refusal decide. It only narrows them: whatever asks a person to
// read or edit the text (a "Must fix" finding, a doubtful sentence nobody answered) is decided in the Review Queue.
// Pure: no React, no fetch. Tested in lib/tourReview.test.mjs.

import type { ReviewFinding } from "./reviewDays";

/** What is still open on the review's current text. */
export type OpenChecks = {
  /** "Must fix" findings. */
  mustFix: number;
  /** Confirmations: ticked in the publish dialog of an edited draft, never on an approve. */
  confirm: number;
  /** Doubtful sentences without an answer (an elephant riding one is its own finding, not counted twice). */
  source: number;
};

export function openChecks(findings: Pick<ReviewFinding, "severity" | "check">[]): OpenChecks {
  const out: OpenChecks = { mustFix: 0, confirm: 0, source: 0 };
  for (const f of findings) {
    if (f.severity === "block") out.mustFix += 1;
    else if (f.severity === "confirm") out.confirm += 1;
    else if (f.check && f.check.blocked !== "policy") out.source += 1;
  }
  return out;
}

/** "publish": the edited draft, through the Review Queue's publish dialog. "approve": the version as it is, through the
 *  queue's Approve. "queue": nothing here, the review page has the tools. */
export type HeldAction = "publish" | "approve" | "queue";

/** `canApprove`: the queue's own rule for the row. An edited draft always wins: approving the older text beside it would
 *  put the text the person replaced on sale. */
export function heldAction(a: { open: OpenChecks; hasDraft: boolean; canApprove: boolean }): HeldAction {
  if (a.open.mustFix > 0 || a.open.source > 0) return "queue";
  if (a.hasDraft) return "publish";
  return a.canApprove && a.open.confirm === 0 ? "approve" : "queue";
}

export type Decider = {
  /** Approve or publish may be offered (when the text is ready for it). */
  release: boolean;
  /** Send back (the queue's Reject) may be offered. */
  reject: boolean;
  /** Who decides instead: the refusal code to explain (ApprovalNote), or null when the caller releases it. */
  note: string | null;
};

/** Who decides. `refusal`: the API's publish refusal for this review and caller; `mode`: the session's (the queue hides
 *  Approve by it). Somebody who wrote the version under two-person publishing (`same_person`) may still send it back;
 *  a caller whose work goes to an approver, a reader and a read-only session decide nothing here. */
export function decider(a: { canWrite: boolean; canAct: boolean; mayPublish: boolean; refusal: string | null;
  mode: string | null }): Decider {
  const code = a.refusal ?? a.mode;
  const holds = a.canWrite && a.canAct;
  if (!a.canWrite || (!a.canAct && !a.mayPublish)) return { release: false, reject: false, note: code ?? "held_for_approval" };
  if (code) return { release: false, reject: holds && code === "same_person", note: code };
  return { release: a.mayPublish, reject: holds, note: null };
}
