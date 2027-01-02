// tests/e2e/admin-routes/places-queues.spec.ts
// AA-1314 — Places and Place cards open on their counted work queue, in a real browser on stubbed answers: the counts and
// the requests behind them, a failed read, the weekly sample per role, a bulk verdict with one refusal, and a reader
// without verdict rights. Invented names only. PLACES_SHOTS=<folder> also writes screenshots (light and dark).

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const REASONS = { duration: ["extra_days"], same_place: ["near_duplicate", "possible_duplicate"], not_a_pin: ["linear_feature"], day_text: ["no_day_text"] };
const check = (reasons: Record<string, number>) => ({ items: Object.values(reasons).reduce((a, b) => a + b, 0), tours: 1, reasons });
const bucket = (dup: number, line: number) => ({
  tours: 40, tours_flagged: 6,
  checks: { duration: check({ extra_days: 5 }), same_place: check({ near_duplicate: dup, possible_duplicate: 1 }), not_a_pin: check({ linear_feature: line }), day_text: check({ no_day_text: 0 }) },
  gate: { reasons: ["near_duplicate", "linear_feature"], items: dup + line, tours: 2, pass: false },
});
const finding = (reason: string, name: string, over = {}) => ({ check: "same_place", reason, country: "Velmora", source_id: `src-${name}-0001`, tour_id: "t-1",
  title: "Copper Loop", day: 2, names: [name], destination_ids: ["d-1"], detail: null, keeper_id: null, km: null, ...over });
const report = (over = {}) => ({ checks: Object.keys(REASONS), reasons: REASONS, summary: { catalog: bucket(4, 3), by_country: { Velmora: bucket(4, 3) } },
  trend: [], page: 1, page_size: 50, total: 7, items: [finding("near_duplicate", "Quillmoor Pier"), finding("linear_feature", "Vessa River", { check: "not_a_pin" }), finding("zz_new_code", "Kelda")], ...over });
const COVERAGE = { countries: [{ country: "Velmora", live: 40, built: 30, partial: 1, in_graph: 30, stop_every_day: 20, build_cost_usd: 1 }],
  totals: { live: 40, built: 30, partial: 1, in_graph: 30, stop_every_day: 20, build_cost_usd: 1 } };

const facts = [{ text: "A stone pier from the old harbour.", kind: "what_it_is" }];
const sampled = (id: string, over = {}) => ({ card_id: id, stratum: "thin_facts", strata: ["thin_facts"], display_name: `Quillmoor ${id}`, locality: "Zorvan",
  region: "Kelda Province", country: "Velmora", naming_note: null, facts, atoms: 2, status: "auto_checked", verified_by: null, verified_at: null, sampled_verdict: null, ...over });
const SAMPLE = [sampled("one"), sampled("two"), sampled("three"), sampled("four", { status: "verified" }),
  sampled("five", { status: "rejected", sampled_verdict: { status: "rejected", error_kind: "fact", actor: "admin:u", at: null } })];

type Verdict = { id: string; body: Record<string, string> };

/** The page's reads, answered here; `sample` null = no weekly sample yet. Returns the requests the page sent. */
async function stub(page: Page, o: { validity?: () => object | null; coverage?: object | null; sample?: typeof SAMPLE | null; refuse?: string } = {}) {
  const sent = { validity: [] as string[], sample: 0, verdicts: [] as Verdict[] };
  const cards = o.sample === undefined ? SAMPLE.map((c) => ({ ...c })) : o.sample;
  await page.route("**/api/admin/places/coverage", (r) => (o.coverage === null ? r.fulfill({ status: 500, json: { detail: "stub" } }) : r.fulfill({ json: COVERAGE })));
  await page.route("**/api/admin/places/validity?*", (r) => {
    sent.validity.push(new URL(r.request().url()).search);
    const body = o.validity ? o.validity() : report();
    return body ? r.fulfill({ json: body }) : r.fulfill({ status: 500, json: { detail: "stub" } });
  });
  await page.route(/\/api\/admin\/content-quality\/place-cards(\/[^/?]+)?(\?|$)/, async (r) => {
    const id = new URL(r.request().url()).pathname.split("/place-cards")[1].slice(1);
    if (r.request().method() === "PATCH") {
      const body = r.request().postDataJSON() as Record<string, string>;
      sent.verdicts.push({ id, body });
      if (id === o.refuse) return r.fulfill({ status: 503, json: { detail: "stub refusal" } });
      const card = cards?.find((c) => c.card_id === id);
      if (card) Object.assign(card, { status: body.status }, body.sample_id ? { sampled_verdict: { status: body.status } } : {});
      return r.fulfill({ json: { card_id: id, status: body.status } });
    }
    if (id === "sample") {
      sent.sample += 1;
      if (!cards) return r.fulfill({ status: 404, json: { detail: "No weekly place card sample yet" } });
      return r.fulfill({ json: { sample_id: "s-1", created_at: "2026-12-28T03:00:00Z", mode: "weekly", week: "2026-W53", total: cards.length, checked: 1, cards } });
    }
    return r.fulfill({ json: { data: cards ?? [], total: cards?.length ?? 0, limit: 50, offset: 0 } });
  });
  return sent;
}

async function signIn(page: Page, baseURL: string | undefined, role: string) {
  const url = baseURL ?? "http://localhost:3001";
  await page.context().addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: role, url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
}

/** No sideways scroll, no serious axe finding in light and dark, and the screenshots when asked for. */
async function checkLook(page: Page, name: string) {
  for (const scheme of ["light", "dark"] as const) {
    await page.evaluate((s) => { document.documentElement.dataset.theme = s; }, scheme);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    // A tab changes its colours over 150 ms: axe (and a screenshot) in the middle of that reads a contrast no person sees.
    await expect.poll(() => page.evaluate(() => document.getAnimations()
      .filter((a) => a instanceof CSSTransition && a.playState === "running").length)).toBe(0);
    if (process.env.PLACES_SHOTS) await page.screenshot({ path: `${process.env.PLACES_SHOTS}/${name}-${scheme}.png`, fullPage: true });
    const { violations } = await new AxeBuilder({ page }).include("main").analyze();
    expect(violations.filter((v) => ["serious", "critical"].includes(v.impact ?? "")).map((v) => `${scheme} ${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
  }
}

const row = (page: Page, text: string) => page.locator("[data-kit-row]").filter({ hasText: text });
const tick = (page: Page, text: string) => row(page, text).getByRole("checkbox").check();

for (const [width, height] of [[1440, 900], [390, 844]] as const) {
  test(`Places opens on what blocks the map, counted (${width}px)`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height });
    await signIn(page, baseURL, "admin");
    const sent = await stub(page);
    await page.goto("/admin/places");
    await expect(page.getByTestId("places-queue").getByRole("button")).toHaveText(
      ["Blocks the map (7)", "Two pins for one place (4)", "Route shown as a pin (3)", "All findings (13)"]);
    expect(sent.validity[0]).toContain("gate=true");
    await expect(row(page, "Quillmoor Pier")).toContainText("Two pins for one place");
    await expect(row(page, "Quillmoor Pier")).toContainText("The duplicate merge joins the pins.");
    await expect(row(page, "Kelda")).toContainText("Zz new code");   // an unknown code, as the kit badge writes it
    await checkLook(page, `places-${width}`);
    await page.getByRole("button", { name: "Route shown as a pin (3)" }).click();
    await expect.poll(() => sent.validity.at(-1)).toContain("reason=linear_feature");
    expect(sent.validity.at(-1)).not.toContain("gate=");
    await page.getByLabel("Search tours and places").fill("pier");
    await expect.poll(() => sent.validity.at(-1)).toContain("q=pier");   // the server searches every page
  });

  test(`Place cards open on the cards of this week (${width}px)`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height });
    await signIn(page, baseURL, "admin");
    await stub(page);
    await page.goto("/admin/places/cards");
    await expect(page.getByRole("tab", { selected: true })).toHaveText("This week (4 left)");
    await expect(page.getByTestId("place-cards-week")).toHaveText("Week 2026-W53: 1 of 5 cards checked.");
    await expect(page.locator("[data-kit-row]")).toHaveCount(4);
    await expect(row(page, "Quillmoor one")).toContainText("Few facts");
    await expect(row(page, "Quillmoor one")).toContainText("A stone pier from the old harbour.");
    await checkLook(page, `cards-${width}`);
  });
}

test("Places: a failed read shows Retry and works again; failed coverage does not hide the queue", async ({ page, baseURL }) => {
  await signIn(page, baseURL, "admin");
  let up = false;
  await stub(page, { validity: () => (up ? report() : null), coverage: null });
  await page.goto("/admin/places");
  const failed = page.getByTestId("kit-load-error");
  await expect(failed).toContainText("the places to fix", { timeout: 15_000 });
  up = true;
  await failed.getByRole("button", { name: "Retry" }).click();
  await expect(page.getByTestId("places-queue")).toBeVisible();
  await expect(page.getByLabel("Country", { exact: true }).locator("option")).toHaveText(["All countries", "Velmora"]);
  await page.getByRole("tab", { name: "Coverage" }).click();
  await expect(failed).toContainText("the coverage of the places");
});

test("Place cards: a sampled reject says what is wrong, and a bulk run keeps the card that failed selected", async ({ page, baseURL }) => {
  await signIn(page, baseURL, "admin");
  const sent = await stub(page, { refuse: "two" });
  await page.goto("/admin/places/cards");
  for (const name of ["one", "two", "four"]) await tick(page, `Quillmoor ${name}`);
  await page.getByRole("button", { name: "Reject 3", exact: true }).click();
  const dialog = page.getByTestId("card-verdict-dialog");
  await expect(dialog).toContainText("Reject 3 place cards?");
  await expect(dialog).toContainText("text of every agency");
  await dialog.getByRole("button", { name: "Reject 3" }).click();
  await expect(dialog.getByRole("alert")).toHaveText("Choose what is wrong.");
  expect(sent.verdicts).toEqual([]);
  await dialog.getByLabel("Wrong fact").check();
  const reads = sent.sample;
  await dialog.getByRole("button", { name: "Reject 3" }).click();
  await expect(page.getByText("2 saved, 1 failed: stub refusal.")).toBeVisible();
  await expect(dialog).toBeHidden();
  const body = { status: "rejected", sample_id: "s-1", error_kind: "fact" };
  expect(sent.verdicts).toEqual(["one", "two", "four"].map((id) => ({ id, body })));
  expect(sent.sample).toBe(reads + 1);
  await expect(page.getByRole("tab", { selected: true })).toHaveText("This week (2 left)");
  await expect(row(page, "Quillmoor two").getByRole("checkbox")).toBeChecked();
  await expect(row(page, "Quillmoor three").getByRole("checkbox")).not.toBeChecked();
});

test("Place cards: All cards verifies the selected cards that are not verified yet; saved cards lose their tick", async ({ page, baseURL }) => {
  await signIn(page, baseURL, "admin");
  const sent = await stub(page);
  await page.goto("/admin/places/cards?status=auto_checked");
  await expect(page.getByRole("tab", { selected: true })).toHaveText("All cards");
  for (const name of ["one", "four"]) await tick(page, `Quillmoor ${name}`);
  await page.getByRole("button", { name: "Verify 1", exact: true }).click();
  await page.getByTestId("card-verdict-dialog").getByRole("button", { name: "Verify 1" }).click();
  await expect(page.getByText("1 saved")).toBeVisible();
  expect(sent.verdicts).toEqual([{ id: "one", body: { status: "verified" } }]);
  await expect(row(page, "Quillmoor one")).toContainText("Verified");
  await expect(page.locator("[data-kit-row] input[type=checkbox]:checked")).toHaveCount(0);
});

test("Place cards: the content role gives plain verdicts on this week's cards", async ({ page, baseURL }) => {
  await signIn(page, baseURL, "content");
  const sent = await stub(page);
  await page.goto("/admin/places/cards");
  await expect(page.getByRole("tab", { selected: true })).toHaveText("This week (3 left)");
  await row(page, "Quillmoor one").getByRole("button", { name: "Reject" }).click();
  await expect(page.getByRole("tab", { selected: true })).toHaveText("This week (2 left)");
  expect(sent.verdicts).toEqual([{ id: "one", body: { status: "rejected" } }]);
});

test("Place cards: no sample yet is not an error", async ({ page, baseURL }) => {
  await signIn(page, baseURL, "admin");
  await stub(page, { sample: null });
  await page.goto("/admin/places/cards");
  await expect(page.getByText("No weekly sample yet")).toBeVisible();
  await expect(page.getByTestId("kit-load-error")).toHaveCount(0);
  await page.getByTestId("place-cards-ready").getByRole("button", { name: "All cards" }).click();
  await expect(page).toHaveURL(/view=all/);
});

test("Place cards: a reader without verdict rights sees every card, no checkbox and never asks for the sample", async ({ page, baseURL }) => {
  await signIn(page, baseURL, "custom_places_reader");
  await page.context().addCookies([{ name: "cis_caps", value: encodeURIComponent("places.read"), url: baseURL ?? "http://localhost:3001", sameSite: "Lax" }]);
  const sent = await stub(page);
  await page.goto("/admin/places/cards?view=week");
  await expect(row(page, "Quillmoor one")).toBeVisible();
  await expect(page.getByRole("tab")).toHaveCount(0);
  await expect(page.getByTestId("place-cards-ready").getByRole("checkbox")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^(Verify|Reject)/ })).toHaveCount(0);
  expect(sent.sample).toBe(0);
});

for (const width of [1440, 390]) {
  test(`the place picker groups its results by country, each with its type (${width}px)`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 900 });
    await signIn(page, baseURL, "admin");
    await page.route("**/api/admin/content-workspace/options*", (r) => r.fulfill({ json: {
      countries: [{ iso2: "VN", name: "Vietnam" }, { iso2: "LA", name: "Laos" }], limits: { max_days: 21, min_inclusions: 1, min_exclusions: 0, bulk_max: 50 },
      tour_types: [], quick_inclusions: [], quick_exclusions: [], suppliers_available: false, two_person_publish: false,
      place_picker: { search_limit: 20, typed_allowed: true } } }));
    const place = (id: string, name: string, country: string | null, country_iso2: string | null, kind: string) => ({ id, name, country, country_iso2, kind });
    await page.route("**/api/admin/content-workspace/places?*", (r) => r.fulfill({ json: { available: true, limit: 20, items: [
      place("d-1", "Quillmoor", "Laos", "LA", "place"), place("d-2", "Quillmoor River", null, null, "route"), place("d-3", "Quillmoor Park", "Vietnam", "VN", "area")] } }));
    await page.goto("/admin/content-workspace/new");
    await page.getByLabel(/^Country/).first().selectOption("VN");
    const search = page.getByLabel("Search the catalog of places").first();
    await search.fill("quillmoor");
    const offers = page.getByTestId("place-offers");
    await expect(offers.getByRole("button")).toHaveText([/Quillmoor Park\s*Area/, /Quillmoor\s*Place/, /Quillmoor River\s*Route/]);
    expect(await offers.getByRole("group").evaluateAll((els) => els.map((e) => e.getAttribute("aria-label")))).toEqual(["Vietnam", "Laos", "Country not known"]);
    await offers.scrollIntoViewIfNeeded();
    await checkLook(page, `picker-${width}`);
    await search.press("Enter");
    await expect(page.getByRole("button", { name: "Remove Quillmoor", exact: true })).toBeVisible();
  });
}
