"use client";
// app/admin/tenants/_components/Tenant360Cost.tsx
// AA-766 — Tenant 360 Cost tab: month-to-date LLM spend per stage, $/piece (blog vs social),
// $/tour (T2 rewrite) and plan revenue vs LLM cost -> margin. GET /admin/tenants/{id}/cost, same
// cost definition as the Usage & Billing tab (AA-798: llm_call_log, Jev in, shadow out).
// AA-994: text in the UI language (tenant360.messages.ts); the API's cost definition stays as sent.
// AA-1016 UI (S262 C4): the tenant's monthly AI budget tile (Tenant360AiBudget: set / edit / remove, staff only).

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { formatUsd, K, mono, Badge, DataTable, ErrorState, KpiTile, Spinner, apiGet, useT, type Translator, TYPE, SPACE } from "../../../_kit";
import { type TenantCost, pct } from "./tenant360";
import { Tenant360AiBudget } from "./Tenant360AiBudget";
import { T360 } from "./tenant360.messages";

type T = Translator<typeof T360.en>;

type ChannelRow = TenantCost["by_channel"][number];
type StageRow = TenantCost["by_stage"][number] & { share: number | null };

const tabular: React.CSSProperties = { fontVariantNumeric: "tabular-nums" };
const KIND_TONE: Record<string, "accent" | "info" | "neutral"> = { blog: "accent", social: "info", other: "neutral" };

const channelColumns = (t: T): ColumnDef<ChannelRow, unknown>[] => [
  { accessorKey: "channel", header: t("colChannel"), cell: c => <span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{String(c.getValue())}</span> },
  { accessorKey: "kind", header: t("colKind"), cell: c => <Badge tone={KIND_TONE[String(c.getValue())] ?? "neutral"} dot={false}>{String(c.getValue())}</Badge> },
  { accessorKey: "pieces", header: t("colPieces"), cell: c => <span style={tabular}>{Number(c.getValue())}</span> },
  { accessorKey: "cost_usd", header: t("colCost"), cell: c => <span style={tabular}>{formatUsd(c.getValue() as number)}</span> },
  { accessorKey: "cost_per_piece_usd", header: t("colPerPiece"), cell: c => <strong style={tabular}>{formatUsd(c.getValue() as number | null, { form: "unit" })}</strong> },
];

const stageColumns = (t: T): ColumnDef<StageRow, unknown>[] => [
  { accessorKey: "stage", header: t("colStage"), cell: c => <span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{String(c.getValue())}</span> },
  { accessorKey: "calls", header: t("colCalls"), cell: c => <span style={tabular}>{Number(c.getValue()).toLocaleString()}</span> },
  { accessorKey: "cost_usd", header: t("colCost"), cell: c => <span style={tabular}>{formatUsd(c.getValue() as number)}</span> },
  { accessorKey: "share", header: t("colShare"), cell: c => <span style={{ ...tabular, color: K.muted }}>{pct(c.getValue() as number | null)}</span> },
];

function H({ children }: { children: React.ReactNode }) {
  return <div style={{ fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.1em", color: K.muted, margin: `${SPACE.lg} 0 ${SPACE.sm}` }}>{children}</div>;
}

export function Tenant360Cost({ tenantId }: { tenantId: string }) {
  const t = useT(T360);
  const channelCols = useMemo(() => channelColumns(t), [t]);
  const stageCols = useMemo(() => stageColumns(t), [t]);
  const q = useQuery({
    queryKey: ["tenant360", tenantId, "cost"],
    queryFn: () => apiGet<TenantCost>(`/api/admin/tenants/${tenantId}/cost`, { admin: true }),
  });
  const stageRows = useMemo<StageRow[]>(() => {
    const d = q.data;
    if (!d) return [];
    return d.by_stage.map(st => ({ ...st, share: d.total_cost_usd > 0 ? st.cost_usd / d.total_cost_usd : null }));
  }, [q.data]);
  if (q.isLoading) return <div style={{ fontSize: TYPE.caption, color: K.muted, display: "flex", gap: SPACE.xs, alignItems: "center" }}><Spinner size={12} /> {t("loadingCost")}</div>;
  if (q.isError || !q.data) return <ErrorState message={t("costLoadError", (q.error as Error)?.message ?? t("unknownError"))} onRetry={() => q.refetch()} />;
  const c = q.data;
  const mg = c.margin;
  const marginTone = mg.margin_usd == null ? "neutral" : mg.margin_usd < 0 ? "danger" : "success";
  const kind = (k: string) => c.by_kind.find(x => x.kind === k);
  const blog = kind("blog");
  const social = kind("social");

  return (
    <div style={{ minWidth: 0 }}>
      <Tenant360AiBudget tenantId={tenantId} />
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(150px, 100%), 1fr))", gap: SPACE.sm }}>
        <KpiTile size="sm" label={t("llmCostMtd", c.billing_month ?? t("thisMonth"))} value={formatUsd(c.total_cost_usd, { form: "whole" })} />
        <KpiTile size="sm" label={t("planRevenue")} value={mg.plan_attached ? formatUsd(mg.revenue_usd, { form: "whole" }) : t("noPlan")}
          hint={mg.plan_attached ? t("planPlusOverage", formatUsd(mg.plan_price_usd), formatUsd(mg.overage_usd)) : undefined} />
        <KpiTile size="sm" label={t("llmMargin")} value={mg.margin_usd == null ? "—" : formatUsd(mg.margin_usd, { form: "whole" })} valueTone={marginTone}
          hint={mg.margin_pct == null ? undefined : t("ofRevenue", mg.margin_pct.toFixed(1))} />
        <KpiTile size="sm" label={t("perTour")} value={formatUsd(c.per_tour.cost_per_tour_usd, { form: "unit" })}
          hint={t("overTours", formatUsd(c.per_tour.t2_cost_usd), c.per_tour.tours_rewritten)} />
        <KpiTile size="sm" label={t("perBlog")} value={formatUsd(blog?.cost_per_piece_usd, { form: "unit" })}
          hint={blog ? t("pieces", blog.pieces) : t("noBlog")} />
        <KpiTile size="sm" label={t("perSocial")} value={formatUsd(social?.cost_per_piece_usd, { form: "unit" })}
          hint={social ? t("pieces", social.pieces) : t("noSocial")} />
      </div>

      <H>{t("perPieceByChannel")}</H>
      <DataTable<ChannelRow>
        tableId="tenant360-cost-channels" data={c.by_channel} columns={channelCols}
        getRowId={r => r.channel} searchable={false} pageSize={25} stickyHeader={false}
        emptyTitle={t("noPieceCalls")}
        emptyDescription={t("noPieceCallsBody")} />

      <H>{t("costByStage")}</H>
      <DataTable<StageRow>
        tableId="tenant360-cost-stages" columns={stageCols}
        data={stageRows}
        getRowId={r => r.stage} searchable={false} pageSize={25} stickyHeader={false} enableCsv
        csvFilename={`tenant-${tenantId}-cost-by-stage.csv`}
        emptyTitle={t("noSpend")} emptyDescription={t("noSpendBody")} />

      <div style={{ fontSize: TYPE.caption, color: K.muted2, marginTop: SPACE.sm, lineHeight: 1.5 }}>
        {c.definition} {t("costFootnote", formatUsd(c.unattributed_to_piece_usd))}
      </div>
    </div>
  );
}
