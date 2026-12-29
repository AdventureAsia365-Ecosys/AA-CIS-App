// tests/e2e/admin-routes/alerts-audit.spec.ts
// AA-1311 — Platform › Alerts opens on what fires now and Platform › Audit log opens on Changes. A real browser as the
// administrator on the stub API; every answer below is invented. The API rules are tested in
// tests/unit/test_aa884_platform_audit.py, tests/integration/test_aa884_audit_rows.py and tests/unit/test_aa1171_*.py.

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const alert = (over: Record<string, unknown>) => ({
  id: "cw:x", name: "aa-test-x", app: "cis", app_label: "CIS", component: "api", type: "metric", source: "cloudwatch",
  severity: "ticket", mutable: true, condition: "AWS/Test/Errors Sum > 5 per 5 min, 1 period(s)", threshold: "5",
  threshold_source: "Terraform (AA-CIS-Infra)", editable_via: "terraform", edit_href: "https://github.com/search?q=x",
  channel: ["alerts topic (ALARM + OK)"], runbook: "https://github.com/example/runbooks/x.md", owner_role: "tech lead",
  state: "OK", state_since: "2026-12-01T00:00:00Z", last_alert_at: null, account_id: null, freshness: null,
  coverage_gap: null, description: "Errors are above the limit.", open_href: "https://console.example.com/x", ...over,
});
const ROWS = [
  alert({ id: "check:cis:queue", name: "queue_waits", type: "in_app_check", source: "cis", state: "ALARM", state_since: null,
    last_alert_at: "2026-12-20T03:00:00Z", condition: "Jobs are waiting too long", description: "Look at the oldest waiting job.",
    runbook: null, channel: ["admin bell", "alerts topic e-mail (once per check and UTC day)"], open_href: "/admin/job-runner",
    coverage_gap: "Runs in the API process." }),
  alert({ id: "cw:api", name: "aa-test-api-no-healthy-task-with-a-long-name-for-the-table", severity: "page", state: "ALARM",
    description: "The API has no healthy task. Check the last deploy, then roll back." }),
  alert({ id: "cw:untagged", name: "aa-test-untagged", severity: null, coverage_gap: "No Severity tag." }),
  ...Array.from({ length: 30 }, (_, i) => alert({ id: `cw:quiet-${i}`, name: `aa-test-quiet-${i}`, app: "booking", app_label: "Booking" })),
];
const SOURCE_OK = { status: "ok", as_of: "2026-12-20T04:00:00Z" };
const CATALOGUE = {
  as_of: "2026-12-20T04:00:00Z", environment: "dev",
  summary: { total: ROWS.length, by_type: {}, by_app: {}, by_severity: { page: 1, ticket: 31, untagged: 1 }, firing: 2,
    firing_by_app: {}, page_firing: 1, gaps: 1 },
  freshness: { aws: SOURCE_OK, cis: SOURCE_OK, booking: SOURCE_OK, crm: SOURCE_OK, budgets: SOURCE_OK },
  rows: ROWS, gaps: [{ key: "k", text: "No outside check calls the public sites." }],
};
const recipient = { id: "r-1", email: "on-call@example.com", note: null, status: "confirmed", topic: "alerts", removed_reason: null,
  has_subscription: true, created_at: null, created_by: null, confirmed_at: null, removed_at: null, removed_by: null,
  last_confirmation_sent_at: null, last_seen_state: "confirmed", last_reconciled_at: null, resend_available_at: null };
const recipients = (canWrite: boolean) => ({
  configured: true, topic_name: "test-alerts", topics: ["alerts"], bootstrap: null, ops_fallback_email: null,
  ops_mail_configured: true, recipients: [recipient], unmanaged: [], leaving: [], history: [],
  limits: { max_active: 7, active: 1, adds_left_today: 3, max_note: 80 }, reconciled_at: null, reconcile_error: null,
  viewer: { auth: "cognito", can_write: canWrite, read_only: !canWrite },
});

const TENANT = "00000000-0000-4000-8000-000000000001";
const event = (n: number, over: Record<string, unknown>) => ({
  id: `00000000-0000-4000-8000-0000000001${String(n).padStart(2, "0")}`, created_at: "2026-12-20T04:00:00Z", tenant_id: null,
  actor: "admin:x", actor_type: null, actor_name: "Mai Example", actor_email: null, action: "settings.value_approved",
  resource_type: "setting", resource_id: "cis.ops.alert_recipients_max", http_method: null, route: null, status: null,
  details: {}, chain_seq: n, row_hash: "h", ...over,
});
const CHANGES = [event(3, {}), event(2, { action: "brand.new_event", resource_type: "gadget", resource_id: "g-1" }),
  event(1, { action: "tenant.plan_changed", resource_type: "tenant", resource_id: TENANT, tenant_id: TENANT })];
const REQUEST = event(4, { action: "staff.request", actor_type: "staff", resource_type: "http_route", resource_id: "/admin/x",
  http_method: "POST", route: "/admin/x", status: 200 });
const VERIFY = { checked: 4, ok: true, first_bad_seq: null, problem: null, last_seq: 4, from_seq: null, pre_chain_rows: 0,
  unchained_after_genesis: 0, unchained_after_genesis_ids: [], chain_boundary: null, verified_at: "2026-12-20T04:00:00Z", _cached: false };

let auditCalls: URLSearchParams[] = [];

test.beforeEach(async ({ context, page, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  auditCalls = [];
  await context.addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
  await page.route("**/api/admin/platform/alerts/catalogue", (r) => r.fulfill({ status: 200, json: CATALOGUE }));
  await page.route("**/api/admin/platform/alert-recipients", (r) => r.fulfill({ status: 200, json: recipients(true) }));
  await page.route("**/api/admin/platform/audit/verify", (r) => r.fulfill({ status: 200, json: VERIFY }));
  await page.route("**/api/admin/platform/audit?*", (r) => {
    const q = new URL(r.request().url()).searchParams;
    auditCalls.push(q);
    const rows = q.get("cursor") ? [event(0, { action: "staff.created", resource_type: "admin_user", resource_id: TENANT })]
      : q.get("view") === "all" ? [REQUEST, ...CHANGES] : CHANGES;
    return r.fulfill({ status: 200, json: { rows, next_cursor: q.get("cursor") ? null : "next-1", limit: Number(q.get("limit")) } });
  });
});

async function clean(page: Page, what: string) {
  // Refresh fades back in when the reads end: axe would measure the half-faded text.
  await expect(page.getByRole("button", { name: "Refresh" })).toBeEnabled();
  await page.evaluate(() => Promise.all(document.getAnimations().filter((a) => a.effect?.getTiming().iterations !== Infinity)
    .map((a) => a.finished.catch(() => null))));
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide, `${what}: sideways scroll`).toBeLessThanOrEqual(0);
  const { violations } = await new AxeBuilder({ page }).include("main").analyze();
  expect(violations.filter((v) => ["serious", "critical"].includes(v.impact ?? "")).map((v) => `${v.id}: ${v.nodes[0]?.target}`), what)
    .toEqual([]);
  if (process.env.ALERTS_AUDIT_SHOTS) {
    await page.screenshot({ path: `${process.env.ALERTS_AUDIT_SHOTS}/${what}.png`, fullPage: true });
  }
}

for (const theme of ["light", "dark"] as const) {
  for (const [width, height] of [[1440, 900], [390, 844]] as const) {
    test(`both pages are accessible and fit (${theme}, ${width}px)`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      await page.addInitScript((v) => window.localStorage.setItem("cis_theme", v), theme);
      await page.goto("/admin/platform/alerts", { waitUntil: "load" });
      await expect(page.getByTestId("alert-firing")).toHaveCount(2, { timeout: 20_000 });
      expect(await page.evaluate(() => document.documentElement.dataset.theme ?? "light")).toBe(theme);
      await clean(page, `alerts-${theme}-${width}`);
      await page.goto("/admin/platform/audit", { waitUntil: "load" });
      await expect(page.getByText("Setting change approved").first()).toBeVisible({ timeout: 20_000 });
      await clean(page, `audit-${theme}-${width}`);
    });
  }
}

test("alerts open on what fires now; the cause and the next step are one click away", async ({ page }) => {
  await page.goto("/admin/platform/alerts", { waitUntil: "load" });
  const cards = page.getByTestId("alert-firing");
  await expect(cards).toHaveCount(2, { timeout: 20_000 });
  await expect(cards.first()).toContainText("The API has no healthy task.");
  await expect(cards.first()).toContainText("Check the last deploy, then roll back.");
  await expect(cards.first()).toContainText("on-call@example.com");
  await expect(cards.first()).toContainText(/Firing for .+, since/);
  await expect(cards.first().getByTestId("alert-runbook")).toHaveAttribute("href", "https://github.com/example/runbooks/x.md");
  await expect(cards.first().getByTestId("alert-open")).toHaveAttribute("href", "https://console.example.com/x");
  await expect(cards.last()).toContainText("Look at the oldest waiting job.");
  await expect(cards.last()).toContainText("No runbook yet");
  await expect(cards.last().getByTestId("alert-open")).toHaveAttribute("href", "/admin/job-runner");
  await cards.last().getByRole("button", { name: /Details/ }).click();
  await expect(page.getByTestId("alert-details")).toContainText("Runs in the API process.");
  await expect(page).toHaveURL(/alert=check/);
});

test("the table has six columns and low rows; chips, search and filters live in the URL", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/admin/platform/alerts", { waitUntil: "load" });
  const row = page.getByTestId("alerts-row-cw:api");
  await expect(row).toBeVisible({ timeout: 20_000 });
  await expect(page.locator("table thead th")).toHaveCount(6);
  expect((await row.boundingBox())!.height).toBeLessThanOrEqual(52);
  const state = (await row.getByText("Firing", { exact: true }).boundingBox())!;
  const table = (await page.locator("[data-testid=kit-datatable-scroll], table").first().boundingBox())!;
  expect(state.x + state.width).toBeLessThanOrEqual(table.x + table.width);
  const chips = page.getByTestId("alerts-quick");
  await expect(chips.getByRole("radio", { name: /All/ })).toHaveAttribute("aria-checked", "true");
  await chips.getByRole("radio", { name: /Set-up gaps/ }).click();
  await expect(page).toHaveURL(/gaps=1/);
  await expect(page.locator("[data-kit-row]")).toHaveCount(1);
  await chips.getByRole("radio", { name: /Firing now/ }).click();
  await expect(page).toHaveURL(/state=firing/);
  await expect(page).not.toHaveURL(/gaps=1/);
  await expect(page.locator("[data-kit-row]")).toHaveCount(2);
  await page.getByRole("searchbox").fill("queue");
  await expect(page).toHaveURL(/q=queue/);
  await page.reload({ waitUntil: "load" });
  await expect(page.locator("[data-kit-row]")).toHaveCount(1, { timeout: 20_000 });
  await expect(page.getByTestId("alert-firing"), "a filter never hides what fires now").toHaveCount(2);
});

test("nothing firing is said only when every source answered", async ({ page }) => {
  const quiet = { ...CATALOGUE, rows: ROWS.filter((r) => r.state !== "ALARM") };
  await page.route("**/api/admin/platform/alerts/catalogue", (r) => r.fulfill({ status: 200, json: quiet }));
  await page.goto("/admin/platform/alerts", { waitUntil: "load" });
  await expect(page.getByTestId("alerts-quiet")).toContainText("Nothing is firing", { timeout: 20_000 });
  await page.route("**/api/admin/platform/alerts/catalogue", (r) => r.fulfill({ status: 200,
    json: { ...quiet, freshness: { ...CATALOGUE.freshness, aws: { status: "unavailable", reason: "aws_error" } } } }));
  await page.reload({ waitUntil: "load" });
  await expect(page.getByTestId("alerts-incomplete")).toContainText("AWS alarms and rules", { timeout: 20_000 });
  await expect(page.getByTestId("alerts-quiet")).toHaveCount(0);
});

test("a read-only session has no Add or Send test button; the cap is the API's", async ({ page }) => {
  await page.goto("/admin/platform/alerts?tab=recipients", { waitUntil: "load" });
  const ready = page.getByTestId("alert-recipients-ready");
  await expect(ready).toContainText("on-call@example.com", { timeout: 20_000 });
  await expect(ready).toContainText("7");
  await expect(page.getByRole("button", { name: /Add recipient/ })).toBeVisible();
  await page.route("**/api/admin/platform/alert-recipients", (r) => r.fulfill({ status: 200, json: recipients(false) }));
  await page.reload({ waitUntil: "load" });
  await expect(ready).toContainText("on-call@example.com", { timeout: 20_000 });
  await expect(page.getByRole("button", { name: /Add recipient|Send test/ })).toHaveCount(0);
});

test("the audit log opens on changes in words; everything is one click; filters and paging ask the server", async ({ page }) => {
  await page.goto("/admin/platform/audit", { waitUntil: "load" });
  await expect(page.getByText("Setting change approved")).toBeVisible({ timeout: 20_000 });
  expect(auditCalls[0].get("view")).toBe("changes");
  await expect(page.getByText("brand.new_event")).toBeVisible();
  await expect(page.getByText("Request from a staff page")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "cis.ops.alert_recipients_max" }))
    .toHaveAttribute("href", "/admin/platform/settings?app=cis&key=cis.ops.alert_recipients_max");
  await expect(page.locator(`a[href="/admin/tenants/${TENANT}"]`)).toBeVisible();
  await page.getByTestId("platform-audit-more").getByRole("button").click();
  await expect(page.getByText("Staff account created")).toBeVisible();
  expect(auditCalls.at(-1)!.get("cursor")).toBe("next-1");
  await page.getByTestId("platform-audit-view").getByRole("radio", { name: "Everything" }).click();
  await expect(page.getByText("Request from a staff page")).toBeVisible();
  await expect(page).toHaveURL(/view=all/);
  await page.getByRole("searchbox").fill("mai");
  await expect.poll(() => auditCalls.at(-1)!.get("q")).toBe("mai");
  await page.getByRole("combobox", { name: "Area" }).selectOption("tenant.");
  await expect.poll(() => auditCalls.at(-1)!.get("action")).toBe("tenant.");
  await expect(page).toHaveURL(/action=tenant/);   // the list asks before the URL has moved (AA-1243)
  await page.reload({ waitUntil: "load" });
  await expect(page.getByText("Request from a staff page")).toBeVisible({ timeout: 20_000 });
  expect(Object.fromEntries(auditCalls.at(-1)!)).toMatchObject({ view: "all", q: "mai", action: "tenant.", scope: "staff" });
});
