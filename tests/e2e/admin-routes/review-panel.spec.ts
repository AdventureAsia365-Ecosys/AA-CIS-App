// tests/e2e/admin-routes/review-panel.spec.ts
// AA-1303 — Compliance and Supply copy review in one panel with the same keys, in a real browser as the administrator on
// the stub API: J / K and Previous / Next through the records of the list, what stops the keys (a text field, a dialog on
// top, an unsaved reason), what a decision opens next, a refusal that keeps the typed text, who sees no decision, a queue
// that cannot be read, and both pages in English and Vietnamese, desktop and phone, light and dark, with axe. Two small
// neighbours of the same change are here too: the release drawer of Writing memory without a reason nobody can send, and
// the Days tab of the Review Queue for a reader. Every answer below is invented.

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { QUEUE_ROW, REVIEW_ID, workspace } from "./fixtures/review-source";

const AT = "2026-12-02T08:00:00Z";
const REASON = "Checked by hand, the subject is right.";
const LINK = "https://shop.example/tour";

const flag = (n: number, over: Record<string, unknown> = {}) => ({ flag_id: `flag-${n}`, tenant_name: "Corran Ridge Travel",
  kind: "subject_gate", stage: "write", tour_name: "Quillmoor Coast", channel: "blog", external_url: null, codes: ["no_aa_subject"],
  detail: { content_sha256: `sha-${n}` }, tenant_message: `Text ${n} is held.`, action: "none", draft_due_at: null, state: "open",
  resolution: null, resolved_at: null, resolved_by: null, created_at: AT, piece_title: `Piece ${n}`, ...over });
const flags = () => [
  flag(1, { codes: ["no_aa_subject", "off_catalog_link"], detail: { content_sha256: "sha-1", refused_links: [LINK] } }),
  flag(2),
  flag(3, { kind: "tour_retired", stage: "retirement", codes: ["tour_retired"], action: "notice_only" }),
];

const id = (n: number) => `00000000-0000-4000-8000-00000000090${n}`;
const NAMES = ["", "Osmere Lodge", "Tolvina House", "Brackwater Inn", "Velmora Rest"];
const draftOf = (n: number) => ({ id: `ver-${n}`, content_version: 2, supply_version: 1, origin: "llm", description: `Invented text ${n}.`,
  highlights: ["A quiet garden"], good_to_know: [], photos: [], status: "draft", based_on_version_id: null, llm_job_id: null,
  created_by: null, created_at: AT, reviewed_by: null, reviewed_at: null, review_note: null });
const entity = (n: number) => ({ id: id(n), source_system: "booking", source_id: `h-${n}`, entity_type: "hotel", service_type: null,
  title: NAMES[n], country_code: null, facts: { rooms: 12 }, applied_supply_version: 1, active: true, content_status: "in_review",
  published_version_id: null, created_at: AT, updated_at: AT });
const detail = (n: number, open: boolean, over: Record<string, unknown>) => ({ entity: entity(n), versions: [draftOf(n)],
  current_draft: open ? draftOf(n) : null, published: null, diff_base_version: 1, diff: open ? ["-An older text.", `+Invented text ${n}.`] : [],
  media: [], edit_in_booking_path: "/supply", ...over });
const listRow = (n: number) => ({ id: id(n), source_id: `h-${n}`, entity_type: "hotel", service_type: null, title: NAMES[n],
  country_code: null, applied_supply_version: 1, active: true, content_status: "in_review", updated_at: AT, open_drafts: 1 });

type Session = { role: string; read_only: boolean; reason: string | null };
const WRITER: Session = { role: "admin", read_only: false, reason: null };
type Refusal = { status: number; message: string };

/** The API in the browser. A decision takes the record off its list; `refuse` answers the next one with a refusal. */
async function serve(page: Page, base: string | undefined, session: Session = WRITER) {
  const url = base ?? "http://localhost:3001";
  await page.context().addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
  const api = { flags: flags(), drafts: [1, 2, 3], detail: {} as Record<string, unknown>, sent: [] as { path: string; body: unknown }[],
    queues: [] as string[], refuse: null as Refusal | null, queueFails: false };
  await page.route("**/api/admin/session", (r) => r.fulfill({ json: session }));
  await page.route("**/api/admin/tenant-qa/compliance?*", (r) => r.fulfill({ json: { data: api.flags, total: api.flags.length,
    open_counts: { subject_gate: api.flags.length, tour_retired: 0 } } }));
  await page.route("**/api/admin/supply-content?*", (r) => {
    const query = new URL(r.request().url()).searchParams;
    if (query.get("limit") === "200") {
      api.queues.push(query.toString());
      if (api.queueFails) return r.fulfill({ status: 500, json: { detail: "example" } });
    }
    return r.fulfill({ json: { items: api.drafts.map(listRow), total: api.drafts.length, by_status: { in_review: api.drafts.length } } });
  });
  await page.route(new RegExp(`/api/admin/supply-content/00000000-[-0-9]+$`), (r) => {
    const n = Number(r.request().url().slice(-1));
    return r.fulfill({ json: detail(n, api.drafts.includes(n), api.detail) });
  });
  await page.route(/\/(release|publish|reject)$/, (r) => {
    const path = new URL(r.request().url()).pathname.replace("/api/admin/", "");
    api.sent.push({ path, body: r.request().postDataJSON() });
    if (api.refuse) {
      const { status, message } = api.refuse;
      api.refuse = null;
      return r.fulfill({ status, json: { detail: { code: "example", message } } });
    }
    api.flags = api.flags.filter((f) => !path.includes(`/${f.flag_id}/`));
    api.drafts = api.drafts.filter((n) => !path.includes(id(n)));
    return r.fulfill({ json: {} });
  });
  return api;
}

const bar = (page: Page) => page.getByTestId("review-panel-bar");
const place = (page: Page) => page.getByTestId("review-position");
const move = (page: Page, name: "Previous" | "Next") => bar(page).getByRole("button", { name });
const question = (page: Page) => page.getByTestId("unsaved-close-confirm");
const drawer = (page: Page, n: number) => page.getByRole("dialog", { name: `Piece ${n}` });
const reason = (page: Page) => page.getByRole("dialog").getByLabel(/^Reason/);
const heading = (page: Page, n: number) => page.getByRole("heading", { level: 1, name: NAMES[n] });

/** Both pages, opened on their first record; `record` is what shows that record n is open. */
const PAGES = [
  { name: "Compliance", record: drawer, open: async (page: Page) => {
    await page.goto("/admin/tenant-qa/compliance", { waitUntil: "load" });
    await page.getByRole("cell", { name: "Piece 1" }).first().click({ timeout: 20_000 });
    await expect(place(page)).toHaveText("1 of 3");
  } },
  { name: "Supply copy", record: heading, open: async (page: Page) => {
    await page.goto(`/admin/supply-content/${id(1)}`, { waitUntil: "load" });
    await expect(place(page)).toHaveText("1 of 3", { timeout: 20_000 });
  } },
] as const;

for (const { name, record, open } of PAGES) {
  test(`${name}: J and K, Next and Previous move through the records and stop at the ends`, async ({ page, baseURL }) => {
    const api = await serve(page, baseURL);
    await open(page);
    await expect(move(page, "Previous")).toBeDisabled();
    await page.keyboard.press("k");                                    // the first one: nowhere to go
    await expect(record(page, 1)).toBeVisible();
    await page.keyboard.press("j");
    await expect(record(page, 2)).toBeVisible();
    await expect(place(page)).toHaveText("2 of 3");
    await page.keyboard.press("Control+j");                            // the browser's, not ours
    await expect(place(page)).toHaveText("2 of 3");
    await move(page, "Next").click();
    await expect(record(page, 3)).toBeVisible();
    await expect(place(page)).toHaveText("3 of 3");
    await expect(move(page, "Next")).toBeDisabled();
    await page.keyboard.press("j");
    await expect(place(page)).toHaveText("3 of 3");
    await page.keyboard.press("k");
    await expect(record(page, 2)).toBeVisible();
    await move(page, "Previous").click();
    await expect(record(page, 1)).toBeVisible();
    expect(api.sent, "a key decides nothing").toEqual([]);
  });
}

test("Compliance: a key typed in the reason stays there; outside the field an unsaved reason is asked about", async ({ page, baseURL }) => {
  await serve(page, baseURL);
  await PAGES[0].open(page);
  await reason(page).pressSequentially("jk jk");
  await expect(reason(page)).toHaveValue("jk jk");
  await expect(drawer(page, 1)).toBeVisible();
  await page.getByTestId("review-reasons").getByRole("button", { name: "What the tenant reads" }).click();   // the focus leaves the field
  await expect(page.getByRole("region", { name: "What the tenant reads" })).toBeFocused();
  await page.keyboard.press("j");
  await expect(question(page)).toBeVisible();
  await page.keyboard.press("j");                                                  // the question is on top
  await question(page).getByRole("button", { name: "Stay" }).click();
  await expect(question(page)).toHaveCount(0);
  await expect(reason(page)).toHaveValue("jk jk");
  await expect(place(page)).toHaveText("1 of 3");
  await move(page, "Next").click();
  await question(page).getByRole("button", { name: "Leave" }).click();
  await expect(drawer(page, 2)).toBeVisible();
  await expect(reason(page)).toHaveValue("");
});

test("Compliance: a release opens the next flag; the reasons are text; a retired tour has no decision; the last one closes", async ({ page, baseURL }) => {
  const api = await serve(page, baseURL);
  api.flags = [api.flags[2], api.flags[0], api.flags[1]];
  await page.goto("/admin/tenant-qa/compliance", { waitUntil: "load" });
  await page.getByRole("cell", { name: "Piece 3" }).first().click({ timeout: 20_000 });
  await expect(page.getByTestId("review-reasons")).toContainText("the tour is no longer offered");
  await expect(page.getByTestId("review-reasons")).toContainText("tenant asked to edit it");
  await expect(bar(page).getByRole("button", { name: "Release" })).toHaveCount(0);
  await expect(reason(page)).toHaveCount(0);
  await page.keyboard.press("j");
  await expect(page.getByTestId("review-reasons")).toContainText("no Adventure Asia tour, tour moment or place");
  await expect(page.getByTestId("review-reasons")).toContainText("Held: cannot be published");
  await page.getByRole("button", { name: "Sales links refused" }).click();
  await expect(page.getByRole("region", { name: "Sales links refused" })).toBeFocused();
  await expect(page.getByRole("region", { name: "Sales links refused" })).toContainText(LINK);

  await reason(page).fill(REASON);
  await bar(page).getByRole("button", { name: "Release" }).click();
  await expect(drawer(page, 2)).toBeVisible();
  await expect(drawer(page, 2)).toContainText("Released: Piece 1");
  await expect(reason(page)).toHaveValue("");
  await expect(place(page)).toHaveText("2 of 2");                                  // the list was read again
  expect(api.sent).toEqual([{ path: "tenant-qa/compliance/flag-1/release", body: { reason: REASON, content_sha256: "sha-1" } }]);
  await reason(page).fill(REASON);
  await bar(page).getByRole("button", { name: "Release" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText("Released: Piece 2")).toBeVisible();
});

for (const status of [409, 403]) {
  test(`Compliance: a refused release (${status}) keeps the drawer, its message and the reason`, async ({ page, baseURL }) => {
    const api = await serve(page, baseURL);
    await PAGES[0].open(page);
    api.refuse = { status, message: "An invented refusal." };
    await reason(page).fill(REASON);
    await bar(page).getByRole("button", { name: "Release" }).click();
    await expect(drawer(page, 1).getByRole("alert")).toContainText("An invented refusal.");
    await expect(reason(page)).toHaveValue(REASON);
    await expect(place(page)).toHaveText("1 of 3");
  });
}

test("Compliance: a refetch that fails keeps the open flag and what is typed", async ({ page, baseURL }) => {
  await serve(page, baseURL);
  await PAGES[0].open(page);
  await page.route("**/api/admin/tenant-qa/compliance?*", (r) => r.fulfill({ status: 500, json: { detail: "example" } }));
  await reason(page).fill(REASON);
  const failed = page.waitForResponse((r) => r.url().includes("/compliance?") && r.status() === 500);
  await bar(page).getByRole("button", { name: "Release" }).click();
  await failed;
  await reason(page).fill(REASON);
  const again = page.waitForResponse((r) => r.url().includes("/compliance?") && r.status() === 500);
  await again;                                                                     // the client's one retry
  await expect(drawer(page, 2)).toBeVisible();
  await expect(reason(page)).toHaveValue(REASON);
});

test("Supply copy: a dialog on top has the keys, and a letter typed in its note stays there", async ({ page, baseURL }) => {
  await serve(page, baseURL);
  await PAGES[1].open(page);
  await page.getByTestId("supply-reject").getByRole("button").click();
  await page.keyboard.press("j");                                                  // on the dialog, not in the note
  const note = page.getByRole("dialog").getByLabel(/^Note/);
  await note.pressSequentially("jk");
  await expect(note).toHaveValue("jk");
  await page.keyboard.press("Escape");
  await question(page).getByRole("button", { name: "Leave" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(place(page)).toHaveText("1 of 3");
  await expect(page).toHaveURL(new RegExp(id(1)));
});

test("Supply copy: publish and reject open the next draft and say what was done; the end stays", async ({ page, baseURL }) => {
  const api = await serve(page, baseURL);
  await PAGES[1].open(page);
  await expect(page.getByTestId("review-reasons")).toContainText("Ready to publish");
  await page.getByTestId("supply-publish").getByRole("button").click();
  await page.getByTestId("supply-confirm-publish").getByRole("button").click();
  await expect(heading(page, 2)).toBeVisible();
  await expect(page.getByText("Osmere Lodge: Published")).toBeVisible();
  await expect(place(page)).toHaveText("1 of 2");

  api.refuse = { status: 409, message: "An invented refusal." };
  await page.getByTestId("supply-reject").getByRole("button").click();
  await page.getByRole("dialog").getByLabel(/^Note/).fill("Too long");
  await page.getByTestId("supply-confirm-reject").getByRole("button").click();
  await expect(page.getByRole("dialog").getByRole("alert")).toContainText("An invented refusal.");
  await expect(page.getByRole("dialog").getByLabel(/^Note/)).toHaveValue("Too long");
  await page.getByTestId("supply-confirm-reject").getByRole("button").click();
  await expect(heading(page, 3)).toBeVisible();
  await expect(page.getByText("Tolvina House: Draft rejected.")).toBeVisible();

  await expect(place(page)).toHaveText("1 of 1");
  await page.getByTestId("supply-reject").getByRole("button").click();
  await page.getByTestId("supply-confirm-reject").getByRole("button").click();
  await expect(page.getByText("No open draft.")).toBeVisible();
  await expect(heading(page, 3)).toBeVisible();
  await expect(bar(page)).toHaveCount(0);                                          // nothing to decide, nowhere to go
  expect(api.sent.map((s) => s.path.split("/").pop())).toEqual(["publish", "reject", "reject", "reject"]);
});

test("Supply copy: the queue and the way back keep the filters of the list", async ({ page, baseURL }) => {
  const api = await serve(page, baseURL);
  await page.goto("/admin/supply-content?status=in_review&type=hotel", { waitUntil: "load" });
  await page.getByTestId("supply-content-row").first().click({ timeout: 20_000 });
  await expect(place(page)).toHaveText("1 of 3", { timeout: 20_000 });
  expect(api.queues.at(-1)).toBe("status=in_review&entity_type=hotel&has_draft=1&limit=200&offset=0");
  await page.keyboard.press("j");
  await expect(heading(page, 2)).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`${id(2)}\\?status=in_review&type=hotel$`));
  await expect(page.locator('main a[href="/admin/supply-content?status=in_review&type=hotel"]').first()).toBeVisible();
});

test("Supply copy: a page without an open draft offers the first waiting one", async ({ page, baseURL }) => {
  await serve(page, baseURL);
  await page.goto(`/admin/supply-content/${id(4)}`, { waitUntil: "load" });
  await expect(page.getByText("No open draft.")).toBeVisible({ timeout: 20_000 });
  await expect(place(page)).toHaveText("3 in the list");
  await expect(move(page, "Previous")).toBeDisabled();
  await move(page, "Next").click();
  await expect(heading(page, 1)).toBeVisible();
});

test("Supply copy: a queue that cannot be read leaves the page usable", async ({ page, baseURL }) => {
  const api = await serve(page, baseURL);
  api.queueFails = true;
  await page.goto(`/admin/supply-content/${id(1)}`, { waitUntil: "load" });
  await expect(page.getByTestId("supply-draft")).toBeVisible({ timeout: 20_000 });
  await expect.poll(() => api.queues.length).toBe(1);
  await expect(page.getByTestId("supply-reject")).toBeVisible();
  await expect(place(page)).toHaveCount(0);
  await page.keyboard.press("j");
  await page.getByTestId("supply-reject").getByRole("button").click();
  await page.getByTestId("supply-confirm-reject").getByRole("button").click();
  await expect(page.getByText("No open draft.")).toBeVisible();
  await expect(heading(page, 1)).toBeVisible();
});

for (const session of [{ role: "admin", read_only: true, reason: "role" }, { role: "admin", read_only: true, reason: "view_as" }]) {
  test(`a session that may not write (${session.reason}) reads and moves, and sees no decision`, async ({ page, baseURL }) => {
    await serve(page, baseURL, session);
    for (const { open, record } of PAGES) {
      await open(page);
      await expect(bar(page).getByRole("button", { name: /Release|Publish|Reject/ })).toHaveCount(0);
      await expect(page.getByLabel(/^Reason/)).toHaveCount(0);
      await page.keyboard.press("j");
      await expect(record(page, 2)).toBeVisible();
    }
  });
}

test("Supply copy: a role that sends for approval reads who publishes and keeps Reject", async ({ page, baseURL }) => {
  const api = await serve(page, baseURL);
  api.detail = { publish_refusal: "approval_required", publish_refusal_message: "example" };
  await PAGES[1].open(page);
  await expect(bar(page).getByTestId("supply-approval-note")).toContainText("Waiting for approval");
  await expect(page.getByTestId("supply-publish")).toHaveCount(0);
  await expect(page.getByTestId("supply-reject")).toBeVisible();
  await expect(page.getByTestId("supply-hand-over")).toBeVisible();
});

test("A and R move to the decision and send nothing; Enter then does what a click does", async ({ page, baseURL }) => {
  const api = await serve(page, baseURL);
  await PAGES[1].open(page);
  await page.keyboard.press("a");
  await expect(page.getByTestId("supply-publish").getByRole("button")).toBeFocused();
  await page.keyboard.press("r");
  await expect(page.getByTestId("supply-reject").getByRole("button")).toBeFocused();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.keyboard.press("?");
  for (const text of ["Next record", "Previous record", "Move to “Publish”", "Move to “Reject”"]) {
    await expect(page.getByTestId("kit-shortcuts")).toContainText(text);
  }
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("supply-reject").getByRole("button"), "the focus is back").toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog").getByLabel(/^Note/)).toBeVisible();

  await PAGES[0].open(page);
  await page.keyboard.press("r");                                                  // Compliance has no reject
  await page.keyboard.press("a");
  await expect(reason(page), "Release is off until there is a reason").toBeFocused();
  await reason(page).fill(REASON);
  await page.getByTestId("review-reasons").getByRole("button", { name: "What the tenant reads" }).click();
  await page.keyboard.press("a");
  await expect(bar(page).getByRole("button", { name: "Release" })).toBeFocused();
  expect(api.sent).toEqual([]);
});

test("Supply copy: A goes to what blocks the publish; without the right to publish there is no A", async ({ page, baseURL }) => {
  const api = await serve(page, baseURL);
  api.detail = { entity: { ...entity(1), active: false } };
  await PAGES[1].open(page);
  await expect(page.getByTestId("supply-publish").getByRole("button")).toBeDisabled();
  await page.keyboard.press("a");
  await expect(page.locator(":focus")).toContainText("Publish");
  await expect(page.locator(":focus").getByTestId("supply-blockers")).toBeVisible();
  api.detail = { publish_refusal: "approval_required", publish_refusal_message: "example" };
  await PAGES[1].open(page);
  await expect(bar(page)).not.toContainText("A goes to");
  await expect(bar(page)).toContainText("R goes to Reject");
});

const LOOKS = [["en", 1440, 900, "light"], ["vi", 1440, 900, "dark"], ["en", 390, 844, "dark"], ["vi", 390, 844, "light"]] as const;
for (const [lang, width, height, theme] of LOOKS) {
  test(`both pages fit and pass axe (${lang}, ${width}px, ${theme})`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height });
    await page.addInitScript((v) => window.localStorage.setItem("cis_theme", v), theme);
    await serve(page, baseURL);
    await page.context().addCookies([{ name: "cis_lang", value: lang, url: baseURL ?? "http://localhost:3001", sameSite: "Lax" }]);
    for (const [name, url] of [["compliance", "/admin/tenant-qa/compliance"], ["supply", `/admin/supply-content/${id(1)}`]]) {
      await page.goto(url, { waitUntil: "load" });
      if (name === "compliance") await page.getByText("Piece 1", { exact: true }).filter({ visible: true }).first().click({ timeout: 20_000 });
      await expect(place(page)).toHaveText(lang === "en" ? "1 of 3" : "1 trên 3", { timeout: 20_000 });
      await expect(bar(page).getByText(lang === "en" ? "J next · K previous" : "J tới · K lùi")).toHaveCount(width > 767 ? 1 : 0);
      await expect(move(page, "Next").or(bar(page).getByRole("button", { name: "Tiếp" }))).toBeInViewport({ ratio: 1 });
      const nav = page.getByTestId("admin-bottom-nav");
      if (name === "supply" && width < 768) {
        const [barBox, navBox] = [await bar(page).boundingBox(), await nav.boundingBox()];
        expect(barBox!.y + barBox!.height, "above the phone navigation").toBeLessThanOrEqual(navBox!.y);
      }
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(wide, `${name}: the page scrolls sideways`).toBeLessThanOrEqual(0);
      expect(await page.evaluate(() => document.documentElement.dataset.theme ?? "light")).toBe(theme);
      const { violations } = await new AxeBuilder({ page }).include(name === "supply" ? "main" : "[role=dialog]").analyze();
      expect(violations.filter((v) => ["serious", "critical"].includes(v.impact ?? "")).map((v) => `${v.id}: ${v.nodes[0]?.target}`)).toEqual([]);
      if (process.env.REVIEW_PANEL_SHOTS) await page.screenshot({ path: `${process.env.REVIEW_PANEL_SHOTS}/${name}-${lang}-${width}-${theme}.png` });
    }
  });
}

test("Writing memory: an active release with nothing before it asks for no reason", async ({ page, baseURL }) => {
  await serve(page, baseURL);
  const release = { release_id: "rel-9", writer: "t9_social", scope: "platform", tenant_id: null, release_no: 9, train_kind: "monthly",
    content_class: "empty", rule_ids: [], items_sha256: null, status: "active", r0_run_id: null, eval_run_id: null, shadow_run_id: null,
    previous_release_id: null as string | null, train_month: null, emergency_reason: null, emergency_ref: null, reverify: false,
    reverify_reasons: [], reverify_at: null, fingerprint: {}, approved_by: null, approved_at: AT, approval_ref: null, activated_at: AT,
    retired_at: null, retired_reason: null, rejected_by: null, rejected_reason: null, notes: null, created_by: null, created_at: AT, updated_at: null };
  await page.route("**/api/admin/writing-memory/releases?*", (r) => r.fulfill({ json: { items: [release], total: 1, limit: 200, offset: 0 } }));
  await page.route("**/api/admin/writing-memory/releases/active*", (r) => r.fulfill({ json: { items: [], writers: [] } }));
  await page.route("**/api/admin/writing-memory/releases/rel-9", (r) => r.fulfill({ json: { ...release, runs: {}, activation: null } }));
  const field = page.getByRole("dialog").getByPlaceholder(/^Why (roll|reject)/i);
  for (const previous of [null, "rel-8"]) {
    release.previous_release_id = previous;
    await page.goto("/admin/lab/writing-memory?tab=releases", { waitUntil: "load" });
    await page.getByRole("cell", { name: "t9_social" }).first().click({ timeout: 20_000 });
    if (previous) await expect(field).toBeVisible();
    else {
      await expect(page.getByRole("dialog")).toContainText(/no (earlier|previous) release/i);
      await expect(field).toHaveCount(0);
    }
  }
});

test("Review Queue: only a session that may edit reads how to edit the days", async ({ page, baseURL }) => {
  for (const readOnly of [true, false]) {
    await page.unrouteAll();
    await serve(page, baseURL, { role: "admin", read_only: readOnly, reason: readOnly ? "role" : null });
    await page.route("**/api/admin/review-queue?*", (r) => r.fulfill({ json: { data: [QUEUE_ROW], pagination: { total: 1 } } }));
    await page.route(`**/api/admin/review-queue/${REVIEW_ID}/findings`, (r) => r.fulfill({ json: workspace() }));
    await page.goto(`/admin/review/${REVIEW_ID}`, { waitUntil: "load" });
    await expect(page.getByText("Only the days to fix are shown.")).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText("Edit the text under each heading")).toHaveCount(readOnly ? 0 : 1);
  }
});
