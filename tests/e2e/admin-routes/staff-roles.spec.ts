// tests/e2e/admin-routes/staff-roles.spec.ts
// AA-1311 — Platform › Staff opens on its table (directory health is a callout under it) and Platform › Roles &
// permissions reads as words, for a screen reader too. A real browser as the administrator on the stub API; every answer
// below is invented. The API rules are tested in tests/unit/test_aa1155_*.py and tests/unit/test_aa656_staff_roles.py.

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const id = (n: number) => `00000000-0000-4000-8000-0000000002${String(n).padStart(2, "0")}`;
const person = (n: number, over: Record<string, unknown> = {}) => ({
  id: id(n), username: `person-${n}`, email: `person-${n}@example.com`, display_name: `Example Person ${n}`, role: "content",
  custom_role: null, booking_role: null, crm_roles: [], is_active: true, is_owner: false, is_business_owner: false,
  breakglass: false, linked: true, last_login_at: "2026-12-20T04:00:00Z", last_invited_at: "2026-12-01T04:00:00Z",
  last_invite_requested_at: "2026-12-01T04:00:00Z", invite_status: "sent", created_at: "2026-12-01T03:00:00Z",
  updated_at: "2026-12-02T03:00:00Z", ...over,
});
const PEOPLE = [person(1, { role: "admin", is_owner: true, booking_role: "admin", crm_roles: ["platform_admin"] }),
  ...Array.from({ length: 7 }, (_, i) => person(i + 2)), person(9, { is_active: false })];
const STAFF = { staff: PEOPLE, total: 9, active: 8, active_by_role: { admin: 1, content: 7 }, crm_roles_available: true,
  viewer: { auth: "cognito", admin_id: id(1), is_owner: false, can_write: false } };

const REPORT = { trigger: "schedule", drift_total: 0, counts: {}, cognito_without_row: [], rows_unknown_to_cognito: [],
  group_drift: [], status_findings: [], pending_first_sign_in: [], crm_compared: true, groups_missing: [],
  readiness: { ready: true, active_rows: 8, missing_email: [], missing_cognito_sub: [] },
  breakglass: { email: "break-glass@example.com", present: true, issues: [] },
  known_e2e_exceptions: [{ email: "probe@example.com", username: "probe", status: "CONFIRMED", enabled: true, groups: ["cis-content"],
    clause: "Rule 1", reason: "a test account", row_username: "probe", exempt_from: [] }] };
const health = (report: Record<string, unknown> = {}, over: Record<string, unknown> = {}) => ({
  readiness_now: { ...REPORT.readiness, as_of: "2026-12-20T05:00:00Z" }, active: null, last_failed: null,
  latest: { job_id: "j-1", status: "succeeded", created_at: "2026-12-20T04:00:00Z", finished_at: "2026-12-20T04:01:00Z",
    result: { ...REPORT, ...report } }, ...over });
const DRIFT = health({ drift_total: 1, group_drift: [{ email: "person-2@example.com", kind: "cis_role", directory: "content", cognito: ["cis-finance"] }] });

const ALL = ["content.read", "content.write", "review.act", "content.publish", "master.admin", "wave.run", "catalog.read", "atoms.write",
  "quality.write", "photos.write", "places.read", "tenant.read", "tenant.write", "tenant.view_as", "billing.read", "spend.read", "ai.admin",
  "lab.read", "staff.read", "audit.read", "ops.read", "settings.write", "notifications.read", "docs.read", "zeta.unlabelled"];
const role = (code: string, label: string, n: number) => ({ code, label, assignable: code !== "viewer", capabilities: ["docs.read", ...ALL.slice(0, n)] });
const ROLES = {
  cis: { builtin: [{ code: "admin", label: "Administrator", capabilities: ALL }, role("content_lead", "Content Lead", 11), role("content", "Content Team", 3),
    role("tenant_qa", "Tenant Content QA", 1), role("customer_success", "Customer Success", 1), role("support", "Support", 1),
    role("finance", "Finance", 1), role("ai_ops", "AI Operations", 1), role("viewer", "Viewer (read-only)", 1)],
  custom: [{ code: "custom_desk", label: "Desk crew", based_on: "content", archived: false, capabilities: ["content.read"] }], custom_available: true },
  booking: { builtin: [{ code: "admin", label: "Administrator" }], custom: [{ code: "custom_ops", label: "Ops crew", based_on: "sales",
    archived: false, capabilities: ["supply.read"] }], custom_available: true },
  crm: { groups: [{ code: "ops", label: "Operations" }] }, tripplanner: { staff_roles: false }, can_view_as: true,
};
// The Staff page's role editor: an archived role stays readable (it was faded once, below the AA contrast ratio).
const EDITOR = { builtin: [{ code: "content", label: "Content Team", capabilities: ["content.read"], assignable: true, clonable: true }],
  custom: [{ code: "custom_old", label: "Old crew", based_on: "content", archived: true, capabilities: ["content.read"], holders: 0 }],
  custom_available: true, capabilities: [{ name: "content.read", assignable: true }], can_edit: true };
const TABS = { tabs: ["review", "platform/staff"], roles: ["content_lead", "content"], matrix: { content_lead: ["review"], content: [] },
  defaults: { content_lead: ["review"], content: [] }, version: 1, stored: true, available: true, can_edit: true };

test.beforeEach(async ({ context, page, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  await context.addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
  const answer = (path: string, json: unknown) => page.route(`**/api/admin/platform/${path}`, (r) => r.fulfill({ status: 200, json }));
  await answer("staff", STAFF);
  await answer(`staff/${id(1)}`, PEOPLE[0]);
  await answer("staff-directory/health", health());
  await answer("presets", { presets: [], available: true, can_edit: false });
  await answer("roles", ROLES);
  await answer("roles/cis", EDITOR);
  await answer("role-tabs", TABS);
});

async function clean(page: Page, what: string, scope = "main") {
  await page.evaluate(() => Promise.all(document.getAnimations().filter((a) => a.effect?.getTiming().iterations !== Infinity)
    .map((a) => a.finished.catch(() => null))));
  // The shell scrolls inside <main>: neither the document nor main may be wider than its box.
  const wide = await page.evaluate(() => Math.max(...[document.documentElement, ...document.querySelectorAll("main")]
    .map((el) => el.scrollWidth - el.clientWidth)));
  expect(wide, `${what}: sideways scroll`).toBeLessThanOrEqual(0);
  const { violations } = await new AxeBuilder({ page }).include(scope).analyze();
  expect(violations.filter((v) => v.id === "aria-prohibited-attr" || ["serious", "critical"].includes(v.impact ?? ""))
    .map((v) => `${v.id}: ${v.nodes[0]?.target}`), what).toEqual([]);
  if (process.env.STAFF_ROLES_SHOTS) {
    await page.screenshot({ path: `${process.env.STAFF_ROLES_SHOTS}/${what}.png`, fullPage: scope === "main" });
    const matrix = page.getByTestId("roles-cis-matrix");
    if (await matrix.count()) await matrix.screenshot({ path: `${process.env.STAFF_ROLES_SHOTS}/${what}-matrix.png` });
  }
}

for (const theme of ["light", "dark"] as const) {
  for (const [width, height] of [[1440, 900], [390, 844]] as const) {
    test(`both pages are accessible and fit (${theme}, ${width}px)`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      await page.addInitScript((v) => window.localStorage.setItem("cis_theme", v), theme);
      await page.route("**/api/admin/platform/staff-directory/health", (r) => r.fulfill({ status: 200, json: DRIFT }));
      await page.goto("/admin/platform/staff", { waitUntil: "load" });
      await expect(page.getByTestId("staff-row")).toHaveCount(8, { timeout: 20_000 });
      await expect(page.getByTestId("directory-findings")).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.dataset.theme ?? "light")).toBe(theme);
      await expect(page.getByRole("button", { name: "Refresh" })).toBeEnabled();
      await expect(page.getByTestId("role-editor-row-custom_old")).toBeVisible();
      await clean(page, `staff-${theme}-${width}`);
      await page.getByTestId("staff-row").first().click();
      await expect(page.getByTestId("staff-block-record")).toBeVisible();
      await clean(page, `staff-drawer-${theme}-${width}`, "[role=dialog]");
      await page.goto("/admin/platform/roles", { waitUntil: "load" });
      await expect(page.getByTestId("permission-content.read")).toBeVisible({ timeout: 20_000 });
      await clean(page, `roles-${theme}-${width}`);
    });
  }
}

test("staff: the table first, then one quiet health line; drift opens it", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/admin/platform/staff", { waitUntil: "load" });
  await expect(page.getByTestId("staff-row")).toHaveCount(8, { timeout: 20_000 });
  const callout = page.getByTestId("directory-health");
  await expect(callout).toContainText("Directory health: In sync");
  expect((await page.getByTestId("staff-row").first().boundingBox())!.y).toBeLessThan(500);
  expect((await callout.boundingBox())!.y).toBeGreaterThan((await page.getByTestId("staff-row").last().boundingBox())!.y);
  await expect(page.getByTestId("directory-readiness")).toBeHidden();
  await expect(page.getByTestId("directory-health-link")).toHaveCount(0);
  await callout.getByText("Details").click();
  await expect(page.getByTestId("directory-e2e-exceptions")).toContainText("probe@example.com");
  await page.getByTestId("staff-show-disabled").click();
  await expect(page.getByTestId("staff-row")).toHaveCount(9);

  await page.route("**/api/admin/platform/staff-directory/health", (r) => r.fulfill({ status: 200, json: DRIFT }));
  await page.reload({ waitUntil: "load" });
  await expect(page.getByTestId("directory-findings")).toContainText("person-2@example.com: CIS role is content here", { timeout: 20_000 });
  await expect(page.getByTestId("directory-health-link")).toHaveText("Directory health: 1 to check");
});

test("staff: a failed read shows where the table would be", async ({ page }) => {
  await page.route("**/api/admin/platform/staff", (r) => r.fulfill({ status: 500, json: { detail: "Example outage" } }));
  await page.goto("/admin/platform/staff", { waitUntil: "load" });
  const error = page.getByTestId("kit-datatable-error");
  await expect(error).toBeVisible({ timeout: 30_000 });
  expect((await error.boundingBox())!.y).toBeLessThan((await page.getByTestId("directory-health").boundingBox())!.y);
});

test("staff drawer: three blocks and the way to the account's audit trail", async ({ page }) => {
  let asked: URLSearchParams | null = null;
  await page.route("**/api/admin/platform/audit?*", (r) => {
    asked = new URL(r.request().url()).searchParams;
    return r.fulfill({ status: 200, json: { rows: [], next_cursor: null, limit: 50 } });
  });
  await page.goto(`/admin/platform/staff/${id(1)}`, { waitUntil: "load" });
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByRole("heading", { level: 3 })).toHaveText(["Access", "Sign-in", "Record"], { timeout: 20_000 });
  await expect(page.getByTestId("staff-block-access")).toContainText("Administrator");
  await expect(page.getByTestId("staff-block-sign-in")).toContainText("person-1@example.com");
  await drawer.getByRole("link", { name: "See audit trail" }).click();
  await expect(page).toHaveURL(new RegExp(`/admin/platform/audit\\?scope=all&q=${id(1)}`));
  await expect.poll(() => asked?.get("q")).toBe(id(1));
  expect(asked!.get("scope")).toBe("all");
});

test("roles: one matrix by area, in words, with a header that stays and cells that say Yes or No", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/admin/platform/roles", { waitUntil: "load" });
  const matrix = page.getByTestId("roles-cis-matrix");
  await expect(matrix.getByTestId("kit-datatable-group")).toHaveCount(8, { timeout: 20_000 });
  const row = matrix.getByTestId("permission-content.publish");
  await expect(row).toContainText("Publish a tour version");
  await expect(row).toContainText("content.publish");
  await expect(row.getByRole("cell", { name: "Yes", exact: true })).toHaveCount(2);
  await expect(row.getByRole("cell", { name: "No", exact: true })).toHaveCount(8);
  await expect(matrix.getByTestId("permission-zeta.unlabelled")).toContainText("zeta.unlabelled");
  const scroller = matrix.locator("[data-kit-scroll]");
  await scroller.evaluate((el) => { el.scrollIntoView({ block: "center" }); el.scrollTop = el.scrollHeight; });
  await expect(matrix.getByTestId("permission-docs.read")).toBeInViewport();
  await expect(matrix.getByRole("columnheader", { name: "Content Lead" })).toBeInViewport();
  await page.getByTestId("roles-filter").fill("publish a tour");
  await expect(matrix.locator("[data-kit-row]")).toHaveCount(1);
  await page.getByTestId("roles-filter").fill("");
  await expect(page.locator('[data-testid^="role-view-as-"]').first()).toBeVisible();
  await expect(page.getByTestId("role-tabs-save")).toBeVisible();
});

test("roles on a phone: a permission names the roles that hold it", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/admin/platform/roles", { waitUntil: "load" });
  await expect(page.getByTestId("permission-content.publish")).toContainText("Held by: Administrator, Content Lead", { timeout: 20_000 });
});

test("staff for the business owner: she adds with her roles, locks and unlocks, and sees no owner action", async ({ page }) => {
  const viewer = { ...STAFF.viewer, can_add_lock: true, delegate_roles: { cis: ["content", "support"], booking: ["sales"], crm: ["ops"] } };
  const locked = person(9, { is_active: false });
  const admin = person(3, { role: "admin" });
  const lockedAdmin = person(4, { role: "admin", is_active: false });
  await page.route("**/api/admin/platform/staff", (r) => r.fulfill({ status: 200, json: { ...STAFF, viewer } }));
  for (const [n, account] of [[2, PEOPLE[1]], [3, admin], [4, lockedAdmin], [9, locked]] as const) {
    await page.route(`**/api/admin/platform/staff/${id(n)}`, (r) => r.fulfill({ status: 200, json: account }));
  }
  const posted: string[] = [];
  await page.route("**/api/admin/platform/staff/*/disable", (r) => {
    posted.push(new URL(r.request().url()).pathname);
    return r.fulfill({ status: 200, json: { status: "ok", staff: { ...PEOPLE[1], is_active: false } } });
  });

  await page.goto(`/admin/platform/staff/${id(2)}`, { waitUntil: "load" });
  const panel = page.getByTestId("staff-add-lock");
  await expect(panel).toBeVisible({ timeout: 20_000 });
  await clean(page, "business-owner-drawer", "[role=dialog]");
  for (const name of [/sign out/i, /reset sign-in/i, /save roles/i, /business owner/i]) {
    await expect(page.getByRole("dialog").getByRole("button", { name })).toHaveCount(0);
  }
  await page.getByTestId("staff-lock").click();
  await page.getByRole("dialog").last().getByRole("button", { name: "Lock account" }).click();
  await expect.poll(() => posted).toEqual([`/api/admin/platform/staff/${id(2)}/disable`]);

  await page.goto(`/admin/platform/staff/${id(1)}`, { waitUntil: "load" });
  await expect(panel).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId("staff-lock")).toHaveCount(0);   // a platform owner or herself
  await page.goto(`/admin/platform/staff/${id(9)}`, { waitUntil: "load" });
  await expect(page.getByTestId("staff-unlock")).toBeVisible({ timeout: 20_000 });
  await page.getByTestId("staff-unlock").click();   // unlocking gives access back, so it asks first
  await expect(page.getByRole("dialog").last()).toContainText("same roles as before");
  await expect(page.getByRole("dialog").last().getByRole("button", { name: "Unlock account" })).toBeVisible();

  // An administrator who is not a platform owner: she locks, or finishes a lock, and only a platform owner unlocks.
  for (const [n, button] of [[3, "staff-lock"], [4, "staff-lock-again"]] as const) {
    await page.goto(`/admin/platform/staff/${id(n)}`, { waitUntil: "load" });
    await expect(page.getByTestId(button)).toBeVisible({ timeout: 20_000 });
    await expect(page.getByTestId("staff-unlock")).toHaveCount(0);
    await expect(panel).toContainText("only a platform owner can unlock it");
  }
  await page.getByTestId("staff-lock-again").click();
  await expect.poll(() => posted.at(-1)).toBe(`/api/admin/platform/staff/${id(4)}/disable`);

  await page.goto("/admin/platform/staff", { waitUntil: "load" });
  await page.getByRole("button", { name: /add staff/i }).click();
  await expect(page.getByTestId("staff-create-access")).toHaveValue("");   // nobody gets a role by default
  await expect(page.getByRole("dialog").getByRole("button", { name: "Create account" })).toBeDisabled();
  await expect(page.locator("#staff-create-role")).toHaveCount(0);
  await page.getByTestId("staff-create-access").selectOption("custom");
  await expect(page.locator("#staff-create-role option")).toHaveText(["Content Team", "Support"]);
  await clean(page, "business-owner-add", "[role=dialog]");
});
