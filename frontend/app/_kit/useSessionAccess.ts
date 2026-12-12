"use client";
// app/_kit/useSessionAccess.ts
// AA-1127 C3 — may this staff session change data at all? The API answers with its own rules (GET /admin/session:
// a read-only role, or a Dev-only E2E identity whose role cookie says "admin" but whose every write the API refuses
// with 403 e2e_read_only). One read per session in the react-query cache (5 min). AdminShell hands the answer to the
// kit core <ReadOnlyProvider>, so every page reads it with useReadOnly() / <WriteOnly>. While the read is pending or
// when it fails, the role cookie decides (lib/rbac isReadOnlyRole); the API still refuses what it must. `settled` is
// true once the API answered (or the read failed): a page that sends a POST by itself (the status page's automatic AI
// analysis, AA-1154) waits for it, so the E2E identity's "admin" cookie never fires a write before the answer.
// AA-1215: while pending the cookie answer includes an owner's view-as session (useAdminIdentity().readOnly), so its
// write controls never flash in before the API says "view_as".

import { useQuery } from "@tanstack/react-query";
import { sessionReadOnly, SESSION_API, type SessionHint } from "@/lib/sessionAccess";
import { apiGet } from "./api";
import { useAdminIdentity } from "./useAdminIdentity";

export const SESSION_ACCESS_KEY = ["admin", "session"] as const;

export function useSessionAccess(): { readOnly: boolean; reason: SessionHint["reason"]; settled: boolean } {
  const { role, readOnly: cookieReadOnly, viewing } = useAdminIdentity();
  const q = useQuery({
    queryKey: SESSION_ACCESS_KEY,
    queryFn: () => apiGet<SessionHint>(SESSION_API, { admin: true }),
    staleTime: 5 * 60_000,
    retry: false,
    enabled: !!role,
  });
  return {
    // A view-as session is read-only whatever a cached answer says (the API always answers "view_as" for it).
    readOnly: viewing || sessionReadOnly(q.data, cookieReadOnly), reason: q.data?.reason ?? (viewing ? "view_as" : null),
    settled: q.isSuccess || q.isError,
  };
}

/** AA-1407: the session's content publish mode from the same cached GET /admin/session answer (see
 *  lib/sessionAccess.ts SessionHint.content_publish). `undefined` while pending, after a failed read or from an older
 *  API without the field: pages then keep today's buttons and the API refuses with its message. */
export function useContentPublishMode(): SessionHint["content_publish"] | undefined {
  const { role } = useAdminIdentity();
  const q = useQuery({
    queryKey: SESSION_ACCESS_KEY,
    queryFn: () => apiGet<SessionHint>(SESSION_API, { admin: true }),
    staleTime: 5 * 60_000,
    retry: false,
    enabled: !!role,
  });
  return q.data?.content_publish;
}
