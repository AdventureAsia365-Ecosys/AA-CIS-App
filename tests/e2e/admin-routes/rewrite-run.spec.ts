// tests/e2e/admin-routes/rewrite-run.spec.ts
// AA-1305 — a tour rewrite run lives on the server, in a real browser as the administrator on the stub API
// (admin-routes.yml): one request starts it, the page is closed, and a page opened later still shows the run and its
// progress; the result stays readable after it ended; Stop asks first and leaves the running tours alone; a long tour
// is never called failed; a refused start names the tours and starts nothing. English and Vietnamese, light and dark,
// desktop and phone, axe. The "server" below answers in the browser context, so it outlives a closed page like the real
// one; the real run is tested in tests/integration/test_aa1305_rewrite_run_db.py. Invented tours only.

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";

type Status = "queued" | "running" | "done" | "failed" | "stopped" | "skipped";
const NAMES = ["Quenna Walk", "Ombre Lake Days", "Tarn Hill Ride", "Vessel Bay Sail", "Corin Forest Camp"];
const id = (n: number) => `00000000-0000-4000-8000-0000000001${n}0`;
const listed = NAMES.map((src_name, n) => ({
  tour_id: id(n), src_name, country: "Vietnam", pipeline_status: "ingested", ingest_at: "2026-12-20T08:00:00Z", source_id: null,
  batch_id: null, filename: "invented.xlsx", rewrite_count: 0, last_rewritten_at: null, in_review: false,
}));

/** The runs of the API, kept by the browser context: closing a page changes nothing here. */
async function server(context: BrowserContext) {
  const api = {
    run: null as null | { status: Status[]; tours: string[] }, starts: [] as Record<string, unknown>[], stops: 0,
    refuse: null as null | object, fail: false,
    begin(status: Status[]) { api.run = { status, tours: listed.slice(0, status.length).map((t) => t.tour_id) }; },
  };
  const view = () => {
    const { status, tours } = api.run!;
    const counts = { queued: 0, running: 0, done: 0, failed: 0, stopped: 0, skipped: 0 };
    status.forEach((s) => { counts[s] += 1; });
    const active = counts.queued + counts.running > 0;
    return {
      run_id: id(9), active, mine: false, started_by: "Mai Example", started_at: "2026-12-27T08:00:00Z",
      finished_at: active ? null : "2026-12-27T08:20:00Z", seo_mode: "standard", seo_data: "running", can_stop: counts.queued > 0,
      total: status.length, counts,
      tours: status.map((s, n) => ({
        tour_id: tours[n], job_id: `job-${n}`, name: listed.find((t) => t.tour_id === tours[n])!.src_name, country: "Vietnam",
        status: s, stage: s === "running" ? "llm_judge" : null, retrying: false, failure: s === "failed" ? "error" : null,
        quality_score: s === "done" ? 8.4 : null, version_id: null, outcome: s === "done" ? (n ? "held_check" : "published") : null,
      })),
    };
  };
  await context.route("**/api/admin/tours", (r) => r.fulfill({ json: { tours: listed, total: listed.length } }));
  await context.route("**/api/admin/s1/daily-limit?*", (r) => r.fulfill({ json: { applies: false, allowed: true } }));
  await context.route("**/api/admin/s1/runs", (r) => {
    if (r.request().method() === "GET") {
      return r.fulfill({ json: { limits: { max_tours: 4, parallel: 3 }, runs: api.run ? [view()] : [] } });
    }
    const body = r.request().postDataJSON() as { tour_ids: string[] };
    api.starts.push(body);
    if (api.fail) return r.abort();
    if (api.refuse) return r.fulfill({ status: 409, json: { detail: api.refuse } });
    api.run = { tours: body.tour_ids, status: body.tour_ids.map((_, n) => (n < 3 ? "running" : "queued")) };
    return r.fulfill({ status: 202, json: { created: true, run: view() } });
  });
  await context.route("**/api/admin/s1/runs/*/stop", (r) => {
    const waiting = api.run!.status.filter((s) => s === "queued").length;
    api.stops += 1;
    api.run!.status = api.run!.status.map((s) => (s === "queued" ? "stopped" : s));
    return r.fulfill({ json: { stopped: waiting, run: view() } });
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

const card = (page: Page) => page.getByTestId("s1-run-card");
const list = (page: Page) => page.locator('[data-kit-row]').filter({ hasText: "invented.xlsx" });
const pick = (page: Page, name: string) => page.getByRole("checkbox", { name, exact: true }).check();
const open = async (page: Page) => {
  await page.goto("/admin/s1-rewrite", { waitUntil: "load" });
  await expect(list(page).first()).toBeVisible({ timeout: 20_000 });
};

test("a run goes on when the page is closed, and a page opened later shows it to the end", async ({ page, context }) => {
  const api = await server(context);
  await open(page);
  for (const name of NAMES.slice(0, 4)) await pick(page, name);
  await page.getByRole("button", { name: "Run Rewrite (4)" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("3 tours at a time, at most 4 per run.");
  await dialog.getByRole("button", { name: "Yes, Run Rewrite" }).dblclick();
  await expect(card(page)).toContainText("0 of 4 finished");
  expect(api.starts).toHaveLength(1);                                       // one request with every tour, never one each
  expect(api.starts[0].tour_ids).toEqual(listed.slice(0, 4).map((t) => t.tour_id));
  await page.close();

  api.run!.status = ["done", "running", "running", "running"];              // the server went on without the page
  const later = await context.newPage();
  await open(later);
  await expect(card(later)).toContainText("Started by Mai Example");
  await expect(card(later)).toContainText("1 of 4 finished");
  await expect(card(later)).toContainText("The run goes on when you close this page.");
  await expect(later.getByRole("checkbox", { name: NAMES[1], exact: true })).toBeDisabled();       // not offered again
  await expect(later.getByRole("checkbox", { name: NAMES[4], exact: true })).toBeEnabled();
  expect(api.starts).toHaveLength(1);

  api.run!.status = ["done", "done", "failed", "done"];
  await expect(card(later)).toContainText("4 of 4 finished", { timeout: 10_000 });                   // read again by itself
  await expect(later.getByText("The rewrite run has finished: 3 of 4 tours done.")).toBeVisible();
  await later.reload();
  await expect(card(later)).toContainText("Finished");
  await card(later).getByRole("button", { name: "Show the 4 tours" }).click();
  await expect(card(later)).toContainText("Live");
  await expect(card(later)).toContainText("In the Review Queue: a check needs a person");
  await expect(card(later)).toContainText("The rewrite did not work after several tries. Run this tour again.");
});

test("a tour that takes long is never called failed", async ({ page, context }) => {
  const api = await server(context);
  api.begin(["running"]);
  await page.clock.install();
  await open(page);
  await expect(card(page)).toContainText("1 being rewritten");
  await page.clock.runFor(20 * 60_000);
  await expect(card(page)).toContainText("Being rewritten");
  await expect(card(page)).not.toContainText("ailed");
});

test("Stop asks first, cancels the waiting tours and leaves the running one", async ({ page, context }) => {
  const api = await server(context);
  api.begin(["running", "queued", "queued"]);
  await open(page);
  await card(page).getByRole("button", { name: "Stop the waiting tours" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("2 tours waiting");
  await expect(dialog).toContainText("The 1 tour being rewritten now will finish.");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  expect(api.stops).toBe(0);
  await card(page).getByRole("button", { name: "Stop the waiting tours" }).click();
  await dialog.getByRole("button", { name: "Stop them" }).click();
  await expect(card(page)).toContainText("2 stopped");
  await expect(card(page)).toContainText("1 being rewritten");
  await expect(card(page).getByRole("button", { name: "Stop the waiting tours" })).toHaveCount(0);
});

test("a refused start names the tours and starts nothing; a lost answer is tried again with the same key", async ({ page, context }) => {
  const api = await server(context);
  await open(page);
  for (const name of NAMES) await pick(page, name);
  await page.getByRole("button", { name: "Run Rewrite (5)" }).click();
  const dialog = page.getByRole("dialog");
  const yes = dialog.getByRole("button", { name: "Yes, Run Rewrite" });
  await expect(dialog).toContainText("You chose 5 tours. One run takes at most 4.");
  await expect(yes).toBeDisabled();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await page.getByRole("checkbox", { name: NAMES[4], exact: true }).uncheck();
  await page.getByRole("button", { name: "Run Rewrite (4)" }).click();
  api.refuse = { code: "tours_refused", message: "x", tours: [{ tour_id: id(1), name: NAMES[1], reason: "in_progress" }] };
  await yes.click();
  await expect(page.getByTestId("s1-run-refused")).toContainText(`${NAMES[1]}: already being rewritten`);
  await expect(card(page)).toHaveCount(0);
  api.refuse = null;
  await page.getByRole("button", { name: "Take them out of the selection" }).click();
  api.fail = true;
  await yes.click();
  await expect(dialog).toContainText("Press the button again: it never starts twice.");
  api.fail = false;
  await yes.click();
  await expect(card(page)).toContainText("0 of 3 finished");
  const keys = api.starts.map((s) => s.client_key);
  expect(keys[1]).toBe(keys[2]);
  expect(keys[0]).not.toBe(keys[1]);
});

test("runs that cannot be read say so, with a way to try again", async ({ page, context }) => {
  await server(context);
  await context.route("**/api/admin/s1/runs", (r) => r.fulfill({ status: 503, json: { detail: "x" } }));
  await open(page);
  await expect(page.getByTestId("kit-load-error")).toContainText("the rewrite runs");
});

for (const theme of ["light", "dark"] as const) {
  for (const [lang, width, height] of [["en", 1440, 900], ["vi", 1440, 900], ["en", 390, 844], ["vi", 390, 844]] as const) {
    test(`the run and its start fit and pass axe (${theme}, ${lang}, ${width}px)`, async ({ page, context, baseURL }) => {
      await context.addCookies([{ name: "cis_lang", value: lang, url: baseURL ?? "http://localhost:3001", sameSite: "Lax" }]);
      await page.addInitScript((v) => window.localStorage.setItem("cis_theme", v), theme);
      await page.setViewportSize({ width, height });
      const api = await server(context);
      api.begin(["done", "running", "queued", "failed"]);
      await open(page);
      const vi = lang === "vi";
      await expect(card(page)).toContainText(vi ? "Xong 2 trên 4" : "2 of 4 finished");
      const look = async (name: string) => {
        await page.evaluate(() => Promise.all(document.getAnimations()
          .filter((a) => a.effect?.getComputedTiming().iterations !== Infinity).map((a) => a.finished.catch(() => {}))));
        const wide = await page.evaluate(() => [document.documentElement, document.querySelector("main"), document.querySelector('[role="dialog"]')]
          .map((el) => (el ? el.scrollWidth - el.clientWidth : 0)));
        expect(Math.max(...wide), `${name}: scrolls sideways`).toBeLessThanOrEqual(0);
        const { violations } = await new AxeBuilder({ page }).analyze();
        expect(violations.filter((v) => ["serious", "critical"].includes(v.impact ?? "")).map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
        if (process.env.REWRITE_RUN_SHOTS) await page.screenshot({ path: `${process.env.REWRITE_RUN_SHOTS}/${name}-${theme}-${lang}-${width}.png` });
      };
      await look("run");
      expect(await page.locator("body").innerText()).not.toMatch(/AA-\d/);
      await page.getByRole("checkbox", { name: NAMES[4], exact: true }).check();
      await page.getByRole("button", { name: vi ? "Chạy viết lại (1)" : "Run Rewrite (1)" }).click();
      await expect(page.getByTestId("s1-run-limits")).toContainText(vi ? "Chạy 3 tour cùng lúc" : "3 tours at a time");
      await look("start");
    });
  }
}
