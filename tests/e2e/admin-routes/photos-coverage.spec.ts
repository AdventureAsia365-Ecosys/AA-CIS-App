// tests/e2e/admin-routes/photos-coverage.spec.ts
// AA-1414 (AA-1315) — photo coverage on Content › Photos › Overview (per country, per Drive source, CSV) and what the Tours
// tab says for a country without any photo; AA-1458: the last nightly run with its time and counts. A real browser as the administrator on the stub API; the answers below are
// invented, the route itself is tested on Postgres (tests/integration/test_aa1414_photo_coverage_pg.py).

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";

const numbers = { photos: 0, with_file: 0, with_tour: 0, with_destination: 0, unmatched: 0, rejected: 0, errors: 0, tour_folders: 0,
  tours_covered: 0, active_tours: 4, destinations: 9, destinations_with_cover: 1, source_bytes: 0, manual: 0 };
const SUMMARY = { countries: [{ country: "Laos", ...numbers, photos: 22, last_synced: null, has_drive_folder: true },
                              { country: "Nepal", ...numbers, last_synced: null, has_drive_folder: false }],
  totals: { ...numbers, photos: 22 }, last_job: null, last_scheduled: null };
const source = { source_id: "s-1", label: "Zalm library", kind: "place_library", active: true, country: "Laos", matched: true, folders: 95,
  folders_linked: 41, folders_waiting: 12, folders_unlinked: 22, folders_places: 20, photos: 2070, photos_with_place: 1513, photos_flagged: 0 };
const COVERAGE = { countries: [
  { country: "Laos", tours: { live: 1015, tour: 208, place: 300, nearby: 40, country: 460, none: 7 }, sources: [source,
    { ...source, source_id: "s-2", label: "New folder", matched: false, folders: 0, folders_linked: 0, folders_waiting: 0, photos: 3 }] },
  { country: "Nepal", tours: { live: 9, tour: 0, place: 0, nearby: 0, country: 0, none: 9 }, sources: [] }] };

test.beforeEach(async ({ context, page, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  await context.addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
  await page.route("**/api/admin/photos/summary", (r) => r.fulfill({ status: 200, json: SUMMARY }));
  await page.route("**/api/admin/photos/coverage*", (r) => r.fulfill({ status: 200, json: COVERAGE }));
  await page.route("**/api/admin/photos/tour-coverage?*", (r) => r.fulfill({ status: 200, json: { tours: [], with_photos: 0, total: 0 } }));
});

for (const [width, height] of [[1440, 900], [390, 844]] as const) {
  test(`both tables show, export and pass axe (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.goto("/admin/photos", { waitUntil: "load" });
    const panel = page.getByTestId("photo-coverage");
    await expect(panel).toContainText("1,015", { timeout: 20_000 });
    await expect(panel).toContainText("New folder");
    await expect(panel).toContainText("not matched yet");
    await expect(panel.getByRole("link", { name: "Review them" })).toHaveAttribute("href", "/admin/photos?tab=review");
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(wide).toBeLessThanOrEqual(0);
    const { violations } = await new AxeBuilder({ page }).include('[data-testid="photo-coverage"]').analyze();
    expect(violations.filter((v) => ["serious", "critical"].includes(v.impact ?? "")).map((v) => `${v.id}: ${v.nodes[0]?.target}`)).toEqual([]);
    const download = page.waitForEvent("download");
    await panel.getByRole("button", { name: /CSV/ }).first().click();
    const csv = readFileSync(await (await download).path(), "utf8");
    expect(csv).toContain("Nepal");
    expect(csv).toContain("1015");
    if (process.env.PHOTO_REVIEW_SHOTS) await page.screenshot({ path: `${process.env.PHOTO_REVIEW_SHOTS}/coverage-${width}.png`, fullPage: true });
  });
}

test("a country without photos says so and links to Sources; a failed read can be tried again", async ({ page }) => {
  await page.goto("/admin/photos?tab=tours", { waitUntil: "load" });
  await expect(page.getByTestId("no-photos-yet")).toHaveCount(0);
  await page.getByRole("combobox", { name: /country/i }).selectOption("Nepal");
  const note = page.getByTestId("no-photos-yet");
  await expect(note).toContainText("No photos of Nepal yet");
  await expect(note.getByRole("link", { name: "Open Sources" })).toHaveAttribute("href", "/admin/photos?tab=sources");
  await page.route("**/api/admin/photos/coverage*", (r) => r.fulfill({ status: 503, json: {} }));
  await page.getByRole("tab", { name: "Overview" }).click();
  await expect(page.getByTestId("photo-coverage-error")).toBeVisible();
  await page.route("**/api/admin/photos/coverage*", (r) => r.fulfill({ status: 200, json: COVERAGE }));
  await page.getByTestId("photo-coverage-error").getByRole("button").click();
  await expect(page.getByTestId("photo-coverage")).toBeVisible();
});

test("the last nightly run shows its time and counts (AA-1458)", async ({ page }) => {
  const run = { started_at: "2026-12-20T21:00:03Z", finished_at: "2026-12-20T21:06:41Z", sources: 1, folders_seen: 17,
    folders_matched: 14, images: 50, downloaded: 3 };
  const lastScheduled = { day: "2026-12-20", all_ok: true, run, countries: [{ source_id: "s-1", label: "Zalm library",
    country: "Laos", status: "succeeded", errors: 0, job_id: "j-1", finished_at: run.finished_at, started_at: run.started_at,
    folders_seen: 17, folders_matched: 14, images: 50, downloaded: 3 }] };
  await page.route("**/api/admin/photos/summary", (r) => r.fulfill({ status: 200, json: { ...SUMMARY, last_scheduled: lastScheduled } }));
  await page.goto("/admin/photos", { waitUntil: "load" });
  const marker = page.getByTestId("photo-sync-run");
  await expect(marker).toContainText("Last night's run", { timeout: 20_000 });
  await expect(marker).toContainText("17 folders seen · 14 linked to a tour · 50 photos · 3 new");
  await expect(page.getByText("14/17 folders")).toBeVisible();
  await page.route("**/api/admin/photos/summary", (r) => r.fulfill({ status: 200, json: { ...SUMMARY, last_scheduled:
    { ...lastScheduled, run: { ...run, finished_at: null, folders_seen: null, folders_matched: null, images: null, downloaded: null } } } }));
  await page.reload({ waitUntil: "load" });
  await expect(page.getByTestId("photo-sync-run")).toContainText("still running", { timeout: 20_000 });
  await expect(page.getByTestId("photo-sync-run")).toContainText("— folders seen");
});
