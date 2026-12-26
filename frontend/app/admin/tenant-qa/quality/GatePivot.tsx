"use client";
// app/admin/tenant-qa/quality/GatePivot.tsx — AA-1309: the same pieces grouped by gate (was the Gate stats tab): one row
// per gate, a fail rate per channel, and every number opens the pieces behind it. Below, the outcomes per tenant.

import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import {
  DataTable, ErrorState, FilterBar, K, LinkButton, SPACE, TYPE, apiGet, formatUsd, mono, useT, useUrlFilters,
  type ColumnDef,
} from "../../../_kit";
import { failRate, groupByGate, statsQuery, type GateGroup } from "@/lib/tenantQa";
import { useChannelLabel, useQaFilters } from "../_filters";
import { M } from "./messages";
import type { GateStat, TenantStat } from "./shared";
import { useCqText } from "./useCqText";
import { W } from "./workspace.messages";

/** `date_from`: the first day counted, which the pieces list takes so it opens the same pieces. */
interface Stats { days: number | null; date_from: string | null; gates: GateStat[]; tenants: TenantStat[] }

const EMPTY: GateStat[] = [];
const num: React.CSSProperties = { fontFamily: mono, whiteSpace: "nowrap" };
const percent = (rate: number) => `${Math.round(rate * 100)}%`;

function useGateColumns(channels: string[], open: (gate: string, channel: string | null) => void): ColumnDef<GateGroup, unknown>[] {
  const t = useT(M);
  const w = useT(W);
  const { gateLabel } = useCqText();
  const channelLabel = useChannelLabel();
  return useMemo(() => {
    const named = (c: string) => (c === "unknown" ? w("unknownChannel") : channelLabel(c));
    const perChannel = channels.map((c): ColumnDef<GateGroup, unknown> => ({
      id: `channel-${c}`, header: named(c), accessorFn: (r) => failRate(r.channels[c]), sortDescFirst: true, meta: { align: "right" },
      cell: ({ row: { original: r } }) => {
        const n = r.channels[c];
        if (!n?.failed) return <span style={{ ...num, color: K.muted }}>{n ? percent(0) : "—"}</span>;
        const text = <span style={num}>{percent(failRate(n))} · {n.failed}/{n.runs}</span>;
        return c === "unknown" ? text : (
          <LinkButton size="sm" weight="regular" aria-label={w("openGate", gateLabel(r.gate), named(c))} onClick={() => open(r.gate, c)}>{text}</LinkButton>
        );
      },
    }));
    return [
      { id: "gate", accessorFn: (r) => gateLabel(r.gate), header: t("colGate"),
        cell: ({ row: { original: r } }) => <span title={r.gate} style={{ fontWeight: 600 }}>{gateLabel(r.gate)}</span> },
      { accessorKey: "runs", header: t("colRuns"), meta: { align: "right" } },
      { accessorKey: "failed", header: t("colFailed"), sortDescFirst: true, meta: { align: "right" },
        cell: ({ row: { original: r } }) => (r.failed ? (
          <LinkButton size="sm" weight="regular" aria-label={w("openGateAll", gateLabel(r.gate))} onClick={() => open(r.gate, null)}>
            <span style={num}>{r.failed}</span>
          </LinkButton>
        ) : <span style={num}>0</span>) },
      { accessorKey: "blocking_failed", header: t("colBlockingFails"), meta: { align: "right" } },
      { id: "rate", header: t("colFailRate"), accessorFn: failRate, sortDescFirst: true, meta: { align: "right" },
        cell: (c) => <span style={num}>{percent(c.getValue() as number)}</span> },
      ...perChannel,
    ];
  }, [channels, open, t, w, gateLabel, channelLabel]);
}

function useTenantColumns(): ColumnDef<TenantStat, unknown>[] {
  const t = useT(M);
  return useMemo(() => [
    { accessorKey: "tenant_name", header: t("colTenant") },
    { accessorKey: "pieces", header: t("colPieces") },
    { accessorKey: "approved", header: t("colApproved") },
    { accessorKey: "held", header: t("colHeld") },
    { accessorKey: "failed", header: t("colFailed") },
    { accessorKey: "cost_usd", header: t("colLlmCost"), cell: (c) => <span style={num}>{formatUsd(c.row.original.cost_usd, { form: "unit" })}</span> },
  ], [t]);
}

export function GatePivot() {
  const t = useT(M);
  const w = useT(W);
  const { get, setMany } = useUrlFilters();
  const { tenant, dates } = useQaFilters();
  const qs = statsQuery(get).toString();
  const q = useQuery({
    queryKey: ["cq-stats", qs],
    queryFn: () => apiGet<Stats>(`/api/admin/content-quality/stats${qs ? `?${qs}` : ""}`, { admin: true }),
  });
  const gates = q.data?.gates ?? EMPTY;
  const { groups, channels } = useMemo(() => groupByGate(gates), [gates]);
  const days = q.data?.days ?? null;
  const open = (gate: string, channel: string | null) => setMany({
    group: null, tab: null, gate, channel, status: null, published: null, label: null, q: null,
    from: get("from") || (q.data?.date_from ?? null) });
  const gateColumns = useGateColumns(channels, open);
  const tenantColumns = useTenantColumns();
  return (
    <>
      <FilterBar testId="cq-gates-filters" selects={[tenant]} dateRange={dates} />
      {q.isError ? <ErrorState message={q.error.message} onRetry={() => { void q.refetch(); }} /> : (
        <div data-testid="cq-gate-pivot" style={{ display: "flex", flexDirection: "column", gap: SPACE.md, minWidth: 0 }}>
          <div style={{ fontSize: TYPE.caption, color: K.muted }}>{days ? w("gateNoteDays", days) : w("gateNoteDates")}</div>
          <DataTable<GateGroup> data={groups} columns={gateColumns} tableId="admin-cq-gate-pivot" getRowId={(r) => r.gate}
            loading={q.isPending} enableCsv csvFilename="gate-statistics" searchable={false} paginate={false} compact
            emptyTitle={t("statsEmpty")} />
          <h2 style={{ fontSize: TYPE.body, fontWeight: 600, color: K.ink, margin: 0 }}>{w("byTenant")}</h2>
          <DataTable<TenantStat> data={q.data?.tenants ?? []} columns={tenantColumns} tableId="admin-cq-tenant-stats"
            getRowId={(r) => r.tenant_id} loading={q.isPending} searchable={false} pageSize={25} emptyTitle={t("statsEmpty")} />
        </div>
      )}
    </>
  );
}
