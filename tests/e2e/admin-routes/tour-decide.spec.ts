// tests/e2e/admin-routes/tour-decide.spec.ts
// AA-1304 — an approver decides a held tour from its tour workspace (/admin/tours/<key>, History & approvals), in a real
// browser on the stub API: approve, publish an edited draft and send back, each in three clicks; a tour with open checks
// has no decision there; who sees who decides (administrator, content lead, writer); a refusal and a version changed by
// somebody else in words; English and Vietnamese, desktop and phone, light and dark, keyboard and axe. The answers are
// invented; the routes behind the buttons are the Review Queue's (tests/integration/test_aa1377_review_publish_pg.py).

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { QUEUE_ROW, REVIEW_ID, workspace } from "./fixtures/review-source";

const TOUR_ID = QUEUE_ROW.tour_id;
const KEY = "quillmoor-coast-key";
const NAME = "Quillmoor Coast";
const SENT = "2026-12-17T08:00:00Z";
type Review = ReturnType<typeof workspace>;

const tour = (waiting: boolean) => ({
  summary: { tour_id: TOUR_ID, catalog_key: KEY, state: waiting ? "not_published" : "live", name: NAME, source_name: `${NAME} 3D`,
    subtitle: null, country: "Testland", country_iso2: "TL", duration: "3 days", group_size: null, best_time_to_go: null, sku: "QMC-3",
    entry_origin: "upload", lifecycle_stage: "active", master_status: null, published_at: null, quality_score: 8.4, locked: false,
    ingested_at: null },
  days: { source: "master", has_text: true, days: [{ day: 1, last_day: 1, title: "Arrive" }] },
  places: { available: true, count: 0, items: [] }, photos: { available: true, count: 0, items: [] },
  prices: { reference: { available: false, reason: "hidden" }, from_price: null, booking: { available: false } },
  supplier: { available: true, supplier: null, provider_text: null }, channels: { available: false },
  history: { available: true, versions: [{ id: "v-1", version_num: 4, status: waiting ? "hitl" : "approved", origin: "s1", created_at: SENT }],
    reviews: [{ id: REVIEW_ID, review_status: waiting ? "pending" : "approved", created_at: SENT, reviewed_at: null }], lifecycle: [],
    waiting: { available: true, reviews: waiting ? [{ id: REVIEW_ID, sent_at: SENT, sent_by: "Lan Vo" }] : [], draft: null } },
  missing: { available: true, live: false, items: [] },
});

/** The review with nothing open. */
const clean = (over: Record<string, unknown> = {}) => workspace({ findings: [], ...over });
/** An edited draft with one confirmation left, or none. */
const draft = (over: Record<string, unknown> = {}) => clean({ text_from: "draft", draft: { id: "v-2", version_num: 5,
  base_version_num: 4, reason: "Clearer", edited_at: SENT, checks_passed: null }, ...over });
const RIDE = { day: 2, day_index: 1, field: "aa_itineraries", item: null, start: 0, end: 3, code: "ELEPHANT_RIDING", severity: "confirm",
  message: "m", part: null };

type Refusal = { status: number; detail: unknown };
/** The API in the browser. A decision closes the review; `refuse` answers the next one with a refusal instead. */
async function api(page: Page, ws: Review, row: Record<string, unknown> = {}, mode = "publishes") {
  const state = { ws, open: true, sent: [] as { path: string; body: unknown }[], refuse: null as Refusal | null, gone: false,
    exported: true };
  await page.route("**/api/admin/session", (r) => r.fulfill({ json: { role: "admin", read_only: false, reason: null, content_publish: mode } }));
  await page.route("**/api/admin/quality/thresholds*", (r) => r.fulfill({ json: { pass_line: 7, score_bands: null, seo_bands: null } }));
  await page.route(`**/api/admin/tour-workspace/${KEY}`, (r) => r.fulfill({ json: tour(state.open) }));
  await page.route("**/api/admin/review-queue?*", (r) => r.fulfill({ json: { data: state.open ? [{ ...QUEUE_ROW, created_at: SENT,
    score_overall: 8.4, failures: [], failure_summary: "", block: { kind: "other", label: "Held" }, ...row }] : [], pagination: {} } }));
  await page.route(`**/api/admin/review-queue/${REVIEW_ID}/findings`, (r) => r.fulfill({ json: state.ws }));
  await page.route(new RegExp(`/api/admin/review-queue/${REVIEW_ID}/(approve|reject|publish)$`), (r) => {
    state.sent.push({ path: r.request().url().split("/").pop()!, body: r.request().postDataJSON() });
    if (state.refuse) {
      const { status, detail } = state.refuse;
      state.refuse = null;
      if (state.gone) state.open = false;
      return r.fulfill({ status, json: { detail } });
    }
    state.open = false;
    return r.fulfill({ json: { status: "ok", exported: state.exported } });
  });
  return state;
}

async function signIn(context: BrowserContext, url: string, role: string, lang = "en") {
  await context.addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: role, url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check", url, sameSite: "Lax" },
    { name: "cis_lang", value: lang, url, sameSite: "Lax" },
  ]);
}
const held = (page: Page) => page.getByTestId("tw-held");
async function open(page: Page) {
  await page.goto(`/admin/tours/${KEY}`, { waitUntil: "load" });
  await expect(held(page).getByTestId("tw-held-version")).toBeVisible({ timeout: 20_000 });
}
/** Counts the clicks of a decision, the opening of the workspace excluded. */
const clicks = (page: Page) => page.addInitScript(() => {
  const w = window as unknown as { clicks: number };
  w.clicks = 0;
  document.addEventListener("click", (e) => { if (e.isTrusted) w.clicks += 1; }, true);
});
const counted = (page: Page) => page.evaluate(() => (window as unknown as { clicks: number }).clicks);
const outcome = (page: Page) => page.getByTestId("tw-held-outcome");
const focusedInSection = (page: Page) => page.evaluate(() => !!document.activeElement?.closest('[data-testid="tw-held"]'));

test.beforeEach(async ({ context, page, baseURL }) => {
  await signIn(context, baseURL ?? "http://localhost:3001", "admin");
  await clicks(page);
});

test("approve in three clicks at most; the new state shows without a reload", async ({ page }) => {
  const s = await api(page, clean(), { held_for_approval: true });
  await open(page);
  await expect(held(page)).toContainText("Version v4 waits for review");
  await expect(held(page)).toContainText("Rewrite started by Lan Vo, sent to review · 17 Dec 2026");
  await expect(held(page)).toContainText("It passed every check and waits for a person to approve it.");
  await page.getByTestId("tw-held-approve").click();
  await page.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
  await expect(outcome(page)).toContainText("v4 is now the live text on Master");
  expect(await counted(page)).toBeLessThanOrEqual(3);
  await expect(page.getByTestId("tw-held-version")).toHaveCount(0);
  await expect(page.getByTestId("tour-workspace").getByText("Live", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Waiting for review" })).toHaveCount(0);
  await expect.poll(() => focusedInSection(page)).toBe(true);
  expect(s.sent).toEqual([{ path: "approve", body: null }]);
});

test("an approval whose publish did not finish is not called live", async ({ page, context, baseURL }) => {
  for (const [lang, said, toast] of [["en", "the approval of v4 is saved, but publishing it to Master did not finish",
    "Approved, but publishing it to Master did not finish."],
  ["vi", "đã lưu quyết định duyệt v4, nhưng bước đưa lên Master chưa hoàn tất",
    "Đã duyệt nhưng bước đưa lên Master chưa hoàn tất."]] as const) {
    await page.unrouteAll();
    await signIn(context, baseURL ?? "http://localhost:3001", "admin", lang);
    const s = await api(page, clean());
    s.exported = false;
    await open(page);
    await page.getByTestId("tw-held-approve").click();
    await page.getByRole("dialog").getByRole("button", { name: lang === "en" ? "Approve" : "Duyệt" }).click();
    await expect(outcome(page)).toContainText(said);
    await expect(outcome(page)).not.toContainText(/is now the live text|giờ là nội dung đang chạy/);
    await expect(page.getByText(toast)).toBeVisible();   // the toast the Review Queue page shows too
  }
});

test("publish an edited draft with its confirmation in three clicks, through the queue's dialog", async ({ page }) => {
  const s = await api(page, draft({ findings: [RIDE] }));
  await open(page);
  await expect(page.getByTestId("tw-held-approve")).toHaveCount(0);        // never the older text beside a draft
  await page.getByTestId("tw-held-publish").click();
  const dialog = page.getByTestId("review-publish-dialog");
  const publish = dialog.getByRole("button", { name: "Publish to Master" });
  await expect(publish).toBeDisabled();
  await dialog.getByRole("checkbox").click();
  await publish.click();
  await expect(outcome(page)).toContainText("draft v5 is now the live text on Master");
  expect(await counted(page)).toBe(3);
  await expect(dialog).toHaveCount(0);
  await expect.poll(() => focusedInSection(page)).toBe(true);
  expect(s.sent).toEqual([{ path: "publish", body: { text_sha: "a".repeat(64), confirm: ["ELEPHANT_RIDING"] } }]);
});

test("send back with a reason in two clicks, by keyboard too; Escape gives the focus back", async ({ page }) => {
  const s = await api(page, clean());
  await open(page);
  const back = page.getByTestId("tw-held-reject");
  await back.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(back).toBeFocused();
  await page.keyboard.press("Enter");
  await page.getByRole("dialog").getByRole("textbox").fill("Name the inn on day 2.");
  await page.getByTestId("review-reject-confirm").getByRole("button").press("Enter");
  await expect(outcome(page)).toContainText("The reason is kept for the writer.");
  await expect.poll(() => focusedInSection(page)).toBe(true);
  expect(s.sent[0].path).toBe("reject");
  expect(s.sent[0].body).toMatchObject({ note: "Name the inn on day 2.", reason_code: expect.any(String) });
});

for (const [what, ws] of [["the AI version", workspace()], ["an edited draft", workspace({ text_from: "draft",
  draft: { id: "v-2", version_num: 5, base_version_num: 4, reason: "r", edited_at: SENT, checks_passed: true } })]] as const) {
  test(`open checks: ${what} cannot go live from here, the review is one link away`, async ({ page }) => {
    await api(page, ws, { score_overall: 9.5 });
    await open(page);
    await expect(page.getByTestId("tw-held-open")).toContainText("7 sentences to check against the source");
    await expect(page.getByTestId("tw-held-in-queue")).toBeVisible();
    await expect(page.getByTestId("tw-held-approve")).toHaveCount(0);
    await expect(page.getByTestId("tw-held-publish")).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Open the review" })).toHaveAttribute("href", `/admin/review/${REVIEW_ID}`);
  });
}

test("a content lead decides; a writer reads who does, without a button", async ({ page, context, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  await signIn(context, url, "content_lead");
  await api(page, clean());
  await open(page);
  await expect(page.getByTestId("tw-held-approve")).toBeEnabled();
  await expect(page.getByTestId("tw-held-reject")).toBeEnabled();
  await page.unrouteAll();
  await signIn(context, url, "content");
  await api(page, clean({ publish_refusal: "approval_required", publish_refusal_message: "x" }), { assignment: { assignee_id: "u-1",
    assignee_name: "Lan Vo", assignee_active: true, assigned_at: SENT, due_at: SENT, due_state: "upcoming" } }, "approval_required");
  await open(page);
  await expect(page.getByTestId("tw-held-note")).toContainText("an administrator or a content lead publishes this");
  await expect(held(page)).toContainText("Waiting for Lan Vo");
  for (const id of ["tw-held-approve", "tw-held-publish", "tw-held-reject"]) await expect(page.getByTestId(id)).toHaveCount(0);
});

test("an open edit based on another version: decided in the review, and the sent draft is named", async ({ page }) => {
  await api(page, clean({ draft_conflict: { version_num: 6, base_version_num: 3 } }));
  const t = tour(true);
  const mark = { version_num: 6, base_version_num: 3, sent_at: SENT, sent_by: "Lan Vo", current: true };
  await page.route(`**/api/admin/tour-workspace/${KEY}`, (r) => r.fulfill({ json: { ...t, history: { ...t.history,
    waiting: { ...t.history.waiting, draft: mark } } } }));
  await open(page);
  await expect(page.getByTestId("tw-held-conflict")).toContainText("This tour has another open edit (v6, from v3).");
  await expect(page.getByTestId("tw-held-in-queue")).toBeVisible();
  await expect(page.getByTestId("tw-held-approve")).toHaveCount(0);
  await expect(page.getByTestId("tw-held-publish")).toHaveCount(0);
  await expect(page.getByTestId("tw-sent-draft")).toContainText("Edited by a person as draft v6 · sent for approval by Lan Vo");
});

test("a custom role without review decisions reads who approves a clean version", async ({ page, context, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  await signIn(context, url, "custom_desk");
  await context.addCookies([{ name: "cis_caps", value: encodeURIComponent("content.read,content.write,content.publish"), url,
    sameSite: "Lax" }]);
  await api(page, clean());
  await open(page);
  await expect(page.getByTestId("tw-held-note")).toContainText("waits for an administrator or a content lead");
  for (const id of ["tw-held-approve", "tw-held-publish", "tw-held-reject"]) await expect(page.getByTestId(id)).toHaveCount(0);
});

test("a refusal is said in words; a text somebody changed starts the confirmations again", async ({ page }) => {
  const s = await api(page, draft({ findings: [RIDE] }));
  await open(page);
  await page.getByTestId("tw-held-publish").click();
  await page.getByTestId("review-publish-dialog").getByRole("checkbox").click();
  s.refuse = { status: 409, detail: { code: "stale_text", message: "The text changed since you read it." } };
  s.ws = draft({ findings: [RIDE], text_sha: "b".repeat(64) });
  await page.getByRole("button", { name: "Publish to Master" }).click();
  await expect(outcome(page)).toContainText("The decision was not saved. The page now shows the latest state.");
  await expect(outcome(page)).toContainText("The text changed since you read it.");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect.poll(() => focusedInSection(page)).toBe(true);
  await page.getByTestId("tw-held-publish").click();
  await expect(page.getByTestId("review-publish-dialog").getByRole("checkbox")).not.toBeChecked();
});

test("somebody else decided first: a refused send back keeps the note until the dialog closes", async ({ page }) => {
  const s = await api(page, clean());
  await open(page);
  await page.getByTestId("tw-held-reject").click();
  const note = page.getByRole("dialog").getByRole("textbox");
  await note.fill("Name the inn on day 2.");
  Object.assign(s, { refuse: { status: 409, detail: "Review already processed or not found" }, gone: true });
  await page.getByTestId("review-reject-confirm").getByRole("button").click();
  await expect(page.getByText("Review already processed or not found").first()).toBeVisible();
  await expect(note).toHaveValue("Name the inn on day 2.");
  await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();
  // AA-1484: the typed note is not saved, so Cancel asks before it is lost.
  await page.getByTestId("unsaved-close-confirm").getByRole("button", { name: "Leave" }).click();
  await expect(outcome(page)).toContainText("Review already processed or not found");
  await expect(page.getByTestId("tw-held-version")).toHaveCount(0);
});

test("a draft sent for approval with no waiting review is named, with the way to publish it", async ({ page }) => {
  const s = await api(page, clean());
  s.open = false;
  const t = tour(false);
  const mark = { version_num: 6, base_version_num: 4, sent_at: SENT, sent_by: "Lan Vo", current: true };
  await page.route(`**/api/admin/tour-workspace/${KEY}`, (r) => r.fulfill({ json: { ...t, history: { ...t.history,
    waiting: { available: true, reviews: [], draft: mark } } } }));
  await page.goto(`/admin/tours/${KEY}`, { waitUntil: "load" });
  const line = page.getByTestId("tw-sent-draft");
  await expect(line).toContainText("Edited by a person as draft v6 · sent for approval by Lan Vo · 17 Dec 2026", { timeout: 20_000 });
  await expect(line.getByRole("link", { name: "Open the draft" })).toHaveAttribute("href", `/admin/master-content?tour=${TOUR_ID}`);
});

for (const [width, height] of [[1440, 900], [390, 844]] as const) {
  for (const scheme of ["light", "dark"] as const) {
    test(`Vietnamese, ${width}px, ${scheme}: words, no sideways scroll, axe`, async ({ page, context, baseURL }) => {
      await signIn(context, baseURL ?? "http://localhost:3001", "admin", "vi");
      await page.setViewportSize({ width, height });
      await page.addInitScript((mode) => localStorage.setItem("aa-theme", mode), scheme);
      await page.addInitScript((v) => window.localStorage.setItem("cis_theme", v), scheme);
      await api(page, draft({ findings: [RIDE] }));
      await open(page);
      expect(await page.evaluate(() => document.documentElement.dataset.theme ?? "light")).toBe(scheme);
      await expect(held(page)).toContainText("Phiên bản v4 đang chờ duyệt");
      await expect(held(page)).toContainText("Đã có người sửa thành bản nháp v5");
      await expect(held(page)).toContainText("1 xác nhận");
      await expect(held(page)).not.toContainText(/Still open|waits for|Open the review/);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).include('[data-testid="tw-history"]').analyze();
      expect(violations.filter((v) => ["serious", "critical"].includes(v.impact ?? "")).map((v) => `${v.id}: ${v.nodes[0]?.target}`)).toEqual([]);
      if (process.env.TOUR_DECIDE_SHOTS) {
        await page.getByTestId("tw-history").screenshot({ path: `${process.env.TOUR_DECIDE_SHOTS}/decide-vi-${width}-${scheme}.png` });
      }
    });
  }
}
