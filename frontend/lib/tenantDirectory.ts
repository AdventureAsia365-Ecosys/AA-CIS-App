// frontend/lib/tenantDirectory.ts
// AA-1035 (directory capability UI): which write controls the Tenants Directory (app/admin/tenants/page.tsx) and the
// Tenant 360 plan editor show for a staff role. A mirror of api/core/staff_authz.py POLICY plus the field-level PATCH
// rule (api/routers/admin.py _require_tenant_patch, BILLING_PATCH_FIELDS = plan_tier, is_active):
//   - POST /admin/tenants, /offboard, /restore: tenant.write (admin);
//   - PATCH /admin/tenants/{id} with plan_tier or is_active: tenant.write or billing.write (admin, finance);
//     customer_success's tenant.book.write excludes both fields;
//   - GET /admin/unmapped-market-requests: tenant.read (admin).
// UI only: the backend stays the authority and re-checks every call. Dependency-free apart from rbac.ts, so node --test
// loads it (lib/tenantDirectory.test.mjs).

import { AA_INTERNAL_TENANT_ID } from "./adminIa.ts";
import { can } from "./rbac.ts";

export interface TenantDirectoryControls {
  /** "New tenant" in the page header and its create dialog. */
  create: boolean;
  /** Offboard / Restore in the row menu (and their dialogs); Open is shown to everyone. */
  offboardRestore: boolean;
  /** Suspend / Resume in the row menu (AA-1308; the status itself is a read-only badge). */
  statusToggle: boolean;
  /** The "tenants waiting on a market" banner and its GET /admin/unmapped-market-requests call. */
  unmappedMarkets: boolean;
}

/** May `role` send the billing fields of PATCH /admin/tenants/{id} (plan_tier, is_active)? */
export function canPatchBillingFields(role: string | null | undefined): boolean {
  return can(role, "tenant.write") || can(role, "billing.write");
}

/** The Directory's write controls for `role` (an unknown or empty role gets none of them). AA-1215: `mayWrite` false
 *  (a read-only session: view-as, a read-only role, the Dev E2E identity; app/_kit/useCanWrite.ts) drops every write
 *  control whatever the role; the market banner is a read and stays. */
export function tenantDirectoryControls(role: string | null | undefined, mayWrite = true): TenantDirectoryControls {
  return {
    create: mayWrite && can(role, "tenant.write"),
    offboardRestore: mayWrite && can(role, "tenant.write"),
    statusToggle: mayWrite && canPatchBillingFields(role),
    unmappedMarkets: can(role, "tenant.read"),
  };
}

export type TenantRowAction = "open" | "suspend" | "resume" | "offboard" | "restore";

/** AA-1308: the row menu of one tenant, in order. An offboarded tenant can only be restored; AA's own internal tenant
 *  is never offered Offboard. */
export function tenantRowActions(
  tenant: { tenant_id: string; plan_tier: string; status: "active" | "suspended" | "offboarded" },
  controls: Pick<TenantDirectoryControls, "offboardRestore" | "statusToggle">,
): TenantRowAction[] {
  if (tenant.status === "offboarded") return controls.offboardRestore ? ["open", "restore"] : ["open"];
  const internal = tenant.plan_tier === "internal" || tenant.tenant_id === AA_INTERNAL_TENANT_ID;
  return [
    "open",
    ...(controls.statusToggle ? [tenant.status === "active" ? "suspend" as const : "resume" as const] : []),
    ...(controls.offboardRestore && !internal ? ["offboard" as const] : []),
  ];
}
