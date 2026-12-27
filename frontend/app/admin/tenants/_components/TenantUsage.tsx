"use client";
// app/admin/tenants/_components/TenantUsage.tsx
// AA-1308: this month's use against the plan's quota: the "Usage vs quota" column of the list and the facts of Tenant
// 360. A tenant without a plan, and a plan without that quota, are said in words; no number is made up for them.

import { K, RADIUS, SPACE, TYPE, useLang, useT } from "../../../_kit";
import { fmtCount } from "@/lib/numberFormat";
import { fullTone, quotaUse, type QuotaUse } from "@/lib/tenantUsage";
import { TEN } from "../messages";
import { quotaTone } from "./tenant360";
import type { Tenant } from "./tenantRow";

export function toursUse(x: Tenant): QuotaUse {
  return quotaUse(x.plan_attached, x.this_month.tours_rewritten, x.plan.tours_quota_monthly, x.this_month.quota_tours_pct, fullTone);
}
/** Coloured by the same Platform settings as the API Usage section (quotaTone). */
export function callsUse(x: Tenant): QuotaUse {
  return quotaUse(x.plan_attached, x.this_month.api_calls_used, x.plan.api_calls_quota_monthly, x.this_month.quota_calls_pct,
    (pct) => quotaTone(pct, x.quota_levels));
}

export const TONE_COLOR = { danger: K.danger, warning: K.amber, ok: undefined };

/** "12 of 50 (24%)", "12, no quota", "12, unlimited", "No plan, so no quota". */
export function QuotaText({ use }: { use: QuotaUse }) {
  const t = useT(TEN);
  const lang = useLang();
  if (use.kind === "no_plan") return <>{t("useNoPlan")}</>;
  const used = fmtCount(use.used, lang);
  if (use.kind === "no_quota") return <>{t("useNoQuota", used)}</>;
  if (use.kind === "unlimited") return <>{t("useUnlimited", used)}</>;
  const color = TONE_COLOR[use.tone];
  return <span data-tone={use.tone} style={color && { color, fontWeight: 600 }}>{t("useOfQuota", used, fmtCount(use.quota, lang), use.pct)}</span>;
}

function QuotaBar({ use }: { use: QuotaUse }) {
  if (use.kind !== "quota") return null;
  return (
    <div aria-hidden="true" style={{ height: 6, background: K.line2, borderRadius: RADIUS.pill, overflow: "hidden", margin: `${SPACE["2xs"]} 0 ${SPACE.xs}` }}>
      <div style={{ width: `${Math.min(100, use.pct)}%`, height: "100%", background: TONE_COLOR[use.tone] ?? K.accent }} />
    </div>
  );
}

/** The list cell: tours with a bar, then API calls. Without a plan it is one line. */
export function TenantUsageCell({ tenant }: { tenant: Tenant }) {
  const t = useT(TEN);
  const tours = toursUse(tenant);
  return (
    <div data-testid="tenant-usage" style={{ minWidth: 180, fontSize: TYPE.caption, color: K.body, textAlign: "left" }}>
      {tours.kind === "no_plan" ? <span style={{ color: K.muted }}>{t("useNoPlan")}</span> : (
        <>
          <div><span style={{ color: K.muted }}>{t("useTours")}</span> <QuotaText use={tours} /></div>
          <QuotaBar use={tours} />
          <div><span style={{ color: K.muted }}>{t("useCalls")}</span> <QuotaText use={callsUse(tenant)} /></div>
        </>
      )}
    </div>
  );
}
