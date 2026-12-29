// tests/e2e/admin-routes/tour-lists.spec.ts
// AA-1243 — the two lists of tours are filled by name with the kit TourListPicker: the tours of a batch (AI providers,
// Batches, Send a batch: tour ids, or a pasted list) and the tours of an AA content item (catalogue keys). In a real
// browser on stubbed answers, with invented names only. PICKER_SHOTS=<folder> also writes screenshots.

import { expect, test, type Locator, type Page } from "@playwright/test";

const id = (n: string) => `00000000-0000-4000-8000-0000000000${n}`;
const TOURS = [
  { id: id("d1"), source_key: id("e1"), name: "Quillmoor Harbour Walk", country: "Velmora", duration: "4 days", supplier: "Lotus Boats" },
  { id: id("d2"), source_key: id("e2"), name: "Quillmoor Hills by Bicycle, the Long Way Round with Two Nights by the Lake",
    country: "Velmora", duration: null, supplier: null },
];
const NAMES: Record<string, string> = { [id("d3")]: "Corran Ridge by Rail", [id("e3")]: "Corran Ridge by Rail" };
const AT = "2026-12-02T08:00:00Z";
const APPLIES = { tours: [{ source_system: "cis", source_id: id("e3") }, { source_system: "cis", source_id: "OLD-1" }] };
const pack = {
  content_id: "c-1", kind: "prep_pack", locale: "en", group_key: "example-pack", state: "draft", published_version: null,
  draft_version: 1, retired_at: null, retired_by: null, created_at: AT, created_by: null, updated_at: AT,
  versions: [{ version: 1, status: "draft", title: "Example pack", body_markdown: "Example text.", applies_to: APPLIES,
    content_hash: null, published_at: null, published_by: null, created_at: AT, created_by: null, updated_at: AT }],
};

async function stub(page: Page) {
  const sent = { named: [] as string[][], batches: [] as unknown[], drafts: [] as { applies_to: unknown }[] };
  await page.route("**/api/admin/photos/tours?*", (r) => r.fulfill({ json: { tours: TOURS } }));
  await page.route("**/api/admin/tour-options?*", (r) => {
    const ids = new URL(r.request().url()).searchParams.getAll("ids");
    sent.named.push(ids);
    return r.fulfill({ json: { tours: ids.filter((x) => NAMES[x]).map((x) => ({ id: x, name: NAMES[x], country: null, duration: null })) } });
  });
  await page.route("**/api/admin/page-limits", (r) => r.fulfill({ json: { ai_batch: { max_tours: 3, max_cap_usd: 50 } } }));
  await page.route("**/api/admin/ai-gateway/batches", (r) => {
    if (r.request().method() !== "POST") return r.fulfill({ json: { batches: [], totals: null, lane_closed_reason: null } });
    sent.batches.push(r.request().postDataJSON());
    return r.fulfill({ json: { job_id: "job-7" } });
  });
  await page.route("**/api/admin/aa-content?*", (r) => r.fulfill({ json: { items: [], total: 0, limit: 25, offset: 0 } }));
  await page.route("**/api/admin/aa-content/groups/example-pack", (r) => r.fulfill({ json: { group_key: "example-pack", items: [pack] } }));
  await page.route("**/api/admin/aa-content/c-1/draft", (r) => {
    sent.drafts.push(r.request().postDataJSON());
    return r.fulfill({ json: pack });
  });
  return sent;
}

const options = (page: Page) => page.locator('[data-kit-combobox-panel] [role="option"]');

async function pick(page: Page, box: Locator, index: number) {
  await box.fill("quill");
  await expect(options(page)).toHaveCount(2);
  await options(page).nth(index).click();
  await expect(box, "ready for the next tour").toHaveValue("");
}

async function expectNoSidewaysScroll(page: Page, holder: Locator) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  expect(await holder.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
}

async function shot(page: Page, name: string) {
  if (process.env.PICKER_SHOTS) await page.screenshot({ path: `${process.env.PICKER_SHOTS}/${name}.png` });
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
  test(`Batches: tours found by name and pasted ids are one list (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const sent = await stub(page);
    await page.goto("/admin/ai-gateway?tab=batches", { waitUntil: "networkidle" });
    await page.getByTestId("batch-send-open").click();
    const form = page.getByTestId("batch-send-form");
    const box = form.getByRole("combobox", { name: "Tours", exact: true });
    const chips = form.getByTestId("batch-tour-chips").getByRole("button");
    const pasted = page.getByTestId("batch-send-tours");
    await expect(pasted, "the list of ids is folded").toBeHidden();
    await pick(page, box, 0);
    await pick(page, box, 1);
    await pick(page, box, 0);   // already on the list
    await expect(chips).toHaveText([TOURS[0].name, TOURS[1].name]);
    await expect(form.getByText("2 tours chosen")).toBeVisible();
    expect(sent.named, "a picked tour needs no second read").toEqual([]);
    await expectNoSidewaysScroll(page, form.locator(".."));   // the drawer's body is what scrolls

    await page.getByTestId("batch-paste-ids").click();
    await expect(pasted).toHaveValue(`${TOURS[0].id}\n${TOURS[1].id}`);
    await pasted.fill(`${TOURS[0].id}\n${TOURS[1].id}\n${id("d3")}\n${id("d4")}`);
    await expect(chips).toHaveText([TOURS[0].name, TOURS[1].name, NAMES[id("d3")], id("d4")]);
    expect(sent.named).toEqual([[id("d3"), id("d4")]]);
    await expect(form.getByText("At most 3 tours in one batch.")).toBeVisible();
    await shot(page, `batches-${width}`);
    await expect(page.getByTestId("batch-send-submit")).toBeDisabled();
    await chips.nth(3).click();
    await expect(chips).toHaveCount(3);
    await expect(chips.nth(2), "the focus goes to the neighbour").toBeFocused();
    await chips.nth(0).press("Enter");
    await expect(chips).toHaveText([TOURS[1].name, NAMES[id("d3")]]);
    await page.getByTestId("batch-send-cap").fill("5");
    await page.getByTestId("batch-send-submit").click();
    await expect.poll(() => sent.batches).toMatchObject([{ tour_ids: [id("d2"), id("d3")], cap_usd: 5, dry_run: true }]);
  });

  test(`AA content: a picked tour is saved under its catalogue key, an old id stays (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const sent = await stub(page);
    await page.goto("/admin/aa-content?group=example-pack", { waitUntil: "networkidle" });
    const panel = page.getByTestId("aa-content-panel-en");
    const box = panel.getByRole("combobox", { name: "Tours (optional)" });
    const chips = panel.getByTestId("aa-c-1-tours-chips").getByRole("button");
    await expect(chips).toHaveText([NAMES[id("e3")], "OLD-1"]);
    expect(sent.named, "only a UUID is asked for").toEqual([[id("e3")]]);
    await box.scrollIntoViewIfNeeded();
    await pick(page, box, 1);
    await expect(chips).toHaveText([NAMES[id("e3")], "OLD-1", TOURS[1].name]);
    await chips.first().click();
    await expectNoSidewaysScroll(page, panel);
    await shot(page, `aa-content-${width}`);
    await panel.getByRole("button", { name: /^Save draft/ }).click();
    await expect.poll(() => sent.drafts.map((d) => d.applies_to)).toEqual([
      { tours: [{ source_system: "cis", source_id: "OLD-1" }, { source_system: "cis", source_id: TOURS[1].source_key }] },
    ]);
  });
}
