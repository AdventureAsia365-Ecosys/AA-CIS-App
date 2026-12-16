// tests/e2e/admin-routes/tour-sync.spec.ts
// AA-1428 — the section Tour sync of Platform › Overview › Data coverage and its row on Today, in a real browser as the
// administrator on the stub API. The answers below are invented; the routes are tested on Postgres
// (tests/integration/test_aa1428_tour_sync_run_db.py).

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const check = (id: string, severity: string, state: string, n: number | null, en: string, vi: string, extra = {}) => ({
  id, dataset: "atoms", severity, en, vi, state, n, older: null, example_kind: "tour", examples: [],
  repair: { kind: "route", how: "POST /admin/atoms/atomize", en: "Read the tour's facts.", vi: "Đọc dữ kiện của tour." }, ...extra,
});
const tour = (i: number) => ({ id: `0000000${i}-0000-0000-0000-000000000000`, name: `Velmora canal and Corran Ridge walk ${i}` });
const CHECKS = [
  check("master_equals_version", "must_be_zero", "ok", 0, "The page is not the text of its version.", "Trang không trùng với phiên bản."),
  check("tour_without_atoms", "must_be_zero", "differs", 5, "A tour on sale has no facts read from its text.",
    "Tour đang bán chưa có dữ kiện nào.", { older: 12, examples: [1, 2, 3, 4, 5].map(tour) }),
  check("routes_of_todays_moments", "must_be_zero", "error", null, "A journey is not the one its moments give today.", "Hành trình không khớp."),
  check("photo_on_replaced_tour", "information", "differs", 2, "A photo is still on an older version of a tour.", "Ảnh vẫn ở phiên bản cũ.",
    { example_kind: "photo", examples: [{ id: "abcdef1234", name: null }] }),
];
const RUN = { run_id: "r1", trigger: "after_change", job_id: null, requested_by: null, started_at: "2026-12-17T02:00:00Z",
  finished_at: "2026-12-17T02:01:00Z", status: "failed", queue_open: 0, failing: 1 };
const FAILED = { run: RUN, active_job_id: null, checks: CHECKS,
  closed_with_reason: [{ name: "Corran wave 3", closed_at: "2026-12-16T15:00:00Z", reason: "Two test uploads are left", failing: 1 }] };
const NO_COVERAGE = { status: 503, json: { detail: "not in this test" } };

async function open(page: Page, answer: unknown) {
  await page.route("**/api/admin/data-coverage*", (r) => r.fulfill(NO_COVERAGE));
  await page.route("**/api/admin/tour-sync", (r) => r.fulfill({ status: 200, json: answer }));
  await page.goto("/admin/data-coverage", { waitUntil: "load" });
  return page.getByTestId("tour-sync");
}

test.beforeEach(async ({ context, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  await context.addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
});

for (const [width, height] of [[1440, 900], [390, 844]] as const) {
  test(`what differs comes first, with the tours and the repair (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const panel = await open(page, FAILED);
    await expect(panel.getByTestId("tour-sync-verdict")).toContainText("1 check found a difference", { timeout: 20_000 });
    const kinds = () => panel.locator("[data-kind]").evaluateAll((els) => els.map((e) => e.getAttribute("data-kind")));
    expect(await kinds()).toEqual(["wrong", "unproven", "list"]);
    await expect(panel.getByRole("link", { name: tour(1).name })).toHaveAttribute("href", `/admin/master-content?tour=${tour(1).id}`);
    await expect(panel).toContainText("and 2 more");
    await expect(panel).toContainText("+ 12 on tours with an older text");
    await expect(panel).toContainText("Read the tour's facts.");
    await expect(panel.getByTestId("tour-sync-overrides")).toContainText("Corran wave 3: Two test uploads are left");
    await panel.getByRole("button", { name: "Show all 4 checks" }).click();
    expect(await kinds()).toEqual(["wrong", "unproven", "list", "fine"]);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(wide).toBeLessThanOrEqual(0);
    const { violations } = await new AxeBuilder({ page }).include('[data-testid="tour-sync"]').analyze();
    expect(violations.filter((v) => ["serious", "critical"].includes(v.impact ?? "")).map((v) => `${v.id}: ${v.nodes[0]?.target}`)).toEqual([]);
    if (process.env.TOUR_SYNC_SHOTS) await panel.screenshot({ path: `${process.env.TOUR_SYNC_SHOTS}/tour-sync-${width}.png` });
  });
}

test("Vietnamese: every word of the section, on a phone", async ({ page, context, baseURL }) => {
  await context.addCookies([{ name: "cis_lang", value: "vi", url: baseURL ?? "http://localhost:3001", sameSite: "Lax" }]);
  await page.setViewportSize({ width: 390, height: 844 });
  const panel = await open(page, FAILED);
  await expect(panel).toContainText("1 phép kiểm thấy sai lệch", { timeout: 20_000 });
  await expect(panel).toContainText("Tour đang bán chưa có dữ kiện nào.");
  await expect(panel).toContainText("Đọc dữ kiện của tour.");
  await expect(panel).not.toContainText("How to put it right");
  if (process.env.TOUR_SYNC_SHOTS) await panel.screenshot({ path: `${process.env.TOUR_SYNC_SHOTS}/tour-sync-vi-390.png` });
});

test("a run that proves nothing says why, and Check now queues one", async ({ page }) => {
  let posted = 0;
  await page.route("**/api/admin/tour-sync/run", (r) => { posted += 1; return r.fulfill({ status: 200, json: { job_id: "j1", created: true } }); });
  const panel = await open(page, { run: { ...RUN, status: "not_ready", queue_open: 3, failing: 0 }, active_job_id: null, checks: CHECKS.slice(0, 1) });
  await expect(panel).toContainText("3 tour jobs were still running", { timeout: 20_000 });
  await expect(panel).toContainText("Nothing differs.");
  await panel.getByRole("button", { name: "Check now" }).click();
  await expect(page.getByText("The check is in the queue.")).toBeVisible();
  expect(posted).toBe(1);
});

test("before the first run the section says so; a failed read can be tried again", async ({ page }) => {
  const panel = await open(page, { run: null, active_job_id: "j1", checks: CHECKS.map((c) => ({ ...c, state: "not_run", n: null })) });
  await expect(panel).toContainText("Not checked yet", { timeout: 20_000 });
  await expect(panel.getByRole("button", { name: "Checking…" })).toBeDisabled();
  await page.unroute("**/api/admin/tour-sync");
  await page.route("**/api/admin/tour-sync", (r) => r.fulfill({ status: 503, json: { detail: "the tour sync check needs migration 552" } }));
  await page.reload();
  await expect(panel).toContainText("migration 552", { timeout: 30_000 });
});

test("Today's row opens the section", async ({ page }) => {
  await page.route("**/api/admin/my-work/summary*", (r) => r.fulfill({ status: 200, json: { role: "admin", tiles: [],
    generated_at: "2026-12-17T03:00:00Z", viewer: { is_business_owner: false }, deploy_hold: null, alerts: null,
    tour_sync: { count: 2, oldest_at: "2026-12-16T20:00:00Z", href: "/admin/data-coverage#tour-sync" } } }));
  await page.route("**/api/admin/data-coverage*", (r) => r.fulfill(NO_COVERAGE));
  await page.route("**/api/admin/tour-sync", (r) => r.fulfill({ status: 200, json: FAILED }));
  await page.goto("/admin/today", { waitUntil: "load" });
  await expect(page.getByTestId("today-list")).toContainText("Tour data out of step with the tours", { timeout: 20_000 });
  await page.getByTestId("kit-needs-action-tour_sync").click();
  await expect(page).toHaveURL(/\/admin\/data-coverage#tour-sync$/);
  await expect(page.getByTestId("tour-sync")).toBeInViewport({ timeout: 20_000 });
});
