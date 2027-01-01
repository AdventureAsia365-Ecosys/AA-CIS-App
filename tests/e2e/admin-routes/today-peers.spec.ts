// tests/e2e/admin-routes/today-peers.spec.ts
// AA-1390 (root ADR 0025 decision 6) — what waits for the person in Booking, on Today and beside Booking in the
// sidebar's Apps list. For each state of GET /admin/today/peers: the rows, the source that did not answer, and "All
// clear" only when Booking answered with nothing waiting; the sidebar number equals Today's Booking total, "–" when it
// is not known, nothing when the person has no Booking; no other page asks; a late answer moves nothing on the page.
//
// Same project and setup as admin-routes.spec.ts (the runner's own `next start` against stub-api.mjs, the unsigned
// stand-in session). The Today summary and the peers answer come from the fixtures below (invented numbers).

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";

const STAND_IN_TOKEN = "admin-route-check-stand-in";
const AT = "2026-12-08T01:12:00Z";
const BOOKING = "https://booking.lumiguides.it.com";

const SUMMARY = {
  role: "admin", generated_at: AT, contract: "open_items.v1", viewer: { is_business_owner: false }, tiles: [],
};
// The status page with nothing open, so only CIS and Booking decide whether the list says "All clear".
const FIXTURE = JSON.parse(readFileSync(join(__dirname, "fixtures", "overview-status.json"), "utf-8"));
const CALM = { ...FIXTURE, verdict: { ...FIXTURE.verdict, status: "ok", open: 0, attention: [], unknown: [] } };
const queue = (key: string, band: string, counted: number | null) =>
  ({ key, band, counted, late: null, due_today: null, available: counted !== null });
const WAITING = [queue("supplier_bills_to_approve", "decide", 3), queue("trip_checks_overdue", "late", 2),
  queue("stop_sales_to_review", "decide", 0), queue("contracts_ending_soon", "watch", 7)];

interface Answer { state: string; queues?: ReturnType<typeof queue>[]; checked?: boolean }

const peers = ({ state, queues = [], checked }: Answer) => ({
  peers: [
    { app: "booking", state, checked_at: checked ?? ["ok", "partial", "stale"].includes(state) ? AT : null, age_s: 4, queues },
    { app: "partner", state: "none", checked_at: null, age_s: null, queues: [] },
  ],
});

async function open(page: Page, baseURL: string | undefined, answer: Answer | "fails", o: { lang?: string; path?: string; until?: Promise<void> } = {}) {
  const url = baseURL ?? "http://localhost:3001";
  await page.context().addCookies([
    { name: "cis_admin_token", value: STAND_IN_TOKEN, url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
    ...(o.lang ? [{ name: "cis_lang", value: o.lang, url, sameSite: "Lax" as const }] : []),
  ]);
  const asked: string[] = [];
  await page.route("**/api/admin/my-work/summary*", (r) => r.fulfill({ status: 200, json: SUMMARY }));
  await page.route("**/api/admin/overview/status*", (r) => r.fulfill({ status: 200, json: CALM }));
  await page.route("**/api/admin/today/peers*", async (r) => {
    asked.push(r.request().url());
    await o.until;
    return answer === "fails"
      ? r.fulfill({ status: 503, json: { detail: "stub" } })
      : r.fulfill({ status: 200, json: peers(answer) });
  });
  await page.goto(o.path ?? "/admin/today");
  return asked;
}

const count = (page: Page) => page.getByTestId("sidebar-app-count-booking");
const list = (page: Page) => page.getByTestId("today-list");

test("ok: the rows by name with their number, in a new tab, and the same total in the sidebar", async ({ page, baseURL }) => {
  const asked = await open(page, baseURL, { state: "ok", queues: WAITING });
  await expect(list(page)).toContainText("Booking: Supplier bills to approve");
  await expect(list(page)).toContainText("Booking: Trip checks overdue: yours");
  await expect(list(page)).not.toContainText("Stop-sales to review");
  await expect(list(page)).not.toContainText("All clear");
  const link = list(page).locator(`a[href="${BOOKING}/billing?bill_status=received&approvable=me"]`).first();
  await expect(link).toHaveAttribute("target", "_blank");
  await expect(count(page)).toHaveText("5");
  await expect(page.getByTestId("sidebar-app-booking")).toHaveAccessibleName(/Booking.*5 waiting for you/);
  expect(asked).toHaveLength(1);
});

test("nothing waiting in a fresh answer: all clear and 0", async ({ page, baseURL }) => {
  await open(page, baseURL, { state: "ok", queues: [queue("my_open_cases", "do", 0)] });
  await expect(list(page)).toContainText("All clear");
  await expect(count(page)).toHaveText("0");
});

test("partial: the queue without a number says so, and the sidebar knows no total", async ({ page, baseURL }) => {
  await open(page, baseURL, { state: "partial", queues: [...WAITING, queue("supplier_bills_to_pay", "decide", null)] });
  await expect(list(page)).toContainText("Booking: Supplier bills to pay");
  await expect(count(page)).toHaveText("–");
  await expect(page.getByTestId("sidebar-app-booking")).toHaveAccessibleName(/number waiting: not known/);
});

test("stale: the last rows stay, Booking is named, no all clear", async ({ page, baseURL }) => {
  await open(page, baseURL, { state: "stale", queues: WAITING });
  await expect(list(page)).toContainText("Booking: Supplier bills to approve");
  await expect(list(page).getByRole("button", { name: /retry/i }).first()).toBeVisible();
  await expect(count(page)).toHaveText("–");
});

for (const state of ["unavailable", "rate_limited", "fails"] as const) {
  test(`${state}: Booking did not answer, with its Retry, never an all clear`, async ({ page, baseURL }) => {
    const asked = await open(page, baseURL, state === "fails" ? "fails" : { state });
    const retry = list(page).getByRole("button", { name: /retry/i }).first();
    await expect(retry).toBeVisible();
    await expect(list(page)).toContainText("Booking");
    await expect(list(page)).not.toContainText("All clear");
    await expect(count(page)).toHaveText("–");
    await retry.click();
    await expect.poll(() => asked.length).toBeGreaterThan(1);
  });
}

for (const [state, en, vi] of [
  ["link_required", "Booking: link your account", "Booking: cần liên kết tài khoản"],
  ["mfa_required", "Booking: use 2-step sign-in", "Booking: cần xác thực 2 bước"],
  ["view_as", "Booking: no count in this view", "Booking: không đếm khi xem thử"],
] as const) {
  test(`${state}: one row that says why, in English and Vietnamese`, async ({ page, baseURL }) => {
    await open(page, baseURL, { state });
    await expect(list(page)).toContainText(en);
    await expect(list(page)).not.toContainText("All clear");
    await expect(count(page)).toHaveText("–");
    await page.context().addCookies([{ name: "cis_lang", value: "vi", url: baseURL ?? "http://localhost:3001", sameSite: "Lax" }]);
    await page.reload();
    await expect(list(page)).toContainText(vi);
  });
}

for (const state of ["none", "disabled"]) {
  test(`${state}: Booking is not mentioned and has no number`, async ({ page, baseURL }) => {
    await open(page, baseURL, { state });
    await expect(list(page)).toContainText("All clear");
    await expect(list(page)).not.toContainText("Booking");
    await expect(page.getByTestId("sidebar-app-booking")).toBeVisible();
    await expect(count(page)).toHaveCount(0);
  });
}

test("no other page asks: the sidebar has no number before Today did, and keeps Today's after", async ({ page, baseURL }) => {
  const asked = await open(page, baseURL, { state: "ok", queues: WAITING }, { path: "/admin/review" });
  await expect(page.getByTestId("sidebar-app-booking")).toBeVisible();
  await page.waitForTimeout(1_500);
  expect(asked).toHaveLength(0);
  await expect(count(page)).toHaveCount(0);
  await page.getByTestId("sidebar-logo").click();
  await expect(count(page)).toHaveText("5");
  await page.goBack();   // a client-side navigation: the tab keeps Today's answer
  await expect(page).toHaveURL(/\/admin\/review/);
  await expect(count(page)).toHaveText("5");
  expect(asked).toHaveLength(1);
});

test("phone: the rows fit 390 px, and Booking's late answer moves (almost) nothing", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  let answer: () => void = () => undefined;
  const until = new Promise<void>((resolve) => { answer = resolve; });
  await open(page, baseURL, { state: "ok", queues: WAITING }, { lang: "vi", until });
  await expect(list(page).getByTestId("kit-needs-source-booking")).toHaveAttribute("data-kit-needs-source", "loading");
  await expect(list(page).getByTestId("kit-needs-source-platform")).toHaveAttribute("data-kit-needs-source", "ok");
  await page.evaluate(() => {   // from here on: only what Booking's answer moves
    const w = window as unknown as { cls: number };
    w.cls = 0;
    new PerformanceObserver((l) => {
      for (const e of l.getEntries() as unknown as { value: number; hadRecentInput: boolean }[]) if (!e.hadRecentInput) w.cls += e.value;
    }).observe({ type: "layout-shift" });
  });
  answer();
  await expect(list(page)).toContainText("Booking: HĐ nhà cung cấp cần duyệt");
  await page.waitForTimeout(500);
  expect(await page.evaluate(() => (window as unknown as { cls: number }).cls)).toBeLessThan(0.1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  await page.screenshot({ path: test.info().outputPath("phone.png"), fullPage: true });
});
