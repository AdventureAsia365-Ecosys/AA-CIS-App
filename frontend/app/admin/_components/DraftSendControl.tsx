// app/admin/_components/DraftSendControl.tsx — AA-1406: who hands a tour's wording draft over to an approver. The
// controls themselves (Send for approval, Withdraw, the notes) are the shared HandOver.tsx (AA-1407 PR 3: every content
// draft kind uses them).

export type { SentMark } from "@/lib/handOver";

/** Whoever may edit but whose Publish of this draft the API would refuse hands it over (the server's
 *  publish_refusal decides; no client role check). */
export function mayHandOver(canEdit: boolean, canPublish: boolean, refusal: string | null | undefined): boolean {
  return canEdit && !canPublish && !!refusal;
}
