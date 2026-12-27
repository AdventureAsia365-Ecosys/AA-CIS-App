// tests/e2e/admin-routes/photos-review.spec.ts
// AA-1414 — Content › Photos › Review in a real browser, as the administrator on the stub API (admin-routes.yml): the three
// lists (folders, places, wrong country) with their counts, every answer and the request it sends, Undo, a refused answer
// (409), the question before photos leave a tour travellers can see, the picker, English and Vietnamese, desktop and phone,
// and axe (no serious or critical finding). The review API is answered in the browser from the invented items below; its
// own behaviour is tested on Postgres (tests/integration/test_aa1414_photo_places_pg.py, test_aa1414_folder_links_pg.py).

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const STAND_IN_TOKEN = "admin-route-check-stand-in";
const PIXEL = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");
const photo = (n: number) => `https://photos.invalid/${n}.png`;

const tour = (id: string, name: string, over = {}) => ({ tour_id: id, name, days: 9, country: "LA", score: 0.8, rule: "exact",
  name_score: 1, days_off: 0, supplier: "same", places: { found: 5, of: 9 }, ...over });
const FOLDERS = [
  { drive_folder_id: "folder-confirm", folder_path: "Copper tours › Copper Loop - 9 days", folder_name: "Copper Loop - 9 days",
    photos: 12, state: "confirm", reason: "close_second", version: 3, country: "Laos", country_iso2: "LA", source: "Laos", sample: [photo(1), photo(2)],
    url: "https://drive.google.com/drive/folders/folder-confirm",
    tour: { id: "t-1", name: "Copper Loop", duration: "9 days", published: true },
    candidates: [tour("t-1", "Copper Loop"), tour("t-2", "Copper Loop in Style", { rule: "head", days_off: 1, country: "TH", places: null })] },
  { drive_folder_id: "folder-none", folder_path: "Misty Ridge", folder_name: "Misty Ridge", photos: 4, state: "review",
    reason: "no_length", version: 1, country: "Laos", country_iso2: "LA", source: "Laos", sample: [], url: "https://drive.google.com/drive/folders/x",
    tour: null, candidates: [] },
];
const NOT_LIVE = { photos: 0, tours: [] as string[], tour_count: 0 };
const PLACES = [
  { country: "Laos", country_iso2: "LA", live: { photos: 2, tours: ["Copper Loop"], tour_count: 1 }, kind: "place", label_key: "road to velmora", label: "Road to Velmora", photos: 3, reason: "several_places",
    suggestion: { destination_id: "d-1", name: "Velmora", country: "Laos", country_iso2: "LA" }, found_country: null, sample: [photo(3)],
    candidates: [{ destination_id: "d-1", name: "Velmora", country_iso2: "LA" }, { destination_id: "d-2", name: "Khelavash", country_iso2: "LA" }],
    folders: ["Copper tours › Copper Loop - 9 days"], folder_count: 3, tours: ["Copper Loop"] },
  { country: "Laos", country_iso2: "LA", live: NOT_LIVE, kind: "no_place", label_key: "sunset @ f", label: "sunset", photos: 1, reason: "no_place_of_country",
    suggestion: null, found_country: null, sample: [photo(4)], candidates: [], folders: ["Pictures"], folder_count: 1, tours: [] },
];
const ABROAD = [
  { country: "Laos", country_iso2: "LA", live: NOT_LIVE, kind: "wrong_country", label_key: "phon pelh", label: "Phon Pelh", photos: 2, reason: "place_abroad",
    suggestion: { destination_id: "d-9", name: "Phon Pelh", country: "Cambodia", country_iso2: "KH" }, found_country: "Cambodia", sample: [photo(5)],
    candidates: [], folders: ["Pictures"], folder_count: 1, tours: ["Copper Loop"] },
];
const SUMMARY = { countries: [{ country: "Laos", photos: 22, with_file: 22, with_tour: 12, with_destination: 0, unmatched: 5, rejected: 0,
  errors: 0, tour_folders: 2, tours_covered: 1, active_tours: 4, destinations: 9, destinations_with_cover: 1, source_bytes: 1000,
  manual: 0, last_synced: null, has_drive_folder: true }], totals: { photos: 22, with_file: 22, with_tour: 12, unmatched: 5, rejected: 0,
  errors: 0, tours_covered: 1, active_tours: 4, source_bytes: 1000, destinations: 9, destinations_with_cover: 1, manual: 0,
  tour_folders: 2 }, last_job: null, last_scheduled: null };

type Item = { photos: number };
type Sent = { path: string; body: Record<string, unknown> };

/** The review API in the browser: an answered item leaves its list; `refuse` answers the next decision with a 409. */
async function reviewApi(page: Page) {
  const lists: Record<string, Item[]> = { folder: [...FOLDERS], place: [...PLACES], country: [...ABROAD] };
  const sent: Sent[] = [];
  const api = { sent, refuse: false };
  await page.route("https://photos.invalid/**", (r) => r.fulfill({ status: 200, contentType: "image/png", body: PIXEL }));
  await page.route("**/api/admin/photos/summary", (r) => r.fulfill({ status: 200, json: SUMMARY }));
  await page.route("**/api/admin/photos/review?*", (r) => {
    const kind = new URL(r.request().url()).searchParams.get("kind") ?? "folder";
    const counts = Object.fromEntries(Object.entries(lists).map(([k, v]) => [k, { items: v.length, photos: v.reduce((n, i) => n + i.photos, 0) }]));
    return r.fulfill({ status: 200, json: { kind, total: lists[kind].length, items: lists[kind], counts } });
  });
  const decided = (kind: string, same: (i: Item) => boolean) => { lists[kind] = lists[kind].filter((i) => !same(i)); };
  await page.route("**/api/admin/photos/**/decision", (r) => {
    const path = new URL(r.request().url()).pathname.replace("/api/admin/photos/", "");
    const body = r.request().postDataJSON() as Record<string, unknown>;
    sent.push({ path, body });
    if (api.refuse) {
      api.refuse = false;
      return r.fulfill({ status: 409, json: { detail: { message: "More photos have this label now: look at them again" } } });
    }
    if (path.startsWith("folders/")) decided("folder", (i) => path.includes((i as (typeof FOLDERS)[0]).drive_folder_id));
    else decided(body.kind === "wrong_country" ? "country" : "place", (i) => (i as (typeof PLACES)[0]).label_key === body.label_key);
    return r.fulfill({ status: 200, json: {} });
  });
  await page.route("**/api/admin/photos/tours?*", (r) => r.fulfill({ status: 200, json: { tours: [
    { id: "t-7", name: "Misty Ridge Trek", country: "Laos", duration: "3 days", supplier: null }] } }));
  await page.route("**/api/admin/photos/destinations?*", (r) => r.fulfill({ status: 200, json: { destinations: [
    { id: "d-7", name: "Tolvina Caves", country: "Laos", country_iso2: "LA" },
    { id: "d-8", name: "Tolmar Bay", country: "Cambodia", country_iso2: "KH" }] } }));
  return api;
}

test.beforeEach(async ({ context, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  await context.addCookies([
    { name: "cis_admin_token", value: STAND_IN_TOKEN, url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
});

const open = async (page: Page, list: string) => {
  await page.goto(`/admin/photos?tab=review&list=${list}`, { waitUntil: "load" });
  await expect(page.getByTestId(list === "folder" ? "photo-review-folder" : "photo-review-label").first()).toBeVisible({ timeout: 20_000 });
};
const card = (page: Page, text: string) => page.locator('[data-testid="photo-review-folder"], [data-testid="photo-review-label"]').filter({ hasText: text });
/** The Undo toast closes by its own button: the answer is sent now. */
const closeToast = (page: Page) => page.getByRole("button", { name: /^(Dismiss|Close)/ }).first().click();

test("folders: the tab and the lists say how many wait, and an answer sends the version on screen", async ({ page }) => {
  const api = await reviewApi(page);
  await open(page, "folder");
  await expect(page.getByRole("tab", { name: "Review (5)" })).toBeVisible();
  await expect(page.getByRole("radio", { name: /Folders/ })).toContainText("2");
  const first = card(page, "Copper Loop - 9 days");
  await expect(first).toContainText("Same name · same length · same supplier · 5 of 9 places");
  await expect(first).toContainText("Same main name · 1 day longer or shorter · same supplier");
  await expect(first).toContainText("Thailand");
  await expect(first.getByTestId("photo-review-candidate").first()).not.toContainText("Laos");      // only another country is named
  await expect(first).toContainText("Two tours fit almost equally well.");
  await first.getByRole("button", { name: "Keep this tour: Copper Loop" }).click();       // same tour: nothing to ask
  await expect(first).toHaveCount(0);
  expect(api.sent).toEqual([]);                                                          // not before the toast closes
  await closeToast(page);
  await expect.poll(() => api.sent).toEqual([{ path: "folders/folder-confirm/decision", body: { action: "link", version: 3, tour_id: "t-1" } }]);
  await expect(page.getByRole("tab", { name: "Review (4)" })).toBeVisible();
});

test("folders: photos leave a tour travellers can see only after a question; Undo sends nothing", async ({ page }) => {
  const api = await reviewApi(page);
  await open(page, "folder");
  const first = card(page, "Copper Loop - 9 days");
  await first.getByRole("button", { name: "No tour" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("12 photos leave the tour.");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(first).toBeVisible();
  await first.getByRole("button", { name: "No tour" }).click();
  await dialog.getByRole("button", { name: "Take them off" }).click();
  await expect(first).toHaveCount(0);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(first).toBeVisible();
  // the other folder: no candidate, a tour found by name
  const second = card(page, "Misty Ridge");
  await expect(second).toContainText("No tour looks close enough to suggest.");
  await second.getByRole("button", { name: "Another tour…" }).click();
  await page.getByRole("searchbox", { name: "Tour name, length or code" }).fill("misty");
  await page.getByTestId("photo-review-result").click();
  await closeToast(page);
  await expect.poll(() => api.sent).toEqual([{ path: "folders/folder-none/decision", body: { action: "link", version: 1, tour_id: "t-7" } }]);
});

test("places: accept, another place, a place found by name, no place", async ({ page }) => {
  const api = await reviewApi(page);
  await open(page, "place");
  const road = card(page, "Road to Velmora");
  await expect(road).toContainText("Looks like Velmora");
  await expect(road).toContainText("Laos · 3 photos · Copper tours › Copper Loop - 9 days and 2 more");
  await road.getByRole("button", { name: "Khelavash" }).click();
  await closeToast(page);
  const base = { country: "Laos", kind: "place", label_key: "road to velmora", expected: 3 };
  await expect.poll(() => api.sent.map((s) => s.body)).toEqual([{ ...base, action: "set", destination_id: "d-2" }]);
  const sunset = card(page, "sunset");
  await expect(sunset.getByRole("button", { name: "Yes, that is it" })).toHaveCount(0);       // there is nothing to accept
  await sunset.getByRole("button", { name: "Choose a place…" }).click();
  await page.getByRole("searchbox", { name: "Place name" }).fill("tol");
  await page.getByTestId("photo-review-result").filter({ hasText: "Tolvina Caves" }).click();
  await closeToast(page);
  await expect.poll(() => api.sent.at(-1)?.body).toMatchObject({ kind: "no_place", action: "set", destination_id: "d-7", expected: 1 });
  await expect(page.getByTestId("kit-empty-state")).toContainText("Nothing to review");
});

test("places: rejected photos and a place of another country leave a live tour only after a question", async ({ page }) => {
  const api = await reviewApi(page);
  await open(page, "place");
  const road = card(page, "Road to Velmora");
  const dialog = page.getByRole("dialog");
  await road.getByRole("button", { name: "Reject photos" }).click();
  await expect(dialog).toContainText("2 photos are on tours travellers can see.");
  await expect(dialog).toContainText("Copper Loop");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(road).toBeVisible();
  await road.getByRole("button", { name: "Choose a place…" }).click();
  await page.getByRole("searchbox", { name: "Place name" }).fill("tol");
  await page.getByTestId("photo-review-result").filter({ hasText: "Tolmar Bay" }).click();
  await expect(dialog).toContainText("does not go to that country");
  expect(api.sent).toEqual([]);
  await dialog.getByRole("button", { name: "Take them off" }).click();
  await expect(road).toHaveCount(0);
  await closeToast(page);
  await expect.poll(() => api.sent.map((s) => s.body)).toEqual([{ country: "Laos", kind: "place", label_key: "road to velmora",
    expected: 3, action: "set", destination_id: "d-8" }]);
  await card(page, "sunset").getByRole("button", { name: "Reject photos" }).click();        // on no live tour: nothing to ask
  await expect(dialog).toHaveCount(0);
  await expect(card(page, "sunset")).toHaveCount(0);
});

test("wrong country: a refused answer brings the card back with the reason", async ({ page }) => {
  const api = await reviewApi(page);
  await open(page, "country");
  const flagged = card(page, "Phon Pelh");
  await expect(flagged).toContainText("Looks like Cambodia (Phon Pelh)");
  api.refuse = true;
  await flagged.getByRole("button", { name: "Yes, that is it" }).click();
  await closeToast(page);
  await expect(page.getByText("Not saved: More photos have this label now: look at them again")).toBeVisible();
  await expect(flagged).toBeVisible();
  await flagged.getByRole("button", { name: "It is right here" }).click();
  // The refusal's toast may still be open, so close the one with Undo. The click stays outside the poll: inside it, a
  // count read before the request arrived left the next round waiting for a toast that was already gone.
  await page.locator("[data-kit-toast]").filter({ has: page.getByRole("button", { name: "Undo" }) })
    .getByRole("button", { name: /^(Dismiss|Close)/ }).click();
  await expect.poll(() => api.sent.length).toBe(2);
  expect(api.sent.map((s) => [s.path, s.body.action, s.body.destination_id])).toEqual([
    ["review/places/decision", "accept", "d-9"], ["review/places/decision", "dismiss", undefined]]);
});

for (const [lang, title, width, height] of [["en", "Wrong country", 1440, 900], ["vi", "Sai nước", 1440, 900],
                                            ["en", "Wrong country", 390, 844], ["vi", "Sai nước", 390, 844]] as const) {
  test(`every list fits and passes axe (${lang}, ${width}px)`, async ({ page, context, baseURL }) => {
    await context.addCookies([{ name: "cis_lang", value: lang, url: baseURL ?? "http://localhost:3001", sameSite: "Lax" }]);
    await page.setViewportSize({ width, height });
    await reviewApi(page);
    for (const list of ["folder", "place", "country"]) {
      await open(page, list);
      await expect(page.getByRole("radio", { name: new RegExp(title) })).toBeVisible();
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(wide, `${list}: the page scrolls sideways`).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).include('[data-testid="photo-review"]').analyze();
      expect(violations.filter((v) => ["serious", "critical"].includes(v.impact ?? "")).map((v) => `${v.id}: ${v.nodes[0]?.target}`)).toEqual([]);
      if (process.env.PHOTO_REVIEW_SHOTS) {
        await page.screenshot({ path: `${process.env.PHOTO_REVIEW_SHOTS}/${list}-${lang}-${width}.png`, fullPage: true });
      }
    }
  });
}
