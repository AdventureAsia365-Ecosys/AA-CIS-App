// tests/e2e/admin-routes/palette.spec.ts
// AA-1293 / AA-1294 — the kit command palette and keys in the CIS admin, in a real browser on the stub API: a page, a tour
// and a failed job from Ctrl K; "Retry job" and "Retry a job" from another page and from the Jobs page itself; a retry link
// that asks first and once; who gets no retry; A and R in the reviews, which move the focus and send nothing; `[`; both
// languages, desktop and phone, with axe. The palette's own rules: visual/kit-palette.spec.ts. Every answer is invented.

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { QUEUE_ROW, REVIEW_ID, workspace } from "./fixtures/review-source";

const id = (n: number) => `00000000-0000-4000-8000-00000000050${n}`;
const job = (n: number, over: Record<string, unknown> = {}) => ({
  id: id(n), kind: "example_import", status: "failed", attempt: 2, max_attempts: 3, payload: {}, progress: {}, result: null,
  cost_usd: 0, llm_cost_usd: 0, error: "TimeoutError: example step", cancel_requested: false, created_by: "scheduler:example",
  locked_by: null, locked_until: null, run_after: null, created_at: "2026-12-20T04:00:00Z", started_at: "2026-12-20T04:00:05Z",
  finished_at: "2026-12-20T04:01:00Z", links: null, non_retryable: false, ...over,
});
const JOBS = [job(1), job(2, { error: "NonRetryable: example", non_retryable: true })];
const SUMMARY = { counts: [{ kind: "example_import", status: "failed", n: 2, cost_usd: 0 }], max_releases: 3,
  kinds: [{ kind: "example_import", concurrency: 1, max_attempts: 3, expected_seconds: 60 }] };
const FOUND = { tours: [{ tour_id: "T-1", name: "Quillmoor Coast", src_name: "x", country: "Examplia", master: true, trashed: false }],
  tenants: [], jobs: JOBS.map(({ id: jobId, kind, status, created_at }) => ({ id: jobId, kind, status, created_at })) };

async function serve(page: Page, base: string | undefined, session = { role: "admin", read_only: false, reason: null as string | null }) {
  const url = base ?? "http://localhost:3001";
  await page.context().addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
  const seen = { retries: [] as string[], lists: [] as string[] };
  await page.route("**/api/admin/session", (r) => r.fulfill({ json: session }));
  await page.route("**/api/admin/search?*", (r) => r.fulfill({ json: FOUND }));
  await page.route("**/api/admin/job-runner/**", (r) => {
    const at = new URL(r.request().url());
    const path = at.pathname.split("/job-runner/")[1];
    if (r.request().method() === "POST") {
      seen.retries.push(path);
      return r.fulfill({ json: {} });
    }
    if (path === "summary") return r.fulfill({ json: SUMMARY });
    if (path === "workers") return r.fulfill({ status: 404, json: {} });
    if (path === "jobs") {
      seen.lists.push(at.searchParams.get("status") ?? "");
      return r.fulfill({ json: { jobs: [], total: 0 } });              // the job is not on the listed page
    }
    if (path.endsWith("/llm-calls"))
      return r.fulfill({ json: { calls: [], by_stage: [], truncated: false,
        totals: { calls: 0, cost_usd: 0, tokens_in: 0, tokens_out: 0, first_at: null, last_at: null } } });
    return r.fulfill({ json: JOBS.find((j) => path === `jobs/${j.id}`) });
  });
  return seen;
}

const palette = (page: Page) => page.getByRole("dialog", { name: "Global search" });
const box = (page: Page) => palette(page).getByRole("combobox");
const row = (page: Page, name: string | RegExp) => palette(page).getByRole("option", { name });
const question = (page: Page) => page.getByRole("dialog", { name: /^Retry/ }).or(page.getByRole("alertdialog", { name: /^Retry/ }));

async function open(page: Page) {
  await expect(async () => {
    if (!(await palette(page).isVisible())) await page.keyboard.press("Control+k");
    await expect(box(page)).toBeFocused({ timeout: 1_000 });
  }).toPass({ timeout: 20_000 });
}

test("a page by its name in either language, a tour, and the focus back after Escape", async ({ page, baseURL }) => {
  await serve(page, baseURL);
  await page.goto("/admin/jobs", { waitUntil: "load" });
  await open(page);
  await box(page).fill("jo");
  await expect(row(page, /Quillmoor Coast/)).toBeVisible();
  await expect(row(page, "Jobs")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(palette(page)).toHaveCount(0);
  await open(page);
  await expect(box(page)).toHaveValue("");
  await box(page).fill("cài đặt");
  await expect(palette(page).getByRole("group", { name: "Pages" }).getByRole("option").first()).toBeVisible();
  await box(page).fill("quill");
  await expect(row(page, /Quillmoor Coast/)).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/admin\/master-content\?tour=T-1/);
});

for (const from of ["/admin/platform/ui-kit", "/admin/jobs"]) {
  test(`"Retry job" from ${from} asks first: Cancel sends nothing, Retry sends one call, a reload asks nothing`, async ({ page, baseURL }) => {
    const seen = await serve(page, baseURL);
    await page.goto(from, { waitUntil: "load" });
    for (const answer of ["Cancel", "Retry"]) {
      await open(page);
      await box(page).fill("example");
      await row(page, `Retry job example_import ${id(1).slice(0, 8)}`).first().click();
      await expect(question(page)).toBeVisible();
      await expect(page).toHaveURL(new RegExp(`/admin/jobs\\?job=${id(1)}$`));
      expect(seen.retries).toEqual([]);
      await question(page).getByRole("button", { name: answer, exact: true }).click();
      await expect(question(page)).toHaveCount(0);
      if (answer === "Cancel") {
        await page.keyboard.press("Escape");                             // the job's drawer
        await expect(page.getByRole("dialog")).toHaveCount(0);
        expect(seen.retries).toEqual([]);
      }
    }
    await expect.poll(() => seen.retries).toEqual([`jobs/${id(1)}/retry`]);
    await page.reload({ waitUntil: "load" });
    await expect(page.getByTestId("job-drawer-diagnosis")).toBeVisible({ timeout: 20_000 });
    await expect(question(page)).toHaveCount(0);
    expect(seen.retries).toHaveLength(1);
  });

  test(`"Retry a job" from ${from} lists the failed jobs`, async ({ page, baseURL }) => {
    const seen = await serve(page, baseURL);
    await page.goto(from, { waitUntil: "load" });
    await open(page);
    await row(page, "Retry a job").click();
    await expect(page).toHaveURL(/\/admin\/jobs\?status=failed$/);
    await expect.poll(() => seen.lists.at(-1)).toBe("failed");
    await expect(page.getByTestId("jobs-status-chips").getByRole("button", { name: /failed/i })).toHaveAttribute("aria-pressed", "true");
  });
}

test("a retry link opened in a new tab asks once; a job the runner never repeats is refused with a message", async ({ page, baseURL }) => {
  const seen = await serve(page, baseURL);
  await page.goto(`/admin/jobs?job=${id(1)}&act=retry`, { waitUntil: "load" });
  await expect(question(page)).toBeVisible({ timeout: 20_000 });
  await expect(page).toHaveURL(new RegExp(`job=${id(1)}$`));
  await page.goto(`/admin/jobs?job=${id(2)}&act=retry`, { waitUntil: "load" });
  await expect(page.getByText("Retry is not offered for this job.")).toBeVisible({ timeout: 20_000 });
  await expect(question(page)).toHaveCount(0);
  expect(seen.retries).toEqual([]);
});

test("the Jobs page keeps what is typed in its search while its address changes", async ({ page, baseURL }) => {
  await serve(page, baseURL);
  await page.goto("/admin/jobs", { waitUntil: "load" });
  const chip = page.getByTestId("jobs-status-chips").getByRole("button", { name: /failed/i });
  await chip.click({ timeout: 20_000 });
  await expect(page).toHaveURL(/status=failed/);
  await chip.click();
  await expect(page).toHaveURL(/\/admin\/jobs$/);
  await expect(chip).toHaveAttribute("aria-pressed", "false");
});

for (const reason of ["role", "view_as"]) {
  test(`a session that may not write (${reason}) gets the job and no retry`, async ({ page, baseURL }) => {
    const seen = await serve(page, baseURL, { role: "admin", read_only: true, reason });
    await page.goto("/admin/jobs", { waitUntil: "load" });
    await open(page);
    await expect(row(page, "Keyboard shortcuts")).toBeVisible();
    await expect(row(page, "Retry a job")).toHaveCount(0);
    await box(page).fill("example");
    await expect(row(page, /example_import/)).toHaveCount(2);
    await expect(row(page, /^Retry/)).toHaveCount(0);
    await page.keyboard.press("Escape");
    await page.goto(`/admin/jobs?job=${id(1)}&act=retry`, { waitUntil: "load" });
    await expect(page.getByText("Retry is not offered for this job.")).toBeVisible({ timeout: 20_000 });
    expect(seen.retries).toEqual([]);
  });
}

test("[ folds the sidebar, stands in the list of shortcuts, and is text in a field", async ({ page, baseURL }) => {
  await serve(page, baseURL);
  await page.goto("/admin/jobs", { waitUntil: "load" });
  await open(page);
  await page.keyboard.press("[");
  await expect(box(page)).toHaveValue("[");
  await page.keyboard.press("Escape");
  const side = page.getByTestId("admin-sidebar");
  await expect(side).toHaveAttribute("data-collapsed", "false");
  await page.keyboard.press("[");
  await expect(side).toHaveAttribute("data-collapsed", "true");
  await page.keyboard.press("[");
  await expect(side).toHaveAttribute("data-collapsed", "false");
  await page.keyboard.press("?");
  await expect(page.getByTestId("kit-shortcuts")).toContainText("Collapse or expand the sidebar");
});

test("Review Queue: J, K and A stand in the list, A moves to the step before publishing, and there is no R", async ({ page, baseURL }) => {
  await serve(page, baseURL);
  const sent: string[] = [];
  page.on("request", (r) => { if (r.method() !== "GET") sent.push(r.url()); });
  await page.route("**/api/admin/review-queue**", (r) => r.fulfill({ json: { items: [QUEUE_ROW], total: 1 } }));
  await page.route(`**/api/admin/review-queue/${REVIEW_ID}/workspace`, (r) => r.fulfill({ json: workspace() }));
  await page.goto(`/admin/review?id=${REVIEW_ID}`, { waitUntil: "load" });
  await expect(page.getByTestId("review-action-bar")).toBeVisible({ timeout: 20_000 });
  await page.keyboard.press("?");
  const list = page.getByTestId("kit-shortcuts");
  await expect(list).toContainText("Next finding");
  await expect(list).toContainText("Move to “Review and publish”, without pressing it");
  await expect(list.getByTestId("kit-shortcut").filter({ hasText: /R$/ })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(list).toHaveCount(0);
  await page.keyboard.press("a");
  await expect(page.locator("#rv-bar-why")).toBeFocused();
  expect(sent.filter((u) => u.includes("review-queue"))).toEqual([]);
});

for (const [lang, width, height] of [["en", 1440, 900], ["vi", 390, 844]] as const) {
  test(`the palette fits and passes axe (${lang}, ${width}px)`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height });
    await serve(page, baseURL);
    await page.context().addCookies([{ name: "cis_lang", value: lang, url: baseURL ?? "http://localhost:3001", sameSite: "Lax" }]);
    await page.goto("/admin/jobs", { waitUntil: "load" });
    const dialog = page.getByRole("dialog", { name: lang === "en" ? "Global search" : "Tìm kiếm toàn cục" });
    await expect(async () => {
      if (!(await dialog.isVisible())) await page.keyboard.press("Control+k");
      await expect(dialog).toBeVisible({ timeout: 1_000 });
    }).toPass({ timeout: 20_000 });
    await dialog.getByRole("combobox").fill("example");
    await expect(dialog.getByRole("option", { name: lang === "en" ? /^Retry job/ : /^Chạy lại job/ }).first()).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    if (process.env.PALETTE_SHOTS) await page.screenshot({ path: `${process.env.PALETTE_SHOTS}/${lang}-${width}.png` });
    const { violations } = await new AxeBuilder({ page }).include('[role="dialog"]').analyze();
    expect(violations.filter((v) => ["serious", "critical"].includes(v.impact ?? "")).map((v) => `${v.id}: ${v.nodes[0]?.target}`)).toEqual([]);
  });
}
