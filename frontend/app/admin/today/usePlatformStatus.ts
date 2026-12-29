"use client";
// app/admin/today/usePlatformStatus.ts — AA-1254 (journey T1 "one number on every surface"): the platform rows of
// Today come from the Ecosystem status page's own answer, read with the default query of its Now tab and its react-query key,
// so Today and the status page share one cached answer and one count ("N things need you"). Only for a person who may
// open the status page, never for the business owner (Engineering hidden). Its own source chip: a slow or failed status
// read never blanks the CIS rows (root ADR 0025 decision 4.1).

import { useQuery } from "@tanstack/react-query";
import { apiGet, type NeedsSource } from "../../_kit";
import type { MyWorkSummary } from "@/lib/myWork";
import { hidesEngineering, STATUS_PAGE } from "@/lib/openItems";
import { STATUS_QUERY_KEY, type StatusResp } from "@/lib/opsStatus";
import { STATUS_DEFAULT_QUERY } from "@/lib/opsStatusTabs";
import { canSeePage, type StaffSubject } from "@/lib/rbac";
import type { Tabs } from "@/lib/roleTabs";

export interface PlatformStatus {
  /** True when Today takes its platform rows from the status page (the backend platform tile is then left out). */
  on: boolean;
  data: StatusResp | undefined;
  source: NeedsSource | null;
  refresh: () => void;
}

export function usePlatformStatus(role: StaffSubject, tabs: Tabs, summary: MyWorkSummary | undefined,
  label: string): PlatformStatus {
  // AA-1434: the role's tabs too (a role whose tabs hide the status page gets no platform rows)
  const on = !!summary && !hidesEngineering(summary) && canSeePage(role, STATUS_PAGE, tabs);
  const q = useQuery({
    queryKey: [STATUS_QUERY_KEY, STATUS_DEFAULT_QUERY],
    queryFn: () => apiGet<StatusResp>(`/api/admin/overview/status?${STATUS_DEFAULT_QUERY}`, { admin: true }),
    enabled: on,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const refresh = () => { void q.refetch(); };
  if (!on) return { on, data: undefined, source: null, refresh };
  const state = q.data ? "ok" : q.isError ? "error" : "loading";
  return {
    on, data: q.data, refresh,
    source: { id: "platform", label, state, checkedAt: q.data?.generated_at ?? null, onRetry: refresh },
  };
}
