// tests/e2e/admin-routes/jobs-settings.spec.ts
// AA-1311 — Platform › Jobs: the drawer opens with why a job failed and what to do next, and offers no Retry for a job that
// failed on an error the runner never repeats. Platform › Settings: "approve it now" starts unticked for a setting two
// people decide. A real browser as the administrator on the stub API; every answer below is invented. The rules are
// tested in frontend/lib/{jobDiagnosis,settingsRegistry}.test.mjs and tests/unit/jobs/test_aa1311_non_retryable.py.

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const id = (n: number) => `00000000-0000-4000-8000-00000000030${n}`;
const job = (n: number, over: Record<string, unknown> = {}) => ({
  id: id(n), kind: "example_import", status: "failed", attempt: 2, max_attempts: 3, payload: { example: true }, progress: {},
  result: null, cost_usd: 0.02, llm_cost_usd: 0, error: null, cancel_requested: false, created_by: "scheduler:example",
  locked_by: null, locked_until: null, run_after: "2026-12-20T04:00:00Z", created_at: "2026-12-20T04:00:00Z",
  started_at: "2026-12-20T04:00:05Z", finished_at: "2026-12-20T04:01:00Z", links: null, non_retryable: false, ...over,
});
const JOBS = [
  job(1, { error: "NonRetryable: payload needs example_id", non_retryable: true }),
  job(2, { error: "TimeoutError: example step" }),
  job(3, { error: "ValueError: example of an error nobody mapped" }),
  job(4, { status: "stopped_budget", error: "example daily budget $5.00 reached" }),
  job(5, { status: "queued", attempt: 1, error: "ConnectError: example", finished_at: null }),
];
const SUMMARY = { counts: [{ kind: "example_import", status: "failed", n: 3, cost_usd: 0.06 }], max_releases: 3,
  kinds: [{ kind: "example_import", concurrency: 1, max_attempts: 3, expected_seconds: 60 }] };
const WORKERS = { workers: [{ worker_id: "w-1", host: "example", started_at: "2026-12-20T03:00:00Z", last_seen_at: "2026-12-20T05:00:00Z",
  stopped_at: null, max_parallel: 4, caps: {}, task_revision: 1, running_jobs: 0, reaped_requeued: 0, reaped_failed: 0,
  last_reap_at: null, last_reaped: null, alive: true }], running: [], queued: [], alive_seconds: 60 };

const setting = (key: string, label: string, approval: string) => ({
  key, app: "cis", area: "publish", label, description: "An invented setting.", value_type: "int", unit: null, min_value: 1,
  max_value: 10, allowed_values: null, default_value: 5, scope_kind: "platform", impact: "high", approval,
  evidence_required: false, env_override: null, cache_s: 30, enforced: true, guide: null, value: 5, source: "default",
  version: null, overridden_by_env: false, env_ignored: null, refused: null, last_change: null, proposals: [], tenant_overrides: [],
});
const TWO = setting("cis.example.two", "Example limit for two", "maker_checker");
const ONE = setting("cis.example.one", "Example limit for one", "single");
const REGISTRY = { app: "cis", areas: ["publish"], settings: [TWO, ONE], two_person_approval: false, reader_error: null };

test.beforeEach(async ({ context, page, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  await context.addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
  await page.route("**/api/admin/job-runner/**", (r) => {
    const path = new URL(r.request().url()).pathname.split("/job-runner/")[1];
    if (path === "summary") return r.fulfill({ status: 200, json: SUMMARY });
    if (path === "workers") return r.fulfill({ status: 200, json: WORKERS });
    if (path === "jobs") return r.fulfill({ status: 200, json: { jobs: JOBS, total: JOBS.length } });
    if (path.endsWith("/llm-calls"))
      return r.fulfill({ status: 200, json: { calls: [], by_stage: [], truncated: false,
        totals: { calls: 0, cost_usd: 0, tokens_in: 0, tokens_out: 0, first_at: null, last_at: null } } });
    return r.fulfill({ status: 200, json: JOBS.find((j) => path === `jobs/${j.id}`) });
  });
  await page.route("**/api/admin/settings/registry?*", (r) => r.fulfill({ status: 200, json: REGISTRY }));
});

async function clean(page: Page, what: string, scope: string) {
  await page.evaluate(() => Promise.all(document.getAnimations().filter((a) => a.effect?.getTiming().iterations !== Infinity)
    .map((a) => a.finished.catch(() => null))));
  const wide = await page.evaluate((s) => Math.max(...[document.documentElement, ...document.querySelectorAll(`main, ${s}`)]
    .map((el) => el.scrollWidth - el.clientWidth)), scope);
  expect(wide, `${what}: sideways scroll`).toBeLessThanOrEqual(0);
  const { violations } = await new AxeBuilder({ page }).include(scope).analyze();
  expect(violations.filter((v) => ["serious", "critical"].includes(v.impact ?? "")).map((v) => `${v.id}: ${v.nodes[0]?.target}`),
    what).toEqual([]);
  if (process.env.JOBS_SETTINGS_SHOTS) await page.screenshot({ path: `${process.env.JOBS_SETTINGS_SHOTS}/${what}.png` });
}

const openJob = async (page: Page, n: number) => {
  await page.goto(`/admin/jobs?job=${id(n)}`, { waitUntil: "load" });
  await expect(page.getByTestId("job-drawer-diagnosis")).toBeVisible({ timeout: 20_000 });
  return page.getByRole("dialog");
};
const openSetting = async (page: Page, key: string) => {
  await page.goto(`/admin/platform/settings?app=cis&key=${key}`, { waitUntil: "load" });
  await page.getByRole("button", { name: "Change", exact: true }).first().click({ timeout: 20_000 });
  return page.getByTestId("settings-propose");
};

for (const theme of ["light", "dark"] as const) {
  for (const [width, height] of [[1440, 900], [390, 844]] as const) {
    test(`the job drawer and the change dialog are accessible and fit (${theme}, ${width}px)`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      await page.addInitScript((v) => window.localStorage.setItem("cis_theme", v), theme);
      for (const n of [1, 4]) {
        await openJob(page, n);
        await clean(page, `job-${n}-${theme}-${width}`, "[role=dialog]");
      }
      expect(await page.evaluate(() => document.documentElement.dataset.theme ?? "light")).toBe(theme);
      await page.goto("/admin/jobs", { waitUntil: "load" });
      await expect(page.getByText("NonRetryable: payload needs example_id").first()).toBeVisible({ timeout: 20_000 });
      await clean(page, `jobs-${theme}-${width}`, "main");
      const dialog = await openSetting(page, TWO.key);
      await dialog.getByTestId("settings-propose-value").fill("99");
      await expect(dialog).toContainText("The value is above the maximum 10");
      await clean(page, `setting-${theme}-${width}`, "[role=dialog]");
    });
  }
}

test("a job that failed for good says why, what to do instead, and has no Retry", async ({ page }) => {
  const drawer = await openJob(page, 1);
  await expect(drawer.getByTestId("job-drawer-diagnosis")).toContainText("Why it failed");
  await expect(drawer.getByTestId("job-drawer-why")).toContainText("its input or a rule does not allow it");
  await expect(drawer.getByTestId("job-drawer-next")).toContainText("start a new run");
  await expect(drawer.getByTestId("job-drawer-no-retry")).toContainText("Retry is not offered");
  await expect(drawer.getByTestId("job-drawer-error")).toContainText("NonRetryable: payload needs example_id");
  await expect(drawer.getByRole("button", { name: "Retry" })).toHaveCount(0);
  const top = async (testId: string) => (await drawer.getByTestId(testId).boundingBox())!.y;
  expect(await top("job-drawer-diagnosis")).toBeLessThan(await top("job-drawer-error"));
  expect(await top("job-drawer-error")).toBeLessThan((await drawer.getByText("Lifecycle").boundingBox())!.y);
});

test("other jobs keep Retry, an unknown error says so, and a held or retrying job says what to wait for", async ({ page }) => {
  let drawer = await openJob(page, 2);
  await expect(drawer.getByTestId("job-drawer-why")).toContainText("took too long to answer");
  await expect(drawer.getByRole("button", { name: "Retry" })).toBeVisible();
  drawer = await openJob(page, 3);
  await expect(drawer.getByTestId("job-drawer-why")).toContainText("The cause is not known");
  await expect(drawer.getByTestId("job-drawer-no-retry")).toHaveCount(0);
  drawer = await openJob(page, 4);
  await expect(drawer.getByTestId("job-drawer-diagnosis")).toContainText("Why it is on hold");
  await expect(drawer.getByTestId("job-drawer-next").getByRole("link")).toHaveAttribute("href", "/admin/ai-gateway?tab=budgets");
  drawer = await openJob(page, 5);
  await expect(drawer.getByTestId("job-drawer-diagnosis")).toContainText("Why it is trying again");
  await expect(drawer.getByTestId("job-drawer-next")).toContainText("1 of 3 attempts used");
});

test("the table offers Retry for every finished job but the one that failed for good", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/admin/jobs", { waitUntil: "load" });
  const row = (text: string) => page.locator("[data-kit-row]").filter({ hasText: text });
  await expect(row("TimeoutError").getByRole("button", { name: "Retry" })).toHaveCount(1, { timeout: 20_000 });
  await expect(row("example daily budget").getByRole("button", { name: "Retry" })).toHaveCount(1);
  await expect(row("NonRetryable").getByRole("button", { name: "Retry" })).toHaveCount(0);
});

test("a setting two people decide goes to another administrator unless the proposer ticks the box", async ({ page }) => {
  const sent: Record<string, unknown>[] = [];
  await page.route("**/api/admin/settings/registry/*/proposals", (r) => {
    sent.push(r.request().postDataJSON());
    return r.fulfill({ status: 200, json: { ok: true } });
  });
  const dialog = await openSetting(page, TWO.key);
  const box = dialog.getByRole("checkbox"), submit = dialog.getByTestId("settings-propose-submit");
  await expect(box).not.toBeChecked();
  await expect(submit).toHaveText("Propose");
  await expect(dialog.getByTestId("settings-propose-other")).toContainText("another administrator approves it");
  await box.check();
  await expect(submit).toHaveText("Save and approve");
  await box.uncheck();
  await dialog.getByTestId("settings-propose-value").fill("99");
  await expect(dialog.getByTestId("settings-propose-value")).toHaveAttribute("aria-invalid", "true");
  await dialog.getByTestId("settings-propose-value").fill("7");
  await dialog.getByTestId("settings-propose-reason").fill("An invented reason that is long enough to be sent.");
  // the page keeps its rows while the list is read again
  await page.route("**/api/admin/settings/registry?*", async (r) => {
    await new Promise((done) => setTimeout(done, 1500));
    await r.fulfill({ status: 200, json: REGISTRY });
  });
  const again = page.waitForRequest((q) => q.url().includes("/settings/registry?"));
  await submit.click();
  await again;
  await expect(page.getByText(TWO.label).first()).toBeVisible({ timeout: 1000 });
  expect(sent).toHaveLength(1);
  expect(sent[0]).toMatchObject({ value: 7, apply: false });
});

test("a setting one person decides keeps the box ticked", async ({ page }) => {
  const dialog = await openSetting(page, ONE.key);
  await expect(dialog.getByRole("checkbox")).toBeChecked();
  await expect(dialog.getByTestId("settings-propose-submit")).toHaveText("Save and approve");
});
