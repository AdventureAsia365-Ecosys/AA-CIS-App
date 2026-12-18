"use client";
// app/_kit/useRoleTabs.ts
// AA-1431 — the tabs this staff session's role sees (lib/roleTabs.ts): the API's answer (GET /admin/session `tabs`, the
// same react-query entry the shell already reads, 5 min) once it is there, the cis_tabs cookie of this sign-in before
// that. null = no narrowing (an administrator, a role the setting does not list). The sidebar, the bottom bar and the
// ⌘K palette hide every entry outside the list; the proxy refuses the page itself. A UI hint: the API keeps its own
// capability checks.

import { useQuery } from "@tanstack/react-query";
import { SESSION_API, sessionTabs, type SessionHint } from "@/lib/sessionAccess";
import { apiGet } from "./api";
import { useAdminIdentity } from "./useAdminIdentity";
import { SESSION_ACCESS_KEY } from "./useSessionAccess";

export function useRoleTabs(): readonly string[] | null {
  const { role, tabs } = useAdminIdentity();
  const q = useQuery({
    queryKey: SESSION_ACCESS_KEY,
    queryFn: () => apiGet<SessionHint>(SESSION_API, { admin: true }),
    staleTime: 5 * 60_000,
    retry: false,
    enabled: !!role,
  });
  return sessionTabs(q.data, tabs);
}
