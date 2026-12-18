// tests/e2e/admin-routes/today-links.spec.ts (was my-work-tile-links.spec.ts)
// AA-1190 (S296 live check) — every My work tile opens its target page WITH the tile's filter after a CLIENT-SIDE
// click (a next/link <Link>), not only on a direct load. The live check found the Review Queue (?policy=none,
// ?policy=elephant_riding) and Data erasure (?tab=offboarding) opening unfiltered on a click while a typed URL filtered
// correctly: they read window.location.search once in a lazy useState, and on a client navigation the new page renders
// before the browser URL changes. lib/placeCardsView.test.mjs guards the source pattern; this spec proves the
// behaviour in a real browser.
//
// AA-1254: My work is now Today (/admin/today; /admin/my-work redirects there). The queues are rows of the kit
// NeedsYouNow: a queue too large for its listed items is ONE row whose action (`kit-needs-action-<key>`) opens the
// tile's page with the backend's filter; a queue that fits shows its items, each opening its own page. This is the
// parity check behind "each row opens its page with the same filter, so the number there matches the number here".
//
// Same project and setup as admin-routes.spec.ts (the runner's own `next start` against stub-api.mjs, the unsigned
// stand-in administrator session). Today's summary is answered in the browser from the fixture below (one queue per key
// of lib/myWork.ts MY_WORK_TILES, each with the backend's filter and link, api/routers/admin_my_work.py; nine waiting
// and no item listed, so every queue is one row); the Review Queue list is answered empty so its toolbar renders, Data
// erasure gets empty settings so its tabs render; every other read goes to the stub (503, the page's error state).
//
// For each queue with a filter: click its row on Today, record the page's /api/* reads, then load the same URL
// directly and record again. Every direct-load read that carries a filter pair (key=value of the queue's filter) must
// also be made after the click; a filter that never reaches an API read (a tab, a client-side list filter) is checked
// on screen instead (UI_CHECKS). A queue whose filter is visible neither way fails the run, so a new tile needs one.
// The last tests: an item row opens its own page, and the Review Queue follows Back / Forward.

import { expect, test, type Page } from "@playwright/test";
import { MY_WORK_TILES, tileHref, type MyWorkKey } from "../../../frontend/lib/myWork";
import { STATUS_REPLACES_TILE } from "../../../frontend/lib/openItems";

const STAND_IN_TOKEN = "admin-route-check-stand-in";
const QUIET_MS = 1_200;
const SETTLE_CAP_MS = 8_000;

// The backend's filter of each tile (api/routers/admin_my_work.py; the settings tile adds the app of its oldest
// proposal). Fixed values only.
const FILTERS: Record<MyWorkKey, Record<string, string>> = {
  settings_to_approve: { pending: "1", app: "cis" },
  compliance_exceptions_to_approve: { tab: "exceptions" },
  erasure_to_approve: { tab: "offboarding" },
  review_assigned_to_me: { assignee: "me" },
  review_waiting: { policy: "none" },
  supply_drafts: { has_draft: "1" },
  supply_no_description: { status: "draft" },
  aa_content_drafts: { status: "draft" },
  compliance_holds: {},
  ops_open_problems: {},
  review_held_by_policy: { policy: "elephant_riding" },
  place_cards_to_review: { status: "auto_checked" },
  tours_without_cover: { cover: "missing", tab: "tours" },   // S309 UAT D1: the list of those tours
  content_to_publish: {},                // AA-1406: the list of what waits for an approver
  sent_for_approval: { mine: "1" },      // AA-1406: the same list, what the caller sent
  s1_decided_for_you: { would_publish: "1" },   // AA-1410: held runs that would have published
};

// Bands of at most five rows each, so no row hides behind "Show N more".
const BAND: Partial<Record<MyWorkKey, string>> = {
  settings_to_approve: "decide", compliance_exceptions_to_approve: "decide", erasure_to_approve: "decide",
  review_assigned_to_me: "decide", review_waiting: "decide", review_held_by_policy: "watch",
  place_cards_to_review: "watch", tours_without_cover: "watch",
  // AA-1406: content_to_publish in "late" here only to keep every band at five rows or fewer (the fixture's bands are
  // not the backend's)
  content_to_publish: "late", sent_for_approval: "watch", s1_decided_for_you: "watch",
};
const REVIEW_ITEM = { id: "tour-7", label: "Everest Base Camp", type: "Tour", href: "/admin/review?policy=none&tour_id=tour-7",
  entered_at: "2026-11-26T08:00:00Z", due_at: null, band: "decide" };

const SUMMARY = {
  role: "admin",
  generated_at: "2026-11-27T08:00:00Z",
  contract: "open_items.v1",
  viewer: { is_business_owner: false },
  tiles: MY_WORK_TILES.map((t) => ({
    key: t.key, capability: t.capability, group: BAND[t.key] === "watch" ? "watch" : "work",
    counts_toward_total: BAND[t.key] !== "watch", filter: FILTERS[t.key], available: true, count: 9,
    oldest_at: "2026-11-20T08:00:00Z", band: BAND[t.key] ?? "do", href: tileHref(t, FILTERS[t.key]), items: [],
  })),
};
// One queue that fits in its listed item: it shows the item, not the queue.
const WITH_ITEM = {
  ...SUMMARY,
  tiles: SUMMARY.tiles.map((t) => (t.key === "review_waiting" ? { ...t, count: 1, items: [REVIEW_ITEM] } : t)),
};

// Data erasure draws its tabs only once its settings have loaded (an invented, empty registry).
const ERASURE_SETTINGS = {
  kind: "data_erasure", apply_enabled: false, tenant_retention_days: 30, dry_run_max_age_hours: 24, tenant_tables: [],
  traveller_scans: [], tenant_checklist: [], traveller_checklist: [],
};

// S309 UAT D1: Photos draws its tabs once its summary has loaded (an invented, empty catalogue); the Tours list with
// the cover filter answers the tile's own number.
const PHOTOS_SUMMARY = { countries: [], totals: { photos: 0, with_file: 0, with_tour: 0, unmatched: 0, rejected: 0,
  errors: 0, tours_covered: 0, active_tours: 9, source_bytes: 0, destinations: 0, destinations_with_cover: 0,
  manual: 0, tour_folders: 0 }, last_job: null, last_scheduled: null };
const NO_COVER_LIST = { tours: [], with_photos: 0, total: 9, cover: "missing" };

const EMPTY_REVIEW_PAGE = { data: [], pagination: { total: 0, page: 1, page_size: 25 }, facets: { countries: [], policy_reviews: 0 } };

const selectedTab = (page: Page, testId: string) => page.locator(`[data-testid="${testId}"] [role="tab"][aria-selected="true"]`);
// AA-1302: the Review Queue's tab (?policy=elephant_riding -> Held by policy; no filter -> Needs a fix). The older links
// that name rows of more than one tab (?policy=none, its count is Needs a fix + Ready to approve; ?tour_id=) open no tab.
const reviewTab = (page: Page) => selectedTab(page, "review-tabs");
const noReviewTab = async (page: Page) => {
  await expect(page.getByTestId("review-tabs")).toBeVisible();
  await expect(reviewTab(page)).toHaveCount(0);
};

// What the target page shows for a filter that never reaches an API read.
const UI_CHECKS: Partial<Record<MyWorkKey, (page: Page) => Promise<void>>> = {
  erasure_to_approve: async (page) => { await expect(selectedTab(page, "data-erasure-tabs")).toHaveText(/offboard/i); },
  compliance_exceptions_to_approve: async (page) => {
    await expect(selectedTab(page, "compliance-tabs")).toHaveText(/exception/i);
  },
  settings_to_approve: async (page) => { await expect(page.getByTestId("settings-pending-only")).toBeVisible(); },
  // AA-1302: the policy select became the queue's tabs; ?policy=none lists every row its tile counts (no tab)
  review_waiting: noReviewTab,
  review_held_by_policy: async (page) => { await expect(reviewTab(page)).toHaveText(/Held by policy/); },
  tours_without_cover: async (page) => {
    await expect(page.getByTestId("photos-cover-missing-total")).toHaveText("9 live tours without a cover photo");
  },
};

test.describe.configure({ mode: "parallel" });

test.beforeEach(async ({ context, baseURL, page }) => {
  const url = baseURL ?? "http://localhost:3001";
  await context.addCookies([
    { name: "cis_admin_token", value: STAND_IN_TOKEN, url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
  await page.route("**/api/admin/my-work/summary*", (r) => r.fulfill({ status: 200, json: SUMMARY }));
  await page.route("**/api/admin/review-queue?*", (r) => r.fulfill({ status: 200, json: EMPTY_REVIEW_PAGE }));
  await page.route("**/api/admin/job-runner/erasure", (r) => r.fulfill({ status: 200, json: ERASURE_SETTINGS }));
  await page.route("**/api/admin/photos/summary", (r) => r.fulfill({ status: 200, json: PHOTOS_SUMMARY }));
  await page.route("**/api/admin/photos/tour-coverage?*", (r) => r.fulfill({ status: 200, json: NO_COVER_LIST }));
});

/** Records the same-origin /api/* reads (path + query) and waits until none has been in flight for a while. */
function recorder(page: Page, origin: string) {
  const seen: string[] = [];
  let inflight = 0;
  let last = Date.now();
  let on = false;
  const isApi = (u: string) => u.startsWith(origin) && new URL(u).pathname.startsWith("/api/");
  page.on("request", (r) => {
    if (!isApi(r.url())) return;
    inflight++;
    last = Date.now();
    if (on) { const u = new URL(r.url()); seen.push(`${u.pathname}${u.search}`); }
  });
  const done = (r: { url(): string }) => { if (isApi(r.url())) { inflight = Math.max(0, inflight - 1); last = Date.now(); } };
  page.on("requestfinished", done);
  page.on("requestfailed", done);
  return {
    // the quiet window starts now: a page whose first read only starts after hydration is still waited for
    start() { seen.length = 0; on = true; last = Date.now(); },
    async settle(): Promise<string[]> {
      const t0 = Date.now();
      while (Date.now() - t0 < SETTLE_CAP_MS && (inflight > 0 || Date.now() - last < QUIET_MS)) await page.waitForTimeout(200);
      on = false;
      return [...seen];
    },
  };
}

/** The reads that carry one of the filter's key=value pairs. */
function filtered(reads: string[], filter: Record<string, string>): string[] {
  const pairs = Object.entries(filter);
  return reads.filter((r) => {
    const q = new URL(r, "http://x").searchParams;
    return pairs.some(([k, v]) => q.get(k) === v);
  });
}

async function openToday(page: Page) {
  await page.goto("/admin/today", { waitUntil: "load" });
  await expect(page.getByTestId("today-ready")).toBeAttached({ timeout: 20_000 });
}

test("the fixture has a filter for every tile key", () => {
  expect(Object.keys(FILTERS).sort()).toEqual(MY_WORK_TILES.map((t) => t.key).sort());
});

test("the old My work address lands on Today with its query string", async ({ page }) => {
  await page.goto("/admin/my-work?from=bookmark", { waitUntil: "commit" });
  await expect(page).toHaveURL(/\/admin\/today\?from=bookmark$/);
});

for (const def of MY_WORK_TILES) {
  const filter = FILTERS[def.key];
  if (!Object.keys(filter).length) continue; // opens the page's default view: nothing to carry
  if (def.key === STATUS_REPLACES_TILE) continue; // Today shows the status page's own rows for it (today-journey)
  const href = tileHref(def, filter);

  test(`queue ${def.key}: a click on its Today row opens ${href} filtered`, async ({ page, baseURL }) => {
    const origin = new URL(baseURL ?? "http://localhost:3001").origin;
    const rec = recorder(page, origin);
    await openToday(page);
    const link = page.getByTestId(`kit-needs-action-${def.key}`);
    await expect(link).toHaveAttribute("href", href);

    // the client-side click
    rec.start();
    await link.click();
    await page.waitForURL((u) => `${u.pathname}${u.search}` === href, { timeout: 20_000 });
    const clicked = await rec.settle();
    const ui = UI_CHECKS[def.key];
    if (ui) await ui(page);

    // the same URL loaded directly (the reference: it always filtered)
    rec.start();
    await page.goto(href, { waitUntil: "load" });
    const direct = await rec.settle();
    if (ui) await ui(page);

    const wanted = [...new Set(filtered(direct, filter))];
    expect(wanted.length > 0 || !!ui, `${href}: the filter reaches no API read and the tile has no UI check`).toBe(true);
    for (const r of wanted) expect(clicked, `${href}: a direct load reads ${r}; after the click it did not`).toContain(r);
  });
}

test("an item row opens its own page (the queue that fits shows its items, not one queue row)", async ({ page }) => {
  await page.route("**/api/admin/my-work/summary*", (r) => r.fulfill({ status: 200, json: WITH_ITEM }));
  await openToday(page);
  await expect(page.getByTestId("kit-needs-row-review_waiting")).toHaveCount(0);
  const link = page.getByTestId(`kit-needs-action-review_waiting:${REVIEW_ITEM.id}`);
  await expect(link).toHaveAttribute("href", REVIEW_ITEM.href);
  await link.click();
  await page.waitForURL((u) => `${u.pathname}${u.search}` === REVIEW_ITEM.href, { timeout: 20_000 });
  await noReviewTab(page);   // the tour's row may sit in Needs a fix or Ready to approve
});

test("Review Queue follows Back / Forward and a link without a filter", async ({ page, baseURL }) => {
  const origin = new URL(baseURL ?? "http://localhost:3001").origin;
  const rec = recorder(page, origin);
  await openToday(page);
  await page.getByTestId("kit-needs-action-review_waiting").click();
  await page.waitForURL(/\/admin\/review\?policy=none$/);
  await noReviewTab(page);

  // another link to the same page (the router pushes; the page stays mounted)
  rec.start();
  await page.evaluate(() => window.history.pushState(null, "", "/admin/review?policy=elephant_riding"));
  await expect(reviewTab(page)).toHaveText(/Held by policy/);
  expect(await rec.settle()).toContain("/api/admin/review-queue?status=pending&page=1&page_size=25&tab=policy");

  await page.goBack();
  await page.waitForURL(/\/admin\/review\?policy=none$/);
  await noReviewTab(page);
  await page.goForward();
  await page.waitForURL(/policy=elephant_riding$/);
  await expect(reviewTab(page)).toHaveText(/Held by policy/);

  // a person's pick holds on its URL; the menu link without a filter opens the first tab again
  await page.getByTestId("review-tabs").getByRole("tab", { name: /Ready to approve/ }).click();
  await expect(reviewTab(page)).toHaveText(/Ready to approve/);
  await page.evaluate(() => window.history.pushState(null, "", "/admin/review"));
  await expect(reviewTab(page)).toHaveText(/Needs a fix/);
});
