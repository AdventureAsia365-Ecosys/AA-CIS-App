// frontend/lib/tenantUsage.test.mjs
// AA-1308: usage vs quota never shows a number the plan does not have (lib/tenantUsage.ts). Run: npm run test:unit.

import assert from "node:assert/strict";
import { test } from "node:test";

import { UNLIMITED_QUOTA, fullTone, quotaUse as quotaUseWith, quotaWord } from "./tenantUsage.ts";

const quotaUse = (...a) => quotaUseWith(...a, fullTone);

test("a quota shows used, quota and the API's own percent", () => {
  assert.deepEqual(quotaUse(true, 12, 50, 24), { kind: "quota", used: 12, quota: 50, pct: 24, tone: "ok" });
  assert.deepEqual(quotaUse(undefined, 0, 50, 0), { kind: "quota", used: 0, quota: 50, pct: 0, tone: "ok" });
});

test("no plan, a plan without this quota, and unlimited are kinds of their own", () => {
  assert.deepEqual(quotaUse(false, 0, null, 0), { kind: "no_plan" });
  assert.deepEqual(quotaUse(true, 7, null, 0), { kind: "no_quota", used: 7 });
  assert.deepEqual(quotaUse(true, 7, UNLIMITED_QUOTA, 0), { kind: "unlimited", used: 7 });
});

test("the colour of a quota: tours only when all of it is used; another rule (API calls: Platform settings) is passed in", () => {
  assert.deepEqual([95, 99.9, 100, 140].map((p) => quotaUse(true, 1, 50, p).tone), ["ok", "ok", "danger", "danger"]);
  assert.equal(quotaUseWith(true, 1, 50, 95, () => "warning").tone, "warning");
});

test("a coloured quota is also said in words", () => {
  assert.equal(quotaWord(50, "ok"), null);
  assert.equal(quotaWord(75, "warning"), "high");
  assert.equal(quotaWord(95, "danger"), "near");
  assert.equal(quotaWord(100, "danger"), "full");
  assert.equal(quotaWord(120, "warning"), "full");
});
