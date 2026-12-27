// tests/e2e/admin-routes/data-coverage-queue.spec.ts
// AA-1316 — Data coverage opens on a counted list of what is missing, in a real browser on the stub API. Invented numbers.

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const row = (id: string, over = {}) => ({
  id, label: `Metric ${id}`, unit: "tours", kind: "must", polarity: "coverage", value: 90, denominator: 100,
  denominator_label: "live tours", pct: 90, missing: 10, expected_gap: 0, expected_note: null, limit: null, status: "gap",
  reason: null, issue: null, drill: "/admin/photos", source: "stub", timing_ms: 1, as_of: "2026-12-27T03:00:00Z", ...over,
});
const ROWS = [
  row("ready", { status: "ok", missing: 0 }), row("small"), row("unread", { status: "na", missing: null, reason: "timeout" }),
  row("planned", { kind: "backlog", missing: 80 }), row("large", { missing: 1060, per_tour: true }),
];
const answer = (rows: unknown[], summary: object) => ({
  as_of: "2026-12-27T03:00:00Z", generated_ms: 5, cached: false, stale: false, live_tours: 100, sources: {},
  summary: { rows: rows.length, ...summary }, groups: [{ id: "master", label: "Master content", note: null, rows }],
});

async function open(page: Page, body: unknown, hash = "") {
  await page.route("**/api/admin/data-coverage*", async (r) => {
    await new Promise((done) => setTimeout(done, 700)); // the counts arrive after the page is drawn
    await r.fulfill({ status: 200, json: body });
  });
  await page.goto(`/admin/data-coverage${hash}`, { waitUntil: "load" });
  const queue = page.getByTestId("dc-queue");
  await expect(queue).toBeVisible({ timeout: 20_000 });
  return queue;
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
  test(`the page opens on the counted gaps, defects first (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const queue = await open(page, answer(ROWS, { gaps: 2, backlog: 1, na: 1 }));
    await expect(queue.getByRole("heading")).toHaveText("What is missing (3)");
    const ids = await queue.locator('[data-testid^="dc-queue-status-"]').evaluateAll((els) => els.map((e) => e.getAttribute("data-testid")));
    expect(ids).toEqual(["dc-queue-status-large", "dc-queue-status-small", "dc-queue-status-planned"]);
    await expect(queue.getByTestId("dc-queue-unread")).toContainText("1 count could not be read");
    await expect(queue.getByTestId("dc-queue-tours-large")).toHaveAttribute("href", /\/admin\/tours\?item=large/);
    const top = async (id: string) => (await page.getByTestId(id).boundingBox())!.y;
    expect(await top("dc-queue")).toBeLessThan(await top("tour-sync"));
    expect(await top("tour-sync")).toBeLessThan(await top("dc-group-master"));
    await expect(queue.getByRole("heading")).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    if (process.env.COVERAGE_SHOTS) await page.screenshot({ path: `${process.env.COVERAGE_SHOTS}/coverage-${width}.png` });
    const { violations } = await new AxeBuilder({ page }).include('[data-testid="dc-queue"]').analyze();
    expect(violations.filter((v) => ["serious", "critical"].includes(v.impact ?? "")).map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
  });
}

test("nothing over its expected gap: the page says so, and still names what it could not read", async ({ page }) => {
  const queue = await open(page, answer([ROWS[0], ROWS[2]], { gaps: 0, backlog: 0, na: 1 }));
  await expect(queue).toContainText("No count is over its expected gap.");
  await expect(queue.getByTestId("dc-queue-unread")).toBeVisible();
});

test("a link to Tour sync still lands on it after the counts arrive above it", async ({ page }) => {
  // Safari does not keep the scroll position when content grows above it (no scroll anchoring); Chromium does.
  await page.addInitScript(() => document.addEventListener("DOMContentLoaded", () => {
    document.head.insertAdjacentHTML("beforeend", "<style>* { overflow-anchor: none !important }</style>");
  }));
  const many = Array.from({ length: 25 }, (_, i) => row(`m${i}`));
  await open(page, answer(many, { gaps: 25, backlog: 0, na: 0 }), "#tour-sync");
  await expect(page.getByTestId("tour-sync")).toBeInViewport();
});
