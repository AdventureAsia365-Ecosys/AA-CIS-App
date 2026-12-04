"use client";
// app/admin/platform/web-vitals/WebVitalsPage.tsx — AA-1201 (S304): Platform › Web Vitals.
//
// The 75th percentile of LCP, INP, CLS, FCP and TTFB per app (one card per app), per app and day, and per route over a
// range of whole UTC days, each value coloured good / needs improvement / poor with the thresholds in force (settings
// cis.web_vitals.*), grey under the minimum sample count. The numbers come from the kit reporter of the four Next.js
// apps (app/_kit/core/WebVitalsReporter.tsx), stored by the CIS ingest (api/services/web_vitals.py). "Dev numbers"
// label on the header: few visits.
//
// API (backend api/routers/web_vitals.py; BFF /api/admin/platform/web-vitals, admin only — lib/rbac.ts "platform"):
//   GET /api/admin/platform/web-vitals?days=&app=&route=
// The range, app and route live in the URL (?days=7&app=crm&route=/bff/x). Pure helpers: lib/webVitals.ts. Kit only.

import { useQuery } from "@tanstack/react-query";
import { Gauge, SlidersHorizontal, X } from "lucide-react";
import { useMemo, useState } from "react";
import {
  Badge, Button, DataTable, EmptyState, ErrorState, FilterBar, InfoTip, K, KpiTile, PageFrame, PageHeader, Section,
  apiGet, mono, useT, useUrlFilters, type ColumnDef, RADIUS, SPACE, TYPE,
} from "../../../_kit";
import {
  DEFAULT_DAYS, VITALS_PATH, VITAL_APPS, WEB_VITALS_SETTINGS_HREF, clampDays, dayChoices, fmtVital, ratingTone,
  vitalsQuery,
  type VitalApp, type VitalCell, type VitalMetricName, type VitalsResp,
} from "@/lib/webVitals";
import { VITALS } from "./messages";

const METRICS: VitalMetricName[] = ["LCP", "INP", "CLS", "FCP", "TTFB"];
const small = { fontSize: TYPE.caption, color: K.muted, lineHeight: 1.45 } as const;
const grid = { display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.md } as const;
const linkStyle = { color: K.accentDeep, display: "inline-flex", gap: SPACE.xs, alignItems: "center", fontSize: TYPE.caption } as const;

function useVitalsT() {
  return useT(VITALS);
}
type VT = ReturnType<typeof useVitalsT>;

function appLabel(t: VT, app: VitalApp): string {
  return t(`app${app}` as Parameters<VT>[0]);
}

function Cell({ metric, cell, t }: { metric: VitalMetricName; cell: VitalCell | undefined; t: VT }) {
  if (!cell) return <span style={small}>—</span>;
  return (
    <span title={`${t(cell.rating)} · ${t("n", cell.n)}`} style={{ display: "inline-flex", gap: SPACE.xs, alignItems: "center" }}>
      <Badge tone={ratingTone(cell.rating)}>{fmtVital(metric, cell.p75)}</Badge>
      <span style={small}>{t("n", cell.n)}</span>
    </span>
  );
}

function metricColumns<T extends { metrics: Partial<Record<VitalMetricName, VitalCell>> }>(t: VT): ColumnDef<T, unknown>[] {
  return METRICS.map((m) => ({
    id: m,
    header: () => <span style={{ display: "inline-flex", gap: SPACE.xs, alignItems: "center" }}>
      {m} <InfoTip text={t(`tip${m}` as Parameters<VT>[0])} /></span>,
    accessorFn: (r: T) => r.metrics[m]?.p75 ?? null,
    cell: ({ row }) => <Cell metric={m} cell={row.original.metrics[m]} t={t} />,
  }));
}

function AppCards({ data, t }: { data: VitalsResp; t: VT }) {
  const shown = data.filter.app ? [data.filter.app] : data.apps_known;
  return (
    <Section title={t("secApps")} description={t("secAppsDesc")} testId="vitals-apps">
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 320px), 1fr))", gap: SPACE.md }}>
        {shown.map((app) => {
          const row = data.apps.find((a) => a.app === app);
          return (
            <div key={app} data-testid={`vitals-app-${app}`}
              style={{ border: `1px solid ${K.line}`, borderRadius: RADIUS.md, padding: SPACE.md, display: "grid", gap: SPACE.sm }}>
              <strong style={{ fontSize: TYPE.small, color: K.ink }}>{appLabel(t, app)}</strong>
              {!row ? <span style={small}>{t("noSamples")}</span> : (
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 120px), 1fr))", gap: SPACE.sm }}>
                  {METRICS.map((m) => {
                    const c = row.metrics[m];
                    return <KpiTile key={m} size="sm" label={m} info={t(`tip${m}` as Parameters<VT>[0])}
                      testId={`vitals-kpi-${app}-${m}`} value={c ? fmtVital(m, c.p75) : null}
                      valueTone={c ? ratingTone(c.rating) : undefined}
                      hint={c ? `${t(c.rating)} · ${t("n", c.n)}` : undefined} hintTone={c ? ratingTone(c.rating) : "neutral"} />;
                  })}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </Section>
  );
}

type DailyRow = VitalsResp["daily"][number];
type RouteRow = VitalsResp["routes"][number];

function DailySection({ data, t }: { data: VitalsResp; t: VT }) {
  const columns = useMemo<ColumnDef<DailyRow, unknown>[]>(() => [
    { id: "day", header: t("colDay"), accessorKey: "day",
      cell: ({ row }) => <span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{row.original.day}</span> },
    { id: "app", header: t("colApp"), accessorKey: "app", cell: ({ row }) => appLabel(t, row.original.app) },
    ...metricColumns<DailyRow>(t),
  ], [t]);
  return (
    <Section title={t("secDaily")} description={t("secDailyDesc")} testId="vitals-daily">
      <DataTable<DailyRow> tableId="vitals-daily" data={[...data.daily].reverse()} columns={columns}
        getRowId={(r) => `${r.day}-${r.app}`} searchable={false} tableMinWidth={880} emptyTitle={t("noSamples")} />
    </Section>
  );
}

function RoutesSection({ data, t, pick }: { data: VitalsResp; t: VT; pick: (route: string, app: VitalApp) => void }) {
  const columns = useMemo<ColumnDef<RouteRow, unknown>[]>(() => [
    { id: "app", header: t("colApp"), accessorKey: "app", cell: ({ row }) => appLabel(t, row.original.app) },
    { id: "route", header: t("colRoute"), accessorKey: "route",
      cell: ({ row }) => <Button size="sm" variant="ghost" onClick={() => pick(row.original.route, row.original.app)}
        testId={`vitals-route-${row.index}`}><span style={{ fontFamily: mono, overflowWrap: "anywhere" }}>
          {row.original.route}</span></Button> },
    { id: "samples", header: t("colSamples"), accessorKey: "samples" },
    ...metricColumns<RouteRow>(t),
  ], [t, pick]);
  return (
    <Section title={t("secRoutes")} description={t("secRoutesDesc")} testId="vitals-routes">
      {data.routes_total > data.routes.length && (
        <span style={small} data-testid="vitals-routes-capped">{t("routesCapped", data.routes.length, data.routes_total)}</span>
      )}
      <DataTable<RouteRow> tableId="vitals-routes" data={data.routes} columns={columns}
        getRowId={(r) => `${r.app}-${r.route}`} tableMinWidth={1040} emptyTitle={t("noSamples")} />
    </Section>
  );
}

type ThresholdRow = { metric: VitalMetricName; good: number; poor: number };

function ThresholdsSection({ data, t }: { data: VitalsResp; t: VT }) {
  const rows: ThresholdRow[] = METRICS.map((m) => ({ metric: m, good: data.thresholds[m].good, poor: data.thresholds[m].poor }));
  const columns = useMemo<ColumnDef<ThresholdRow, unknown>[]>(() => [
    { id: "metric", header: t("colMetric"), accessorKey: "metric",
      cell: ({ row }) => <span style={{ display: "inline-flex", gap: SPACE.xs, alignItems: "center" }}>
        {row.original.metric} <InfoTip text={t(`tip${row.original.metric}` as Parameters<VT>[0])} /></span> },
    { id: "good", header: t("colGood"), accessorKey: "good",
      cell: ({ row }) => <Badge tone="success">{fmtVital(row.original.metric, row.original.good)}</Badge> },
    { id: "poor", header: t("colPoor"), accessorKey: "poor",
      cell: ({ row }) => <Badge tone="danger">{fmtVital(row.original.metric, row.original.poor)}</Badge> },
  ], [t]);
  return (
    <Section title={t("secThresholds")} description={t("secThresholdsDesc")} testId="vitals-thresholds">
      <DataTable<ThresholdRow> tableId="vitals-thresholds" data={rows} columns={columns} getRowId={(r) => r.metric}
        paginate={false} searchable={false} />
    </Section>
  );
}

/** The page query from the URL. The longest range is the retention setting (window.max_days of the last answer): a URL
 * asking for more is cut to it, and the API reads a longer range as that many days, so a stale link never fails. */
function useVitals(get: (key: string) => string) {
  const [maxDays, setMaxDays] = useState<number | null>(null);
  const days = clampDays(get("days"), maxDays);
  const app = (VITAL_APPS as readonly string[]).includes(get("app")) ? (get("app") as VitalApp) : null;
  const route = get("route") || null;
  const query = vitalsQuery({ days, app, route });
  const q = useQuery({
    queryKey: ["platform-web-vitals", query],
    queryFn: () => apiGet<VitalsResp>(`${VITALS_PATH}?${query}`),
    staleTime: 60_000, retry: false,
  });
  // Keep the setting from the last answer (state from a previous render, no effect): the next render clamps the range.
  const answered = q.data?.window.max_days;
  if (answered !== undefined && answered !== maxDays) setMaxDays(answered);
  return { q, route, rangeMax: maxDays ?? days };
}

/** The range and app pickers (range choices up to the retention setting) and the picked route, if any. */
function Filters({ t, maxDays, route, clearRoute }: { t: VT; maxDays: number; route: string | null; clearRoute: () => void }) {
  return (
    <>
      <FilterBar testId="vitals-filters" extraKeys={["route"]} selects={[
        { key: "days", label: t("days"), allLabel: t("lastDays", DEFAULT_DAYS),
          options: dayChoices(maxDays).filter((d) => d !== DEFAULT_DAYS)
            .map((d) => ({ value: String(d), label: t("lastDays", d) })) },
        { key: "app", label: t("app"), allLabel: t("allApps"),
          options: VITAL_APPS.map((a) => ({ value: a, label: appLabel(t, a) })) },
      ]} />
      {route && (
        <span style={{ display: "inline-flex", gap: SPACE.sm, alignItems: "center" }} data-testid="vitals-route-filter">
          <Badge tone="accent">{t("routeFilter", route)}</Badge>
          <Button size="sm" variant="secondary" onClick={clearRoute} testId="vitals-route-clear">
            <X size={13} /> {t("clearRoute")}</Button>
        </span>
      )}
    </>
  );
}

export default function WebVitalsPage() {
  const t = useVitalsT();
  const { get, set, setMany } = useUrlFilters();
  const { q, route, rangeMax } = useVitals(get);
  const data = q.data;
  const pick = useMemo(() => (r: string, a: VitalApp) => setMany({ route: r, app: a }), [setMany]);
  return (
    <PageFrame>
      <PageHeader
        title={<span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.sm }}>
          <Gauge size={18} /> {t("title")} <Badge tone="warning">{t("devNumbers")}</Badge></span>}
        description={<span>{t("description")} <span style={small}>{t("devNote")}</span></span>}
        actions={<a href={WEB_VITALS_SETTINGS_HREF} style={linkStyle}><SlidersHorizontal size={13} /> {t("thresholds")}</a>}
      />
      <div style={grid}>
        <Filters t={t} maxDays={rangeMax} route={route} clearRoute={() => set("route", null)} />
        {q.error && <ErrorState message={`${t("loadError")}: ${(q.error as Error).message}`} onRetry={() => void q.refetch()} />}
        {!data && !q.error && <KpiTile label="LCP" value={undefined} />}
        {data && (
          <>
            <span style={small} data-testid="vitals-sample-note">{t("sampleNote", data.sample_pct, data.min_samples)}</span>
            {data.apps.length === 0 && <EmptyState icon={<Gauge size={18} />} title={t("noSamples")} />}
            <AppCards data={data} t={t} />
            <DailySection data={data} t={t} />
            <RoutesSection data={data} t={t} pick={pick} />
            <ThresholdsSection data={data} t={t} />
          </>
        )}
      </div>
    </PageFrame>
  );
}
