// frontend/lib/aa1488ImportJob.test.mjs — AA-1488: a preview and a save are jobs the page starts, asks for and finds again
// after a reload. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { beforeEach, test } from "node:test";
import { fileURLToPath } from "node:url";
import { followJob, MISSED_LOOKS, startJob } from "../app/admin/upload/importJob.ts";
import * as store from "../app/admin/upload/importStore.ts";

const read = (rel) => readFileSync(fileURLToPath(new URL(`../app/admin/upload/${rel}`, import.meta.url)), "utf8");
const words = { start: (s) => `start ${s}`, stopped: (why) => `stopped ${why}`, cancelled: "cancelled", expired: "expired", lost: "lost" };
const job = (status, more = {}) => ({ status, phase: null, done: 0, total: 0, result: null, expired: false, error: null, ...more });

/** Each look gets the next answer: a state, a status code or a network error. */
function answers(t, list) {
  const urls = [];
  t.mock.method(globalThis, "fetch", async (url) => {
    urls.push(url);
    const next = list[Math.min(urls.length - 1, list.length - 1)];
    if (next === "down") throw new TypeError("fetch failed");
    return typeof next === "number" ? new Response("{}", { status: next }) : Response.json(next);
  });
  return urls;
}
const follow = (more) => followJob("j1", words, { delays: [0], ...more });

test("the page shows each step and gets the answer of the job", async (t) => {
  const urls = answers(t, [job("queued"), job("running", { phase: "comparing", done: 3, total: 9 }),
    job("succeeded", { result: { status: "parsed" } })]);
  const seen = [];
  assert.deepEqual(await follow({ onProgress: (p) => seen.push(p) }), { status: "parsed" });
  assert.deepEqual(seen, [{ phase: null, done: 0, total: 0 }, { phase: "comparing", done: 3, total: 9 }]);
  assert.equal(urls[0], "/api/admin/tour-imports/j1");
});

test("a failed job says why", async (t) => {
  const cases = [
    [job("failed", { error: { code: "refused", message: "No such tab." } }), "No such tab."],
    [job("failed", { error: { code: "failed", message: "X" } }), "stopped X"],
    [job("failed", { error: { code: "failed", message: null } }), "stopped null"],
    [job("failed", { error: { code: "cancelled", message: null } }), "cancelled"],
    [job("succeeded", { expired: true }), "expired"],
    [404, "start 404"],
  ];
  for (const [state, message] of cases) {
    answers(t, [state]);
    await assert.rejects(follow(), { message });
  }
});

test("a deploy or a network break in between does not lose the import, a long one says so", async (t) => {
  answers(t, ["down", 502, job("succeeded", { result: { status: "done" } })]);
  assert.deepEqual(await follow(), { status: "done" });
  const urls = answers(t, ["down"]);
  await assert.rejects(follow(), { message: "lost" });
  assert.equal(urls.length, MISSED_LOOKS);
});

test("a closed page stops asking and shows nothing", async (t) => {
  const page = new AbortController();
  const urls = answers(t, [job("running")]);
  let ended = false;
  void follow({ signal: page.signal, onProgress: () => page.abort() }).then(() => { ended = true; }, () => { ended = true; });
  await new Promise((done) => { setTimeout(done, 30); });
  assert.deepEqual([urls.length, ended], [2, false]);
});

test("a refused start gives the sentence of the server, else the page's own", async (t) => {
  t.mock.method(globalThis, "fetch", async () => Response.json({ detail: "The file is 60 MB; the limit is 50 MB." }, { status: 413 }));
  await assert.rejects(startJob({ s3Key: "k" }, true, words), { message: "The file is 60 MB; the limit is 50 MB." });
  t.mock.method(globalThis, "fetch", async () => new Response("<html>", { status: 504 }));
  await assert.rejects(startJob({ s3Key: "k" }, true, words), { message: "start 504" });
});

const file = (id) => ({ id, file: { name: `${id}.xlsx`, size: 10 }, status: "parsed", s3Key: `raw-inbox/${id}`, tabs: ["Laos"], expanded: true });
beforeEach(() => {
  const kept = new Map();
  globalThis.window = { sessionStorage: { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => kept.set(k, v) } };
});

test("a reload finds the preview, and the save once there is one", () => {
  store.keepImport(file("a"), { previewJob: "p1" });
  assert.deepEqual(store.keptImports().map(store.restoredFile).map((f) => [f.file.name, f.status, f.tabs]), [["a.xlsx", "parsing", ["Laos"]]]);
  store.keepImport(file("a"), { saveJob: "s1" });
  store.keepImport(file("b"), { previewJob: "p2", tabs: ["Nepal"] });
  assert.deepEqual(store.keptImports().map((k) => [k.id, k.previewJob, k.saveJob, k.tabs]),
    [["a", "p1", "s1", ["Laos"]], ["b", "p2", undefined, ["Nepal"]]]);
  assert.equal(store.restoredFile(store.keptImports()[0]).status, "committing");
});

test("a check with other tabs is kept while it runs, next to the last preview", () => {
  const kept = () => store.keptImports().map((k) => [k.previewJob, k.tabs, k.next?.previewJob]);
  store.keepImport(file("a"), { previewJob: "p1" });
  store.keepImport(file("a"), { next: { previewJob: "p2", tabs: ["Nepal"] } });
  assert.deepEqual(kept(), [["p1", ["Laos"], "p2"]]);
  store.endNextPreview("a", "p2", false);
  assert.deepEqual(kept(), [["p1", ["Laos"], undefined]], "it failed: the last preview is still there");
  store.keepImport(file("a"), { next: { previewJob: "p3", tabs: ["Nepal"] } });
  store.endNextPreview("a", "p2", true);
  assert.deepEqual(kept(), [["p1", ["Laos"], "p3"]], "an older check does not end the newer one");
  store.endNextPreview("a", "p3", true);
  assert.deepEqual(kept(), [["p3", ["Nepal"], undefined]]);
});

test("a closed Duplicate Review stays closed, and Start again forgets the files", () => {
  store.keepImport(file("a"), { saveJob: "s1" });
  store.markReviewed(["s1"]);
  assert.equal(store.keptImports()[0].reviewed, true);
  store.forgetImport("a");
  assert.deepEqual(store.keptImports(), []);
  store.keepImport(file("b"), { previewJob: "p" });
  store.forgetImports();
  assert.deepEqual(store.keptImports(), []);
});

test("a browser that keeps nothing, or keeps something else, still opens the page", () => {
  window.sessionStorage.setItem("aa.import-tours.jobs", '[null, {"id": "x"}]');
  assert.deepEqual(store.keptImports(), []);
  globalThis.window = { get sessionStorage() { throw new Error("blocked"); } };
  store.keepImport(file("a"), { previewJob: "p" });
  assert.deepEqual(store.keptImports(), []);
});

test("nothing of the page calls the synchronous import any more", () => {
  for (const rel of ["importApi.ts", "importJob.ts", "useImport.ts", "WorkbookTabsPanel.tsx", "MatchListPanel.tsx"]) {
    assert.doesNotMatch(read(rel), /ingest-s3/, rel);
  }
});
