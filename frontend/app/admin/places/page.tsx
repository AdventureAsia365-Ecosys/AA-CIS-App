"use client";
// app/admin/places/page.tsx — AA-847 places of the live catalog (ADR 0007 decision 10, design §5).
// Tabs:
//   To fix — AA-1314, the default: the counted work queue of the content-validity report, opened on the findings that
//     block the map (ValidityTab.tsx).
//   Coverage — per country: live tours, built by the place pipeline, in the current graph, a stop on every
//     extracted day (GET /admin/places/coverage). The gate for removing TripPlanner's places fallback.
//   Lines — AA-847 (owner decision S246): rivers, roads and trails drawn as lines; the state of each line's geometry,
//     the shapes backfill (dry run first) and the manual GeoJSON exception path (LinesTab.tsx).
//   Merges (AA-847 Problem 2) — the automatic duplicate merge: allow-list, dry run approval, merge log with undo
//     (MergesTab.tsx).
//   Covers — AA-1452: the places with photos and their cover; staff with photos.write choose a place's cover (with
//     undo), and the automatic photo refill keeps it (CoversTab.tsx). Outside the ops.write read-only frame.
// Geocoded points come from Geoapify over OpenStreetMap data: the attribution footer is required (ADR 0007).
// AA-1393: the content roles read every tab (places.read); every fix, backfill, shape and merge control is wrapped in
// <WriteOnly> under a read-only provider unless the session holds ops.write (the backend refuses the writes too).

import { useMemo, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { RefreshCw, MapPin, AlertTriangle, CheckCircle2, Route } from "lucide-react";
import {
  apiGet, formatUsd, Button, Tabs, PageFrame, DataTable, PageHeader, useT, K, KpiTile, LoadError, LoadingScreen, mono, Callout,
  SPACE, TYPE, ReadOnlyProvider, useCanWrite,
} from "../../_kit";
import { PL } from "./messages";
import { PQ } from "./queue.messages";
import ValidityTab, { PLACES_KEY } from "./ValidityTab";
import LinesTab from "./LinesTab";
import MergesTab from "./MergesTab";
import CoversTab from "./CoversTab";

type CoverageRow = {
  country: string; live: number; built: number; partial: number; in_graph: number; stop_every_day: number;
  build_cost_usd: number;
};
type Coverage = { countries: CoverageRow[]; totals: Omit<CoverageRow, "country"> };

// Tab labels are message keys (messages.ts). The key "validity" stays: links to ?tab=validity keep working.
const TABS = [{ key: "validity", label: "tabValidity" }, { key: "coverage", label: "tabCoverage" },
              { key: "lines", label: "tabLines" },
              { key: "merges", label: "tabMerges" }, { key: "covers", label: "tabCovers" }] as const;
const ATTRIBUTION = {
  geoapify: "Powered by Geoapify", geoapify_url: "https://www.geoapify.com/",
  osm: "© OpenStreetMap contributors", osm_url: "https://www.openstreetmap.org/copyright",
};

const pct = (a: number, b: number) => (b ? Math.round((a / b) * 100) : 0);

/** The open tab. Covers (AA-1452) sits outside the ops.write read-only frame: photos.write decides. */
function OpenTab({ tab, coverage, onError }: {
  tab: string; coverage: UseQueryResult<Coverage>; onError: (m: string) => void;
}) {
  // A coverage read that failed never hides another tab: only its country names are missing there.
  const countries = coverage.data?.countries.map((c) => c.country) ?? [];
  if (tab === "coverage") return <CoverageTab read={coverage} />;
  if (tab === "lines") return <LinesTab countries={countries} onError={onError} />;
  if (tab === "merges") return <MergesTab onError={onError} />;
  if (tab === "covers") return <ReadOnlyProvider readOnly={false}><CoversTab countries={countries} /></ReadOnlyProvider>;
  return <ValidityTab countries={countries} onError={onError} />;
}

function Bar({ value, total, color = K.accent }: { value: number; total: number; color?: string }) {
  const p = pct(value, total);
  return (
    <div style={{ minWidth: 110 }}>
      <div style={{ fontSize: TYPE.caption, fontFamily: mono }}>{value}/{total} · {p}%</div>
      <div style={{ height: 5, background: K.line2, borderRadius: 3, overflow: "hidden", marginTop: SPACE["2xs"] }}>
        <div style={{ width: `${p}%`, height: "100%", background: color }} />
      </div>
    </div>
  );
}

function AttributionFooter() {
  const a = ATTRIBUTION;
  return (
    <div style={{ marginTop: SPACE.xl, fontSize: TYPE.caption, color: K.muted, display: "flex", gap: SPACE.md, flexWrap: "wrap" }}>
      <a href={a.geoapify_url} target="_blank" rel="noreferrer" style={{ color: K.muted }}>{a.geoapify}</a>
      <a href={a.osm_url} target="_blank" rel="noreferrer" style={{ color: K.muted }}>{a.osm}</a>
    </div>
  );
}

function CoverageTab({ read }: { read: UseQueryResult<Coverage> }) {
  const t = useT(PL);
  const q = useT(PQ);
  const coverageColumns = useMemo<ColumnDef<CoverageRow, unknown>[]>(() => [
    { accessorKey: "country", header: t("country") },
    { accessorKey: "live", header: t("live"), meta: { align: "right" } },
    { accessorKey: "built", header: t("built"), cell: ({ row }) => <Bar value={row.original.built} total={row.original.live} color={K.success} /> },
    { accessorKey: "in_graph", header: t("inGraph"), cell: ({ row }) => <Bar value={row.original.in_graph} total={row.original.live} /> },
    { accessorKey: "stop_every_day", header: t("stopEveryDay"),
      cell: ({ row }) => <Bar value={row.original.stop_every_day} total={row.original.live} color={K.accent} /> },
    { accessorKey: "build_cost_usd", header: t("cost"), meta: { align: "right" },
      cell: ({ row }) => <span style={{ fontFamily: mono }}>{formatUsd(row.original.build_cost_usd)}</span> },
  ], [t]);

  if (read.isError) {
    return <LoadError what={q("theCoverage")} detail={read.error.message} retrying={read.isFetching} onRetry={() => read.refetch()} />;
  }
  if (!read.data) return <LoadingScreen message={t("loadingPlaces")} />;
  const { totals: tot, countries } = read.data;
  return (
    <>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: SPACE.md, marginBottom: SPACE.lg }}>
        <KpiTile label={t("liveTours")} value={String(tot.live)} icon={<MapPin size={16} />} hint={t("countriesCount", countries.length)} />
        <KpiTile label={t("built")} value={`${pct(tot.built, tot.live)}%`} icon={<CheckCircle2 size={16} />} hintTone="success"
                  hint={t("builtSub", tot.built, tot.partial)} />
        <KpiTile label={t("inTheGraph")} value={`${pct(tot.in_graph, tot.live)}%`} icon={<Route size={16} />}
                  hint={t("inGraphSub", tot.in_graph)} />
        <KpiTile label={t("stopEveryDay")} value={`${pct(tot.stop_every_day, tot.live)}%`} icon={<AlertTriangle size={16} />}
                  hintTone={tot.stop_every_day < tot.live ? "warning" : "success"} hint={t("gateSub")} />
        <KpiTile label={t("buildCost")} value={formatUsd(tot.build_cost_usd, { form: "whole" })} icon={<MapPin size={16} />} hint="geo.tour_build" />
      </div>
      <DataTable<CoverageRow> tableId="admin-places-coverage" data={countries} columns={coverageColumns}
                              getRowId={r => r.country} searchable searchPlaceholder={t("country")} enableCsv
                              csvFilename="places-coverage.csv" emptyTitle={t("noLiveTours")} />
    </>
  );
}

export default function PlacesPage() {
  const t = useT(PL);
  const mayFix = useCanWrite("ops.write");   // AA-1393: places.read holders read only
  const qc = useQueryClient();
  const [tab, setTab] = useState("validity");
  const [error, setError] = useState<string | null>(null);
  const coverage = useQuery({ queryKey: [PLACES_KEY, "coverage"], queryFn: () => apiGet<Coverage>("/api/admin/places/coverage") });

  return (
    <ReadOnlyProvider readOnly={!mayFix}>
    <PageFrame>
      <PageHeader
        description={t("description")}
        actions={<Button onClick={() => qc.invalidateQueries({ queryKey: [PLACES_KEY] })} size="sm">
          <RefreshCw size={13} /> {t("refresh")}</Button>}
      />

      {error && (
        <Callout tone="danger" role="alert" onDismiss={() => setError(null)} style={{ marginBottom: SPACE.lg }}>{error}</Callout>
      )}

      <div style={{ marginBottom: SPACE.lg }}><Tabs tabs={TABS.map((x) => ({ key: x.key, label: t(x.label) }))} active={tab} onChange={setTab} urlParam="tab" /></div>

      <OpenTab tab={tab} coverage={coverage} onError={setError} />

      <AttributionFooter />
    </PageFrame>
    </ReadOnlyProvider>
  );
}
