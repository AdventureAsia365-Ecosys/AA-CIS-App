"use client";
// app/_kit/useCanWrite.ts
// AA-1215 — may this staff session use a write control? One answer for every CIS admin page: the role holds the
// capability (lib/rbac can(), when one is named) AND the session may change data at all (the kit read-only hint the
// shell provides from GET /admin/session, app/_kit/useSessionAccess.ts: a read-only role, an owner's "view as a lower
// role" session, or the Dev-only E2E identity). Before this, most pages asked can(role, …) alone, so a read-only
// session saw New / Save / Run buttons the API then refused with 403.
//
// `e2eAllowlisted`: the control's route is on the Dev-only E2E write allow-list (api/core/e2e_staff.py
// E2E_ALLOWED_WRITES, the synthetic-tenant drills), so the E2E identity keeps it; a read-only role and a view-as
// session still do not (lib/sessionAccess.ts writeControlsShown).
//
// A display hint only: the BFF and the API decide every call.

import { can, type Capability } from "@/lib/rbac";
import { writeControlsShown } from "@/lib/sessionAccess";
import { useReadOnly } from "./core/ReadOnly";
import { useAdminIdentity } from "./useAdminIdentity";
import { useSessionAccess } from "./useSessionAccess";

export function useCanWrite(capability?: Capability | readonly Capability[],
                            opts: { e2eAllowlisted?: boolean } = {}): boolean {
  const { role } = useAdminIdentity();
  const readOnly = useReadOnly();
  const { reason } = useSessionAccess();
  const caps = capability === undefined ? [] : typeof capability === "string" ? [capability] : capability;
  // No role yet (the server render, before the identity cookie is read) shows nothing, so a write control never
  // appears in the server HTML and then disappears for a view-as session once the page hydrates.
  const held = role !== "" && (caps.length === 0 || caps.some((c) => can(role, c)));
  return held && writeControlsShown(readOnly, reason, opts.e2eAllowlisted);
}
