// tests/e2e/admin-routes/import-tours.spec.ts
// AA-1488 — Import tours: the preview and the save run as jobs. The page shows the running step, finds the job again after
// a reload, saves once for two clicks and says why a job failed. In a real browser on stubbed answers, with invented
// names only. IMPORT_SHOTS=<folder> also writes screenshots.

import { expect, test, type Page } from "@playwright/test";

type Body = { s3_key: string; dry_run: boolean; tabs?: string[] };
const PREVIEW = "11111111-0000-4000-8000-000000000001";
const SAVE = "11111111-0000-4000-8000-000000000002";
const AGAIN = "11111111-0000-4000-8000-000000000003";      // a check with chosen tabs
const tour = { tour_id: "t-1", src_name: "Quillmoor Harbour Walk", country: "Velmora", duration: "4 days", price_raw: "410", provider: "Lotus Boats" };
const PARSED = { status: "parsed", dry_run: true, batch_id: null, tours: [tour], tours_found: 1, tours_checked: 1, ready_count: 1,
  warning_count: 0, warning_tours: [], review_count: 0, review_tours: [], blocked_count: 0, blocked_tours: [], check_tours: [], tabs: [] };
const tab = (name: string, selected: boolean) => ({ name, kind: "template", header_row: 1, rows: 1, tours: 1, selected, importable: true,
  unmatched: [], no_itinerary: [], no_itinerary_count: 0, llm_used: false, note: null });
const withTabs = (chosen: string) => ({ ...PARSED, tabs: ["Velmora", "Ostrava Isles"].map((name) => tab(name, name === chosen)) });
const SAVED = { status: "done", batch_id: SAVE, tour_count: 1, tours_written: 1, tours_staged: 0, rows_parsed: 1, rows_dropped: 0,
  rows_failed: 0, skipped_rows: [], check_rows: [] };
const state = (status: string, more = {}) => ({ status, phase: null, done: 0, total: 0, result: null, expired: false, error: null, ...more });

/** The API: each job answers what `jobs` holds at that moment, so a test moves it on by hand. */
async function stub(page: Page) {
  const jobs: Record<string, unknown> = { [PREVIEW]: state("queued"), [AGAIN]: state("queued"), [SAVE]: state("running", { phase: "saving" }) };
  const started: Body[] = [];
  await page.route("**/api/admin/upload-limits", (r) => r.fulfill({ json: { max_file_mb: 50, max_tours: 500 } }));
  await page.route("**/api/admin/upload-url", (r) => r.fulfill({ json: { upload_url: "/stub-put", s3_key: "raw-inbox/velmora.xlsx" } }));
  await page.route("**/stub-put", (r) => r.fulfill({ status: 200, body: "" }));
  await page.route("**/api/admin/tour-imports", (r) => {
    const body = r.request().postDataJSON() as Body;
    started.push(body);
    return r.fulfill({ status: 202, json: { job_id: !body.dry_run ? SAVE : body.tabs ? AGAIN : PREVIEW, created: true } });
  });
  await page.route("**/api/admin/tour-imports/*", (r) => r.fulfill({ json: jobs[new URL(r.request().url()).pathname.split("/").pop() ?? ""] }));
  return { jobs, started };
}

test.beforeEach(async ({ context, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  await context.addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
});

async function choose(page: Page) {
  await page.goto("/admin/upload");
  await expect(page.getByRole("button", { name: "Choose files" }), "no file is taken before the limits are read").toBeEnabled();
  await page.getByTestId("import-file-input").setInputFiles({ name: "velmora.xlsx", mimeType: "application/octet-stream", buffer: Buffer.from("x") });
  await page.getByRole("button", { name: "Upload and check" }).click();
}

const progress = (page: Page) => page.getByTestId("import-file-progress");
async function shot(page: Page, name: string) {
  if (process.env.IMPORT_SHOTS) await page.screenshot({ path: `${process.env.IMPORT_SHOTS}/${name}.png`, fullPage: true });
}

test("the page shows the step, and a reload finds the running check and then the save", async ({ page }) => {
  const api = await stub(page);
  await choose(page);
  await expect(progress(page)).toContainText("Waiting for the import to start.");
  api.jobs[PREVIEW] = state("running", { phase: "comparing", done: 120, total: 400 });
  await expect(progress(page)).toContainText("Comparing with the tours in CIS: 120 of 400.");
  await shot(page, "running");

  await page.reload();
  await expect(progress(page)).toContainText("120 of 400");
  await expect(page.getByTestId("import-file-card")).toContainText("velmora.xlsx");
  api.jobs[PREVIEW] = state("succeeded", { result: PARSED });
  await expect(progress(page)).toHaveCount(0);

  await page.getByRole("button", { name: "Save 1 file" }).dblclick();
  await expect(progress(page)).toContainText("Saving the tours.");
  await page.reload();
  await expect(progress(page)).toContainText("Saving the tours.");
  api.jobs[SAVE] = state("succeeded", { result: SAVED });
  await expect(page.getByTestId("import-result")).toBeVisible();
  await shot(page, "saved");
  expect(api.started.map((b) => b.dry_run), "one check and one save").toEqual([true, false]);

  await page.getByRole("button", { name: "Import more files" }).click();
  await page.reload();
  await expect(page.getByTestId("import-file-input")).toBeAttached();
  await expect(page.getByTestId("import-file-card")).toHaveCount(0);
});

test("a failed check says why and can be tried again after a reload", async ({ page }) => {
  const api = await stub(page);
  api.jobs[PREVIEW] = state("failed", { error: { code: "refused", message: "This workbook has no tab with tours." } });
  await choose(page);
  await expect(page.getByRole("alert").filter({ hasText: "This workbook has no tab with tours." })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("alert").filter({ hasText: "This workbook has no tab with tours." })).toBeVisible();
  api.jobs[PREVIEW] = state("succeeded", { result: PARSED });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("button", { name: "Save 1 file" })).toBeEnabled();
  expect(api.started.map((b) => b.s3_key)).toEqual(["raw-inbox/velmora.xlsx", "raw-inbox/velmora.xlsx"]);
});

/** A file with two tabs, read with the first one, and then the check with only the second one started. */
async function checkOtherTab(page: Page) {
  const api = await stub(page);
  api.jobs[PREVIEW] = state("succeeded", { result: withTabs("Velmora") });
  await choose(page);
  await page.getByRole("button", { name: "Show details" }).click();
  await page.getByRole("checkbox", { name: "Velmora" }).click();
  await page.getByRole("checkbox", { name: "Ostrava Isles" }).click();
  await page.getByRole("button", { name: "Preview with these tabs" }).click();
  api.jobs[AGAIN] = state("running", { phase: "checking", done: 40, total: 344 });
  await expect(progress(page)).toContainText("40 of 344");
  await page.reload();
  await expect(progress(page)).toContainText("40 of 344");
  await expect(page.getByRole("button", { name: /^Save/ }), "nothing to save while it runs").toHaveCount(0);
  return api;
}

test("a reload finds the check with other tabs, and the save sends those tabs", async ({ page }) => {
  const api = await checkOtherTab(page);
  api.jobs[AGAIN] = state("succeeded", { result: withTabs("Ostrava Isles") });
  await expect(progress(page)).toHaveCount(0);
  await page.getByRole("button", { name: "Show details" }).click();
  await expect(page.getByRole("checkbox", { name: "Ostrava Isles" })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Velmora" })).not.toBeChecked();
  await page.getByRole("button", { name: "Save 1 file" }).click();
  await expect(progress(page)).toContainText("Saving the tours.");
  expect(api.started.map((b) => b.tabs)).toEqual([undefined, ["Ostrava Isles"], ["Ostrava Isles"]]);
});

test("when the check with other tabs fails after a reload, the page says why and shows the last preview", async ({ page }) => {
  const api = await checkOtherTab(page);
  api.jobs[AGAIN] = state("failed", { error: { code: "refused", message: "This tab has no tours." } });
  await expect(page.getByText("This tab has no tours.")).toBeVisible();
  await page.getByRole("button", { name: "Save 1 file" }).click();
  await expect(progress(page)).toContainText("Saving the tours.");
  expect(api.started.map((b) => b.tabs)).toEqual([undefined, ["Ostrava Isles"], undefined]);
});
