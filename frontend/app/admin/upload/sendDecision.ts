// app/admin/upload/sendDecision.ts — the calls of Duplicate Review (moved out of page.tsx, AA-1307).

import { FACT_DRAFT_HAND_MADE, refusalText } from "@/lib/factDraftErrors";
import type { MergeChoice } from "./MergePanel";
import { isStale, refusalParts, type StaleCode } from "./reviewRows";
import { decisionBody, type Decision, type StagingItem } from "./stagingDecisions";

/** The staged rows of the given imports; throws when one of them cannot be read (never "no duplicates"). */
export async function readStaged(batchIds: string[]): Promise<StagingItem[]> {
  const lists = await Promise.all(batchIds.map(async (id) => {
    const res = await fetch(`/api/admin/upload-staging/${id}`);
    if (!res.ok) throw new Error(String(res.status));
    return ((await res.json()).items ?? []) as StagingItem[];
  }));
  return lists.flat();
}

/** AA-1488: write what to check on a waiting row (an empty note removes it); throws when the row refused it. */
export async function saveStagingNote(stagingId: string, note: string): Promise<void> {
  const res = await fetch(`/api/admin/upload-staging/${stagingId}/note`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ note }),
  });
  if (!res.ok) throw new Error(String(res.status));
}

/** `stale`: the row's tour changed since the page read it (reviewRows.ts STALE_CODES); the page has its own sentence. */
export type DecisionSent = { ok: boolean; notice?: string; failure?: string; stale?: StaleCode };

/** The refusal of a call: its sentence without the code, and whether the row's tour changed meanwhile. */
function refused(body: unknown, status: number, handMade: string): { failure: string; stale?: StaleCode } {
  const { code, text } = refusalParts(refusalText(body, String(status), { [FACT_DRAFT_HAND_MADE]: handMade }));
  return { failure: text, stale: isStale(code) ? code : undefined };
}

/** AA-1491: the merge of one row of a bulk action: every choice keeps the tour's value. `failure`: why it cannot merge. */
export async function keepCurrentMerge(item: StagingItem, reason: string, handMade: string, failedPlain: string,
): Promise<{ merge?: MergeChoice; failure?: string; stale?: StaleCode }> {
  try {
    const res = await fetch(`/api/admin/upload-staging/${item.staging_id}/merge-preview`);
    const body = await res.json().catch(() => ({}));
    if (!res.ok) return refused(body, res.status, handMade);
    const fields = ((body.conflicts ?? []) as { field: string }[]).map((c) => [c.field, "current"] as const);
    return { merge: { resolutions: Object.fromEntries(fields), reason, ready: true } };
  } catch {
    return { failure: failedPlain };
  }
}

// One staged row's decision. `notice`: AA-1427, the sheet's SKU is another tour's (the server names the row and the
// SKU the tour kept); `failure`: the refusal shown on the row. A network error is a plain failure (no line).
export async function sendDecision(item: StagingItem, dec: Decision, merge: MergeChoice | undefined,
                                   handMade: string): Promise<DecisionSent> {
  try {
    const res = await fetch(`/api/admin/upload-staging/${item.staging_id}/decide`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(decisionBody(dec, merge)),
    });
    const body = await res.json().catch(() => ({}));
    if (res.ok) return { ok: true, notice: body?.sku_refused?.message || undefined };
    return { ok: false, ...refused(body, res.status, handMade) };
  } catch {
    return { ok: false };
  }
}
