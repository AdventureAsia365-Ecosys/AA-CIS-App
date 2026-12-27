"use client";
// app/admin/tenant-qa/review-log/Statistics.tsx — the totals of the social pieces (GET /admin/a4/platform-stats) and the
// same signals per tenant and channel (GET /admin/a4/gate-telemetry). AA-1309: both follow the page's one filter bar;
// every number is a database aggregate over all matching pieces, never a page of them.

import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import {
  Badge, DataTable, EmptyState, ErrorState, K, KitLink, KpiTile, SPACE, SkeletonBar, mono, useT, useUrlFilters, type ColumnDef,
} from "../../../_kit";
import { fetchJson } from "../../_components/auditPanels";
import { reviewLogQueries } from "@/lib/tenantQa";
import { useChannelLabel } from "../_filters";
import { STATUS } from "../quality/messages";
import { useCqText, useLookup } from "../quality/useCqText";
import { LOG } from "./messages";
import { Bars, LogSection, SubTitle, tokenBadge } from "./parts";

interface Totals {
  total_pieces: number; published_count: number;
  by_status: { status: string; count: number }[];
  by_channel: { channel: string; count: number }[];
  top_gate_failures: { gate: string; fail_count: number }[];
}
interface TenantChannel {
  tenant_id: string; tenant_name: string | null; channel: string | null; total: number; warn_count: number;
  held_count: number; failed_count: number; retry_count: number; publish_count: number; export_count: number;
}
interface Telemetry {
  by_tenant_channel: TenantChannel[];
  top_gate_failures_by_channel: { channel: string | null; gate: string; blocking: boolean; fail_count: number }[];
}

function useFiltered<T>(path: string) {
  const { get } = useUrlFilters();
  const query = reviewLogQueries(get).statistics;
  return useQuery({
    queryKey: [path, query],
    queryFn: () => fetchJson<{ data: T }>(`/api/admin/a4/${path}${query ? `?${query}` : ""}`).then((d) => d.data),
  });
}

function TotalsBody({ stats }: { stats: Totals }) {
  const t = useT(LOG);
  const status = useLookup(STATUS);
  const channel = useChannelLabel();
  const { gateLabel } = useCqText();
  return (
    <>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))", gap: SPACE.sm }}>
        <KpiTile size="sm" label={t("totalPieces")} value={stats.total_pieces} />
        <KpiTile size="sm" label={t("published")} value={stats.published_count} />
        {stats.by_status.map((s) => <KpiTile key={s.status} size="sm" label={status(s.status)} value={s.count} />)}
      </div>
      <SubTitle>{t("byChannel")}</SubTitle>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs }}>
        {stats.by_channel.length === 0 ? <span style={{ color: K.muted }}>{t("noChannel")}</span>
          : stats.by_channel.map((c) => <Badge key={c.channel} tone="neutral" style={tokenBadge}>{channel(c.channel)} ×{c.count}</Badge>)}
      </div>
      <SubTitle>{t("topGatesAll")}</SubTitle>
      {stats.top_gate_failures.length === 0 ? <span style={{ color: K.muted }}>{t("noGateFailures")}</span> : (
        <Bars rows={stats.top_gate_failures.map((g) => ({ key: g.gate, label: gateLabel(g.gate), title: g.gate, count: g.fail_count }))} />
      )}
    </>
  );
}

export function PieceTotals() {
  const t = useT(LOG);
  const q = useFiltered<Totals>("platform-stats");
  const intro = <>{t("aggIntro")} <KitLink look="inline" href="/admin/tenant-qa/quality">{t("quality")}</KitLink>.</>;
  return (
    <LogSection title={t("aggTitle")} intro={intro} testId="review-log-totals">
      {q.isPending ? <SkeletonBar h={120} />
        : q.isError ? <ErrorState message={q.error.message} onRetry={() => { void q.refetch(); }} />
          : q.data.total_pieces === 0 ? <EmptyState title={t("noStats")} description={t("nothingYet")} />
            : <TotalsBody stats={q.data} />}
    </LogSection>
  );
}

type CountKey = "total" | "warn_count" | "held_count" | "failed_count" | "retry_count" | "publish_count" | "export_count";

function useTenantChannelColumns(): ColumnDef<TenantChannel, unknown>[] {
  const t = useT(LOG);
  const channel = useChannelLabel();
  return useMemo(() => {
    const num = (key: CountKey, header: string, color?: string): ColumnDef<TenantChannel, unknown> => ({
      id: key, header, accessorKey: key, sortDescFirst: true, meta: { align: "right" },
      cell: ({ row: { original: r } }) => <span style={{ fontFamily: mono, color: r[key] ? color : K.muted }}>{r[key]}</span> });
    return [
      { id: "tenant", header: t("colTenant"), accessorFn: (r) => r.tenant_name ?? "—" },
      { id: "channel", header: t("colChannel"), accessorFn: (r) => channel(r.channel) },
      num("total", t("colTotal")), num("warn_count", t("warn"), K.amber), num("held_count", t("held"), K.danger),
      num("failed_count", t("colFailed"), K.danger), num("retry_count", t("retry")), num("publish_count", t("colPublish")),
      num("export_count", t("colExport")),
    ];
  }, [t, channel]);
}

function TelemetryBody({ data }: { data: Telemetry }) {
  const t = useT(LOG);
  const channel = useChannelLabel();
  const { gateLabel } = useCqText();
  const columns = useTenantChannelColumns();
  const gates = data.top_gate_failures_by_channel;
  return (
    <>
      <DataTable<TenantChannel> tableId="a4-gate-telemetry" data={data.by_tenant_channel} columns={columns}
        getRowId={(r) => `${r.tenant_id}:${r.channel ?? ""}`} searchable={false} pageSize={25} compact />
      <SubTitle>{t("topGatesByChannel")}</SubTitle>
      {gates.length === 0 ? <span style={{ color: K.muted }}>{t("noGateFailures")}</span> : (
        <Bars rows={gates.map((g) => ({
          key: `${g.channel}:${g.gate}:${g.blocking}`, title: g.gate, count: g.fail_count, warning: !g.blocking,
          label: <>{channel(g.channel)} · {gateLabel(g.gate)} ({g.blocking ? t("block") : t("warnBadge")})</>,
        }))} />
      )}
    </>
  );
}

export function TenantChannelTotals() {
  const t = useT(LOG);
  const q = useFiltered<Telemetry>("gate-telemetry");
  const intro = (
    <>
      <strong>{t("warn")}</strong> {t("warnMeans")} <strong>{t("held")}</strong> {t("heldMeans")}{" "}
      <strong>{t("retry")}</strong> {t("retryMeans")}
    </>
  );
  return (
    <LogSection title={t("telemetryTitle")} intro={intro} testId="review-log-tenant-channel">
      {q.isPending ? <SkeletonBar h={160} />
        : q.isError ? <ErrorState message={q.error.message} onRetry={() => { void q.refetch(); }} />
          : q.data.by_tenant_channel.length === 0 ? <EmptyState title={t("noTelemetry")} description={t("nothingYet")} />
            : <TelemetryBody data={q.data} />}
    </LogSection>
  );
}
