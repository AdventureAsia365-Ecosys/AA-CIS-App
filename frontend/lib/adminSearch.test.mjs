// frontend/lib/adminSearch.test.mjs — AA-1293: the rows the CIS command palette makes of a search answer, who gets the
// retry row, and that the admin has no palette or listener of its own beside the kit's. In a browser:
// tests/e2e/admin-routes/palette.spec.ts. Run: npm run test:unit
import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { FAILED_JOBS_HREF, retryJobHref, searchRows } from "./adminSearch.ts";

const APP = fileURLToPath(new URL("../app", import.meta.url));
const words = {
  groupTours: "Tours", groupTenants: "Tenants", groupJobs: "Jobs", tourTrashed: "trashed", tourMaster: "master", tourRaw: "raw",
  tenantActive: "active", tenantInactive: "inactive", retryJob: (kind, id) => `Retry job ${kind} ${id}`,
};
const JOB = "00000000-0000-4000-8000-000000000001";
const job = (status, id = JOB) => ({ id, kind: "example_import", status, created_at: null });
const rows = (found, over = {}) => searchRows(found, {
  words, shown: () => true, mayRetry: true, tenantHref: (id) => `/admin/tenants/${id}`, ...over,
});

test("tours, tenants and jobs under their headings, with their state and their page", () => {
  const got = rows({
    tours: [{ tour_id: "T 1", name: "", src_name: "Quillmoor Coast", country: "Examplia", master: true, trashed: true },
      { tour_id: "T2", name: "Osmere Walk", src_name: "x", country: null, master: false, trashed: false }],
    tenants: [{ tenant_id: "t1", name: "Corran Ridge Travel", slug: "corran", is_active: false }],
    jobs: [job("running")],
  });
  assert.deepEqual(got.map((r) => [r.group, r.label, r.sub, r.href]), [
    ["Tours", "Quillmoor Coast", "Examplia · trashed", "/admin/master-content?tour=T%201"],
    ["Tours", "Osmere Walk", "raw", "/admin/master-content?tour=T2"],
    ["Tenants", "Corran Ridge Travel", "corran · inactive", "/admin/tenants/t1"],
    ["Jobs", "example_import", "00000000 · running", `/admin/jobs?job=${JOB}`],
  ]);
  assert.deepEqual(rows({}), []);
});

test("a failed job has a second row that retries it, only for who may", () => {
  const got = rows({ jobs: [job("failed")] });
  assert.deepEqual(got.map((r) => r.label), ["example_import", "Retry job example_import 00000000"]);
  assert.equal(got[1].href, retryJobHref(JOB));
  assert.equal(new Set(got.map((r) => r.key)).size, 2);
  assert.equal(rows({ jobs: [job("failed")] }, { mayRetry: false }).length, 1);
  for (const status of ["queued", "running", "succeeded", "cancelled"]) assert.equal(rows({ jobs: [job(status)] }).length, 1, status);
});

test("a row whose page the role's tabs hide is left out, the retry row with it", () => {
  const found = { tours: [{ tour_id: "T1", name: "Osmere Walk", src_name: "x", country: null, master: true, trashed: false }],
    jobs: [job("failed")] };
  assert.deepEqual(rows(found, { shown: (p) => p !== "/admin/jobs" }).map((r) => r.kind), ["tour"]);
});

test("the action opens the failed jobs", () => {
  assert.equal(FAILED_JOBS_HREF, "/admin/jobs?status=failed");
});

const sources = (dir) => readdirSync(dir, { recursive: true }).map(String).filter((f) => /\.tsx?$/.test(f) && !/(^|\/)core\//.test(f));

test("one palette and one listener for single keys: the kit's", () => {
  assert.ok(!existsSync(join(APP, "_kit/CommandPalette.tsx")));
  for (const f of sources(APP)) {
    const src = readFileSync(join(APP, f), "utf8");
    assert.doesNotMatch(src, /key\s*[!=]==\s*"[[jkarJKAR?]"/, `${f}: register the key with useShortcuts`);
  }
});

test("a session that may write and sees the Jobs page is asked for: the action and the row share one rule", () => {
  const src = readFileSync(join(APP, "_kit/AdminPalette.tsx"), "utf8");
  assert.match(src, /const mayWrite = useCanWrite\("ops\.write"\);/);
  assert.match(src, /const mayRetry = mayWrite && entries\.some/);
  assert.match(src, /usePaletteActions\(mayRetry \? \[/);
});
