"use client";
// app/admin/tenants/_components/Tenant360Usage.tsx
// AA-1308: two sections of the Usage & money tab of Tenant 360, moved here from TenantDetail.tsx: Usage & billing (AA-666)
// and API usage. Each loads its own data when it is opened.

import { useQuery } from "@tanstack/react-query";
import { K, SPACE, TYPE, serif, useFormat, useT } from "../../../_kit";
import type { ColourLevels } from "@/lib/pageLimits";
import { UNLIMITED_QUOTA, fullTone, quotaWord, type QuotaTone } from "@/lib/tenantUsage";
import { TEN } from "../messages";
import { PanelError, PanelLoading } from "./PanelState";
import { quotaTone } from "./tenant360";
import { TONE_COLOR } from "./TenantUsage";
import { useTenantDetails, type TenantDetails } from "./useTenantDetails";

/** `pct`: the API's own share of the quota, the number (and colour) of the facts and the list. */
function ApiUsage({ usage, pct }: { usage: TenantDetails["api_usage"]; pct: number }) {
  const t = useT(TEN);
  const tone = quotaTone(pct, usage.quota_levels);
  const barColor = { danger: K.danger, warning: K.amber, ok: K.success }[tone];
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
      <div>
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: TYPE.caption, marginBottom: SPACE.xs }}>
          <span style={{ color: K.muted }}>{t("apiQuota")}</span>
          <span data-testid="api-quota" data-tone={tone} style={{ fontWeight: 700, color: barColor }}>{usage.quota_used.toLocaleString()} / {usage.quota_total.toLocaleString()} ({pct}%)</span>
        </div>
        <div style={{ height: 8, background: K.line2, borderRadius: 4, overflow: "hidden" }}>
          <div style={{ height: "100%", width: `${Math.min(100, pct)}%`, background: barColor, borderRadius: 4, transition: "width .4s" }} />
        </div>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 160px), 1fr))", gap: SPACE.sm }}>
        {([[t("totalCalls"), usage.total_calls.toLocaleString()], [t("rateLimit"), t("perMin", usage.rate_limit_per_min)], [t("quotaUsed"), `${pct}%`]] as [string, string][]).map(([l, v]) => (
          <div key={l} style={{ padding: `${SPACE.sm} ${SPACE.md}`, background: K.card, border: `1px solid ${K.line}`, borderRadius: 8 }}>
            <div style={{ fontSize: TYPE.caption, color: K.muted2, marginBottom: SPACE["2xs"] }}>{l}</div>
            <div style={{ fontFamily: serif, fontSize: TYPE.h3, fontWeight: 500, color: K.ink }}>{v}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function TenantApiUsage({ tenantId }: { tenantId: string }) {
  const t = useT(TEN);
  const q = useTenantDetails(tenantId);
  if (q.isPending) return <PanelLoading label={t("loading")} rows={2} cols={3} />;
  if (q.isError) return <PanelError message={t("detailsLoadError")} onRetry={() => q.refetch()} />;
  return <ApiUsage usage={q.data.api_usage} pct={q.data.summary.quota_pct} />;
}

// AA-666 — Usage & Billing: quota meters + overage + LLM cost, from GET /admin/billing?tenant_id=
/** `levels`: the API quota's colour levels of the tenant row, the ones the facts and the list use. The tours quota has
 *  none, so it is marked only when all of it is used. */
export function TenantBilling({ tenantId, levels }: { tenantId: string; levels: ColourLevels | undefined }) {
  const t = useT(TEN);
  const { formatUsd } = useFormat();
  const q = useQuery({
    queryKey: ["tenant-billing", tenantId],
    staleTime: 0,
    queryFn: async () => {
      const res = await fetch(`/api/admin/billing?tenant_id=${tenantId}`);
      if (!res.ok) throw new Error(String(res.status));
      return (await res.json()) as Record<string, number | string | boolean | null>;
    },
  });
  // The all-time figure is the details' own (it was on the header strip of every tab): a dash until it answers.
  const allTime = useTenantDetails(tenantId).data?.summary.total_llm_cost_usd ?? null;
  if (q.isPending) return <PanelLoading label={t("loadingBilling")} rows={3} />;
  if (q.isError) return <PanelError message={t("billingLoadError")} onRetry={() => q.refetch()} />;
  const b = q.data;
  const num = (v: unknown) => (v == null ? 0 : Number(v));
  // AA-798 — no plan attached: show it, never an invented price/quota (and no "∞" for a null quota).
  const noPlan = b.plan_attached === false;
  const meter = (id: string, label: string, pct: number, used: number, quota: number | null, toneOf: (pct: number) => QuotaTone) => {
    const tone = toneOf(pct);
    const word = quotaWord(pct, tone);
    return (
      <div data-testid={`billing-meter-${id}`} data-tone={tone} style={{ marginBottom: SPACE.md }}>
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: TYPE.caption, marginBottom: SPACE.xs }}>
          <span style={{ color: K.ink, fontWeight: 600 }}>{label}</span>
          <span style={{ color: TONE_COLOR[tone] ?? K.muted, fontWeight: word ? 600 : undefined }}>{quota == null ? `${used} / —` : `${used} / ${quota >= UNLIMITED_QUOTA ? t("unlimited") : quota} (${pct}%)`}{word && `, ${t(`quotaWord_${word}`)}`}</span>
        </div>
        <div style={{ height: 7, background: K.line2, borderRadius: 4, overflow: "hidden" }}>
          <div style={{ width: `${Math.min(100, pct)}%`, height: "100%", background: TONE_COLOR[tone] ?? K.accent }} />
        </div>
      </div>
    );
  };
  return (
    <div>
      <div style={{ display: "flex", gap: SPACE.xl, marginBottom: SPACE.lg, flexWrap: "wrap" }}>
        {[
          [t("plan"), noPlan ? t("noPlan") : String(b.plan_tier ?? "—")],
          [t("pricePerMo"), formatUsd(b.price_usd_monthly as number | null)],
          [t("llmCostMtd"), formatUsd(num(b.llm_cost_usd))],
          [t("llmCostAllTime"), formatUsd(allTime)],
          [t("overage"), b.overage_usd == null ? "—" : t("overageTours", formatUsd(num(b.overage_usd)), num(b.tours_overage))],
        ].map(([l, v]) => (
          <div key={l}><div style={{ fontSize: TYPE.caption, color: K.muted2 }}>{l}</div>
            <div style={{ fontFamily: serif, fontSize: TYPE.h3, color: K.body }}>{v}</div></div>
        ))}
      </div>
      {meter("tours", t("toursQuota"), num(b.quota_tours_pct), num(b.tours_rewritten), b.tours_quota_monthly == null ? null : num(b.tours_quota_monthly), fullTone)}
      {meter("calls", t("apiCallsQuota"), num(b.quota_calls_pct), num(b.api_calls_used), b.api_calls_quota_monthly == null ? null : num(b.api_calls_quota_monthly), (pct) => quotaTone(pct, levels))}
      <div style={{ fontSize: TYPE.caption, color: K.muted2, marginTop: SPACE.xs }}>
        {t("billingNote")}
      </div>
    </div>
  );
}
