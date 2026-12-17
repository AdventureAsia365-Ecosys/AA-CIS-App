// tests/e2e/admin-routes/review-source.spec.ts
// AA-1428 — the Review Queue's source check in a real browser, as the administrator on the stub API (admin-routes.yml):
// a doubtful sentence beside what the supplier wrote, the whole source opened at the passage, Keep with Undo and the
// optional reason, typing that survives a Keep, the sentences without a button (no stored check, elephant riding),
// another person's answer, English and Vietnamese, desktop and phone, keyboard, and axe (no serious or critical finding).
// The API is answered in the browser from fixtures/review-source.ts; its own behaviour is tested on Postgres
// (tests/integration/test_aa1428_review_answers_pg.py).

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { BREAKFAST, IT, LODGE, PATH, PIER, QUEUE_ROW, REVIEW_ID, RIDE, workspace } from "./fixtures/review-source";

const STAND_IN_TOKEN = "admin-route-check-stand-in";
const LAN = { by: "u-1", by_name: "Lan Vo", at: "2026-12-17T08:00:00Z" };

/** The review API in the browser. `refuse`: the next answer is refused once with this status and detail. */
async function reviewApi(page: Page, ws: ReturnType<typeof workspace> = workspace()) {
  const api = { sent: [] as Record<string, unknown>[], reads: 0, refuse: null as null | { status: number; detail: unknown } };
  await page.route("**/api/admin/review-queue?*", (r) => r.fulfill({ json: { data: [QUEUE_ROW], pagination: { total: 1 } } }));
  await page.route(`**/api/admin/review-queue/${REVIEW_ID}/findings`, (r) => {
    api.reads += 1;
    return r.fulfill({ json: ws });
  });
  await page.route(`**/api/admin/review-queue/${REVIEW_ID}/claims/label`, (r) => {
    const body = r.request().postDataJSON() as Record<string, unknown>;
    api.sent.push(body);
    if (api.refuse) {
      const { status, detail } = api.refuse;
      api.refuse = null;
      return r.fulfill({ status, json: { detail } });
    }
    const answer = body.kept === false ? null : { kind: "kept", basis: body.basis ?? null, ...LAN };
    return r.fulfill({ json: { rows_updated: 1, answer } });
  });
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

const open = async (page: Page) => {
  await page.goto(`/admin/review/${REVIEW_ID}`, { waitUntil: "load" });
  await expect(page.getByTestId("source-check-card").first()).toBeVisible({ timeout: 20_000 });
};
const day = (page: Page, n: number) => page.locator(`[data-day-index="${n - 1}"]`);
const card = (page: Page, text: string) => page.getByTestId("source-check-card").filter({ hasText: text });
const kept = (page: Page, text: string) => page.getByTestId("source-kept-row").filter({ hasText: text });
const fields = (page: Page) => page.getByRole("tab", { name: /Other fields|Trường khác/ }).click();

test("a sentence stands beside what the supplier wrote; the whole source opens at that place", async ({ page }) => {
  await reviewApi(page);
  await open(page);
  const path = card(page, PATH);
  await expect(path).toContainText("Check against the source · optional");
  await expect(path).toContainText("The computer is not sure. Read both sides and decide.");
  await expect(path).toContainText("What the supplier wrote · Field: Day 2");
  await expect(path).toContainText("Closest passage in the source");
  await expect(path).toContainText("Fern walk in the valley to the falls.");
  await expect(path).not.toContainText("Not in the source");              // the usual case: nothing is missing
  await path.getByRole("button", { name: "Show the whole source" }).click();
  const panel = page.getByRole("dialog", { name: "The whole source" });
  await expect(panel).toContainText("Please bring good shoes.");
  await expect(panel.locator("mark")).toHaveText("Fern walk in the valley to the falls.");
  await expect(panel.locator("mark")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(path.getByRole("button", { name: "Show the whole source" })).toBeFocused();
  // a weak match shows the whole day, and a fact of another day is named as such
  const second = day(page, 2).getByTestId("source-check-card").filter({ hasText: BREAKFAST });
  await expect(second).toContainText("No close sentence was found, so this is the whole part");
  await expect(second).toContainText("In day 1 of the source, not this day:");
  await fields(page);
  await expect(card(page, PIER)).toContainText("No passage in the source is about this. Compared with: Summary, Day 1, Day 2.");
  await expect(page.locator('[data-mark*="aa_highlights"]')).toHaveText(PIER);             // marked in its own line
  await card(page, IT).getByRole("button", { name: IT }).click();
  await expect.poll(() => page.locator("#rf-aa_summary").evaluate((el) => {
    const area = el as HTMLTextAreaElement;
    return area.value.slice(area.selectionStart, area.selectionEnd);
  })).toBe(IT);
});

test("typing survives a lost connection while another person saved", async ({ page, context }) => {
  const ws = workspace();
  const api = await reviewApi(page, ws);
  await open(page);
  const text = day(page, 1).getByRole("textbox", { name: "Day 1 text" });
  await text.fill("My unsaved day one.");
  ws.text_sha = "c".repeat(64);                                   // what the next read would bring
  await page.clock.setFixedTime(new Date(Date.now() + 120_000));  // the loaded review is not fresh any more
  const reads = api.reads;
  await context.setOffline(true);
  await page.evaluate(() => new Promise((r) => setTimeout(r, 300)));
  await context.setOffline(false);
  await page.waitForTimeout(1500);
  await expect(text).toHaveValue("My unsaved day one.");
  expect(api.reads).toBe(reads);
});

test("Keep folds the card with who and when, keeps the typing, and Undo brings it back", async ({ page }) => {
  const api = await reviewApi(page);
  await open(page);
  const text = day(page, 1).getByRole("textbox", { name: "Day 1 text" });
  await text.fill(`${await text.inputValue()} Typed and not saved.`);
  await card(page, PATH).getByRole("button", { name: "Correct, keep it" }).click();
  const row = kept(page, PATH);
  await expect(row).toContainText("Kept by Lan Vo on 17 Dec 2026");
  await expect(row).toBeFocused();
  await expect(card(page, PATH)).toHaveCount(0);
  await expect(text).toHaveValue(/Typed and not saved\.$/);
  expect(api.reads).toBe(1);                                              // no reload, so nothing can be overwritten
  await row.getByRole("button", { name: "General knowledge" }).click();
  await expect(row.getByRole("button", { name: "General knowledge" })).toHaveAttribute("aria-pressed", "true");
  await row.getByRole("button", { name: "Undo" }).click();
  await expect(card(page, PATH)).toBeVisible();
  expect(api.sent).toEqual([{ subject_key: "k-path", kept: true }, { subject_key: "k-path", kept: true, basis: "background" },
    { subject_key: "k-path", kept: false }]);
});

test("the same sentence on another day is asked, not kept along", async ({ page }) => {
  const api = await reviewApi(page);
  await open(page);
  await day(page, 1).getByRole("button", { name: "Correct, keep it" }).click();
  const row = kept(page, BREAKFAST);
  await expect(row).toContainText("The same sentence is also in Day 2.");
  await expect(day(page, 2).getByTestId("source-check-card").filter({ hasText: BREAKFAST })).toBeVisible();
  await row.getByRole("button", { name: "Keep it in Day 2 too" }).click();
  await expect(kept(page, BREAKFAST)).toHaveCount(2);
  expect(api.sent.map((s) => s.subject_key)).toEqual(["k-day1", "k-day2"]);
});

test("a sentence the checker read in two pieces is one card, kept and undone as a whole", async ({ page }) => {
  const one = workspace();
  const findings = one.findings.map((f) => ("check" in f && f.check?.subject_key === "k-path"
    ? { ...f, check: { ...f.check, subject_keys: ["k-path", "k-path-2"] } } : f));
  const api = await reviewApi(page, workspace({ findings }));
  await open(page);
  await card(page, PATH).getByRole("button", { name: "Correct, keep it" }).click();
  await expect(kept(page, PATH)).toHaveCount(1);
  await expect(card(page, PATH)).toHaveCount(0);
  await expect(kept(page, PATH)).not.toContainText("The same sentence is also in");
  await kept(page, PATH).getByRole("button", { name: "Undo" }).click();
  await expect(card(page, PATH)).toHaveCount(1);
  expect(api.sent).toEqual([{ subject_key: "k-path", also: ["k-path-2"], kept: true },
    { subject_key: "k-path", also: ["k-path-2"], kept: false }]);
  expect(api.reads).toBe(1);
});

test("no button where an answer cannot be stored or belongs elsewhere", async ({ page }) => {
  await reviewApi(page);
  await open(page);
  const ride = card(page, RIDE);
  await expect(ride.getByRole("button", { name: "Correct, keep it" })).toHaveCount(0);
  await ride.getByRole("button", { name: "Go to the elephant riding finding" }).click();
  await expect(day(page, 2).getByRole("button", { name: /Elephant riding/ })).toHaveAttribute("aria-current", "true");
  await fields(page);
  const lodge = card(page, LODGE);
  await expect(lodge).toContainText("Not in the source: 12");
  await expect(lodge).toContainText("The result of the old check is no longer stored");
  await expect(lodge.getByRole("button", { name: "Correct, keep it" })).toHaveCount(0);
});

test("an answer that was not stored leaves the card; another person's answer is asked about first", async ({ page }) => {
  const api = await reviewApi(page);
  await open(page);
  const keep = card(page, PATH).getByRole("button", { name: "Correct, keep it" });
  api.refuse = { status: 409, detail: { code: "not_stored", message: "x" } };
  await keep.click();
  await expect(page.getByText("The answer was not saved. Reload the page and try again.")).toBeVisible();
  await expect(card(page, PATH)).toBeVisible();
  const other = { code: "other_answer", message: "x", answer: { kind: "unsupported", basis: null, by: "u-2", by_name: "Minh Do", at: LAN.at } };
  api.refuse = { status: 409, detail: other };
  await keep.click();
  const ask = page.getByRole("alertdialog").or(page.getByRole("dialog"));
  await expect(ask).toContainText("Minh Do answered “Not in the source” on 17 Dec 2026.");
  await ask.getByRole("button", { name: "Leave it" }).click();
  await expect(card(page, PATH)).toBeVisible();
  api.refuse = { status: 409, detail: other };
  await keep.click();
  await ask.getByRole("button", { name: "Use my answer" }).click();
  await expect(kept(page, PATH)).toBeVisible();
  expect(api.sent.at(-1)).toEqual({ subject_key: "k-path", kept: true, replace: true });
});

test("all answered: the page says what happens next instead of asking for a draft", async ({ page }) => {
  const one = workspace();
  const only = one.findings.filter((f) => "check" in f && f.check?.subject_key === "k-path");
  await reviewApi(page, workspace({ findings: only }));
  await open(page);
  await card(page, PATH).getByRole("button", { name: "Correct, keep it" }).click();
  await expect(page.getByTestId("review-all-answered")).toContainText("All answered. Nothing to edit here");
  await expect(page.getByTestId("review-action-bar")).not.toContainText("save a draft first");
  await expect(kept(page, PATH)).toBeVisible();                            // still there, with its Undo
});

test("keyboard only: Tab reaches the buttons of a card and Enter keeps the sentence", async ({ page }) => {
  await reviewApi(page);
  await open(page);
  await card(page, PATH).getByRole("button", { name: PATH }).focus();
  await page.keyboard.press("Tab");
  await expect(card(page, PATH).getByRole("button", { name: "Show the whole source" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(card(page, PATH).getByRole("button", { name: "Correct, keep it" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(kept(page, PATH)).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(kept(page, PATH).getByRole("button", { name: "Undo" })).toBeFocused();
});

for (const [lang, width, height] of [["en", 1440, 900], ["vi", 1440, 900], ["en", 390, 844], ["vi", 390, 844]] as const) {
  test(`the cards fit and pass axe (${lang}, ${width}px)`, async ({ page, context, baseURL }) => {
    await context.addCookies([{ name: "cis_lang", value: lang, url: baseURL ?? "http://localhost:3001", sameSite: "Lax" }]);
    await page.setViewportSize({ width, height });
    await reviewApi(page);
    await open(page);
    await expect(card(page, PATH)).toContainText(lang === "vi" ? "không bắt buộc" : "optional");
    await card(page, PATH).getByRole("button", { name: lang === "vi" ? "Đúng, giữ lại" : "Correct, keep it" }).click();
    await expect(kept(page, PATH)).toContainText(lang === "vi" ? "Đã giữ bởi Lan Vo" : "Kept by Lan Vo");
    const look = async (name: string) => {
      const wide = await page.evaluate(() => [document.documentElement, document.querySelector("main")]
        .map((el) => (el ? el.scrollWidth - el.clientWidth : 0)));
      expect(Math.max(...wide), `${name}: the page scrolls sideways`).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).analyze();
      expect(violations.filter((v) => ["serious", "critical"].includes(v.impact ?? "")).map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
      if (process.env.REVIEW_SOURCE_SHOTS) {
        await page.screenshot({ path: `${process.env.REVIEW_SOURCE_SHOTS}/${name}-${lang}-${width}.png`, fullPage: true });
      }
    };
    await look("days");
    if (width === 390) {
      const box = await day(page, 1).getByRole("button", { name: lang === "vi" ? "Đúng, giữ lại" : "Correct, keep it" }).boundingBox();
      expect(box?.height).toBeGreaterThanOrEqual(44);
    }
    await fields(page);
    await expect(card(page, IT)).toBeVisible();
    await look("fields");
    await card(page, IT).getByRole("button", { name: lang === "vi" ? "Xem toàn bộ nguồn" : "Show the whole source" }).click();
    const panel = page.getByTestId("review-source-panel");
    await expect(panel.locator("mark")).toBeInViewport();
    await panel.evaluate((el) => Promise.all(el.getAnimations().map((a) => a.finished)));    // it slides in half clear
    await look("source");
  });
}
