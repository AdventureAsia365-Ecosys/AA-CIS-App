// AA-1215 (S300 UI audit P0-05): a read-only session (an owner's view-as, a read-only role, the Dev E2E identity)
// is offered no write control on the CIS admin pages the audit listed. The rule is one hook (app/_kit/useCanWrite.ts)
// over the kit read-only hint; these tests pin the pure rule and that every listed page asks it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { writeControlsShown } from "./sessionAccess.ts";

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (p) => readFileSync(join(FRONTEND, p), "utf8");

test("writeControlsShown: a read-only session sees no write control, except an E2E drill control for the E2E identity", () => {
  assert.equal(writeControlsShown(false, null), true);
  for (const reason of ["role", "view_as", "e2e", null]) assert.equal(writeControlsShown(true, reason), false, reason);
  assert.equal(writeControlsShown(true, "e2e", true), true);
  assert.equal(writeControlsShown(true, "view_as", true), false);
  assert.equal(writeControlsShown(true, "role", true), false);
});

test("the identity hook carries the read-only flag; the session hint treats a view-as session as read-only at once", () => {
  const identity = read("app/_kit/useAdminIdentity.ts");
  assert.match(identity, /readOnly: boolean;/);
  assert.match(identity, /canWrite: boolean;/);
  assert.match(identity, /viewing: true, readOnly: true, canWrite: false/);
  const access = read("app/_kit/useSessionAccess.ts");
  assert.match(access, /viewing \|\| sessionReadOnly\(q\.data, cookieReadOnly\)/);
  const hook = read("app/_kit/useCanWrite.ts");
  assert.match(hook, /useReadOnly\(\)/);
  assert.match(hook, /writeControlsShown\(readOnly, reason, opts\.e2eAllowlisted\)/);
  // No role yet (server render, before the cookie is read): no write control, so nothing flashes and then vanishes.
  assert.match(hook, /const held = role !== "" && \(/);
  assert.match(read("app/_kit/index.ts"), /export \{ useCanWrite \} from "\.\/useCanWrite";/);
});

// Every page of the audit finding asks useCanWrite (not the role alone) before it renders its write controls.
const PAGES = {
  "app/admin/tenants/page.tsx": /tenantDirectoryControls\(useAdminIdentity\(\)\.role, mayWrite\)/,
  "app/admin/tenants/assignments/Assignments.tsx": /useCanWrite\("tenant\.assign"\)/,
  "app/admin/tenants/plans/PlansCatalogue.tsx": /useCanWrite\("tenant\.write"\)/,
  "app/admin/tenants/data-erasure/DataErasure.tsx": /useCanWrite\("tenant\.write"\)/,
  "app/admin/tenants/data-erasure/TenantOffboarding.tsx": /useCanWrite\("tenant\.write", \{ e2eAllowlisted: true \}\)/,
  "app/admin/reports/ReportsBoard.tsx": /useCanWrite\("ops\.write"\)/,
  "app/admin/platform/staff/DirectoryHealth.tsx": /useCanWrite\("staff\.read"\)/,
  "app/admin/platform/staff/StaffDirectory.tsx": /canWriteStaff\(viewer\) && mayWrite/,
  "app/admin/platform/alerts/AlertRecipients.tsx": /viewer\?\.can_write && mayWrite/,
  "app/admin/platform/compliance/CompliancePage.tsx": /useCanWrite\("compliance\.write"\)/,
  "app/admin/platform/settings/SettingsRegistry.tsx": /isAdmin && !crmReadOnly && mayWrite/,
  "app/admin/content-workspace/_parts/TourWorkspaceEditor.tsx": /useCanWrite\("content\.write"\)/,
  "app/admin/content-workspace/_parts/FactsDraftPanel.tsx": /useCanWrite\("content\.write"\)/,
  "app/admin/_components/TourDraftEditor.tsx": /useCanWrite\("content\.write"\)/,
  "app/admin/content-workspace/page.tsx": /useCanWrite\("content\.write"\)/,
};

test("every audited page gates its write controls on useCanWrite, not on the role cookie alone", () => {
  for (const [file, re] of Object.entries(PAGES)) assert.match(read(file), re, file);
  // The content workspace editor and the tour draft editor no longer read the role for a write decision.
  for (const file of ["app/admin/content-workspace/_parts/TourWorkspaceEditor.tsx", "app/admin/_components/TourDraftEditor.tsx",
    "app/admin/content-workspace/_parts/FactsDraftPanel.tsx"]) {
    assert.doesNotMatch(read(file), /\bcan\(role, "content\./, file);
  }
});

test("the alert recipients page hides Refresh status too (a POST) and the plans drawer opens read-only", () => {
  const alerts = read("app/admin/platform/alerts/AlertRecipients.tsx");
  const i = alerts.indexOf('t("refreshStatus")');
  assert.ok(alerts.lastIndexOf("{mayWrite && (", i) > alerts.lastIndexOf("actions={", i), "Refresh status inside mayWrite");
  assert.match(alerts, /const mayWrite = useCanWrite\("alerts\.write"\)/, "Refresh status needs the POST's capability");
  assert.match(read("app/admin/tenants/plans/PlansCatalogue.tsx"), /readOnly=\{!canWrite\}/);
  assert.match(read("app/admin/tenants/plans/PlanDrawer.tsx"), /noWrite: frozen \|\| readOnly/);
});
