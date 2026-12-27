// frontend/lib/tenantDirectory.test.mjs
// AA-1035 (directory capability UI): the Tenants Directory shows only the write controls the backend allows the role
// (lib/tenantDirectory.ts, a mirror of api/core/staff_authz.py and the field-level PATCH rule). Run: npm run test:unit.

import assert from "node:assert/strict";
import { test } from "node:test";

import { STAFF_ROLES, can } from "./rbac.ts";
import { AA_INTERNAL_TENANT_ID } from "./adminIa.ts";
import { canPatchBillingFields, tenantDirectoryControls, tenantRowActions } from "./tenantDirectory.ts";

const NONE = { create: false, offboardRestore: false, statusToggle: false, unmappedMarkets: false };

test("admin keeps every Directory control", () => {
  assert.deepEqual(tenantDirectoryControls("admin"),
    { create: true, offboardRestore: true, statusToggle: true, unmappedMarkets: true });
});

test("finance toggles suspend / resume only (billing.write); no create, offboard, restore or market banner", () => {
  assert.deepEqual(tenantDirectoryControls("finance"), { ...NONE, statusToggle: true });
});

test("customer_success, support and viewer get no write control and no unmapped-markets call", () => {
  for (const role of ["customer_success", "support", "viewer"]) {
    assert.deepEqual(tenantDirectoryControls(role), NONE, role);
  }
});

test("an unknown, empty or missing role (before the identity cookie is read) gets none", () => {
  for (const role of ["", null, undefined, "tenant", "reviewer"]) {
    assert.deepEqual(tenantDirectoryControls(role), NONE, String(role));
  }
});

test("every role: the flags follow the capability map (create = offboard = tenant.write; banner = tenant.read)", () => {
  for (const role of STAFF_ROLES) {
    const c = tenantDirectoryControls(role);
    assert.equal(c.create, can(role, "tenant.write"), role);
    assert.equal(c.offboardRestore, can(role, "tenant.write"), role);
    assert.equal(c.statusToggle, can(role, "tenant.write") || can(role, "billing.write"), role);
    assert.equal(c.unmappedMarkets, can(role, "tenant.read"), role);
  }
});

test("the Tenant 360 plan editor follows the same billing-field rule: admin and finance, never customer_success", () => {
  assert.equal(canPatchBillingFields("admin"), true);
  assert.equal(canPatchBillingFields("finance"), true);
  for (const role of ["customer_success", "support", "viewer", "content", ""]) {
    assert.equal(canPatchBillingFields(role), false, role);
  }
});

test("AA-1215: a read-only session gets no write control whatever the role; the market banner (a read) stays", () => {
  assert.deepEqual(tenantDirectoryControls("admin", false), { ...NONE, unmappedMarkets: true });
  assert.deepEqual(tenantDirectoryControls("finance", false), NONE);
  assert.deepEqual(tenantDirectoryControls("admin", true),
    { create: true, offboardRestore: true, statusToggle: true, unmappedMarkets: true });
});

test("AA-1308: the row menu follows the role and the status; AA's own tenant is never offered Offboard", () => {
  const partner = { tenant_id: "t-1", plan_tier: "starter" };
  const menu = (role, status, tenant = partner, write = true) =>
    tenantRowActions({ ...tenant, status }, tenantDirectoryControls(role, write));
  assert.deepEqual(menu("admin", "active"), ["open", "suspend", "offboard"]);
  assert.deepEqual(menu("admin", "suspended"), ["open", "resume", "offboard"]);
  assert.deepEqual(menu("admin", "offboarded"), ["open", "restore"]);
  assert.deepEqual(menu("finance", "active"), ["open", "suspend"]);
  assert.deepEqual(menu("finance", "offboarded"), ["open"]);
  assert.deepEqual(menu("customer_success", "active"), ["open"]);
  assert.deepEqual(menu("admin", "active", partner, false), ["open"], "a read-only session");
  assert.deepEqual(menu("admin", "active", { tenant_id: "t-1", plan_tier: "internal" }), ["open", "suspend"]);
  assert.deepEqual(menu("admin", "active", { tenant_id: AA_INTERNAL_TENANT_ID, plan_tier: "business" }), ["open", "suspend"]);
});
