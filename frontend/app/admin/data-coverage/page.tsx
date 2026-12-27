"use client";
// app/admin/data-coverage/page.tsx
// AA-992 — Platform › Overview › Data coverage: live counts of every stage, from the raw upload to TripPlanner,
// Booking and the partner CRM, to audit where data is missing. Numbers only (no tour ids, names or samples).
//
// API: GET /api/admin/data-coverage (backend api/routers/admin_data_coverage.py → api/services/data_coverage/;
// ops.read = admin; BFF API_READ_RULES "data-coverage"). One call returns every row; the backend caches it (DB counts
// 60 s, the slow sources 600 s, the CRM 600 s). One load on open, no polling; Refresh sends ?refresh=1 (the backend
// recomputes the DB counts only when its copy is older than 15 s) and is disabled for 15 s after a click.
//
// AA-1316: the page opens on what is missing (GapQueue: every row with a gap, defects first), then Tour sync, then every
// stage in full.
//
// The page computes nothing: status, missing and the expected gap come from the API; the badge colour is `status` +
// `kind` (lib/dataCoverage.ts statusBadge). Admin only (lib/rbac.ts PAGE_RULES). AA-994: text in the UI language
// (messages.ts + lib/dataCoverage.messages.ts); API labels, notes and reasons stay as sent.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ArrowUpRight, Download, RefreshCw } from "lucide-react";
import Link from "next/link";
import { ContentPipeline } from "./ContentPipeline";
import { TourSync } from "./TourSync";
import { useEffect, useMemo, useState } from "react";
import {
  Badge,
  Button,
  DataTable,
  ErrorState,
  InfoTip,
  K,
  KitLink,
  PageHeader,
  RADIUS,
  SkeletonBar,
  SkeletonStyle,
  apiGet,
  downloadCsv,
  sans,
  toCsv, PageFrame,
  useLang,
  useT,
  type Translator,
  useIsPhone, SPACE, TYPE, space,
} from "../../_kit";
import {
  DATA_COVERAGE_PATH,
  REFRESH_THROTTLE_MS,
  csvColumns,
  csvRows,
  formatAge,
  formatCount,
  formatExpected,
  formatOf,
  formatPct,
  formatUtcTime,
  gapQueue,
  groupGaps,
  groupUnavailableReason,
  statusBadge,
  type CoverageGroup,
  type CoverageRow,
  type DataCoverageResponse,
  type DcWords,
  type GapRow,
} from "@/lib/dataCoverage";
import { toursMissingHref } from "@/lib/toursMissing";
import { DC_MESSAGES } from "@/lib/dataCoverage.messages";
import { TOUR_SYNC_ANCHOR } from "@/lib/tourSync";
import { DC } from "./messages";

type T = Translator<typeof DC.en>;

function useDcWords(): DcWords {
  return DC_MESSAGES[useLang()];
}

const QUERY_KEY = ["data-coverage"] as const;

/** The queue above Tour sync is drawn when the counts arrive and pushes it down: a link to #tour-sync lands again then. */
function useTourSyncLink(counted: boolean) {
  useEffect(() => {
    if (counted && window.location.hash === `#${TOUR_SYNC_ANCHOR}`) document.getElementById(TOUR_SYNC_ANCHOR)?.scrollIntoView();
  }, [counted]);
}

export default function DataCoveragePage() {
  const t = useT(DC);
  const w = useDcWords();
  const qc = useQueryClient();
  const query = useQuery({
    queryKey: QUERY_KEY,
    queryFn: () => apiGet<DataCoverageResponse>(DATA_COVERAGE_PATH),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });
  const [throttledUntil, setThrottledUntil] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  const refresh = useMutation({
    mutationFn: () => apiGet<DataCoverageResponse>(`${DATA_COVERAGE_PATH}?refresh=1`),
    onSuccess: (data) => qc.setQueryData(QUERY_KEY, data),
  });
  // One clock tick a second only while the Refresh button is throttled (re-enables it; no data polling).
  useEffect(() => {
    if (throttledUntil <= now) return;
    const t = setTimeout(() => setNow(Date.now()), 1000);
    return () => clearTimeout(t);
  }, [throttledUntil, now]);

  const data = query.data;
  const throttled = throttledUntil > now;
  const busy = query.isFetching || refresh.isPending;
  const error = (refresh.error as Error | null) ?? (query.error as Error | null);

  useTourSyncLink(Boolean(data));

  const onRefresh = () => {
    const at = Date.now();
    setThrottledUntil(at + REFRESH_THROTTLE_MS);
    setNow(at);
    refresh.mutate();
  };
  const onExport = () => {
    if (!data) return;
    downloadCsv(`data-coverage-${data.as_of.slice(0, 10)}`, toCsv(csvRows(data), csvColumns(w)));
  };

  return (
    <PageFrame>
      <SkeletonStyle />
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
            {data && <AsOf data={data} />}
            <Button variant="secondary" size="sm" onClick={onRefresh} disabled={busy || throttled}
              title={throttled ? t("refreshedMoment") : t("refreshTitle")}>
              <RefreshCw size={13} /> {refresh.isPending ? t("counting") : t("refresh")}
            </Button>
            <Button variant="secondary" size="sm" onClick={onExport} disabled={!data}
              title={t("exportTitle")}>
              <Download size={13} /> {t("exportCsv")}
            </Button>
          </div>
        }
      />

      {error && !data ? (
        <ErrorState message={error.message || t("loadError")} onRetry={() => query.refetch()} />
      ) : !data ? (
        <PageSkeleton />
      ) : (
        <div data-testid="data-coverage-ready">
          {refresh.isError && <RefreshFailed error={refresh.error} />}
          <SummaryStrip data={data} />
          <GapQueue data={data} />
        </div>
      )}

      {/* AA-1428: is everything made from the live tours in step (Today's row opens it here) */}
      <TourSync />

      {data && <AllStages data={data} />}
      {/* AA-1140: the content pipeline funnel and the content counts moved here from the old Overview */}
      <ContentPipeline />
    </PageFrame>
  );
}

function RefreshFailed({ error }: { error: Error }) {
  const t = useT(DC);
  return (
    <div style={{ ...noteStyle, color: K.danger, marginBottom: SPACE.md }}>
      {t("refreshFailed", error.message || t("unknownError"))}
    </div>
  );
}

function AllStages({ data }: { data: DataCoverageResponse }) {
  const t = useT(DC);
  return (
    <div>
      {data.groups.map((g) => <GroupSection key={g.id} group={g} />)}
      <div style={{ ...noteStyle, marginTop: SPACE.md }}>
        {t("legend")} {t("builtIn", formatCount(data.generated_ms))}
      </div>
    </div>
  );
}

function AsOf({ data }: { data: DataCoverageResponse }) {
  const t = useT(DC);
  const age = formatAge(data.as_of, undefined, useDcWords());
  return (
    <span data-testid="data-coverage-as-of" style={{ fontSize: TYPE.caption, color: K.muted, fontFamily: sans, display: "inline-flex", gap: SPACE.xs, alignItems: "center" }}>
      {t("asOf", formatUtcTime(data.as_of))}{data.cached && age ? t("cached", age) : ""}
      {data.stale && <Badge tone="warning">{t("stale")}</Badge>}
    </span>
  );
}

/** Four tiles a row; two on a phone (was the `.aa-kpi-grid` media query, AA-1006). */
function useKpiColumns(): string {
  return useIsPhone() ? "repeat(2, minmax(0, 1fr))" : "repeat(4, minmax(0, 1fr))";
}

function SummaryStrip({ data }: { data: DataCoverageResponse }) {
  const t = useT(DC);
  const kpiColumns = useKpiColumns();
  const tiles: { label: string; value: string; color: string; testId: string }[] = [
    { label: t("tileLive"), value: formatCount(data.live_tours), color: K.ink, testId: "dc-live" },
    { label: t("tileGaps"), value: formatCount(data.summary.gaps), color: data.summary.gaps ? K.danger : K.ink, testId: "dc-gaps" },
    { label: t("tileBacklog"), value: formatCount(data.summary.backlog), color: data.summary.backlog ? K.amber : K.ink, testId: "dc-backlog" },
    { label: t("tileNa"), value: formatCount(data.summary.na), color: K.ink3, testId: "dc-na" },
  ];
  return (
    <div style={{ display: "grid", gridTemplateColumns: kpiColumns, gap: SPACE.md, marginBottom: space(5) }}>
      {tiles.map((tile) => (
        <div key={tile.testId} data-testid={tile.testId} style={tileStyle}>
          <div style={{ fontSize: TYPE.caption, color: K.muted, textTransform: "uppercase", letterSpacing: "0.04em", fontWeight: 600 }}>{tile.label}</div>
          <div style={{ fontSize: TYPE.h1, fontWeight: 700, color: tile.color, fontVariantNumeric: "tabular-nums", marginTop: SPACE.xs }}>{tile.value}</div>
        </div>
      ))}
    </div>
  );
}

/** AA-1316: what the page opens on. A count that could not be read is named, so an empty list never means "all fine". */
function GapQueue({ data }: { data: DataCoverageResponse }) {
  const t = useT(DC);
  const w = useDcWords();
  const rows = useMemo(() => gapQueue(data), [data]);
  const columns = useMemo(() => {
    const [metric, ...rest] = buildColumns(t, w, "dc-queue") as ColumnDef<GapRow, unknown>[];
    return [metric, stageColumn(t), ...rest]; // the metric first: it is the title of the card on a phone
  }, [t, w]);
  const unread = data.summary.na;
  return (
    <section data-testid="dc-queue" style={{ marginBottom: SPACE.xl }}>
      <h2 style={{ fontSize: TYPE.body, fontWeight: 700, color: K.ink, margin: 0, marginBottom: SPACE.sm, fontFamily: sans }}>
        {t("queueTitle", rows.length)}
      </h2>
      {unread > 0 && <div style={{ ...noteStyle, marginBottom: SPACE.sm }} data-testid="dc-queue-unread">{t("queueUnread", unread)}</div>}
      {rows.length === 0 ? (
        <div style={noteStyle}>{t("queueEmpty")}</div>
      ) : (
        <DataTable<GapRow>
          tableId="data-coverage-queue"
          data={rows}
          columns={columns}
          getRowId={(r) => r.id}
          compact
          paginate={false}
          searchable={false}
          enableCsv={false}
        />
      )}
    </section>
  );
}

const stageColumn = (t: T): ColumnDef<GapRow, unknown> => ({
  id: "stage",
  header: t("colStage"),
  accessorFn: (r) => r.stage,
});

function GroupSection({ group }: { group: CoverageGroup }) {
  const t = useT(DC);
  const w = useDcWords();
  const columns = useMemo(() => buildColumns(t, w), [t, w]);
  const gaps = groupGaps(group);
  const allNa = groupUnavailableReason(group, w);
  return (
    <section data-testid={`dc-group-${group.id}`} style={{ marginBottom: SPACE.xl }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: SPACE.sm, flexWrap: "wrap", marginBottom: SPACE.sm, fontFamily: sans }}>
        <h2 style={{ fontSize: TYPE.body, fontWeight: 700, color: K.ink, margin: 0 }}>{group.label}</h2>
        <span style={{ fontSize: TYPE.caption, color: gaps ? K.danger : K.muted }}>
          {t("groupCount", group.rows.length, gaps)}
        </span>
      </div>
      {group.note && <div style={{ ...noteStyle, marginBottom: SPACE.sm }}>{group.note}</div>}
      {allNa && <div style={{ ...noteStyle, marginBottom: SPACE.sm }}>{t("notAvailable", allNa)}</div>}
      <DataTable<CoverageRow>
        tableId={`data-coverage-${group.id}`}
        data={group.rows}
        columns={columns}
        getRowId={(r) => r.id}
        compact
        paginate={false}
        searchable={false}
        enableCsv={false}
        stickyHeader
      />
    </section>
  );
}

/** `pre` keeps the test ids apart: a row with a gap is in the queue and in its stage. */
const buildColumns = (t: T, w: DcWords, pre = "dc"): ColumnDef<CoverageRow, unknown>[] => [
  {
    id: "metric",
    header: t("colMetric"),
    accessorFn: (r) => r.label,
    cell: ({ row }) => {
      const r = row.original;
      return (
        <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, flexWrap: "wrap" }}>
          <span>{r.label}</span>
          {r.issue && <Badge tone="neutral" dot={false} style={{ textTransform: "none", letterSpacing: 0 }}>{r.issue}</Badge>}
          <InfoTip text={t("sourceTip", r.source, r.timing_ms)} label={t("sourceOf", r.label)} testId={`${pre}-src-${r.id}`} />
        </span>
      );
    },
  },
  {
    id: "count",
    header: t("colCount"),
    accessorFn: (r) => r.value,
    meta: { align: "right" },
    cell: ({ row }) => <span style={numStyle}>{formatCount(row.original.value)}</span>,
  },
  {
    id: "of",
    header: t("colOf"),
    accessorFn: (r) => r.denominator,
    cell: ({ row }) => <span style={{ ...numStyle, color: K.ink3 }}>{formatOf(row.original)}</span>,
  },
  {
    id: "pct",
    header: "%",
    accessorFn: (r) => r.pct,
    meta: { align: "right" },
    cell: ({ row }) => <span style={numStyle}>{formatPct(row.original.pct)}</span>,
  },
  {
    id: "missing",
    header: t("colMissing"),
    accessorFn: (r) => r.missing,
    meta: { align: "right" },
    cell: ({ row: { original: r } }) => (
      <span style={numStyle}>
        {r.per_tour && r.missing
          ? <KitLink look="inline" href={toursMissingHref({ item: r.id })} aria-label={t("missingTours", formatCount(r.missing), r.label, r.expected_gap ?? 0)}
              title={r.expected_gap ? t("missingTours", formatCount(r.missing), r.label, r.expected_gap) : undefined} data-testid={`${pre}-tours-${r.id}`}>{formatCount(r.missing)}</KitLink>
          : formatCount(r.missing)}
      </span>
    ),
  },
  {
    id: "expected",
    header: t("colExpected"),
    accessorFn: (r) => r.expected_gap,
    cell: ({ row }) => <span style={{ fontSize: TYPE.caption, color: K.muted }}>{formatExpected(row.original)}</span>,
  },
  {
    id: "status",
    header: t("colStatus"),
    accessorFn: (r) => r.status,
    cell: ({ row }) => {
      const r = row.original;
      const b = statusBadge(r, w);
      return (
        <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs }} data-testid={`${pre}-status-${r.id}`}>
          <Badge tone={b.tone}>{b.label}</Badge>
          {r.status === "na" && r.reason && <InfoTip text={r.reason} label={t("whyNa", r.label)} testId={`${pre}-na-${r.id}`} />}
        </span>
      );
    },
  },
  {
    id: "open",
    header: t("colOpen"),
    enableSorting: false,
    meta: { hideLabelOnCard: true },
    cell: ({ row }) => {
      const d = row.original.drill;
      return d ? (
        <Link href={d} aria-label={t("open", row.original.label)} style={{ color: K.accentDeep, display: "inline-flex" }}>
          <ArrowUpRight size={15} />
        </Link>
      ) : null;
    },
  },
];

function PageSkeleton() {
  const kpiColumns = useKpiColumns();
  return (
    <div aria-busy="true">
      <div style={{ display: "grid", gridTemplateColumns: kpiColumns, gap: SPACE.md, marginBottom: space(5) }}>
        {[0, 1, 2, 3].map((i) => <div key={i} style={tileStyle}><SkeletonBar w="60%" /><SkeletonBar w="40%" h={22} style={{ marginTop: SPACE.sm }} /></div>)}
      </div>
      {[0, 1, 2].map((i) => (
        <div key={i} style={{ marginBottom: space(5) }}>
          <SkeletonBar w={220} h={16} />
          {[0, 1, 2, 3].map((j) => <SkeletonBar key={j} w="100%" h={28} style={{ marginTop: SPACE.sm }} />)}
        </div>
      ))}
    </div>
  );
}

const noteStyle: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted, fontFamily: sans, lineHeight: 1.5 };
const numStyle: React.CSSProperties = { fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" };
const tileStyle: React.CSSProperties = {
  background: K.card,
  border: `1px solid ${K.line}`,
  borderRadius: RADIUS.md,
  padding: `${SPACE.md} ${SPACE.md}`,
  minWidth: 0,
  fontFamily: sans,
};
