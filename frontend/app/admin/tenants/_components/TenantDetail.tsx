"use client";
// app/admin/tenants/_components/TenantDetail.tsx
// Tenant 360 (/admin/tenants/<id>, ../[id]/page.tsx): the kit RecordLayout with the facts of the tenant on the left and
// five tabs (AA-1308): Content, Usage & money, Brand & markets, People, Audit. The fourteen tabs before it are the
// sections of these five, under their old `?tab=` values (lib/tenant360Tabs.ts), so an old link opens the same panel.
// The facts come from the tenant row the page already has; every section loads its own data when it is opened.

import { useSearchParams } from "next/navigation";
import {
  Badge, DateText, Fact, FactList, PageHeader, RecordLayout, Section, SPACE, Tabs, useAdminIdentity, useLang, useT,
} from "../../../_kit";
import { can } from "@/lib/rbac";
import {
  openTenantTab, tenantAccess, tenantTabs, type TenantAccess, type TenantTab, type TenantView,
} from "@/lib/tenant360Tabs";
import { TEN } from "../messages";
import { T360_WORDS_MESSAGES } from "./tenant360.messages";
import { dailyPublishDefault, fmtDailyPublishLimit } from "./tenant360";
import { Tenant360BookingBilling } from "./Tenant360BookingBilling";
import { TenantAudit } from "./Tenant360Audit";
import { TenantBrand } from "./Tenant360Brand";
import { ChannelGateTelemetry, TenantPipeline, TenantRewriteActivity, TenantSocial, TenantTours } from "./Tenant360Content";
import { Tenant360Cost } from "./Tenant360Cost";
import { Tenant360Markets } from "./Tenant360Markets";
import { Tenant360Members } from "./Tenant360Members";
import { Tenant360Quality } from "./Tenant360Quality";
import { Tenant360Settings } from "./Tenant360Settings";
import { Tenant360Subscription } from "./Tenant360Subscription";
import { TenantApiUsage, TenantBilling } from "./Tenant360Usage";
import type { Tenant } from "./tenantRow";
import { PLAN_BADGE, TenantStatusBadge, tenantStatus } from "./TenantStatus";
import { QuotaText, callsUse, toursUse } from "./TenantUsage";
import { PanelLoading } from "./PanelState";
import { showParam } from "./showParam";
import { ViewAsStart } from "./ViewAsStart";

const TAB_LABEL: Record<TenantTab, "tabContent" | "tabUsage" | "tabBrandMarkets" | "tabPeople" | "tabAudit"> = {
  content: "tabContent", usage: "tabUsage", brand: "tabBrandMarkets", people: "tabPeople", audit: "tabAudit",
};
const VIEW_LABEL = {
  tours: "tabTours", pipeline: "tabPipeline", activity: "tabActivity", social_content: "tabSocial", quality: "tabQuality",
  billing: "tabBilling", subscription: "tabSubscription", cost: "tabCost", api: "tabApi", settings: "tabSettings",
  brand: "tabBrand", markets: "tabMarkets", members: "tabMembers", audit: "tabAudit",
} as const satisfies Record<TenantView, string>;

const showTab = (key: string) => showParam("tab", key);

function TenantFacts({ tenant }: { tenant: Tenant }) {
  const t = useT(TEN);
  const words = T360_WORDS_MESSAGES[useLang()];
  return (
    <Section title={t("factsTitle")}>
      <FactList layout="rows">
        <Fact label={t("colStatus")}><TenantStatusBadge tenant={tenant} /></Fact>
        <Fact label={t("plan")}><Badge tone={PLAN_BADGE[tenant.plan_tier] ?? "neutral"}>{tenant.plan_tier}</Badge></Fact>
        <Fact label={t("useToursMonth")}><QuotaText use={toursUse(tenant)} /></Fact>
        <Fact label={t("useCallsMonth")}><QuotaText use={callsUse(tenant)} /></Fact>
        <Fact label={t("rateLimit")}>{t("perMin", tenant.rate_limit_rpm)}</Fact>
        <Fact label={t("publishLimit")}>{fmtDailyPublishLimit(tenant.daily_publish_limit, words, dailyPublishDefault(tenant))}</Fact>
        <Fact label={t("colCountry")}>{tenant.country}</Fact>
        <Fact label={t("slug")} mono>{tenant.slug}</Fact>
        <Fact label={t("memberSince")}><DateText value={tenant.created_at} /></Fact>
      </FactList>
    </Section>
  );
}

interface SectionProps {
  tenant: Tenant; access: TenantAccess; fresh: boolean; onChanged: () => void;
}

/** The forms take their values once, so they wait for the row this page asked for, never a cached one. */
function SettingsSection({ tenant, fresh, onChanged }: SectionProps) {
  const t = useT(TEN);
  if (!fresh) return <PanelLoading label={t("loading")} cols={2} />;
  return (
    <Tenant360Settings tenantId={tenant.tenant_id} planTier={tenant.plan_tier} rateLimitRpm={tenant.rate_limit_rpm}
      dailyPublishLimit={tenant.daily_publish_limit} dailyPublishDefault={dailyPublishDefault(tenant)}
      status={tenantStatus(tenant)} onChanged={onChanged} />
  );
}

const SECTION: Record<TenantView, (p: SectionProps) => React.ReactNode> = {
  tours: ({ tenant: x }) => <TenantTours tenantId={x.tenant_id} />,
  pipeline: ({ tenant: x }) => <TenantPipeline tenantId={x.tenant_id} />,
  activity: ({ tenant: x }) => <TenantRewriteActivity tenantId={x.tenant_id} />,
  social_content: ({ tenant: x }) => <TenantSocial tenantId={x.tenant_id} />,
  quality: ({ tenant: x }) => <Tenant360Quality tenantId={x.tenant_id} byChannel={<ChannelGateTelemetry tenantId={x.tenant_id} />} />,
  // AA-1037 (root ADR 0019 d9): Booking's agency billing status above the usage meters (not for AA itself)
  billing: ({ tenant: x }) => (
    <>
      {x.plan_tier !== "internal" && <Tenant360BookingBilling tenantId={x.tenant_id} />}
      <TenantBilling tenantId={x.tenant_id} levels={x.quota_levels} />
    </>
  ),
  subscription: ({ tenant: x }) => <Tenant360Subscription tenantId={x.tenant_id} />,
  cost: ({ tenant: x }) => <Tenant360Cost tenantId={x.tenant_id} />,
  api: ({ tenant: x }) => <TenantApiUsage tenantId={x.tenant_id} />,
  settings: (p) => <SettingsSection {...p} />,
  brand: ({ tenant: x, access }) => <TenantBrand tenantId={x.tenant_id} voice={access.account} />,
  markets: ({ tenant: x }) => <Tenant360Markets tenantId={x.tenant_id} />,
  members: ({ tenant: x }) => <Tenant360Members tenantId={x.tenant_id} />,
  audit: ({ tenant: x }) => <TenantAudit tenantId={x.tenant_id} />,
};

export function TenantDetail({ tenant, fresh, onChanged }: {
  tenant: Tenant;
  /** The row was read since the page opened (a row cached by the list shows at once, then is read again). */
  fresh: boolean;
  onChanged: () => void;
}) {
  const t = useT(TEN);
  const role = useAdminIdentity().role;
  const isInternal = tenant.plan_tier === "internal";
  const access = tenantAccess(role);
  const tabs = tenantTabs(access, isInternal);
  const { tab, view } = openTenantTab(useSearchParams().get("tab"), tabs);
  const views = tabs.find((x) => x.key === tab)?.views ?? [view];
  // AA-1035 R2 slice 2: read-only "view as partner" (tenant.view_as: admin, customer_success, support; the backend
  // re-checks the scope). Not for the AA internal tenant or an offboarded one (the API answers 409).
  const viewAs = can(role, "tenant.view_as") && !isInternal && tenantStatus(tenant) !== "offboarded";

  return (
    <RecordLayout
      testId="tenant-record"
      header={
        <PageHeader title={tenant.name} breadcrumbs={[{ label: t("title"), href: "/admin/tenants" }, { label: tenant.name }]}
          actions={viewAs ? <ViewAsStart tenantId={tenant.tenant_id} tenantName={tenant.name} /> : undefined} />
      }
      facts={<TenantFacts tenant={tenant} />}
      factsLabel={t("factsTitle")}
      factsSummary={[
        { label: t("colStatus"), value: <TenantStatusBadge tenant={tenant} /> },
        { label: t("plan"), value: tenant.plan_tier },
        { label: t("useToursMonth"), value: <QuotaText use={toursUse(tenant)} /> },
      ]}
      tabs={{
        tabs: tabs.map((x) => ({ key: x.key, label: t(TAB_LABEL[x.key]) })), active: tab, onChange: showTab,
        ariaLabel: t("detailTabsLabel"), testId: "tenant-tabs",
      }}
    >
      {views.length > 1 && (
        <div style={{ marginBottom: SPACE.lg }}>
          <Tabs tabs={views.map((v) => ({ key: v, label: t(VIEW_LABEL[v]) }))} active={view} onChange={showTab}
            ariaLabel={t("sectionsOf", t(TAB_LABEL[tab]))} testId="tenant-sections" />
        </div>
      )}
      <div data-testid={`tenant-section-${view}`} style={{ minWidth: 0 }}>
        {SECTION[view]({ tenant, access, fresh, onChanged })}
      </div>
    </RecordLayout>
  );
}
