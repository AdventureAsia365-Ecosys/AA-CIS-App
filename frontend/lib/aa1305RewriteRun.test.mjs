// frontend/lib/aa1305RewriteRun.test.mjs — AA-1305: the Rewrite page reads a run from the server and keeps no queue of
// its own. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { endedCount, justEnded, outcomeKey, pollEvery, refusedTours, toursAtWork } from "../app/admin/s1-rewrite/rewriteRun.ts";

const read = (rel) => readFileSync(fileURLToPath(new URL(`../app/admin/s1-rewrite/${rel}`, import.meta.url)), "utf8");

function run(id, statuses) {
  const counts = { queued: 0, running: 0, done: 0, failed: 0, stopped: 0, skipped: 0 };
  statuses.forEach((s) => { counts[s] += 1; });
  return { run_id: id, active: counts.queued + counts.running > 0, total: statuses.length, counts,
    tours: statuses.map((status, i) => ({ tour_id: `${id}-${i}`, status })) };
}

test("a going run is read often, and its waiting and running tours are not offered again", () => {
  const runs = [run("a", ["done", "running", "queued", "failed"]), run("b", ["done", "stopped"])];
  assert.equal(pollEvery(runs), 5_000);
  assert.equal(pollEvery([runs[1]]), 60_000);
  assert.equal(pollEvery(undefined), 60_000);
  assert.deepEqual([...toursAtWork(runs).keys()], ["a-1", "a-2"]);
  assert.equal(endedCount(runs[0]), 2);
});

test("a run that ends is told once, and not on the first read after a reload", () => {
  const going = run("a", ["running"]);
  const over = run("a", ["done"]);
  assert.deepEqual(justEnded([going], [over]).map((r) => r.run_id), ["a"]);
  assert.deepEqual(justEnded([over], [over]), []);
  assert.deepEqual(justEnded(undefined, [over]), []);
});

test("the outcome and a refusal read from what the server sent", () => {
  assert.deepEqual(["published", "held_check", "held_sample", null].map(outcomeKey), ["outLive", "outCheck", "outApproval", null]);
  assert.equal(refusedTours({ code: "tours_refused", tours: [{ tour_id: "t" }] }).length, 1);
  assert.deepEqual([null, "text", { code: "x" }].map(refusedTours), [[], [], []]);
});

test("one request starts the run; nothing in the page queues tours or gives a tour up after a time", () => {
  const all = ["page.tsx", "StartRunDialog.tsx", "RunCard.tsx", "useRewriteRuns.ts"].map(read).join("\n");
  assert.equal(all.match(/"\/api\/admin\/s1\/runs"/g)?.length, 2, "one read, one start");
  assert.doesNotMatch(all, /run-tour-async|seo-prefetch|300_000|setInterval/);
});

test("the words exist in both languages, without issue codes", () => {
  const src = read("rewriteRun.messages.ts").replace(/^\/\/.*$/gm, "");
  assert.doesNotMatch(src, /AA-\d+/);
  const [en, vi] = src.split("\n  },\n  {\n");
  const keys = (part) => [...part.matchAll(/^ {4}(\w+): /gm)].map((m) => m[1]);
  assert.deepEqual(keys(en), keys(vi));
});
