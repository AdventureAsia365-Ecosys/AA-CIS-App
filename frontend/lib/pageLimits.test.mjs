// AA-1255: the policy limits the admin pages read from GET /admin/page-limits, and the pages that use them.
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { workflowRed } from "./deliveryMetrics.ts";
import { PAGE_LIMITS_API, minuteChoices, reasonRule, reasonRuleOf } from "./pageLimits.ts";
import { quotaTone } from "../app/admin/tenants/_components/tenant360.ts";
import { errorRateRed } from "./usageExplorer.ts";

const LIMITS = {
  reason: { min: 5, high_impact_min: 25 },
  view_as: { min_minutes: 5, default_minutes: 20, max_minutes: 45 },
  review: { assign_max: 500, claim_accept_max: 500 },
  ai_batch: { max_tours: 200, max_cap_usd: 100 },
};

test("a reason follows the loaded limit of its kind; spaces around it do not count", () => {
  const ordinary = reasonRuleOf(LIMITS, "ordinary");
  assert.equal(ordinary.ok("abcd"), false);
  assert.equal(ordinary.ok("  abcd  "), false);
  assert.equal(ordinary.ok("abcde"), true);
  assert.equal(ordinary.ok("x".repeat(501)), false);
  assert.equal(reasonRuleOf(LIMITS, "high_impact").ok("x".repeat(24)), false);
  assert.equal(reasonRuleOf(LIMITS, "high_impact").ok("x".repeat(25)), true);
  assert.equal(reasonRuleOf(LIMITS, "high_impact", 2000).ok("x".repeat(2000)), true);
});

test("limits not loaded: any non-empty reason may be sent, the API decides", () => {
  const rule = reasonRuleOf(undefined, "high_impact");
  assert.equal(rule.min, null);
  assert.equal(rule.ok("  "), false);
  assert.equal(rule.ok("a"), true);
  assert.equal(reasonRule(null, 10).ok("x".repeat(11)), false);
});

test("the session lengths stay inside the setting and hold its default and its longest", () => {
  assert.deepEqual(minuteChoices(LIMITS.view_as), [15, 20, 30, 45]);
  assert.deepEqual(minuteChoices({ min_minutes: 5, default_minutes: 30, max_minutes: 60 }), [15, 30, 60]);
  assert.deepEqual(minuteChoices({ min_minutes: 5, default_minutes: 5, max_minutes: 5 }), [5]);
  assert.deepEqual(minuteChoices(undefined), []);
});

test("the words name the limits in force, in both languages", () => {
  const words = readFileSync(fileURLToPath(new URL("./pageLimits.messages.ts", import.meta.url)), "utf8");
  for (const w of ["`${min} to ${max} characters`", "`${min} đến ${max} ký tự`", "`up to ${max} characters`",
    "`tối đa ${max} ký tự`"]) assert.ok(words.includes(w), w);
});

test("the red levels come with the answer; without one nothing is red", () => {
  const totals = (error_rate) => ({ error_rate });
  assert.equal(errorRateRed({ totals: totals(0.06), limits: { error_rate_red_pct: 5 } }), true);
  assert.equal(errorRateRed({ totals: totals(0.05), limits: { error_rate_red_pct: 5 } }), false);
  assert.equal(errorRateRed({ totals: totals(0.9) }), false);
  assert.equal(errorRateRed({ totals: totals(null), limits: { error_rate_red_pct: 0 } }), false);
  assert.equal(workflowRed(0.01, 0), true);
  assert.equal(workflowRed(0, 0), false);
  assert.equal(workflowRed(0.01, undefined), false);
});

test("the read is the API's route and no admin page text carries a reason length of its own", () => {
  const root = fileURLToPath(new URL("..", import.meta.url));
  assert.match(readFileSync(`${root}../api/routers/admin_page_limits.py`, "utf8"), /page-limits/);
  assert.equal(PAGE_LIMITS_API, "/api/admin/page-limits");
  const files = readdirSync(`${root}app/admin`, { recursive: true }).filter((f) => f.endsWith("messages.ts"));
  assert.ok(files.length > 50);
  const own = files.filter((f) => /\b(3|20) (to|đến) \d{3,4} (characters|ký tự)|(at least|ít nhất) 20 (characters|ký tự)/i
    .test(readFileSync(`${root}app/admin/${f}`, "utf8")));
  assert.deepEqual(own, []);
});

test("a partner's quota is coloured by the levels of the answer, none without them", () => {
  const levels = { warn_pct: 70, red_pct: 90 };
  for (const [used, tone] of [[0, "ok"], [70, "ok"], [71, "warning"], [90, "warning"], [91, "danger"]]) {
    assert.equal(quotaTone(used, levels), tone, String(used));
  }
  assert.equal(quotaTone(61, { warn_pct: 60, red_pct: 60 }), "danger");
  assert.equal(quotaTone(100, undefined), "ok");
});
