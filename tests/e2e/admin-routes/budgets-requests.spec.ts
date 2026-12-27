// tests/e2e/admin-routes/budgets-requests.spec.ts
// AA-1238 — AI gateway › Budgets asks its API a bounded number of times, also while a read fails: the central caps table
// used to read the spend controls again in every row, and each failed read drew new rows, which asked again without end.
// A real browser as the administrator on the stub API; every answer below is invented.

import { expect, test, type Page } from "@playwright/test";

const AT = "2026-12-02T08:00:00Z";
const central = (scope: string, scope_kind: string, target: string | null) => ({
  provider: "all", scope, scope_kind, target, per_run_usd: 3, per_day_usd: 5, per_month_usd: 50, hard_stop: true,
  alert_pct: 80, updated_at: AT, updated_by: "person-1@example.com", spent_today_usd: 0, spent_month_usd: 0, used_pct: 0,
  state: "ok",
});
const BUDGETS = {
  generated_at: AT, day_start: AT, month_start: AT, providers: ["openai"], tenant_ready: true, coverage: [], errors: [],
  spent_today_usd: {}, call_sites: [],
  tiers: { provider: [], job: [], connection: [], tenant: [],
    central: [central("app:cis", "app", "cis"), central("eval", "eval", null), central("adhoc", "adhoc", null)] },
};
/** One setting that is the per-run cap of the eval scope. */
const CONTROLS = {
  settings: [{ key: "cis.example.eval_cap", label: "Example cap", description: "", value_type: "float", unit: "USD",
    allowed_values: null, min_value: 0, max_value: 50, default_value: 7, value: 7, source: "default", version: null,
    href: "/admin/platform/settings?key=cis.example.eval_cap" }],
  run_cap_scopes: { eval: "cis.example.eval_cap" }, missing: [], errors: [], settings_href: "/admin/platform/settings",
  connection_cap_mode: "fails_over", anomaly: { mode: "off", policy: null, apps: [] },
};
const READ = "ai-gateway/spend-controls";
const ACCESS = "ai-gateway/access";
/** How long the page is watched, and the most reads of one path in that time: far below one refresh interval (120 s),
 *  so a page that is not looping asks once or twice (a second reader that mounts late may ask again). */
const WATCH_MS = 4_000;
const MOST_READS = 3;

/** `controls`: the answer of the spend controls read (none: it fails). The access read always fails. */
async function open(page: Page, base: string, controls?: object): Promise<Record<string, number>> {
  await page.context().addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url: base, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url: base, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url: base, sameSite: "Lax" },
  ]);
  const asked: Record<string, number> = { [READ]: 0, [ACCESS]: 0 };
  await page.route("**/api/admin/**", (r) => {
    const path = new URL(r.request().url()).pathname.split("/api/admin/")[1];
    if (path in asked) {
      asked[path] += 1;
      if (path === READ && controls) return r.fulfill({ status: 200, json: controls });
      return r.fulfill({ status: 503, json: { detail: "invented outage" } });
    }
    return path === "ai-gateway/budgets" ? r.fulfill({ status: 200, json: BUDGETS }) : r.fallback();
  });
  await page.goto("/admin/ai-gateway?tab=budgets");
  await expect(page.getByTestId("ai-gateway-budgets-ready")).toBeVisible();
  return asked;
}

test("a failing read is not asked again and again", async ({ page, baseURL }) => {
  const asked = await open(page, baseURL!);
  await page.waitForTimeout(WATCH_MS);
  expect(asked[READ]).toBeGreaterThan(0);
  expect(asked[READ]).toBeLessThanOrEqual(MOST_READS);
  expect(asked[ACCESS]).toBeLessThanOrEqual(MOST_READS);
  // The section says that it failed; the rows stay usable: the row's own per-run amount shows, and the editor opens.
  await expect(page.getByTestId("ai-gateway-spend-controls").getByText(/invented outage/)).toBeVisible();
  const table = page.getByTestId("ai-gateway-budgets-central-tier");
  await expect(table.getByText("3.00 USD").first()).toBeVisible();
  await page.getByTestId("central-edit-app:cis").click();
  await expect(page.getByTestId("central-per-day")).toHaveValue("5");
});

test("a central cap whose per-run cap is a setting shows the setting", async ({ page, baseURL }) => {
  const asked = await open(page, baseURL!, CONTROLS);
  const link = page.getByTestId("ai-gateway-budgets-central-tier").locator(`a[href="${CONTROLS.settings[0].href}"]`);
  await expect(link).toHaveCount(1);
  const row = link.locator("xpath=ancestor::tr");
  await expect(row).toContainText("Eval runs");
  await expect(row).not.toContainText("3.00 USD");
  await page.waitForTimeout(WATCH_MS);
  expect(asked[READ]).toBeLessThanOrEqual(MOST_READS);
});
