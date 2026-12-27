// tests/e2e/admin-routes/tours-missing.spec.ts
// AA-1316 — Tours missing data (/admin/tours) in a real browser on invented answers: the countries and tours come most
// gaps first, the filter lives in the URL, a check that could not be read says so, and the page fits a phone in light
// and dark. The answers of the API are tested on Postgres (tests/integration/test_aa1316_tours_missing_db.py).

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

const item = (id: string, label: string, kind: string, missing: number | null, unknown = 0, expected = 0) => ({
  id, label, group: "places", kind, drill: null, missing, expected, unknown, reason: unknown ? "timeout" : null });
const ITEMS = [
  item("master.quality_score", "No quality score", "must", 2), item("photo.tours", "No photo", "backlog", 3),
  item("geo.built", "Places not built", "backlog", null, 4), item("card.tours", "No place card", "info", 1),
  item("master.writer_v2", "Older wording", "must", 0, 0, 2),
];
const tour = (i: number, country: string, items: string[]) => ({
  catalog_key: `6b0f4c1e-1316-4a00-9000-00000000aa0${i}`, tour_id: `t${i}`, name: `Velmora canal and Corran Ridge walk ${i}`,
  country, gaps: items.filter((x) => x !== "card.tours").length, items, unknown: ["geo.built"] });
const TOURS = [
  tour(1, "Corranland", ["master.quality_score", "photo.tours", "card.tours"]),
  tour(2, "Corranland", ["master.quality_score", "photo.tours"]), tour(3, "Orskland", ["photo.tours"]),
];
const country = (name: string, live: number, score: number, photo: number, card: number) => ({
  country: name, live, with_gap: photo, gaps: score + photo,
  missing: { "master.quality_score": score, "photo.tours": photo, "geo.built": null, "card.tours": card } });

function answer(url: URL) {
  const c = url.searchParams.get("country"), i = url.searchParams.get("item");
  const countries = [country("Corranland", 2, 2, 2, 1), country("Orskland", 2, 0, 1, 0)];
  const rows = TOURS.filter((t) => (!c || t.country === c) && (!i || t.items.includes(i)));
  return { as_of: "2026-12-27T08:00:00+00:00", stale: false, live: c ? 2 : 4, with_gap: rows.length, items: ITEMS,
    country_names: ["Corranland", "Orskland"],
    countries: i === "master.writer_v2" ? [] : countries,
    tours: { total: rows.length, page: 1, page_size: 50, rows } };
}

async function visit(page: Page, path: string) {
  await page.route("**/api/admin/tours-missing-data*", (r) => r.fulfill({ json: answer(new URL(r.request().url())) }));
  await page.goto(path, { waitUntil: "load" });
}

async function open(page: Page, path = "/admin/tours") {
  await visit(page, path);
  await expect(page.getByTestId("tours-missing-open").first()).toBeVisible({ timeout: 20_000 });
}

test.use({ timezoneId: "UTC" });   // the page shows the time of the count in the viewer's zone

test.beforeEach(async ({ context, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  await context.addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
});

for (const [width, height] of [[1440, 900], [390, 844]] as const) {
  for (const theme of ["light", "dark"] as const) {
    test(`countries and tours, most gaps first (${width}px, ${theme})`, async ({ page }, info) => {
      await page.setViewportSize({ width, height });
      await page.addInitScript((v) => window.localStorage.setItem("cis_theme", v), theme);
      await open(page);
      const names = await page.getByTestId("tours-missing-open").allTextContents();
      expect(names.map((n) => n.slice(-1))).toEqual(["1", "2", "3"]);
      await expect(page.getByTestId("tours-missing-open").first())
        .toHaveAttribute("href", `/admin/tours/${TOURS[0].catalog_key}`);
      await expect(page.getByTestId("tours-missing-unknown")).toContainText("Places not built");
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(wide).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).include("main").analyze();
      expect(violations.map((v) => `${v.id}: ${v.nodes[0].html}`)).toEqual([]);
      await page.screenshot({ path: info.outputPath(`tours-missing-${width}-${theme}.png`), fullPage: true });
    });
  }
}

test("a country opens its tours, the item filter comes from the link, and the CSV holds the filter", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await open(page, "/admin/tours?item=master.quality_score");
  await expect(page.getByTestId("tours-missing-open")).toHaveCount(2);
  await page.getByTestId("tours-missing-country").first().click();
  await expect(page).toHaveURL(/country=Corranland&item=master\.quality_score/);
  await expect(page.getByTestId("tours-missing-country")).toHaveCount(0);
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByTestId("tours-missing-csv").click()]);
  const lines = readFileSync(await file.path(), "utf8").trim().split("\n");
  expect(lines).toHaveLength(3);
  expect(lines[1]).toContain("No quality score; No photo; No place card");
});

test("an item that could not be read is not known, never 0 tours", async ({ page }) => {
  await visit(page, "/admin/tours?item=geo.built");
  const list = page.getByTestId("tours-missing-list");
  await expect(list).toContainText("Tours · not known", { timeout: 20_000 });
  await expect(list).toContainText("This check could not be read");
  await expect(page.getByText("0 tours")).toHaveCount(0);
  await expect(page.getByText("No tour misses this")).toHaveCount(0);
});

test("an item whose gaps are all accepted says how many tours keep it on purpose", async ({ page }) => {
  await visit(page, "/admin/tours?item=master.writer_v2");
  const list = page.getByTestId("tours-missing-list");
  await expect(list).toContainText("2 tours have this gap on purpose (accepted)", { timeout: 20_000 });
  await expect(list).toContainText("Only accepted gaps are left");
  await expect(page.getByText("No tour misses this")).toHaveCount(0);
});

for (const [lang, counted, earlier] of [
  ["en", /^Counted 27 Dec 2026, 08:00$/, "The count of 27 Dec 2026, 08:00 is shown while a new one is made."],
  ["vi", /^Đếm lúc .*2026/, "trong khi đếm lại."],
] as const) {
  test(`the page says when it was counted, also for an earlier count (${lang})`, async ({ page, context, baseURL }) => {
    await context.addCookies([{ name: "cis_lang", value: lang, url: baseURL ?? "http://localhost:3001", sameSite: "Lax" }]);
    let stale = false;
    await page.route("**/api/admin/tours-missing-data*", (r) =>
      r.fulfill({ json: { ...answer(new URL(r.request().url())), stale } }));
    await page.goto("/admin/tours", { waitUntil: "load" });
    await expect(page.getByTestId("tours-missing-as-of")).toHaveText(counted, { timeout: 20_000 });
    await expect(page.getByTestId("tours-missing-stale")).toHaveCount(0);
    stale = true;
    await page.reload({ waitUntil: "load" });
    const note = page.getByTestId("tours-missing-stale");
    await expect(note).toContainText(earlier, { timeout: 20_000 });
    await expect(note).toContainText("2026");
  });
}

test("a page past the end shows the page the API served, and paging goes on from there", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const asked: string[] = [];
  await page.route("**/api/admin/tours-missing-data*", (r) => {
    const url = new URL(r.request().url());
    asked.push(url.searchParams.get("page") ?? "");
    const served = Math.min(Number(url.searchParams.get("page")), 3);
    const body = answer(url);
    return r.fulfill({ json: { ...body, tours: { ...body.tours, total: 103, page: served } } });
  });
  await page.goto("/admin/tours?page=9", { waitUntil: "load" });
  const list = page.getByTestId("tours-missing-list");
  await expect(list.getByTestId("tours-missing-row").first()).toBeVisible({ timeout: 20_000 });
  await list.getByRole("button", { name: /previous/i }).click();
  await expect(page).toHaveURL(/page=2/);
  await expect.poll(() => [...new Set(asked)]).toEqual(["9", "2"]);
});

test("a failed read says so and offers a retry, never an empty list", async ({ page }) => {
  await page.route("**/api/admin/tours-missing-data*", (r) => r.fulfill({ status: 503, json: { detail: "Reload in a few seconds." } }));
  await page.goto("/admin/tours", { waitUntil: "load" });
  await expect(page.getByTestId("tours-missing-error")).toContainText("Reload in a few seconds.", { timeout: 20_000 });
  await expect(page.getByText("No live tour misses data")).toHaveCount(0);
});
