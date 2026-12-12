// frontend/lib/publishRefusal.ts
// AA-1407 — show who approves instead of a publish button the API refuses. The API computes the refusal with the
// publish gate itself (api/routers/admin_pipeline/_publish.publish_refusal_of) and returns it on each GET payload as
// `publish_refusal` (per item), and on GET /admin/session as `content_publish` (list pages). The client never
// decides the rule: it only reads the code. A missing field (an older API) keeps today's button; the API still
// refuses with its message. Pure, tested in lib/publishRefusal.test.mjs.

import { can, type StaffSubject } from "./rbac.ts";

export type PublishRefusal = "approval_required" | "two_person_required" | "same_person" | "held_for_approval";
export type ContentPublishMode = "publishes" | "approval_required" | "two_person_required";

/** May the page show a publish / approve / promote / unpublish button? `canCap`: the role holds the capability and
 *  the session may write (useCanWrite). `refusal`: the server flag; `undefined` = the API did not send one. */
export function showPublish(canCap: boolean, refusal: string | null | undefined): boolean {
  if (refusal === undefined) return canCap;
  return canCap && refusal === null;
}

/** Master Content "Promote" (make a version current): only an `approved` version can be promoted (the promote route
 *  refuses every other status with 409, and the list sends publish_refusal only on approved versions), then the
 *  server's flag decides as for any publish button. */
export function showPromote(canCap: boolean, v: { status?: string | null; publish_refusal?: string | null }): boolean {
  return v.status === "approved" && showPublish(canCap, v.publish_refusal);
}

/** The refusal to explain in place of the button, or null. `holdsCap`: the role holds the capability (read-only or
 *  not: an owner's View-as session sees the note too). */
export function noteRefusal(holdsCap: boolean, refusal: string | null | undefined): string | null {
  return holdsCap && refusal ? refusal : null;
}

/** The session-level refusal of a list page (Approve, Make current), or null when the mode publishes or is unknown.
 *  `same_person` is per item and never decided here. */
export function modeRefusal(mode: ContentPublishMode | null | undefined): PublishRefusal | null {
  return mode === "approval_required" || mode === "two_person_required" ? mode : null;
}

/** The note's message key for a code (an unknown code falls back to the server's own message). */
export function refusalKey(code: string): "approvalRequired" | "twoPersonRequired" | "samePerson" | "heldForApproval"
  | null {
  switch (code) {
    case "approval_required": return "approvalRequired";
    case "two_person_required": return "twoPersonRequired";
    case "same_person": return "samePerson";
    case "held_for_approval": return "heldForApproval";
    default: return null;
  }
}

/** AA-1407: the Supply content buttons of a review.act holder, split so a role whose publishing goes to an approver
 *  keeps Reject but sees who approves instead of Publish, Publish again and Unpublish (the detail's server flags). */
export function supplyActions(canReview: boolean, d: {
  publish_refusal?: string | null; republish_refusal?: string | null; unpublish_refusal?: string | null;
}): {
  reject: boolean; publish: boolean; republish: boolean; unpublish: boolean;
  publishNote: string | null; republishNote: string | null; unpublishNote: string | null;
} {
  return {
    reject: canReview,
    publish: showPublish(canReview, d.publish_refusal),
    republish: showPublish(canReview, d.republish_refusal),
    unpublish: showPublish(canReview, d.unpublish_refusal),
    publishNote: noteRefusal(canReview, d.publish_refusal),
    republishNote: noteRefusal(canReview, d.republish_refusal),
    unpublishNote: noteRefusal(canReview, d.unpublish_refusal),
  };
}

/** Does the role hold a publish capability (content.publish, or review.act: the route policy of every publish)? Used
 *  for the note only, read-only sessions included (an owner's View-as sees what the role would see); the button
 *  itself also needs a session that may write (useCanWrite). */
export function holdsPublishCap(role: StaffSubject): boolean {
  return can(role, "content.publish") || can(role, "review.act");
}
