// frontend/lib/sessionAccess.ts
// AA-1127 C3 — the shape of GET /admin/session (api/routers/admin_session.py) and the one rule that turns it into the
// read-only hint the admin shell hands to the kit (app/_kit/useSessionAccess.ts). Pure, tested in
// lib/sessionAccess.test.mjs.

export const SESSION_API = "/api/admin/session";

export interface SessionHint {
  role: string | null;
  read_only: boolean;
  /** AA-1157: "view_as" = the owner's read-only "view as a lower role" session. */
  reason: "role" | "e2e" | "view_as" | null;
  /** AA-1407: how the content publish gate treats this session, for list pages (Review Queue Approve, Make current):
   *  "approval_required" (a role that sends content for approval), "two_person_required" (no content.publish while
   *  two-person publishing is on), "publishes"; null without a publish capability; missing from an older API. */
  content_publish?: "publishes" | "approval_required" | "two_person_required" | null;
  /** AA-1431: the admin tabs this session's role sees (lib/roleTabs.ts); null = no narrowing; missing from an older
   *  API (the cis_tabs cookie decides then). */
  tabs?: string[] | null;
}

/** AA-1431: the tabs to narrow the menu with: the API's answer when it has one (an owner's view-as session gets the
 *  view role's), else the cis_tabs cookie of this sign-in (`cookieTabs`; null = no narrowing). */
export function sessionTabs(
  hint: SessionHint | undefined | null, cookieTabs: readonly string[] | null,
): readonly string[] | null {
  if (hint && "tabs" in hint && hint.tabs !== undefined) return Array.isArray(hint.tabs) ? hint.tabs : null;
  return cookieTabs;
}

/** The API's answer when it has one; otherwise (pending, failed) the role cookie's own rule. */
export function sessionReadOnly(hint: SessionHint | undefined | null, roleIsReadOnly: boolean): boolean {
  if (hint && typeof hint.read_only === "boolean") return hint.read_only;
  return roleIsReadOnly;
}

/** AA-1215: may a page show a write control to this session? Not when the session is read-only, with one exception:
 *  a control whose route is on the Dev-only E2E write allow-list (`e2eAllowlisted`; api/core/e2e_staff.py
 *  E2E_ALLOWED_WRITES: the synthetic-tenant drills) stays for the E2E identity (reason "e2e"), which the API lets
 *  through there and nowhere else. A read-only role and a view-as session never see one. */
export function writeControlsShown(readOnly: boolean, reason: SessionHint["reason"], e2eAllowlisted = false): boolean {
  if (!readOnly) return true;
  return e2eAllowlisted && reason === "e2e";
}
