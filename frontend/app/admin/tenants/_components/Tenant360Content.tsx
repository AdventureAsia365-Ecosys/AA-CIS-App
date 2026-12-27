"use client";
// app/admin/tenants/_components/Tenant360Content.tsx
// AA-1308: the Content tab of Tenant 360 (Tours, Pipeline or Activity, Social content, and the per-channel gate table of
// Quality). The tables moved here unchanged from TenantDetail.tsx; each section now loads its own data when it is opened.

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  useFormat, useLang, useT,
  K, serif, mono, Badge,
  DataTable, type ColumnDef,
  type Tone,
  SPACE, TYPE,
} from "../../../_kit";
import { fmtCount } from "@/lib/numberFormat";
import { scoreTone, type ScoreBands } from "@/lib/qualityThresholds";
import { useScoreBands } from "../../_components/useQualityThresholds";
import { Pagination } from "../../_components/Pagination";
import { TEN } from "../messages";
import { PanelError, PanelLoading } from "./PanelState";
import { TOURS_PAGE_SIZE, useTenantDetails, type PipelineRun, type RewrittenTour, type TenantDetails } from "./useTenantDetails";

const SCORE_COLOR = (s: number | null, bands: ScoreBands | null | undefined) => {
  const tone = scoreTone(s, bands);
  return tone === "success" ? K.success : tone === "warning" ? K.accent : tone === "danger" ? K.danger : K.muted2;
};

const STATUS_TONE: Record<string, Tone> = {
  approved: "success", ai_generated: "info", rejected: "danger", needs_review: "warning",
  pending: "warning", completed: "success", failed: "danger", ingesting: "info",
};
function StatusChip({ status }: { status: string }) {
  return <Badge tone={STATUS_TONE[status] ?? "neutral"} dot={false} style={{ textTransform: "none", letterSpacing: 0 }}>{status}</Badge>;
}

/** The line above a table: what it lists and how many. */
function Intro({ children }: { children: React.ReactNode }) {
  return <div style={{ fontSize: TYPE.caption, color: K.muted, marginBottom: SPACE.sm }}>{children}</div>;
}

// ─── Tours ────────────────────────────────────────────────────────────────────

/** AA-1127: the Tours count is the API's total (pagination.total), never the length of one page. */
function toursTotal(d: TenantDetails): number {
  return d.pagination?.total ?? d.rewritten_tours.length;
}

// AA-1127 (C1, S283 UI audit): the Tours tab pages on the server (the API's page / page_size) and its label reads the
// API's total, so "Tours (n)" and the header's total agree and every tour is reachable.
function ToursTable({ tours, toursView, page, total, onPage }: {
  tours: RewrittenTour[]; toursView?: string; page: number; total: number; onPage: (p: number) => void;
}) {
  const bands = useScoreBands();
  const tr = useT(TEN);
  const { formatDate: fmtD } = useFormat();
  const isPublished = toursView === "published";
  return (
    <>
      {isPublished && (
        <div style={{ fontSize: TYPE.caption, color: K.muted, marginBottom: SPACE.sm, fontStyle: "italic" }}>
          {tr("internalCatalog")}
        </div>
      )}
      <DataTable<RewrittenTour>
        tableId={isPublished ? "tenant-tours-published" : "tenant-tours-rewrites"}
        data={tours}
        getRowId={(x) => x.version_id}
        searchable={false}
        paginate={false}
        compact
        emptyTitle={isPublished ? tr("noPublished") : tr("noRewrites")}
        columns={[
          { id: "name", header: tr("colName"), accessorKey: "tour_name", cell: ({ row: { original: x } }) => (
            <span style={{ display: "inline-block", maxWidth: "min(100%, 380px)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", verticalAlign: "bottom" }}
              title={x.tour_name}>{x.tour_name}</span>
          ) },
          { id: "country", header: tr("colCountry"), accessorFn: (x) => x.country ?? "", cell: ({ row: { original: x } }) => <span style={{ color: K.muted }}>{x.country ?? "—"}</span> },
          { id: "score", header: tr("colScore"), accessorFn: (x) => x.quality_score ?? -1, meta: { align: "right" }, cell: ({ row: { original: x } }) => (
            <span style={{ fontWeight: 700, color: SCORE_COLOR(x.quality_score, bands) }}>{x.quality_score != null ? x.quality_score.toFixed(1) : "—"}</span>
          ) },
          { id: "status", header: tr("colStatus"), accessorKey: "status", meta: { align: "right" }, cell: ({ row: { original: x } }) => <StatusChip status={x.status} /> },
          ...(isPublished ? [] : [{ id: "version", header: tr("colVersion"), accessorFn: (x: RewrittenTour) => x.version_number ?? -1, meta: { align: "right" },
            cell: ({ row: { original: x } }: { row: { original: RewrittenTour } }) => (
              <span style={{ fontFamily: mono, color: K.muted2 }}>{x.version_number != null ? `v${x.version_number}` : "—"}</span>
            ) } as ColumnDef<RewrittenTour, unknown>]),
          { id: "date", header: isPublished ? tr("colPublishedAt") : tr("colDate"), accessorKey: "created_at", meta: { align: "right" },
            cell: ({ row: { original: x } }) => <span style={{ fontFamily: mono, color: K.muted2 }}>{fmtD(x.created_at)}</span> },
        ]}
      />
      {total > TOURS_PAGE_SIZE && (
        <div data-testid="tenant-tours-pager" style={{ display: "flex", justifyContent: "flex-end", marginTop: SPACE.sm }}>
          <Pagination page={page} total={total} pageSize={TOURS_PAGE_SIZE} onPage={onPage} />
        </div>
      )}
    </>
  );
}

export function TenantTours({ tenantId }: { tenantId: string }) {
  const t = useT(TEN);
  const [page, setPage] = useState(1);
  const q = useTenantDetails(tenantId, page);
  if (q.isPending) return <PanelLoading label={t("loading")} />;
  if (q.isError) return <PanelError message={t("detailsLoadError")} onRetry={() => q.refetch()} />;
  const d = q.data;
  return (
    <>
      <Intro>
        <span data-testid="tenant-total-rewrites">{t("totalRewrites")}: <strong style={{ color: K.ink }}>{d.summary.total_rewrites.toLocaleString()}</strong></span>
        {toursTotal(d) !== d.summary.total_rewrites && <> · {t("rowsCount", toursTotal(d))}</>}
      </Intro>
      <ToursTable tours={d.rewritten_tours} toursView={d.summary.tours_view} page={page} total={toursTotal(d)} onPage={setPage} />
    </>
  );
}

// ─── Pipeline (the AA internal tenant) ────────────────────────────────────────

function PipelineTable({ runs, pipelineNote }: { runs: PipelineRun[]; pipelineNote?: string | null }) {
  const t = useT(TEN);
  const { formatDateTime: fmtDT, formatUsd } = useFormat();
  return (
    <>
      {pipelineNote && (
        <div style={{ fontSize: TYPE.caption, color: K.muted, marginBottom: SPACE.sm, fontStyle: "italic" }}>{pipelineNote}</div>
      )}
      <DataTable<PipelineRun>
        tableId="tenant-pipeline-runs"
        data={runs}
        getRowId={(r) => r.run_id}
        searchable={false}
        paginate={false}
        compact
        emptyTitle={t("noRuns")}
        columns={[
          { id: "started", header: t("colStarted"), accessorKey: "started_at",
            cell: ({ row: { original: r } }) => <span style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.muted }}>{fmtDT(r.started_at)}</span> },
          { id: "tours", header: t("colTours"), accessorKey: "tours_processed", meta: { align: "right" } },
          { id: "passed", header: t("colPassed"), accessorKey: "tours_passed", meta: { align: "right" },
            cell: ({ row: { original: r } }) => <span style={{ color: K.success }}>{r.tours_passed}</span> },
          { id: "model", header: t("colModel"), accessorFn: (r) => r.llm_model ?? "", meta: { align: "right" },
            cell: ({ row: { original: r } }) => (
              <span style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.muted2 }}>
                {r.llm_model ? r.llm_model.replace(/us\.anthropic\./, "").replace(/-v1:0$/, "") : "—"}
              </span>
            ) },
          { id: "cost", header: t("colCost"), accessorKey: "llm_cost_usd", meta: { align: "right" },
            cell: ({ row: { original: r } }) => <span style={{ color: K.accentDeep }}>{formatUsd(r.llm_cost_usd)}</span> },
          { id: "status", header: t("colStatus"), accessorKey: "status", meta: { align: "right" },
            cell: ({ row: { original: r } }) => <StatusChip status={r.status} /> },
        ]}
      />
    </>
  );
}

/** AA-1127: the runs list is the newest-N window when it is full ("Latest 20 runs"), else a real count. */
export function TenantPipeline({ tenantId }: { tenantId: string }) {
  const t = useT(TEN);
  const q = useTenantDetails(tenantId);
  if (q.isPending) return <PanelLoading label={t("loading")} />;
  if (q.isError) return <PanelError message={t("detailsLoadError")} onRetry={() => q.refetch()} />;
  const runs = q.data.pipeline_runs;
  const shown = q.data.summary.pipeline_runs_shown;
  return (
    <>
      <Intro>{shown != null && runs.length >= shown ? t("runsLatest", shown) : t("runsCount", runs.length)}</Intro>
      <PipelineTable runs={runs} pipelineNote={q.data.summary.pipeline_note} />
    </>
  );
}

// ─── Activity (every other tenant) ────────────────────────────────────────────

interface RewriteActivityItem {
  version_id: string; tour_name: string; country: string | null;
  version_number: number; status: string; quality_score: number | null;
  edit_source: string | null; created_at: string;
}
function ActivityTable({ items }: { items: RewriteActivityItem[] }) {
  const bands = useScoreBands();
  const t = useT(TEN);
  const { formatDate: fmtD } = useFormat();
  return (
    <div>
      <Intro>{t("activityIntro")} · {t("rowsCount", items.length)}</Intro>
      <DataTable<RewriteActivityItem>
        tableId="tenant-rewrite-activity"
        data={items}
        getRowId={(r) => r.version_id}
        searchable={false}
        paginate={false}
        compact
        emptyTitle={t("noActivity")}
        columns={[
          { id: "name", header: t("colTourName"), accessorKey: "tour_name", cell: ({ row: { original: r } }) => (
            <span style={{ display: "inline-block", maxWidth: "min(100%, 380px)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", verticalAlign: "bottom" }}
              title={r.tour_name}>{r.tour_name}</span>
          ) },
          { id: "country", header: t("colCountry"), accessorFn: (r) => r.country ?? "", cell: ({ row: { original: r } }) => <span style={{ color: K.muted }}>{r.country ?? "—"}</span> },
          { id: "version", header: t("colVersion"), accessorKey: "version_number", meta: { align: "right" },
            cell: ({ row: { original: r } }) => <span style={{ fontFamily: mono, color: K.muted2 }}>v{r.version_number}</span> },
          { id: "status", header: t("colStatus"), accessorKey: "status", meta: { align: "right" }, cell: ({ row: { original: r } }) => <StatusChip status={r.status} /> },
          { id: "score", header: t("colScore"), accessorFn: (r) => r.quality_score ?? -1, meta: { align: "right" }, cell: ({ row: { original: r } }) => (
            <span style={{ fontWeight: 700, color: SCORE_COLOR(r.quality_score, bands) }}>{r.quality_score != null ? r.quality_score.toFixed(1) : "—"}</span>
          ) },
          { id: "date", header: t("colDate"), accessorKey: "created_at", meta: { align: "right" },
            cell: ({ row: { original: r } }) => <span style={{ fontFamily: mono, color: K.muted2 }}>{fmtD(r.created_at)}</span> },
        ]}
      />
    </div>
  );
}

export function TenantRewriteActivity({ tenantId }: { tenantId: string }) {
  const t = useT(TEN);
  const q = useQuery({
    queryKey: ["tenant-rewrite-activity", tenantId],
    queryFn: async () => {
      const res = await fetch(`/api/admin/tenants/${tenantId}/rewrite-activity`);
      if (!res.ok) throw new Error(String(res.status));
      return ((await res.json()).rewrite_activity ?? []) as RewriteActivityItem[];
    },
  });
  if (q.isPending) return <PanelLoading label={t("loading")} />;
  if (q.isError) return <PanelError message={t("activityLoadError")} onRetry={() => q.refetch()} />;
  return <ActivityTable items={q.data} />;
}

// ─── Social content (AA-557 I.22) ────────────────────────────────────────────
// Two counts (content-log / publish-log, both filtered by `tenant_id`, admin_a4.py) and a link to Content Trace
// filtered to this tenant (`?tenant=`), which holds the per-piece detail. AA-1127 C3: the note no longer says a merge
// decision is pending (closed) or that Trace cannot filter by tenant (it can).
interface SocialContentSummary { pieces_written: number; pieces_published: number; }

export function TenantSocial({ tenantId }: { tenantId: string }) {
  const t = useT(TEN);
  const lang = useLang();
  const q = useQuery({
    queryKey: ["tenant-social-summary", tenantId],
    queryFn: () => Promise.all([
      fetch(`/api/admin/a4/content-log?tenant_id=${tenantId}&limit=500`).then(r => r.ok ? r.json() : Promise.reject()),
      fetch(`/api/admin/a4/publish-log?tenant_id=${tenantId}&limit=500`).then(r => r.ok ? r.json() : Promise.reject()),
    ]).then(([content, publish]): SocialContentSummary => ({
      pieces_written: content.total ?? 0,
      pieces_published: publish.total ?? 0,
    })),
  });
  if (q.isPending) return <PanelLoading label={t("loading")} rows={2} cols={2} />;
  if (q.isError) return <PanelError message={t("socialLoadError")} onRetry={() => q.refetch()} />;
  const data = q.data;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
      <div style={{ display: "flex", gap: SPACE.md }}>
        {([[t("piecesWritten"), data.pieces_written], [t("published"), data.pieces_published]] as [string, number][]).map(([l, v]) => (
          <div key={l} style={{ padding: `${SPACE.sm} ${SPACE.md}`, background: K.card, border: `1px solid ${K.line}`, borderRadius: 8, minWidth: 140 }}>
            <div style={{ fontSize: TYPE.caption, color: K.muted2, marginBottom: SPACE["2xs"] }}>{l}</div>
            <div style={{ fontFamily: serif, fontSize: TYPE.h3, fontWeight: 500, color: K.ink }}>{fmtCount(v, lang)}</div>
          </div>
        ))}
      </div>
      <div style={{ fontSize: TYPE.caption, color: K.muted2, fontStyle: "italic" }}>
        {t("socialNoteA")}{" "}
        <a href={`/admin/tenant-qa/trace?tenant=${encodeURIComponent(tenantId)}`} style={{ color: K.accentDeep }}
          data-testid="tenant-social-trace-link">{t("contentTrace")}</a> {t("socialNoteB")}
      </div>
    </div>
  );
}

// AA-666 — per-channel gate telemetry for this tenant (client-filtered from the platform endpoint);
// AA-766 shows it under the per-gate Quality view.
export function ChannelGateTelemetry({ tenantId }: { tenantId: string }) {
  const t = useT(TEN);
  const q = useQuery({
    queryKey: ["tenant-gate-telemetry", tenantId],
    queryFn: async () => {
      const res = await fetch("/api/admin/a4/gate-telemetry");
      if (!res.ok) throw new Error(String(res.status));
      const all = ((await res.json())?.data?.by_tenant_channel ?? []) as Record<string, number | string>[];
      return all.filter((r) => String(r.tenant_id) === tenantId);
    },
  });
  if (q.isPending) return <PanelLoading label={t("loadingQuality")} rows={3} />;
  if (q.isError) return <PanelError message={t("telemetryLoadError")} onRetry={() => q.refetch()} />;
  const rows = q.data;
  if (rows.length === 0) return <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("noGateActivity")}</div>;
  return (
    <DataTable<Record<string, number | string> & { rowId: string }>
      tableId="tenant-gate-quality"
      data={rows.map((r, i) => ({ ...r, rowId: String(i) }))}
      getRowId={(r) => r.rowId}
      searchable={false}
      paginate={false}
      compact
      columns={[
        { id: "channel", header: t("colChannel"), accessorFn: (r) => String(r.channel), cell: ({ row: { original: r } }) => <span style={{ fontWeight: 600 }}>{String(r.channel)}</span> },
        { id: "total", header: t("colTotal"), accessorFn: (r) => Number(r.total), meta: { align: "right" }, cell: ({ row: { original: r } }) => r.total },
        { id: "warn", header: t("colWarn"), accessorFn: (r) => Number(r.warn_count), meta: { align: "right" }, cell: ({ row: { original: r } }) => <span style={{ color: K.amber }}>{r.warn_count}</span> },
        { id: "held", header: t("colHeld"), accessorFn: (r) => Number(r.held_count), meta: { align: "right" }, cell: ({ row: { original: r } }) => <span style={{ color: K.amber }}>{r.held_count}</span> },
        { id: "failed", header: t("colFailed"), accessorFn: (r) => Number(r.failed_count), meta: { align: "right" },
          cell: ({ row: { original: r } }) => <span style={{ color: Number(r.failed_count) > 0 ? K.danger : K.muted }}>{r.failed_count}</span> },
        { id: "published", header: t("colPublished"), accessorFn: (r) => Number(r.publish_count), meta: { align: "right" }, cell: ({ row: { original: r } }) => <span style={{ color: K.success }}>{r.publish_count}</span> },
      ]}
    />
  );
}
