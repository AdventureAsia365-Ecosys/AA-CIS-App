// frontend/lib/tenantUsage.test.mjs
// AA-1308: usage vs quota never shows a number the plan does not have (lib/tenantUsage.ts). Run: npm run test:unit.

import assert from "node:assert/strict";
import { test } from "node:test";

import { UNLIMITED_QUOTA, quotaUse } from "./tenantUsage.ts";

test("a quota shows used, quota and the API's own percent", () => {
  assert.deepEqual(quotaUse(true, 12, 50, 24), { kind: "quota", used: 12, quota: 50, pct: 24 });
  assert.deepEqual(quotaUse(undefined, 0, 50, 0), { kind: "quota", used: 0, quota: 50, pct: 0 });
});

test("no plan, a plan without this quota, and unlimited are kinds of their own", () => {
  assert.deepEqual(quotaUse(false, 0, null, 0), { kind: "no_plan" });
  assert.deepEqual(quotaUse(true, 7, null, 0), { kind: "no_quota", used: 7 });
  assert.deepEqual(quotaUse(true, 7, UNLIMITED_QUOTA, 0), { kind: "unlimited", used: 7 });
});
