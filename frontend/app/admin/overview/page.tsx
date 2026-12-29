"use client";
// app/admin/overview/page.tsx
// AA-1140 (S289) — Ecosystem status: one live and period status page for CIS, TripPlanner, Booking and the partner
// CRM (S285 advisory, mockup v2 approved by the tech lead 19/11). It replaces the old Overview (AA-664 / AA-858):
// the content pipeline funnel and content counts moved to Data coverage (data-coverage/ContentPipeline.tsx), tenant
// activity and quotas to Tenants (tenants/TenantActivity.tsx), cost per app and the paid sources to Spend (its By app
// and AI & data spend tabs already show them, from the same cost module).
//
// AA-1300 (S327): three tabs. Now (is anything broken: one screen), Trends (charts, changes, cost, AI, forecast) and
// Reference (services, events, sources, looked up on demand). Only the open tab is mounted, and it asks only for what
// it shows: GET /api/admin/overview/status?range=&from=&to=&compare=&part= (backend api/services/ops_status/, ops.read
// = admin). `tab` is in the URL; without it an old link opens the tab of its keys (lib/opsStatusTabs.ts). Every URL
// write goes through ONE writer (useView), so the kit Tabs run controlled, without their urlParam.
// `appHealth=<app id>` opens App health of one app in a drawer over the tab (platform/apps/_app/AppDrawer.tsx); a row of
// the Now tab writes it.
//
// Every section carries its own as_of and degrades on its own; a signal with no source is "not measured
// yet", never green; every limit drawn comes from `thresholds` (cis.ops.status_* settings, Platform › Settings).
// The view (time range, compare, app / severity / status filters, legends, sorts) lives in the URL
// (lib/opsStatus.ts), so "Copy link" shares it. A preset range refreshes every minute; a custom one does
// not move. Kit only (ADR 0016); English by default, Vietnamese in status.messages.ts.
//
// AA-1141 (P1, S291): change annotations on every chart and a What changed panel, ack / snooze / mute with a reason
// (viewer.can_ack), "as of" chips that grey out when stale plus the background producers, a capacity forecast, the AI
// cost anomaly banner, the OPS-12 digest from the same verdict, named saved views, auto refresh paused on a hidden
// tab / custom or zoomed range / by hand, and WCAG 2.2 AA (levels in words, table views, aria-live verdict).
//
// AA-1142 (P2, S292): availability and error budget burn per app (sections.slo), the external checks strip next to the
// internal services (sections.external), the incident record with its timeline, and the per-agency drill-down.

import { useQuery } from "@tanstack/react-query";
import { Suspense, useEffect, useState, useSyncExternalStore } from "react";
import {
  ApiError, Button, ErrorState, LoadingScreen, PageFrame, PageHeader, Tabs, ToastProvider, apiGet, useFormat,
  useUrlFilters, SPACE,
} from "../../_kit";
import { usePathname } from "next/navigation";
import {
  RESET_VIEW, STATUS_QUERY_KEY, nextViewQuery, parseView, refreshPause, resetViewQuery, type SetView, type StatusResp,
  type View,
} from "@/lib/opsStatus";
import {
  APP_HEALTH, STATUS_TABS, appHealthQuery, samePart, stayOnTab, tabOf, tabQuery, tabStatusQuery, wholeQueryAfter,
  type StatusTab,
} from "@/lib/opsStatusTabs";
import { AppDrawer } from "../platform/apps/_app/AppDrawer";
import { NowTab } from "./_status/NowTab";
import { ReferenceTab } from "./_status/ReferenceTab";
import { Toolbar } from "./_status/Toolbar";
import { TrendsTab } from "./_status/TrendsTab";
import { Freshness, small, useST } from "./_status/ui";
import { RefreshChip } from "./_status/Views";

const REFRESH_MS = 60_000; // technical-constant: page refresh of a preset range (the server caches its AWS reads)

/** The view in the URL. Reads come from the search params of this render; every write starts from the URL as it is at
 *  that moment (window.location) and goes through the native history.replaceState, which Next.js syncs into
 *  useSearchParams at once (no server round trip). A router.replace only updates the URL after its navigation, so two
 *  quick clicks both started from the old URL and the first was lost. A view change or a reset never moves the person
 *  to another tab (stayOnTab); an opened saved view does (it goes to the tab of its keys). */
function useView(): { view: View; setView: SetView; reset: () => void; dirty: boolean; apply: (qs: string) => void;
  tab: StatusTab; setTab: (tab: string) => void; openedApp: string; openApp: (id: string) => void } {
  const { get, params } = useUrlFilters();
  const pathname = usePathname();
  const view = parseView(get);
  const dirty = Object.keys(RESET_VIEW).some((k) => params.has(k));
  const write = (qs: string) => window.history.replaceState(null, "", qs ? `${pathname}?${qs}` : pathname);
  const stay = (next: string) => write(stayOnTab(window.location.search, next));
  return {
    view, dirty, tab: tabOf(get),
    setTab: (key) => write(tabQuery(window.location.search, STATUS_TABS.find((k) => k === key) ?? "now")),
    setView: (change) => stay(nextViewQuery(window.location.search, change)),
    reset: () => stay(resetViewQuery(window.location.search)),
    apply: write,
    openedApp: get(APP_HEALTH),
    openApp: (id) => write(appHealthQuery(window.location.search, id)),
  };
}

/** AA-1141: is the tab hidden (document.visibilityState)? Auto refresh waits while it is. */
function subscribeVisibility(cb: () => void): () => void {
  document.addEventListener("visibilitychange", cb);
  return () => document.removeEventListener("visibilitychange", cb);
}
function useTabHidden(): boolean {
  return useSyncExternalStore(subscribeVisibility, () => document.visibilityState === "hidden", () => false);
}

/** cis.ops.status_history_days from the last answer (unknown before the first one). */
function historyDaysOf(data: StatusResp | undefined): number | null {
  return data?.thresholds.history_days?.value ?? null;
}

function Countdown({ updatedAt, live }: { updatedAt: number; live: boolean }) {
  const t = useST();
  const { formatDateTime } = useFormat();
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);
  if (!updatedAt) return null;
  const left = Math.max(0, Math.round((updatedAt + REFRESH_MS - now) / 1000));
  return (
    <span style={small} data-testid="status-updated">
      {t("updated", formatDateTime(updatedAt))}{live ? ` · ${t("nextIn", left)}` : ""}
    </span>
  );
}

const TAB_LABEL = { now: "tabNow", trends: "tabTrends", reference: "tabReference" } as const;
const TAB_BODY = { now: NowTab, trends: TrendsTab, reference: ReferenceTab } as const;

/** The answer of one tab. An API older than this page may refuse the part (422): then the whole answer, which holds
 *  every section of the tab. */
async function readStatus(query: string): Promise<StatusResp> {
  const read = (q: string) => apiGet<StatusResp>(`/api/admin/overview/status?${q}`, { admin: true });
  try {
    return await read(query);
  } catch (e) {
    const whole = e instanceof ApiError ? wholeQueryAfter(e, query) : null;
    if (whole === null) throw e;
    return read(whole);
  }
}

function Content({ res, tab, view, setView, openApp }: {
  res: { data?: StatusResp; isLoading: boolean; isError: boolean; error: unknown; refetch: () => unknown };
  tab: StatusTab; view: View; setView: SetView; openApp: (id: string) => void;
}) {
  const t = useST();
  if (res.isLoading) return <LoadingScreen message={t("loading")} />;
  if (!res.data) {
    return res.isError
      ? <ErrorState message={(res.error as Error)?.message || t("loadFailed")} onRetry={() => res.refetch()} />
      : null;
  }
  const { data } = res;
  const TabBody = TAB_BODY[tab];
  return (
    <Freshness.Provider value={{ factor: data.thresholds.stale_factor?.value ?? null, nowMs: Date.parse(data.generated_at) }}>
      <div style={{ display: "grid", gap: tab === "now" ? SPACE.md : SPACE.lg, gridTemplateColumns: "minmax(0, 1fr)" }}
        data-testid="status-body">
        <TabBody data={data} view={view} setView={setView} openApp={openApp} />
      </div>
    </Freshness.Provider>
  );
}

function StatusPage() {
  const t = useST();
  const { view, setView, reset, dirty, apply, tab, setTab, openedApp, openApp } = useView();
  // AA-1141: auto refresh pauses on a custom (or zoomed) range, while the tab is hidden, or by hand
  const hidden = useTabHidden();
  const [manual, setManual] = useState(false);
  const pause = refreshPause(view, hidden, manual);
  const live = pause === null;
  const q = tabStatusQuery(tab, view);
  const res = useQuery({
    queryKey: [STATUS_QUERY_KEY, q],
    queryFn: () => readStatus(q),
    refetchInterval: live ? REFRESH_MS : false,
    refetchOnWindowFocus: false,
    // only the same tab's answer: another part lacks this tab's sections
    placeholderData: (prev, prevQuery) => (samePart(prevQuery?.queryKey[1], q) ? prev : undefined),
  });
  const data = res.data;
  return (
    <PageFrame>
      <PageHeader title={t("title")} description={t("description")}
        actions={<span style={{ display: "inline-flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
          <Countdown updatedAt={res.dataUpdatedAt} live={live} />
          <Button variant="secondary" size="sm" onClick={() => res.refetch()}>{res.isFetching ? t("refreshing") : t("refresh")}</Button>
        </span>} />
      <Tabs variant="underline" ariaLabel={t("tabsLabel")} testId="status-tabs" active={tab} onChange={setTab}
        tabs={STATUS_TABS.map((key) => ({ key, label: t(TAB_LABEL[key]) }))} />
      <Toolbar tab={tab} view={view} setView={setView} range={data?.range} dirty={dirty} onReset={reset} applyQuery={apply}
        historyDays={historyDaysOf(data)}
        refresh={<RefreshChip pause={pause} seconds={REFRESH_MS / 1000} onToggle={() => setManual((m) => !m)} />} />
      <div role="tabpanel" aria-label={t(TAB_LABEL[tab])} data-testid={`status-tab-${tab}`} style={{ marginTop: SPACE.md }}>
        <Content res={res} tab={tab} view={view} setView={setView} openApp={openApp} />
      </div>
      <AppDrawer id={openedApp} onClose={() => openApp("")} />
    </PageFrame>
  );
}

export default function OverviewPage() {
  // useSearchParams (the view in the URL) needs a Suspense boundary for `next build`.
  return (
    // AA-1141: the ack and saved-view controls raise toasts, so the page needs the kit's ToastProvider.
    <ToastProvider>
      <Suspense fallback={null}>
        <StatusPage />
      </Suspense>
    </ToastProvider>
  );
}
