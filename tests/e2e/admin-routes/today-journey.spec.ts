// tests/e2e/admin-routes/today-journey.spec.ts
// AA-1254 Done-when (journey T1 of the S300 UI audit, tech lead): "one number on every surface, 3 clicks after sign-in".
// The S300 walk found four different "needs you" numbers (My work 1, status page 6, Alerts 5, bell 7) that did not
// link to each other, and 11 clicks for the morning check. This script walks the same check on Today:
//
//   sign-in lands on Today (0 clicks; the sign-in keeps the requested page, lib/cognitoRoutes.ts)
//   click 1: Today's platform row -> the Ecosystem status page: its headline "N things need you" is the N Today showed
//            (Today reads the page's own answer, lib/openItems.ts platformRows)
//   click 2: the bell: its unread badge is the count of Today's "Unread alerts" row (same scope on the backend)
//   click 3: the bell's "View all" -> every alert, the same unread rows
//
// It fails when a surface shows another number for the same thing or the walk needs a fourth click. Same project and
// setup as admin-routes.spec.ts (the runner's own `next start` against stub-api.mjs, the unsigned stand-in administrator
// session; the stub answers the status page from fixtures/overview-status.json). The Today summary and the bell are
// answered in the browser from the fixtures below (invented values only).

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { verdictWithoutDrills, type Verdict } from "../../../frontend/lib/opsStatus";

const STAND_IN_TOKEN = "admin-route-check-stand-in";
const MAX_CLICKS = 3;
const UNREAD = 3;
const AT = "2026-12-01T02:00:00Z";

// The status page's answer the stub serves: the number its headline shows (drill items hidden by default).
const STATUS = JSON.parse(readFileSync(join(__dirname, "fixtures", "overview-status.json"), "utf-8"));
const PLATFORM_OPEN = verdictWithoutDrills(STATUS.verdict as Verdict).open;

const SUMMARY = {
  role: "admin", generated_at: AT, contract: "open_items.v1", viewer: { is_business_owner: false },
  deploy_hold: { state: "clear", reasons: [], open_waves: 0, active_jobs: 0 },
  alerts: { count: UNREAD, oldest_at: AT, href: "/admin/notifications?unread=1" },
  tiles: [
    { key: "review_waiting", capability: "review.act", group: "approve", counts_toward_total: true,
      filter: { policy: "none" }, available: true, count: 2, oldest_at: AT, band: "decide",
      href: "/admin/review?policy=none", items: [] },
    // the backend's narrower platform tile: Today leaves it off and shows the status page's own rows instead
    { key: "ops_open_problems", capability: "ops.write", group: "platform", counts_toward_total: true, filter: {},
      available: true, count: 7, oldest_at: AT, band: "do", href: "/admin/overview", items: [] },
  ],
};

const NOTIFS = {
  items: Array.from({ length: UNREAD }, (_, i) => ({
    id: i + 1, event_type: "platform.ops_check.job_long", title: `Job running too long (${i + 1})`, message: "",
    entity_type: "job", entity_id: `j-${i}`, is_read: false, created_at: AT, href: "/admin/jobs",
  })),
};

test.beforeEach(async ({ context, baseURL, page }) => {
  const url = baseURL ?? "http://localhost:3001";
  await context.addCookies([
    { name: "cis_admin_token", value: STAND_IN_TOKEN, url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
  await page.route("**/api/admin/my-work/summary*", (r) => r.fulfill({ status: 200, json: SUMMARY }));
  await page.route("**/api/admin/notifications/count", (r) => r.fulfill({ status: 200, json: { unread: UNREAD } }));
  await page.route("**/api/admin/notifications?*", (r) => r.fulfill({ status: 200, json: NOTIFS }));
});

/** The number a set of Today rows stands for: a queue row its count pill, an item row one. */
async function rowsTotal(page: Page, prefix: string): Promise<number> {
  return page.locator(`[data-testid^="kit-needs-row-${prefix}"]`).evaluateAll((rows) => rows.reduce((n, el) => {
    if (el.getAttribute("data-kit-needs-row") === "item") return n + 1;
    return n + Number((el.firstElementChild?.textContent ?? "0").trim());
  }, 0));
}

test("tech lead morning check: one number on every surface, at most three clicks after sign-in", async ({ page }) => {
  expect(PLATFORM_OPEN, "the fixture has something open").toBeGreaterThan(0);
  let clicks = 0;
  const click = async (selector: string) => { clicks += 1; await page.locator(selector).first().click(); };

  // after sign-in: the landing page is Today (the bare /admin a sign-in callback falls back to)
  await page.goto("/admin", { waitUntil: "load" });
  await expect(page).toHaveURL(/\/admin\/today(\?|$)/);
  await expect(page.getByTestId("today-ready")).toBeAttached({ timeout: 20_000 });
  await expect(page.getByTestId("kit-needs-source-platform")).toHaveAttribute("data-kit-needs-source", "ok",
    { timeout: 20_000 });

  // one platform number: the status page's own, and not the backend's narrower tile
  await expect(page.getByTestId("kit-needs-row-ops_open_problems")).toHaveCount(0);
  expect(await rowsTotal(page, "platform")).toBe(PLATFORM_OPEN);
  // the alerts row and the bell badge
  await expect(page.getByTestId("kit-needs-row-alerts_unread")).toContainText(String(UNREAD));
  await expect(page.getByTestId("bell-unread")).toHaveText(String(UNREAD));

  // click 1: the platform row opens the status page, whose headline says the same number
  await click('[data-testid^="kit-needs-action-platform"]');
  await page.waitForURL(/\/admin\/overview(\?|$)/, { timeout: 20_000 });
  const things = PLATFORM_OPEN === 1 ? "1 thing needs you" : `${PLATFORM_OPEN} things need you`;
  await expect(page.getByTestId("status-verdict-title")).toContainText(things, { timeout: 20_000 });

  // click 2: the bell, same unread count
  await expect(page.getByTestId("bell-unread")).toHaveText(String(UNREAD));
  await click('[data-testid="bell-toggle"]');
  await expect(page.getByTestId("bell-panel")).toBeVisible();
  await expect(page.getByTestId("bell-open-today")).toHaveAttribute("href", "/admin/today");

  // click 3: View all lists the same unread alerts
  await click('[data-testid="bell-view-all"]');
  await page.waitForURL(/\/admin\/notifications(\?|$)/);
  await expect(page.locator('[data-testid="notification-row"][data-read="0"]')).toHaveCount(UNREAD);

  expect(clicks).toBeLessThanOrEqual(MAX_CLICKS);
});
