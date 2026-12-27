// app/admin/review/publishStep.ts — the inputs of the confirm step (PublishDialog) of an edited draft, moved out of
// ReviewWorkspace.tsx unchanged so the review page and the tour workspace (AA-1304) feed the same dialog the same way.

import type { ReviewWorkspace } from "@/lib/reviewDays";
import { dayChanges, fieldChanges, fieldText } from "@/lib/reviewWorkspace";
import type { ReviewItem } from "./reviewModel";

/** The before / after of the confirm step: the review's version (the queue row) against the saved text. */
export function changesOf(row: ReviewItem | null, ws: ReviewWorkspace) {
  const before = row?.raw ?? null;
  if (!before) return { days: null, fields: [] };
  return {
    days: dayChanges(fieldText(before.aa_itineraries), fieldText(ws.fields.aa_itineraries)),
    fields: fieldChanges(before, ws.fields),
  };
}

/** The inputs of the step bar and of Publish to Master. */
export function stepInputOf(ws: ReviewWorkspace, dirty: boolean, mustFix: number, codes: string[], ticked: Set<string>,
  checks: boolean | null) {
  return {
    dirty, hasDraft: !!ws.draft, mustFix, attest: ws.human_attest_publish, confirmed: codes.every((c) => ticked.has(c)),
    checksPassed: checks === true || ws.draft?.checks_passed === true,
  };
}

/** The ticked confirmations with `c` ticked or not. */
export function toggled(s: Set<string>, c: string, on: boolean): Set<string> {
  const next = new Set(s);
  if (on) next.add(c);
  else next.delete(c);
  return next;
}
