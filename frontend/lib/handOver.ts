// lib/handOver.ts — AA-1406 / AA-1407 PR 3: "Send for approval" on every content draft a person writes and an approver
// publishes: tour wording, tour facts (a sheet or a content workspace draft), a hotel or service's supply copy and an
// AA content item. Pure helpers of app/admin/_components/HandOver.tsx; the API decides every call.
//
// - The mark comes from the API (`sent_for_approval`: {by, at, current}); `current` false = the draft changed since it
//   was sent (it no longer waits on the approver's Today).
// - Send is offered to whoever may edit but whose Publish the API would refuse (the caller passes that); it is off
//   while the form has unsaved changes, while a call runs, while the mark is current, and while the draft's checks
//   do not pass (the API answers 409 checks_not_passed; the reason is shown before the call).
// - Withdraw is offered to the same person while a mark exists.
// - An approver who opens a draft that changed since it was sent is warned before publishing.

export interface SentMark { by?: string | null; at?: string | null; current: boolean }
export interface SendProblem { code?: string; message?: string; problems?: unknown[] }

export type DraftKind = "wording" | "facts" | "supply" | "aa_content";

/** Why Send is off now (a message key of app/admin/_components/handOver.messages.ts), or null when it may be pressed. */
export type SendBlock = "busy" | "dirty" | "sent" | "checks" | null;

export function sendBlock(o: { mark: SentMark | null | undefined; problem: SendProblem | string | null | undefined;
  dirty: boolean; idle: boolean }): SendBlock {
  if (!o.idle) return "busy";
  if (o.dirty) return "dirty";
  if (o.mark?.current) return "sent";
  return o.problem ? "checks" : null;
}

/** Withdraw shows for the person who hands drafts over while the draft carries a mark (current or changed). */
export function showWithdraw(canSend: boolean, mark: SentMark | null | undefined): boolean {
  return canSend && !!mark;
}

/** The approver's warning: the draft changed since it was sent ("changed"), it is the sent text ("sent"), or null
 *  (never sent, or the viewer does not publish). */
export function publishWarning(canPublish: boolean, mark: SentMark | null | undefined): "changed" | "sent" | null {
  if (!canPublish || !mark) return null;
  return mark.current ? "sent" : "changed";
}

/** The API path of a send or a withdraw (same-origin BFF). `ids`: the tour, the entity and version, or the item. */
export function handOverUrl(kind: DraftKind, action: "send" | "withdraw",
  ids: { tourId?: string; entityId?: string; versionId?: string; contentId?: string }): string {
  const e = encodeURIComponent;
  switch (kind) {
    case "wording": return `/api/admin/tours/${e(ids.tourId ?? "")}/draft/${action}`;
    case "facts": return `/api/admin/tours/${e(ids.tourId ?? "")}/fact-draft/${action}`;
    case "supply":
      return `/api/admin/supply-content/${e(ids.entityId ?? "")}/versions/${e(ids.versionId ?? "")}/${action}`;
    default: return `/api/admin/aa-content/${e(ids.contentId ?? "")}/draft/${action}`;
  }
}

/** The API's reason a Send would be refused, as text (its message, else null). */
export function problemText(problem: SendProblem | string | null | undefined): string | null {
  if (!problem) return null;
  if (typeof problem === "string") return problem;
  return problem.message ?? null;
}
