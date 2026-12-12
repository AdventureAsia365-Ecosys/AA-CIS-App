// frontend/lib/deliveryNonCodeRed.test.mjs
// AA-1273: unit tests for the non-code red rate helpers of Platform › Delivery (invented data).
// Run: npm run test:unit (node --test with --experimental-strip-types).

import assert from "node:assert/strict";
import { test } from "node:test";

import { fmtRatio1, nonCodeRedRows, nonCodeRedState } from "./deliveryMetrics.ts";

const block = (status, value) => ({ days: 30, from: null, to: null, n: 40, unread: 0, green: 38, red: 2,
  non_code: 1, code: 1, by_cause: { rerun_green: 1, later_green: 0, infra_step: 0 }, value, red_rate: 0.05,
  workflows: [], recent: [], status });
const app = (id, ncr) => ({ id, name: id, non_code_red: ncr });

test("fmtRatio1 shows a share with one decimal, a dash without a number", () => {
  assert.equal(fmtRatio1(0.02), "2.0 %");
  assert.equal(fmtRatio1(0.0163), "1.6 %");
  assert.equal(fmtRatio1(0), "0.0 %");
  assert.equal(fmtRatio1(0.125), "12.5 %");
  assert.equal(fmtRatio1(null), "—");
  assert.equal(fmtRatio1(undefined), "—");
  assert.equal(fmtRatio1(Number.NaN), "—");
});

test("nonCodeRedState follows the API colour only", () => {
  assert.equal(nonCodeRedState(block("green", 0.04)), "within");
  assert.equal(nonCodeRedState(block("red", 0.06)), "over");
  assert.equal(nonCodeRedState(block("few", 0.5)), "few");
  assert.equal(nonCodeRedState(block("none", null)), "none");
  assert.equal(nonCodeRedState(null), "none");
  assert.equal(nonCodeRedState(undefined), "none");
  // a value over any target but no colour from the API stays "none": the page has no target of its own
  assert.equal(nonCodeRedState({ ...block("green", 0.9), status: undefined }), "none");
});

test("nonCodeRedRows lists every app, the ones over target first, the rest in the served order", () => {
  const apps = [app("lantern", block("green", 0.02)), app("harbour", block("red", 0.08)), app("meadow", null),
    { id: "orchard", name: "orchard" }, app("quarry", block("red", 0.06))];
  const rows = nonCodeRedRows(apps);
  assert.deepEqual(rows.map((r) => r.app.id), ["harbour", "quarry", "lantern", "meadow", "orchard"]);
  assert.deepEqual(rows.map((r) => r.state), ["over", "over", "within", "none", "none"]);
  assert.equal(rows[3].block, null);
  assert.equal(rows[4].block, null);
});
