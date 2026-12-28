"use client";
// app/admin/ai-gateway/AiGateway.tsx — AA-804 (root ADR 0009): Platform › AI & spend › AI providers.
//
// The one page for every paid AI and data source. AA-1310: the budget-health strip on top (BudgetHealthStrip.tsx, the
// figures of the budget bell; `?budget=&notice=` is a bell's link to its line), then five tabs (lib/aiGatewayTabs
// TAB_GROUPS): Providers, Routes (Routing, Route control, Trace, Guide), Models & trials, Budgets, Calls (Calls,
// Batches). The `?tab=` values are the sections, unchanged:
//   Providers        one row per paid source (ProvidersTab.tsx): health, spend today / this month, budget, balance;
//                    its views Connections (connection settings and test call) and Jev credit (the top-up ledger).
//   Routing          the model route of every stage (RoutingTab.tsx): primary, fallbacks, shadow, LLM availability.
//   Route control    AA-1042: order mode, presets, chain editor, provider order, preview, versions (RouteControlTab.tsx).
//   Models & trials  the model catalog (on / off; prices view-only) and the shadow comparisons (ModelsTab.tsx).
//   Budgets          every spending cap by tier, the app switches and daily budgets, TripPlanner's caps (BudgetsTab.tsx).
//   Calls            every logged paid call, newest first, across the CIS ledgers and the CRM's (CallsTab.tsx).
//   Batches          AA-1076: the gateway batch lane: status, outcomes and spend per batch; send a wave, cancel one
//                    (BatchesTab.tsx).
//   Trace            AA-1042: how each stage's route behaved, every attempt of a request, the route alerts and the
//                    content a fallback model wrote (TraceTab.tsx); `?rt=<trace id>&rt_at=<time>` opens one request.
//   Guide            AA-1042: the gateway's reference page from the docs catalog (root docs/architecture/ai-gateway.md
//                    and its .vi.md) plus the live routes, matrix, connections, caps and coverage (GuideTab.tsx); the
//                    short page guide (guide.ts / guide.vi.ts) stays on top as "How to read this page".
// UI part 2 moved Routing, Models & trials, the connection settings and the Jev credit ledger here from Settings
// (LLM Models, Jev Credit) and Budgets from Cost Operations; the old links are sent on here by those pages
// (lib/aiGateway RETIRED_SETTINGS_TABS / RETIRED_COST_OPS_TABS).
// The Trace drawer (TraceDrawer.tsx) opens from `?trace=job:<id>` or `?trace=tour:<id>` (the Jobs drawer's and the
// tour panel's "Open trace" links, the decisions log, a Calls row); closing it drops the parameter. `?tab=` picks the tab and `?view=` the Providers view. They are read once on load and kept
// with history.replaceState, so the address always carries exactly one `tab`.
//
// Admin only (lib/rbac.ts PAGE_RULES and API_READ_RULES /admin/ai-gateway; backend spend.read for the reads, the
// writes keep their own capability: ai.admin for routes, catalog and connections, spend.write for budgets and Jev).

import { useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import {
  Button, GuidePanel, LinkButton, PageFrame, PageHeader, SegmentedControl, Tabs, ToastProvider, useLocalized, useT, useUnsavedClose, SPACE,
} from "../../_kit";
import { useUnsavedParts } from "../_components/useUnsavedParts";
import {
  parseTab, parseTraceTarget, parseView, traceParam, type ProviderView, type TabKey, type TraceTarget,
} from "@/lib/aiGateway";
import { TAB_GROUPS, TAB_GROUP_KEYS, tabGroupOf, type TabGroup } from "@/lib/aiGatewayTabs";
import BudgetHealthStrip from "../_components/BudgetHealthStrip";
import BatchesTab from "./BatchesTab";
import BudgetsTab from "./BudgetsTab";
import CallsTab from "./CallsTab";
import { AI_GATEWAY_GUIDE } from "./guide";
import { AI_GATEWAY_GUIDE_VI } from "./guide.vi";
import GuideTab from "./GuideTab";
import { M } from "./messages";
import TraceTab from "./TraceTab";
import { parseRouteTarget, type RouteTarget } from "@/lib/routeTrace";
import ModelsTab from "./ModelsTab";
import ProvidersTab from "./ProvidersTab";
import RouteControlTab from "./RouteControlTab";
import RoutingTab from "./RoutingTab";
import TraceDrawer from "./TraceDrawer";

/** Rewrite one query parameter in the address bar without a navigation (no re-render, no history entry). */
/** State null: Next then keeps its own history state and useSearchParams follows (with the current state it does not). */
function setParam(name: string, value: string | null): void {
  try {
    const url = new URL(window.location.href);
    if (value == null) url.searchParams.delete(name);
    else url.searchParams.set(name, value);
    window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
  } catch {
    /* the address bar is a convenience: the page works without it */
  }
}

/** Every query key the page's tabs read, refreshed together by the header button. */
const PAGE_QUERIES = [
  ["ai-gateway"], ["budget-health"], ["platform-apps"], ["llm-config"], ["llm-catalog"],
  ["llm-shadow-report"], ["llm-availability"], ["llm-connections"],
  ["llm-connection-costs"], ["jev-credit"], ["decisions-summary"], ["ai-gateway", "guide"], ["ai-gateway", "batches"],
] as const;

const GROUP_LABEL = {
  providers: "tabProviders", routes: "tabRoutes", models: "tabModels", budgets: "tabBudgets", calls: "tabCalls",
} as const satisfies Record<TabGroup, string>;
const SECTION_LABEL = {
  providers: "tabProviders", routing: "tabRouting", controls: "tabRouteControl", trace: "tabTrace", guide: "tabGuide",
  models: "tabModels", budgets: "tabBudgets", calls: "tabCalls", batches: "tabBatches",
} as const satisfies Record<TabKey, string>;

/** The open section, read from `?tab=` once. A bell link opened while the page is already on screen is a client
 *  navigation that does not read the state again, so a new `?notice=` also moves to its tab. */
function useTabOfUrl(params: { get: (name: string) => string | null }) {
  const state = useState<TabKey>(() => parseTab(params.get("tab")));
  const notice = params.get("notice");
  const [seen, setSeen] = useState(notice);
  if (notice !== seen) {
    setSeen(notice);
    if (notice) state[1](parseTab(params.get("tab")));
  }
  return state;
}

/** The five tabs and, under a tab with more than one section, the switch between them. */
function GatewayTabs({ tab, onTab }: { tab: TabKey; onTab: (key: string) => void }) {
  const t = useT(M);
  const group = tabGroupOf(tab);
  const sections = TAB_GROUPS[group].map((value) => ({ value: value as TabKey, label: t(SECTION_LABEL[value]) }));
  return (
    <>
      <div style={{ marginBottom: SPACE.md }} data-testid="ai-gateway-tabs">
        <Tabs tabs={TAB_GROUP_KEYS.map((key) => ({ key, label: t(GROUP_LABEL[key]) }))} active={group}
          onChange={(k) => { if (k !== group) onTab(TAB_GROUPS[k as TabGroup][0]); }} />
      </div>
      {sections.length > 1 && (
        <SegmentedControl label={t(GROUP_LABEL[group])} options={sections} value={tab}
          onChange={onTab} testId="ai-gateway-sections" style={{ marginBottom: SPACE.md }} />
      )}
    </>
  );
}

export default function AiGateway() {
  const t = useT(M);
  const qc = useQueryClient();
  const params = useSearchParams();
  const guide = useLocalized({ en: AI_GATEWAY_GUIDE, vi: AI_GATEWAY_GUIDE_VI });
  const [tab, setTabState] = useTabOfUrl(params);
  const [view, setViewState] = useState<ProviderView>(() => parseView(params.get("view")));
  const [trace, setTraceState] = useState<TraceTarget | null>(() => parseTraceTarget(params.get("trace")));
  const [route, setRouteState] = useState<RouteTarget | null>(
    () => parseRouteTarget(params.get("rt"), params.get("rt_at")));

  const setTab = (k: string) => {
    const next = parseTab(k);
    setTabState(next);
    setParam("tab", next === "providers" ? null : next);
    setParam("notice", null);           // so the same bell, opened again, moves back to its tab
    if (next !== "providers") setParam("view", null);
    else setParam("view", view === "overview" ? null : view);
  };
  // The changed routes of Route control are lost with its tab.
  const { parts, report } = useUnsavedParts();
  const { ifClean, unsavedDialog } = useUnsavedClose(parts.size > 0);
  const pickTab = (k: string) => ifClean(() => setTab(k));
  const setView = (v: ProviderView) => {
    setViewState(v);
    setParam("view", v === "overview" ? null : v);
  };
  const openTrace = (target: TraceTarget) => {
    setTraceState(target);
    setParam("trace", traceParam(target));
  };
  const openRoute = (target: RouteTarget | null) => {
    setRouteState(target);
    setParam("rt", target?.id ?? null);
    setParam("rt_at", target?.at ?? null);
  };
  const openRouteTab = (target: RouteTarget) => {
    setTab("trace");
    openRoute(target);
  };
  const closeTrace = () => {
    setTraceState(null);
    setParam("trace", null);
  };

  return (
    <ToastProvider>
      <PageFrame>
        <PageHeader title={t("title")}
          breadcrumbs={[{ label: t("crumbGroup") }, { label: t("title") }]}
          description={<>{t("description")}{" "}
            <span data-testid="ai-gateway-guide-link" style={{ display: "inline-flex" }}>
              <LinkButton onClick={() => pickTab("guide")}>{t("readGuide")}</LinkButton></span></>}
          actions={
            <Button variant="ghost"
              onClick={() => PAGE_QUERIES.forEach((queryKey) => qc.invalidateQueries({ queryKey: [...queryKey] }))}>
              <RefreshCw size={14} /> {t("refresh")}</Button>
          } />
        <BudgetHealthStrip />
        {unsavedDialog}
        <GatewayTabs tab={tab} onTab={pickTab} />
        {tab === "providers" && <ProvidersTab view={view} onView={setView} onOpenBudgets={() => setTab("budgets")} />}
        {tab === "routing" && <RoutingTab />}
        {tab === "controls" && <RouteControlTab onUnsaved={report} ifClean={ifClean} />}
        {tab === "models" && <ModelsTab />}
        {tab === "budgets" && <BudgetsTab onOpenConnections={() => { setTab("providers"); setView("connections"); }} />}
        {tab === "calls" && <CallsTab onTrace={openTrace} onRoute={openRouteTab} />}
        {tab === "batches" && <BatchesTab />}
        {tab === "trace" && <TraceTab target={route} onOpen={openRoute} />}
        {tab === "guide" && (
          <GuideTab howToRead={<GuidePanel content={guide} testId="ai-gateway-guide-panel" />} />
        )}
        {trace && <TraceDrawer key={traceParam(trace)} target={trace} onClose={closeTrace} />}
      </PageFrame>
    </ToastProvider>
  );
}
