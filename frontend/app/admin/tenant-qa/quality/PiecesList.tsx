"use client";
// app/admin/tenant-qa/quality/PiecesList.tsx — AA-1309: the pieces of every tenant, one line each, with the saved views
// as chips and every filter in the URL (server filters, sort and page). The gates of a piece read as one count; the
// names show on hover and in the drawer's Gates tab.

import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import {
  Badge, ChipButton, DataTable, FilterBar, K, SPACE, StatusBadge, TYPE, apiGet, formatUsd, mono, useFormat, useT,
  useUrlFilters, type ColumnDef, type FilterSelect,
} from "../../../_kit";
import { QA_PAGE_SIZE, SAVED_VIEWS, pageIndexOf, piecesQuery, savedViewOf } from "@/lib/tenantQa";
import { GATE_LABEL_MESSAGES } from "@/lib/gateLabels.messages";
import { useChannelLabel, useQaFilters } from "../_filters";
import { LabelBadge } from "./PieceLabel";
import { LABEL_NAME, M, STATUS } from "./messages";
import { LABEL_NAMES, type PieceLabelValue, type PieceRow, type PiecesPage } from "./shared";
import { useCqText, useLookup } from "./useCqText";
import { VIEW, W } from "./workspace.messages";

const CLEARED = Object.fromEntries(
  ["tenant", "channel", "status", "gate", "label", "published", "from", "to", "q"].map((k) => [k, null]));
const PIECE_BADGE: Record<string, string> = { approved: "succeeded", held: "failed", processing: "running" };
const oneLine: React.CSSProperties = { display: "block", minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" };

/** "2 blocking · 1 warning", with the gates by name on hover. */
function ChecksCell({ row }: { row: PieceRow }) {
  const w = useT(W);
  const { gateLabel, counts } = useCqText();
  const { failed_gates: failed, flag_gates: flagged } = row;
  if (!failed.length && !flagged.length) return <span style={{ color: K.muted }}>{w("noFindings")}</span>;
  return (
    <span title={[...failed, ...flagged].map(gateLabel).join(", ")}>
      <Badge tone={failed.length ? "danger" : "warning"} dot={false}>{counts({ block: failed.length, warn: flagged.length })}</Badge>
    </span>
  );
}

/** Where the piece was written from: place and country, and whether that fits its subject. */
function SeedCell({ seed }: { seed: PieceRow["seed"] }) {
  const w = useT(W);
  if (!seed) return <span style={{ color: K.muted }}>—</span>;
  const place = [seed.place, seed.country].filter(Boolean).join(", ") || w("noSeed");
  return (
    <span style={{ display: "flex", alignItems: "center", gap: SPACE.xs, maxWidth: 260, minWidth: 0 }}
      title={[seed.segment_label, place].filter(Boolean).join(" · ")}>
      <span style={oneLine}>{place}</span>
      {seed.mismatch && <Badge tone="warning" dot={false}>{w("seedMismatch")}</Badge>}
    </span>
  );
}

function LabelCell({ row }: { row: PieceRow }) {
  if (!row.label) return <span style={{ color: K.muted }}>—</span>;
  return (
    <span style={{ display: "inline-flex", gap: SPACE.xs, alignItems: "center" }}>
      <LabelBadge label={row.label} />
      {(row.label_count ?? 0) > 1 && <span style={{ fontSize: TYPE.caption, color: K.muted }}>×{row.label_count}</span>}
    </span>
  );
}

function useColumns(labelsEnabled: boolean): ColumnDef<PieceRow, unknown>[] {
  const t = useT(M);
  const w = useT(W);
  const status = useLookup(STATUS);
  const channel = useChannelLabel();
  const { formatDateTime } = useFormat();
  return useMemo(() => {
    const label: ColumnDef<PieceRow, unknown> = {
      id: "label", header: t("colLabel"), enableSorting: false, cell: (c) => <LabelCell row={c.row.original} /> };
    return [
      { id: "created_at", accessorKey: "created_at", header: t("colWritten"),
        cell: (c) => <span style={{ whiteSpace: "nowrap", color: K.muted }}>{formatDateTime(c.row.original.created_at)}</span> },
      { id: "tenant", accessorKey: "tenant_name", header: t("colTenant"),
        cell: (c) => <span style={{ ...oneLine, maxWidth: 160 }} title={c.row.original.tenant_name}>{c.row.original.tenant_name}</span> },
      { id: "channel", accessorFn: (r) => channel(r.channel), header: t("colChannel") },
      { id: "title", accessorKey: "title", header: t("colTitle"), enableSorting: false,
        cell: (c) => <span style={{ ...oneLine, maxWidth: 260 }} title={c.row.original.title ?? ""}>{c.row.original.title ?? "—"}</span> },
      { id: "seed", accessorFn: (r) => r.seed?.place ?? "", header: w("colSeed"), enableSorting: false,
        cell: (c) => <SeedCell seed={c.row.original.seed} /> },
      { id: "status", accessorKey: "status", header: t("colStatus"),
        cell: (c) => <StatusBadge status={PIECE_BADGE[c.row.original.status] ?? c.row.original.status} label={status(c.row.original.status)} /> },
      ...(labelsEnabled ? [label] : []),
      { id: "gates", accessorFn: (r) => [...r.failed_gates, ...r.flag_gates].join(" "), header: w("colChecks"), enableSorting: false,
        cell: (c) => <ChecksCell row={c.row.original} /> },
      { id: "attempt", accessorKey: "attempt_number", header: t("colAttempt"),
        cell: (c) => <span style={{ fontFamily: mono }}>{c.row.original.attempt_number}</span> },
      { id: "cost_usd", accessorKey: "cost_usd", header: t("colCost"),
        cell: (c) => <span style={{ fontFamily: mono }}>{formatUsd(c.row.original.cost_usd, { form: "unit" })}</span> },
    ];
  }, [labelsEnabled, t, w, status, channel, formatDateTime]);
}

function useSelects(labelsEnabled: boolean): FilterSelect[] {
  const t = useT(M);
  const w = useT(W);
  const g = useT(GATE_LABEL_MESSAGES);
  const status = useLookup(STATUS);
  const labelName = useLookup(LABEL_NAME);
  const { gateFilter } = useCqText();
  const options = [...gateFilter.active, ...gateFilter.retired].map((o) => ({ value: o.value, label: o.text }));
  const label: FilterSelect = {
    key: "label", label: w("label"), allLabel: t("anyLabel"), options: [
      { value: "labelled", label: t("labelled") }, { value: "unlabelled", label: t("notLabelled") },
      ...(Object.keys(LABEL_NAMES) as PieceLabelValue[]).map((l) => ({ value: l, label: labelName(l) })),
    ] };
  return [
    { key: "status", label: w("status"), allLabel: t("allStatuses"),
      options: ["approved", "held", "failed", "processing"].map((s) => ({ value: s, label: status(s) })) },
    { key: "published", label: w("published"), allLabel: w("anyPublished"),
      options: [{ value: "yes", label: w("publishedYes") }, { value: "no", label: w("publishedNo") }] },
    { key: "gate", label: w("gate"), allLabel: g("anyGate"), width: 200, options },
    ...(labelsEnabled ? [label] : []),
  ];
}

function SavedViews({ labelsEnabled }: { labelsEnabled: boolean }) {
  const w = useT(W);
  const view = useT(VIEW);
  const { get, setMany } = useUrlFilters();
  const on = savedViewOf(get);
  return (
    <div role="group" aria-label={w("savedViews")} data-testid="cq-saved-views" style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs }}>
      {SAVED_VIEWS.filter((v) => labelsEnabled || !v.needsLabels).map((v) => (
        <ChipButton key={v.key} size="sm" selected={on === v.key} onClick={() => setMany(v.filters)}>{view(v.key)}</ChipButton>
      ))}
    </div>
  );
}

export function PiecesList() {
  const t = useT(M);
  const { get, setMany } = useUrlFilters();
  const qs = piecesQuery(get).toString();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["cq-pieces", qs],
    queryFn: () => apiGet<PiecesPage>(`/api/admin/content-quality/pieces?${qs}`, { admin: true }),
  });
  const { data: rows = [], total = 0, labels_enabled: labelsEnabled = false } = data ?? {};
  const columns = useColumns(labelsEnabled);
  const { tenant, channel, dates } = useQaFilters(get("channel") ? null : data?.by_channel);
  const selects = [tenant, channel, ...useSelects(labelsEnabled)];
  return (
    <>
      <SavedViews labelsEnabled={labelsEnabled} />
      <FilterBar testId="cq-pieces-filters" search={{ placeholder: t("searchPieces") }} selects={selects} dateRange={dates} />
      <DataTable<PieceRow>
        data={rows} columns={columns} tableId="admin-content-quality-pieces" getRowId={(r) => r.piece_id}
        loading={isLoading} error={error?.message ?? null} onRetry={() => refetch()}
        serverPagination={{ pageIndex: pageIndexOf(get), pageSize: QA_PAGE_SIZE, total,
                            onChange: (i) => setMany({ page: i ? String(i + 1) : null }) }}
        pageSize={QA_PAGE_SIZE} pageSizeOptions={[QA_PAGE_SIZE]} manualSorting
        sorting={[{ id: get("sort") || "created_at", desc: get("dir") !== "asc" }]}
        onSortingChange={(next) => setMany({ sort: next[0]?.id ?? null, dir: next[0] && !next[0].desc ? "asc" : null })}
        enableCsv csvFilename="content-pieces" stickyHeader maxBodyHeight="calc(100vh - 420px)" tableMinWidth={1040} compact
        searchable={false} emptyTitle={t("piecesEmpty")} emptyDescription={t("piecesEmptyDesc")}
        filtered={Object.keys(CLEARED).some((k) => get(k))} onClearFilters={() => setMany(CLEARED)}
        onRowClick={(r) => setMany({ piece: r.piece_id, page: get("page") || null })}
      />
    </>
  );
}
