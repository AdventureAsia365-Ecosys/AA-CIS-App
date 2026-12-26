// frontend/lib/tenant360Tabs.ts
// AA-1308: the five tabs of Tenant 360 (/admin/tenants/<id>) and the sections inside them. One URL key, `?tab=`: it
// names a tab ("usage": its first section) or a section ("cost": the tab that holds it, opened there). The section keys
// ARE the tab values of the fourteen-tab page before it, so a bookmark, a document, a test or another page that links
// to `?tab=subscription` still opens the same panel. Pure (node --test loads it: lib/tenant360Tabs.test.mjs).
//
// Who sees which section is unchanged (a mirror of what the API answers; UI hint only, the backend re-checks):
//   - billing, subscription: the tenant's account or billing.read;
//   - cost, quality: the tenant's account (AA-1035: support reaches a tenant without its money or Tenant QA);
//   - a role with billing.read alone (finance) gets billing and subscription, nothing else;
//   - pipeline is the AA internal tenant's, activity every other tenant's.

import { can, isStaffRole } from "./rbac.ts";

export type TenantView =
  | "tours" | "pipeline" | "activity" | "social_content" | "quality"
  | "billing" | "subscription" | "cost" | "api" | "settings"
  | "brand" | "markets"
  | "members"
  | "audit";
export type TenantTab = "content" | "usage" | "brand" | "people" | "audit";

/** The tabs in order, each with its sections in order (the first one opens with the tab). */
export const TENANT_TABS: readonly { key: TenantTab; views: readonly TenantView[] }[] = [
  { key: "content", views: ["tours", "pipeline", "activity", "social_content", "quality"] },
  { key: "usage", views: ["billing", "subscription", "cost", "api", "settings"] },
  { key: "brand", views: ["brand", "markets"] },
  { key: "people", views: ["members"] },
  { key: "audit", views: ["audit"] },
];

export interface TenantAccess {
  /** Reads the tenant's account: cost, quality, the learned voice. */
  account: boolean;
  /** Reads the tenant's billing: Usage & billing, Subscription. */
  billing: boolean;
  /** Reaches Tenant 360 for its billing sections only. */
  billingOnly: boolean;
}

/** What `role` reads of a tenant. A role not known yet (the identity cookie is not read) hides nothing. */
export function tenantAccess(role: string | null | undefined): TenantAccess {
  const known = isStaffRole(role);
  const account = !known || can(role, "tenant.read") || can(role, "tenant.book.account.read");
  return {
    account,
    billing: account || can(role, "billing.read"),
    billingOnly: known && !can(role, "tenant.read") && !can(role, "tenant.book.read") && can(role, "billing.read"),
  };
}

function viewAllowed(view: TenantView, access: TenantAccess, isInternal: boolean): boolean {
  if (view === "billing" || view === "subscription") return access.billing;
  if (access.billingOnly) return false;
  if (view === "cost" || view === "quality") return access.account;
  if (view === "pipeline") return isInternal;
  if (view === "activity") return !isInternal;
  return true;
}

/** The tabs this role gets for this tenant, with their sections; a tab without a section is left out. */
export function tenantTabs(access: TenantAccess, isInternal: boolean): { key: TenantTab; views: TenantView[] }[] {
  return TENANT_TABS
    .map((x) => ({ key: x.key, views: x.views.filter((v) => viewAllowed(v, access, isInternal)) }))
    .filter((x) => x.views.length > 0);
}

/** The tab and section a `?tab=` value opens. A section the caller does not get opens the first one of its tab; an
 *  unknown value, or a tab the caller does not get, opens the page's first section. */
export function openTenantTab(
  value: string | null, tabs: readonly { key: TenantTab; views: TenantView[] }[],
): { tab: TenantTab; view: TenantView } {
  const home = TENANT_TABS.find((x) => x.key === value || (x.views as readonly string[]).includes(value ?? ""));
  const tab = tabs.find((x) => x.key === home?.key) ?? tabs[0];
  return { tab: tab.key, view: tab.views.find((v) => v === value) ?? tab.views[0] };
}
