// tests/e2e/admin-routes/review-remove.spec.ts
// AA-1428 — "Remove this sentence" of the Review Queue in a real browser, as the administrator on the stub API
// (admin-routes.yml): the before / after preview, copies ticked and the same figure not, what cannot be cut, the second
// question about text a traveller may need, the next sentence that leans on the one that goes, "Put into the text" with
// Undo, one draft save with the hash of each field, and the save that meets another person's: different days together,
// the same day, or a day that cannot be found for certain, side by side with nothing lost. A day's title opens its own
// editor, the day's own undo takes a removal back, reading other fields keeps the ticks, and the keyboard keeps its place. English and Vietnamese, desktop and phone, axe. The API is answered in the
// browser from fixtures/review-source.ts; its own behaviour is tested in tests/unit/quality/test_aa1428_sentence_cut.py
// and tests/integration/test_aa1428_review_cut_pg.py.

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import {
  BREAKFAST, CHAPEL, CUT_SUMMARY, IT, LODGE, PATH, QUEUE_ROW, REVIEW_ID, RIDE, breakfastPlan, chapelPlan, titleMatch, workspace,
} from "./fixtures/review-source";

type Body = Record<string, unknown>;

/** The review API in the browser. `plan` answers the preview; `saved` are the draft saves; `stale` refuses the next one. */
async function reviewApi(page: Page, plan: (take: string[] | null) => unknown = (take) => breakfastPlan(take)) {
  const api = { plans: [] as Body[], saved: [] as Body[], stale: null as null | { detail: unknown; now: unknown }, ws: workspace() as unknown };
  await page.route("**/api/admin/review-queue?*", (r) => r.fulfill({ json: { data: [QUEUE_ROW], pagination: { total: 1 } } }));
  await page.route(`**/api/admin/review-queue/${REVIEW_ID}/findings`, (r) => r.fulfill({ json: api.ws }));
  await page.route(`**/api/admin/review-queue/${REVIEW_ID}/sentences/plan`, (r) => {
    const body = r.request().postDataJSON() as Body;
    api.plans.push(body);
    return r.fulfill({ json: plan(body.take as string[] | null) });
  });
  await page.route("**/api/admin/tours/*/draft", (r) => {
    const body = r.request().postDataJSON() as Body;
    api.saved.push(body);
    if (!api.stale) return r.fulfill({ json: {} });
    const { detail, now } = api.stale;
    api.ws = now;
    api.stale = null;
    return r.fulfill({ status: 409, json: { detail } });
  });
  return api;
}

test.beforeEach(async ({ context, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  await context.addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
});

const open = async (page: Page) => {
  await page.goto(`/admin/review/${REVIEW_ID}`, { waitUntil: "load" });
  await expect(page.getByTestId("source-check-card").first()).toBeVisible({ timeout: 20_000 });
};
const day = (page: Page, n: number) => page.locator(`[data-day-index="${n - 1}"]`);
const text = (page: Page, n: number) => day(page, n).getByRole("textbox", { name: `Day ${n} text` });
const card = (page: Page, words: string) => page.getByTestId("source-check-card").filter({ hasText: words });
const dialog = (page: Page) => page.getByTestId("sentence-cut-dialog");
const banner = (page: Page) => page.getByTestId("sentence-cut-banner");
const removeOn = (page: Page, n: number) => day(page, n).getByTestId("source-check-card").filter({ hasText: BREAKFAST })
  .getByRole("button", { name: "Remove this sentence" }).click();

test("the preview shows before and after, copies are ticked and the same figure is not; Undo gives the text back", async ({ page }) => {
  const api = await reviewApi(page);
  await open(page);
  await text(page, 2).fill(`${await text(page, 2).inputValue()} `);       // a trailing space is no change of the text
  await removeOn(page, 1);
  const d = dialog(page);
  await expect(d.locator("del").first()).toContainText(BREAKFAST);
  await expect(d.getByRole("checkbox", { name: "Cut this sentence in Day 2" })).toBeChecked();
  await expect(d.getByRole("checkbox", { name: "Cut this sentence in Summary" })).not.toBeChecked();
  await expect(d).toContainText("Summary · Also has: 12 rooms");
  await expect(d.getByRole("checkbox", { name: "Cut this sentence in SEO meta" })).toBeDisabled();
  await expect(d).toContainText("The SEO text would be too short or incomplete. Edit it by hand.");
  await expect(d).toContainText("The same thing may be said in other words elsewhere. Please read these again:");
  await expect(d).toContainText("2 sentences go");
  expect(api.plans[0]).toMatchObject({ place: { field: "aa_itineraries", day_index: 0, item: null }, sentence: BREAKFAST, take: null });
  await d.getByRole("checkbox", { name: "Cut this sentence in Day 2" }).uncheck();
  await expect(d).toContainText("1 sentence goes");
  await d.getByRole("button", { name: "Edit Day 2 by hand" }).click();
  await d.getByRole("button", { name: "Put into the text" }).click();
  await expect(text(page, 1)).toHaveValue("Meet your guide at the pier.");
  await expect(banner(page)).toContainText("Put into the text, not saved yet. Press “Save draft”.");
  expect(api.saved).toEqual([]);                                          // nothing is saved by itself
  await expect(day(page, 1)).toContainText("Changed or removed. The new text has not been checked against the source.");
  await banner(page).getByRole("button", { name: "Day 2" }).click();      // what is left by hand, selected in the text
  await expect(text(page, 2)).toBeFocused();
  expect(await text(page, 2).evaluate((el: HTMLTextAreaElement) => el.value.slice(el.selectionStart, el.selectionEnd))).toBe(BREAKFAST);
  await banner(page).getByRole("button", { name: "Undo" }).click();
  await expect(text(page, 1)).toHaveValue(`Meet your guide at the pier. ${BREAKFAST}`);
  await expect(banner(page)).toHaveCount(0);
});

test("Undo is refused once the person typed in that text", async ({ page }) => {
  await reviewApi(page);
  await open(page);
  await removeOn(page, 1);
  await dialog(page).getByRole("button", { name: "Put into the text" }).click();
  await text(page, 1).fill("Meet your guide at the old pier.");
  await banner(page).getByRole("button", { name: "Undo" }).click();
  await expect(page.getByText("That text changed after the sentence was removed.")).toBeVisible();
  await expect(text(page, 1)).toHaveValue("Meet your guide at the old pier.");
});

test("one draft save carries every change and the hash of each field", async ({ page }) => {
  const api = await reviewApi(page);
  await open(page);
  await removeOn(page, 1);
  await expect(dialog(page).getByRole("checkbox", { name: "Cut this sentence in Summary" })).toBeEnabled();
  await dialog(page).getByRole("checkbox", { name: "Cut this sentence in Summary" }).check();
  await expect(dialog(page)).toContainText("3 sentences go");
  await dialog(page).getByRole("button", { name: "Put into the text" }).click();
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect.poll(() => api.saved.length).toBe(1);
  const [save] = api.saved as { fields: Record<string, string>; expected: Body; base_version_num: number;
    cuts: { field: string; sentence: string }[] }[];
  expect(save.fields.aa_itineraries).not.toContain(BREAKFAST);
  expect(save.fields.aa_itineraries).toContain(`${PATH} ${RIDE}`);
  expect(save.fields.aa_summary).toBe(`${CHAPEL} ${IT}`);
  expect(save.expected).toEqual({ aa_itineraries: "i".repeat(64), aa_summary: "s".repeat(64) });
  expect(save.base_version_num).toBe(4);
  expect(save.cuts).toHaveLength(3);         // the audit row names what "Remove this sentence" took out
  expect(save.cuts.map((c) => c.field)).toContain("aa_summary");
});

test("text a traveller may need asks a second time; what code cannot cut says why", async ({ page }) => {
  await reviewApi(page, (take) => breakfastPlan(take, { sensitive: ["fee"] }));
  await open(page);
  await removeOn(page, 1);
  const apply = dialog(page).getByRole("button", { name: "Put into the text" });
  await expect(dialog(page)).toContainText("This sentence is about a fee. A traveller may need it.");
  await expect(apply).toBeDisabled();
  await expect(dialog(page)).toContainText("Tick the confirmation above first.");
  await dialog(page).getByRole("checkbox", { name: "I read it and still want to remove it" }).check();
  await expect(apply).toBeEnabled();
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
  await expect(card(page, RIDE).getByRole("button", { name: "Remove this sentence" })).toHaveCount(0);
  await page.getByRole("tab", { name: /Other fields/ }).click();
  const lodge = card(page, LODGE);
  await expect(lodge.getByRole("button", { name: "Remove this sentence" })).toBeDisabled();
  await expect(lodge).toContainText("This is the only sentence of the field. Edit it by hand.");
  await lodge.getByRole("button", { name: "Edit by hand" }).click();
  await expect(page.locator("#rf-aa_summary")).toBeFocused();
});

test("the next sentence that may be about the one that goes is named and opened; typing meanwhile stops the change", async ({ page }) => {
  await reviewApi(page, () => chapelPlan({ half: ["The house of Cmdr."], known: ["Orla"] }));
  await open(page);
  await page.getByRole("tab", { name: /Other fields/ }).click();
  await card(page, CHAPEL).getByRole("button", { name: "Remove this sentence" }).click();
  await expect(dialog(page)).toContainText(`The next sentence may be about the one that goes: “${IT}”`);
  await expect(dialog(page)).toContainText("The search found nothing to list here.");
  await expect(dialog(page)).toContainText("Other sentences also have: Orla. They are not listed, because the source has the same names.");
  await expect(dialog(page)).toContainText("“The house of Cmdr.” Read it in the text after the change.");
  await dialog(page).getByRole("button", { name: "Put into the text" }).click();
  await expect(banner(page)).toContainText("Still to edit by hand:");
  await expect(banner(page).locator("..")).toBeFocused();
  await banner(page).getByRole("button", { name: "Summary" }).click();
  const area = page.locator("#rf-aa_summary");
  await expect(area).toBeFocused();
  expect(await area.evaluate((el: HTMLTextAreaElement) => [el.value, el.value.slice(el.selectionStart, el.selectionEnd)]))
    .toEqual([CUT_SUMMARY.after, IT]);
});

test("two sentences removed before one save: what the first left to edit stays listed, Undo goes back one at a time", async ({ page }) => {
  let plan: (take: string[] | null) => unknown = () => chapelPlan();
  const api = await reviewApi(page, (take) => plan(take));
  await open(page);
  await page.getByRole("tab", { name: /Other fields/ }).click();
  const summary = page.locator("#rf-aa_summary");
  const before = await summary.inputValue();
  await card(page, CHAPEL).getByRole("button", { name: "Remove this sentence" }).click();
  await dialog(page).getByRole("button", { name: "Put into the text" }).click();
  await page.getByRole("tab", { name: /Days/ }).click();
  plan = (take) => breakfastPlan(take);
  await removeOn(page, 1);
  await dialog(page).getByRole("button", { name: "Put into the text" }).click();
  await expect(banner(page)).toContainText("2 changes put into the text, not saved yet. Press “Save draft”.");
  await expect(banner(page)).toContainText("Still to edit by hand:");
  await banner(page).getByRole("button", { name: "Undo" }).click();               // the last one only
  await expect(text(page, 1)).toHaveValue(`Meet your guide at the pier. ${BREAKFAST}`);
  await banner(page).getByRole("button", { name: "Summary" }).click();
  await expect(summary).toHaveValue(CUT_SUMMARY.after);
  await banner(page).getByRole("button", { name: "Undo" }).click();               // then the first
  await expect(summary).toHaveValue(before);
  await expect(banner(page)).toHaveCount(0);
  // again, and the next sentence edited by hand: nothing is left to do, and one save carries it
  plan = () => chapelPlan();
  await card(page, CHAPEL).getByRole("button", { name: "Remove this sentence" }).click();
  await dialog(page).getByRole("button", { name: "Put into the text" }).click();
  await summary.fill("A chapel was built by fishermen long ago. The lodge has twelve rooms.");
  await expect(banner(page)).not.toContainText("Still to edit by hand:");
  expect(api.saved).toEqual([]);
});

test("a match in a day's title is named as the title and opens the title", async ({ page }) => {
  await reviewApi(page, (take) => breakfastPlan(take, {}, [titleMatch()]));
  await open(page);
  await removeOn(page, 1);
  await dialog(page).getByRole("button", { name: "Edit Title of Day 2 by hand" }).click();
  await dialog(page).getByRole("button", { name: "Put into the text" }).click();
  await banner(page).getByRole("button", { name: "Title of Day 2" }).click();
  const title = day(page, 2).getByRole("textbox").first();
  await expect(title).toBeFocused();
  expect(await title.evaluate((el: HTMLTextAreaElement) => el.value.slice(el.selectionStart, el.selectionEnd))).toBe("Ferns");
  await title.fill("Valley");
  await expect(banner(page)).not.toContainText("Still to edit by hand:");
});

test("the day's own undo takes the removal back: the banner goes and does not come back with typing", async ({ page }) => {
  await reviewApi(page);
  await open(page);
  await removeOn(page, 1);
  await dialog(page).getByRole("checkbox", { name: "Cut this sentence in Day 2" }).uncheck();
  await expect(dialog(page)).toContainText("1 sentence goes");
  await dialog(page).getByRole("button", { name: "Put into the text" }).click();
  await expect(banner(page)).toBeVisible();
  await day(page, 1).getByRole("button", { name: "Undo changes" }).click();
  await expect(text(page, 1)).toHaveValue(`Meet your guide at the pier. ${BREAKFAST}`);
  await expect(banner(page)).toHaveCount(0);
  await text(page, 1).fill("Typed.");
  await expect(banner(page)).toHaveCount(0);
});

test("reading another field stays in the preview: ticks and marks are kept", async ({ page }) => {
  await reviewApi(page);
  await open(page);
  await removeOn(page, 1);
  const d = dialog(page);
  await d.getByRole("checkbox", { name: "Cut this sentence in Summary" }).check();
  await d.getByRole("checkbox", { name: "Cut this sentence in Day 2" }).uncheck();
  await expect(d).toContainText("2 sentences go");
  await d.locator("summary", { hasText: "Summary" }).click();
  await expect(d.locator("details[open]")).toContainText(`${CHAPEL} ${IT}`);
  await expect(d.locator("details[open]")).not.toContainText(LODGE);                // with the ticked cut in it
  await expect(d.getByRole("checkbox", { name: "Cut this sentence in Summary" })).toBeChecked();
  await expect(d.getByRole("checkbox", { name: "Cut this sentence in Day 2" })).not.toBeChecked();
});

test("the keyboard keeps its place: after Cancel, Escape and the last Undo", async ({ page }) => {
  await reviewApi(page);
  await open(page);
  const button = day(page, 1).getByRole("button", { name: "Remove this sentence" });
  for (const close of [() => page.keyboard.press("Escape"), () => dialog(page).getByRole("button", { name: "Cancel" }).click()]) {
    await button.press("Enter");
    await expect(dialog(page).locator("del").first()).toBeVisible();
    await close();
    await expect(dialog(page)).toHaveCount(0);
    await expect(button).toBeFocused();
  }
  await button.press("Enter");
  await dialog(page).getByRole("button", { name: "Put into the text" }).click();
  await banner(page).getByRole("button", { name: "Undo" }).press("Enter");
  await expect(banner(page)).toHaveCount(0);
  await expect(text(page, 1)).toBeFocused();
});

/** The same review after another person saved: `body` is their day, `n` its number. */
function savedByAnother(n: number, body: string) {
  const ws = workspace();
  const days = ws.days.map((d) => (d.day === n ? { ...d, body } : d));
  return { ...ws, text_from: "draft", text_sha: "b".repeat(64), days, findings: [], draft: { id: "d-1", version_num: 5, base_version_num: 4,
    reason: "x", checks_passed: null, edited_at: null }, fields: { ...ws.fields, aa_itineraries:
    days.map((d) => d.heading + d.lead + d.body + d.trail).join("") }, field_shas: { aa_itineraries: "n".repeat(64) } };
}
const STALE = { code: "stale_fields", message: "x", by_name: "Minh Do", at: null, fields: [{ field: "aa_itineraries", current: "x" }] };

test("two people on different days: both edits are saved, and the page says so", async ({ page }) => {
  const api = await reviewApi(page);
  await open(page);
  await text(page, 1).fill("My day one.");
  api.stale = { detail: STALE, now: savedByAnother(2, "Their day two.") };
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("Saved. Minh Do changed other parts in the meantime; both are in the draft.")).toBeVisible();
  expect(api.saved).toHaveLength(2);
  const last = api.saved[1] as { fields: Record<string, string>; expected: Body };
  expect(last.fields.aa_itineraries).toContain("My day one.");
  expect(last.fields.aa_itineraries).toContain("Their day two.");
  expect(last.expected).toEqual({ aa_itineraries: "n".repeat(64) });
});

test("two people on the same day: both texts side by side, my edits stay, nothing is overwritten without a choice", async ({ page }) => {
  const api = await reviewApi(page);
  await open(page);
  await text(page, 1).fill("My day one.");
  api.stale = { detail: STALE, now: savedByAnother(1, "Their day one.") };
  await page.getByRole("button", { name: "Save draft" }).click();
  const d = page.getByTestId("stale-dialog");
  await expect(d).toContainText("Minh Do saved a change here after you opened the page. Your edits are still in the text.");
  const place = d.getByRole("region", { name: "Day 1" });
  await expect(place).toContainText("Saved by Minh Do");
  await expect(place).toContainText("Their day one.");
  await expect(place).toContainText("My day one.");
  await d.getByRole("button", { name: "Back to my edits" }).click();
  await expect(text(page, 1)).toHaveValue("My day one.");
  expect(api.saved).toHaveLength(1);
  api.stale = { detail: STALE, now: savedByAnother(1, "Their day one.") };
  await page.getByRole("button", { name: "Save draft" }).click();
  await d.getByRole("button", { name: "Save with my text here" }).click();
  await expect(d).toHaveCount(0);
  expect((api.saved.at(-1) as { fields: Record<string, string> }).fields.aa_itineraries).toContain("My day one.");
});

test("another person took my day out and put one in: nothing is saved, both texts are shown", async ({ page }) => {
  const api = await reviewApi(page);
  await open(page);
  await text(page, 1).fill("My day one.");
  const ws = workspace();
  const bodies = [ws.days[1].body, ws.days[2].body, "A new last day."];              // day 1 out, one added at the end
  const days = ws.days.map((d, i) => ({ ...d, body: bodies[i] }));
  const now = { ...savedByAnother(0, ""), days, fields: { ...ws.fields,
    aa_itineraries: days.map((d) => d.heading + d.lead + d.body + d.trail).join("") } };
  api.stale = { detail: STALE, now };
  await page.getByRole("button", { name: "Save draft" }).click();
  const d = page.getByTestId("stale-dialog");
  await expect(d).toContainText("it is not certain which day your edit belongs to. Nothing was saved.");
  const place = d.getByRole("region", { name: "Itinerary" });
  await expect(place).toContainText("A new last day.");
  await expect(place).toContainText("My day one.");
  await expect(d.getByRole("button", { name: "Save with my text here" })).toHaveCount(0);
  expect(api.saved).toHaveLength(1);                                                // the refused one only
  await d.getByRole("button", { name: "Back to my edits" }).click();
  await expect(text(page, 1)).toHaveValue("My day one.");
});

test("a day with the same text under another title is not taken for mine: nothing is saved", async ({ page }) => {
  const api = await reviewApi(page);
  await open(page);
  await text(page, 1).fill("My day one.");
  const ws = workspace();
  const days = ws.days.map((d) => (d.day === 1 ? { ...d, heading: `${d.heading_prefix}Another town` } : d));
  const now = { ...savedByAnother(0, ""), days, fields: { ...ws.fields,
    aa_itineraries: days.map((d) => d.heading + d.lead + d.body + d.trail).join("") } };
  api.stale = { detail: STALE, now };
  await page.getByRole("button", { name: "Save draft" }).click();
  const place = page.getByTestId("stale-dialog").getByRole("region", { name: "Itinerary" });
  await expect(place).toContainText("Another town");
  await expect(place).toContainText("My day one.");
  expect(api.saved).toHaveLength(1);                                                // the refused one only
});

for (const [lang, width, height] of [["en", 1440, 900], ["vi", 1440, 900], ["en", 390, 844], ["vi", 390, 844]] as const) {
  test(`the preview fits and passes axe (${lang}, ${width}px)`, async ({ page, context, baseURL }) => {
    await context.addCookies([{ name: "cis_lang", value: lang, url: baseURL ?? "http://localhost:3001", sameSite: "Lax" }]);
    await page.setViewportSize({ width, height });
    await reviewApi(page, (take) => breakfastPlan(take, { sensitive: ["fee"] }));
    await open(page);
    const vi = lang === "vi";
    const button = day(page, 1).getByRole("button", { name: vi ? "Bỏ câu này" : "Remove this sentence" });
    if (width === 390) expect((await button.boundingBox())?.height).toBeGreaterThanOrEqual(44);
    const look = async (name: string) => {
      const wide = await page.evaluate(() => [document.documentElement, document.querySelector("main"), document.querySelector('[role="dialog"]')]
        .map((el) => (el ? el.scrollWidth - el.clientWidth : 0)));
      expect(Math.max(...wide), `${name}: scrolls sideways`).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).analyze();
      expect(violations.filter((v) => ["serious", "critical"].includes(v.impact ?? "")).map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
      if (process.env.REVIEW_SOURCE_SHOTS) await page.screenshot({ path: `${process.env.REVIEW_SOURCE_SHOTS}/${name}-${lang}-${width}.png` });
    };
    if (process.env.REVIEW_SOURCE_SHOTS) {
      await day(page, 1).getByTestId("source-check-card").screenshot({ path: `${process.env.REVIEW_SOURCE_SHOTS}/card-${lang}-${width}.png` });
    }
    await button.click();
    await expect(dialog(page)).toContainText(vi ? "Chưa có gì được lưu." : "Nothing is saved yet.");
    await expect(dialog(page).locator("del").first()).toBeVisible();
    await page.evaluate(() => Promise.all(document.getAnimations().map((a) => a.finished.catch(() => {}))));
    await look("remove");
    await dialog(page).getByRole("checkbox", { name: vi ? "Tôi đã đọc và vẫn muốn bỏ câu này" : "I read it and still want to remove it" }).check();
    await dialog(page).getByRole("button", { name: vi ? "Đưa vào bài" : "Put into the text" }).click();
    await expect(banner(page)).toContainText(vi ? "Đã đưa vào bài, chưa lưu." : "Put into the text, not saved yet.");
    await look("removed");
  });
}

test("another sentence never shows the preview of the last one", async ({ page }) => {
  let wait: (() => void) | null = null;
  await reviewApi(page);
  await open(page);
  await removeOn(page, 1);
  await expect(dialog(page).locator("del").first()).toBeVisible();
  await dialog(page).getByRole("button", { name: "Cancel" }).click();
  await page.route(`**/api/admin/review-queue/${REVIEW_ID}/sentences/plan`, async (r) => {
    await new Promise<void>((go) => { wait = go; });
    await r.fulfill({ status: 404, json: { detail: { code: "sentence_gone", message: "x" } } });
  });
  await card(page, PATH).getByRole("button", { name: "Remove this sentence" }).click();
  await expect(dialog(page)).toContainText("Looking at the text…");
  await expect(dialog(page).locator("del")).toHaveCount(0);
  await expect.poll(() => wait !== null).toBe(true);
  wait!();
  await expect(dialog(page)).toContainText("Could not prepare the change.");
  await expect(dialog(page).getByRole("button", { name: "Put into the text" })).toBeDisabled();
});
