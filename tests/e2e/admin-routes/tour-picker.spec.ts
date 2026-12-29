// tests/e2e/admin-routes/tour-picker.spec.ts
// AA-1243 — nobody types a tour id: Place cards (build the cards of one tour) and Eval runs (one tour's source changes)
// find the tour by name with the kit TourPicker over GET /admin/photos/tours. In a real browser on stubbed answers, with
// invented names only. PICKER_SHOTS=<folder> also writes screenshots.

import { expect, test, type Page } from "@playwright/test";

const TOURS = [
  { id: "00000000-0000-4000-8000-0000000000d1", name: "Quillmoor Harbour Walk", country: "Velmora", duration: "4 days", supplier: "Lotus Boats" },
  { id: "00000000-0000-4000-8000-0000000000d2", name: "Quillmoor Hills by Bicycle, the Long Way Round", country: "Velmora", duration: null, supplier: null },
];

/** The reads and the build of both pages, answered here. Returns what the page sent. */
async function stub(page: Page) {
  const sent = { terms: [] as (string | null)[], builds: [] as unknown[], fanouts: [] as string[] };
  await page.route("**/api/admin/photos/tours?*", (r) => {
    sent.terms.push(new URL(r.request().url()).searchParams.get("q"));
    return r.fulfill({ json: { tours: TOURS } });
  });
  await page.route(/\/api\/admin\/content-quality\/place-cards(\?|$)/, (r) => r.fulfill({ json: { data: [], total: 0, limit: 50, offset: 0 } }));
  await page.route("**/api/admin/content-quality/place-cards/build", (r) => {
    sent.builds.push(r.request().postDataJSON());
    return r.fulfill({ json: { job_id: "job-7" } });
  });
  await page.route("**/api/admin/quality/lineage/fanout/*", (r) => {
    sent.fanouts.push(new URL(r.request().url()).pathname.split("/").at(-1)!);
    return r.fulfill({ json: { tour_id: TOURS[0].id, open: 2, cleared_recent: 1, by_object_kind: {}, by_reason: {}, marks: [] } });
  });
  return sent;
}

async function shot(page: Page, name: string) {
  if (process.env.PICKER_SHOTS) await page.screenshot({ path: `${process.env.PICKER_SHOTS}/${name}.png` });
}

/** The rows of the open list (a native select on the page has options too). */
const options = (page: Page) => page.locator('[data-kit-combobox-panel] [role="option"]');

/** The whole open list is on screen, on top of what is under it, and the page does not scroll sideways. */
async function expectListInView(page: Page) {
  const seen = await page.locator("[data-kit-combobox-panel]").evaluate((panel) => {
    const { left, right, top, bottom } = panel.getBoundingClientRect();
    const over = (y: number) => panel.contains(document.elementFromPoint((left + right) / 2, y));
    return {
      inside: left >= 0 && right <= window.innerWidth, onTop: over(top + 6) && over(bottom - 6),
      sideways: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    };
  });
  expect(seen).toEqual({ inside: true, onTop: true, sideways: 0 });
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
  test(`Place cards: a tour found by name is the one the build gets (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const sent = await stub(page);
    await page.goto("/admin/places/cards?view=all");
    const box = page.getByRole("combobox", { name: "Tour to build cards for" });
    const build = page.getByRole("button", { name: "Build cards for tour" });
    await expect(build).toBeDisabled();
    await expect(async () => {
      await box.fill("");
      await box.fill("quill");
      await expect(options(page)).toHaveCount(2, { timeout: 2_000 });
    }).toPass({ timeout: 20_000 });
    expect(sent.terms.at(-1)).toBe("quill");
    await expect(options(page).first()).toContainText("Velmora · 4 days · Lotus Boats");
    await shot(page, `cards-${width}`);
    await expectListInView(page);
    await box.press("ArrowDown");
    await box.press("Enter");
    await expect(box).toHaveValue(TOURS[1].name);
    await box.press("Backspace");
    await expect(build, "the box no longer names a tour").toBeDisabled();
    await options(page).first().click();
    await build.click();
    await expect.poll(() => sent.builds).toEqual([{ tour_id: TOURS[0].id, force: false }]);
    await expect(box, "ready for the next tour").toHaveValue("");
    await expect(build).toBeDisabled();
  });

  test(`Eval runs: picking a tour shows its source changes (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const sent = await stub(page);
    await page.goto("/admin/lab/eval-runs?tab=lookup");
    const box = page.getByTestId("lineage-fanout").getByRole("combobox", { name: "Tour" });
    // At 390 px the box is at the end of the page: bring it clear of the phone's bottom bar, as a person does. Its list
    // has no room under it there, so it opens above.
    await box.evaluate((el) => el.scrollIntoView({ block: "center" }));
    await expect(async () => {
      await box.fill("");
      await box.fill("quill");
      await expect(options(page)).toHaveCount(2, { timeout: 2_000 });
    }).toPass({ timeout: 20_000 });
    await shot(page, `eval-runs-${width}`);
    await expectListInView(page);
    await box.press("Enter");
    await expect(page.getByTestId("fanout-view")).toBeVisible();
    expect(sent.fanouts).toEqual([TOURS[0].id]);
    await box.press("Backspace");
    await expect(page.getByTestId("fanout-view"), "no answer for a tour the box does not name").toHaveCount(0);
  });
}
