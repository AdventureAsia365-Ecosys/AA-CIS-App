"use client";
// app/admin/tenants/_components/TenantStatus.tsx
// The status of a tenant as a read-only badge (AA-797 active / suspended / offboarded), for the list and Tenant 360.
// AA-1308: the badge is no longer a control; Suspend and Resume are entries of the row menu.

import { Badge, useT, type Tone } from "../../../_kit";
import { TEN } from "../messages";
import type { Tenant, TenantStatus } from "./tenantRow";

export const TENANT_STATUS_STYLE: Record<
  TenantStatus, { label: "statusActive" | "statusSuspended" | "statusOffboarded"; tone: Tone }
> = {
  active: { label: "statusActive", tone: "success" },
  suspended: { label: "statusSuspended", tone: "warning" },
  offboarded: { label: "statusOffboarded", tone: "danger" },
};

export const PLAN_BADGE: Record<string, Tone> = {
  starter: "info", growth: "purple", business: "success", internal: "accent",
};

export function tenantStatus(tenant: Tenant): TenantStatus {
  return tenant.status ?? (tenant.is_active ? "active" : "suspended");
}

export function TenantStatusBadge({ tenant }: { tenant: Tenant }) {
  const t = useT(TEN);
  const s = TENANT_STATUS_STYLE[tenantStatus(tenant)];
  return <span data-testid="tenant-status"><Badge tone={s.tone} dot={false}>{t(s.label)}</Badge></span>;
}
