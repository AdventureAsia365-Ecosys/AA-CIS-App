// tests/e2e/admin-routes/data-erasure.spec.ts
// AA-839 — the Data erasure page in a real browser as the administrator on the stub API. Measured here because only a
// browser can: a row of "Recent erasure jobs" is a line or two high at 1440 and at 1000 px, with the actor id of a
// staff member short in its cell and whole in its tooltip (seen live: the id wrapped one character a line, rows of
// 570 px). The Apply panel names the approver the runbook names and reads right for no row, one row and several.
// Every job below is invented; the page only reads (nothing here starts an erasure).

import { expect, test, type Page } from "@playwright/test";

const ACTOR = "admin:7c1d2e3f-4a5b-4c6d-8e7f-9a0b1c2d3e4f";
const jobId = (n: number) => `00000000-0000-4000-8000-0000000008${n}0`;
const FP = "3b9d50c7".repeat(8);
const SETTINGS = {
  kind: "data_erasure", apply_enabled: true, tenant_retention_days: 30, dry_run_max_age_hours: 24,
  tenant_tables: [], traveller_scans: [], tenant_checklist: [], traveller_checklist: [],
};

function job(n: number, mode: "dry_run" | "apply", totals: Record<string, number>, over: Record<string, unknown> = {}) {
  const now = new Date().toISOString();
  return {
    id: jobId(n), kind: "data_erasure", status: "succeeded", progress: null, error: null, created_by: ACTOR,
    created_at: now, started_at: now, finished_at: now,
    payload: { subject: "traveller", mode, email_sha256: "ab".repeat(32) },
    result: { subject: "traveller", mode, fingerprint: FP, totals, rows: [], blockers: [], blocked: false, checklist: [],
      ...(mode === "apply" ? { verified: true } : {}) },
    ...over,
  };
}
const JOBS = [
  job(1, "dry_run", { delete: 0, redact: 0 }),
  job(2, "dry_run", { delete: 1, redact: 0 }),
  job(3, "dry_run", { delete: 1200, redact: 3 }),
  job(4, "apply", { delete: 0, redact: 0 }),
  job(5, "dry_run", { delete: 0 }, { created_by: "scheduler:tenant_erasure_saga" }),
];

/** The page on invented settings and jobs, signed in with the stand-in session only the stub accepts. */
async function open(page: Page, baseURL: string | undefined, width: number, { query = "", lang = "en" } = {}) {
  const url = baseURL ?? "http://localhost:3001";
  await page.setViewportSize({ width, height: 900 });
  await page.context().addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
    { name: "cis_lang", value: lang, url, sameSite: "Lax" },
  ]);
  await page.route("**/api/admin/job-runner/erasure", (r) => r.fulfill({ json: SETTINGS }));
  await page.route("**/api/admin/job-runner/jobs?*", (r) => r.fulfill({ json: { jobs: JOBS, total: JOBS.length } }));
  await page.route("**/api/admin/job-runner/jobs/*", (r) =>
    r.fulfill({ json: JOBS.find((j) => r.request().url().endsWith(j.id)) }));
  await page.route("**/api/admin/tenant-names", (r) => r.fulfill({ json: { tenants: [] } }));
  await page.goto(`/admin/tenants/data-erasure${query}`, { waitUntil: "load" });
}

/** The tallest row allowed: two lines of text or the two small controls of the last column, plus the cell padding. */
const MAX_ROW_PX = 90;

for (const width of [1440, 1000]) {
  test(`the rows of Recent erasure jobs stay low at ${width} px`, async ({ page, baseURL }, info) => {
    await open(page, baseURL, width);
    const history = page.getByTestId("erasure-history");
    const rows = history.locator("[data-kit-row]");
    await expect(rows).toHaveCount(JOBS.length, { timeout: 20_000 });
    await rows.first().scrollIntoViewIfNeeded();
    if (process.env.ERASURE_SHOTS) await page.screenshot({ path: `${process.env.ERASURE_SHOTS}/history-${width}.png` });
    const heights = await rows.evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().height)));
    info.annotations.push({ type: "row heights", description: heights.join(", ") });
    expect(Math.max(...heights), `row heights ${heights.join(", ")}`).toBeLessThanOrEqual(MAX_ROW_PX);
    await expect(rows.first().getByTitle(ACTOR)).toHaveText("admin:7c1d2e3f…");
    await expect(rows.last()).toContainText("Scheduler · tenant erasure saga");
  });
}

const PANEL = {
  en: { approver: "check that the tech lead approved this fingerprint", from: "from CIS:",
    rows: ["no rows, exactly as approved", "delete 1 row, exactly as approved", "delete 1,200 · redact 3 rows, exactly as approved"] },
  vi: { approver: "kiểm tra rằng tech lead đã duyệt fingerprint này", from: "khỏi CIS:",
    rows: ["không có dòng nào, đúng như đã duyệt", "delete 1 dòng, đúng như đã duyệt", "delete 1,200 · redact 3 dòng, đúng như đã duyệt"] },
};
for (const lang of ["en", "vi"] as const) {
  test(`the Apply panel names the approver and reads right for 0, 1 and many rows (${lang})`, async ({ page, baseURL }) => {
    const want = PANEL[lang];
    for (const [n, rows] of want.rows.entries()) {
      await open(page, baseURL, 1000, { query: `?job=${jobId(n + 1)}`, lang });
      const panel = page.getByTestId("erasure-apply");
      await expect(panel.locator("label").last()).toBeVisible({ timeout: 20_000 });
      await panel.scrollIntoViewIfNeeded();
      if (process.env.ERASURE_SHOTS) await panel.screenshot({ path: `${process.env.ERASURE_SHOTS}/apply-${lang}-${n}.png` });
      await expect(panel).toContainText(want.approver);
      await expect(panel.locator("label").last()).toContainText(`${want.from} ${rows}`);
    }
  });
}
