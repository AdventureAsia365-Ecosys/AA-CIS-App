// AA-1110: the controls the Staff page shows the business owner (lib/staffAddLock.ts), by the backend's rules
// (api/services/staff_delegate.py). Invented accounts only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { addLockActions, delegatePresets, NO_DELEGATE_ROLES } from "./staffAddLock.ts";
import { canAddLockStaff, canWriteStaff } from "./rbac.ts";

const ALLOWED = { cis: ["content_lead", "content"], booking: ["sales"], crm: ["support"] };
const acc = (over = {}) => ({ id: "a", role: "content", booking_role: null, crm_roles: [], is_owner: false,
  breakglass: false, ...over });

test("an ordinary account can be locked and brought back", () => {
  assert.deepEqual(addLockActions(acc({ booking_role: "sales", crm_roles: ["support"] }), "me", ALLOWED),
    { lock: true, restore: true, why: null });
});

test("owners, break-glass and herself show no control", () => {
  for (const [over, why] of [
    [{ is_owner: true, role: "admin" }, "owner"], [{ breakglass: true }, "breakGlass"], [{ id: "me", role: "admin" }, "self"],
  ]) {
    const wide = { cis: ["content", "admin"], booking: ["admin"], crm: ["platform_admin"] };
    assert.deepEqual(addLockActions(acc(over), "me", wide), { lock: false, restore: false, why });
  }
});

test("an administrator of any app can be locked but not brought back, whatever the list says", () => {
  const wide = { cis: ["content", "admin"], booking: ["admin"], crm: ["platform_admin"] };
  for (const over of [{ role: "admin" }, { booking_role: "admin" }, { crm_roles: ["platform_admin"] }]) {
    assert.deepEqual(addLockActions(acc(over), "me", wide), { lock: true, restore: false, why: "admin" });
  }
});

test("a role outside the list can be locked but not brought back", () => {
  for (const over of [{ role: "finance" }, { custom_role: "custom_zz" }, { booking_role: "finance" },
    { crm_roles: ["ops"] }]) {
    assert.deepEqual(addLockActions(acc(over), "me", ALLOWED), { lock: true, restore: false, why: "roles" });
  }
  assert.equal(addLockActions(acc(), "me", NO_DELEGATE_ROLES).restore, false);
});

const preset = (over) => ({ code: "zz", label: "Zz", description: "", cis_role: "content", booking_mode: "clear",
  booking_role: null, crm_mode: "replace", crm_roles: [], additive_only: false, cis_keep_roles: [],
  booking_keep_roles: [], sort_order: 1, archived: false, ...over });

test("Add staff offers only presets made of roles she may hand out", () => {
  const list = [
    preset({ code: "ok" }), preset({ code: "admin", cis_role: "admin" }), preset({ code: "keep", cis_role: null }),
    preset({ code: "bk", booking_mode: "set", booking_role: "admin" }), preset({ code: "crm", crm_roles: ["platform_admin"] }),
    preset({ code: "custom", cis_role: "custom_zz" }),
  ];
  assert.deepEqual(delegatePresets(list, ALLOWED).map((p) => p.code), ["ok"]);
});

test("the narrow right never opens the owner's controls", () => {
  const viewer = { auth: "cognito", is_owner: false, can_write: false, can_add_lock: true, admin_id: "me" };
  assert.equal(canAddLockStaff(viewer), true);
  assert.equal(canWriteStaff(viewer), false);
  assert.equal(canAddLockStaff({ ...viewer, auth: "legacy" }), false);
  assert.equal(canAddLockStaff({ ...viewer, can_add_lock: undefined }), false);
  assert.equal(canAddLockStaff(null), false);
});

test("the Staff page shows the add / lock panel to an allowlisted read-only E2E session, by the server's flag", () => {
  const page = readFileSync(new URL("../app/admin/platform/staff/StaffDirectory.tsx", import.meta.url), "utf8");
  assert.match(page, /const mayWrite = useCanWrite\(undefined, \{ e2eAllowlisted: true \}\);\s+return canAddLockStaff\(viewer\) && mayWrite \?/);
});
