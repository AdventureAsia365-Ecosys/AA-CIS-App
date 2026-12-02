// frontend/lib/aa1217NativeDialogs.test.mjs
// AA-1217 (S300 UI audit P0-07 / M11 / P2-08): the reviewer handle the admin BFF sends comes from the verified staff
// name (no browser prompt), the undoable-toast commit / undo pair settles exactly once (and commits when the page is
// left), and the Review Queue no longer prompts on load. The lint rule itself is tested in eslintKit.test.mjs; the
// zero-violation state of the CIS app is `npm run lint` with the rule on (eslint.config.mjs).

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { reviewerHandle } from "./reviewerHandle.ts";
import { undoableHandle } from "../app/_kit/core/undoable.ts";

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (p) => readFileSync(join(FRONTEND, p), "utf8");

test("reviewerHandle folds the verified name to a header-safe ASCII handle", () => {
  assert.equal(reviewerHandle("Content Lead"), "Content Lead");
  assert.equal(reviewerHandle("Tr\u1ea7n \u0110\u1ee9c Anh"), "Tran Duc Anh");
  assert.equal(reviewerHandle("  a@example.com  "), "a@example.com");
  assert.equal(reviewerHandle("\u5c71\u7530"), "", "nothing printable left");
  assert.equal(reviewerHandle(null), "");
  assert.equal(reviewerHandle("", "old handle"), "old handle", "a browser handle only when the verified name is empty");
  assert.equal(reviewerHandle("Verified", "old handle"), "Verified");
  assert.equal(reviewerHandle("x".repeat(300)).length, 120);
  for (const name of ["Nguy\u1ec5n V\u0103n B", "Ana\u00efs \u00c7elik"]) {
    assert.match(reviewerHandle(name), /^[\x20-\x7e]*$/, "a header value must be Latin-1 safe");
  }
});

function fakeWindow() {
  const listeners = new Map();
  return {
    addEventListener: (type, fn) => listeners.set(type, fn),
    removeEventListener: (type, fn) => { if (listeners.get(type) === fn) listeners.delete(type); },
    fire: (type) => listeners.get(type)?.(),
    has: (type) => listeners.has(type),
  };
}

test("undoableHandle: Undo wins once, a later commit does nothing", () => {
  const calls = [];
  const win = fakeWindow();
  const h = undoableHandle({ onCommit: () => calls.push("commit"), onUndo: () => calls.push("undo") }, win);
  assert.ok(win.has("pagehide"));
  h.undo();
  h.commit();
  win.fire("pagehide");
  assert.deepEqual(calls, ["undo"]);
  assert.ok(!win.has("pagehide"), "the page listener is removed once settled");
});

test("undoableHandle: the toast closing commits once; leaving the page commits too", () => {
  const calls = [];
  const h = undoableHandle({ onCommit: () => calls.push("commit"), onUndo: () => calls.push("undo") }, null);
  h.commit();
  h.commit();
  h.undo();
  assert.deepEqual(calls, ["commit"]);

  const left = [];
  const win = fakeWindow();
  undoableHandle({ onCommit: () => left.push("commit") }, win);
  win.fire("pagehide");
  assert.deepEqual(left, ["commit"]);
});

test("Review Queue: no reviewer prompt on load; the BFF sets the handle from the verified identity", () => {
  const page = read("app/admin/review/page.tsx");
  assert.doesNotMatch(page, /window\.prompt|cis_reviewer_id/);
  const bff = read("app/api/admin/[...path]/route.ts");
  assert.match(bff, /reviewerHandle\(auth\.name,/);
});

test("CIS turns the staged no-native-dialog rule on for page code", () => {
  const cfg = read("eslint.config.mjs");
  assert.match(cfg, /\.\.\.NATIVE_DIALOG_RULES/);
});
