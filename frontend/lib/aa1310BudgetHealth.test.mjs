// frontend/lib/aa1310BudgetHealth.test.mjs
// Run: node --test --experimental-strip-types lib/aa1310BudgetHealth.test.mjs
// AA-1310: the budget-health strip, the five tabs of AI gateway, one place for TripPlanner's caps, and the month a
// statement opens on.

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { TAB_KEYS, parseTab } from "./aiGateway.ts";
import { TAB_GROUPS, TAB_GROUP_KEYS, tabGroupOf } from "./aiGatewayTabs.ts";
import { attentionLines, budgetHealthPath, headline, rangForShare, wholePct } from "./budgetHealth.ts";
import { lastClosedMonth } from "./awsBills.ts";
import { isProvisional } from "./costStatement.ts";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const line = (key, state, used_pct, warning = null) => ({ key, period: "month", state, used_pct, warning });

test("AI gateway has at most five tabs and every old ?tab= value still opens its section", () => {
  assert.ok(TAB_GROUP_KEYS.length <= 5);
  assert.deepEqual(TAB_GROUP_KEYS.flatMap((g) => [...TAB_GROUPS[g]]).sort(), [...TAB_KEYS].sort());
  for (const old of ["providers", "routing", "controls", "models", "budgets", "calls", "batches", "trace", "guide"]) {
    assert.equal(parseTab(old), old);
    assert.ok(TAB_GROUPS[tabGroupOf(old)].includes(old), old);
  }
  const page = read("../app/admin/ai-gateway/AiGateway.tsx");
  for (const key of TAB_KEYS) assert.ok(page.includes(`tab === "${key}" &&`), key);
  assert.match(page, /parseTraceTarget\(params\.get\("trace"\)\)/);
});

test("the asked budget comes first, then reached, near, and last month's warnings", () => {
  const lines = [line("a", "reached", 120), line("b", "warning", 84), line("c", "ok", 10),
    line("d", "ok", 0, { used_pct: 84 }), line("e", "ok", 1)];
  assert.deepEqual(attentionLines(lines, null).map((x) => x.key), ["a", "b", "d"]);
  assert.deepEqual(attentionLines(lines, "e").map((x) => x.key), ["e", "a", "b", "d"]);
});

test("the answer is never 'fine' when a source could not be read", () => {
  const counts = { ok: 3, warning: 0, reached: 0, no_spend: 0, off: 0 };
  assert.equal(headline({ counts, errors: [] }), "ok");
  assert.equal(headline({ counts, errors: [{ source: "x", error: "y" }] }), "unknown");
  assert.equal(headline({ counts: { ...counts, warning: 1 }, errors: [{ source: "x", error: "y" }] }), "warning");
});

test("every budget source that can fail is worded, and the strip says which budgets it does not list", () => {
  const messages = read("../app/admin/_components/budgetHealth.messages.ts");
  for (const source of ["spend_budgets", "central_budgets", "llm_connections", "tenant_budgets", "app_budgets",
    "app_stage_caps", "crm_budget", "copy_refresh", "warnings"]) {
    assert.equal(messages.split(`source_${source}:`).length, 3, source);         // English and Vietnamese
  }
  assert.equal(messages.split("notListed:").length, 3);
  assert.match(read("../app/admin/_components/BudgetHealthStrip.tsx"), /t\("notListed"\)/);
});

test("percent as the bell writes it, and a run stopped by its own cap shows its message", () => {
  assert.equal(wholePct(83.7), "84 %");
  assert.equal(wholePct(null), "—");
  assert.equal(rangForShare({ used_pct: 83.7 }, 80), true);
  assert.equal(rangForShare({ used_pct: 12 }, 80), false);
  assert.equal(rangForShare({ used_pct: null }, 80), false);
});

test("the strip passes a bell link's budget and notice on, and drops a bad notice id", () => {
  assert.equal(budgetHealthPath(null, null), "/api/admin/ai-gateway/budget-health");
  assert.equal(budgetHealthPath("llm_connection/connection:probe", "7"),
    "/api/admin/ai-gateway/budget-health?budget=llm_connection%2Fconnection%3Aprobe&notice=7");
  assert.equal(budgetHealthPath("a/b", "x7"), "/api/admin/ai-gateway/budget-health?budget=a%2Fb");
});

test("the strip is on both pages and works out no percent or level itself", () => {
  for (const f of ["spend/page.tsx", "ai-gateway/AiGateway.tsx"]) {
    assert.match(read(`../app/admin/${f}`), /<BudgetHealthStrip \/>/, f);
  }
  for (const f of ["../app/admin/_components/BudgetHealthStrip.tsx", "./budgetHealth.ts"]) {
    assert.doesNotMatch(read(f), /spent_usd\s*\/|\b80\b/, f);
  }
});

test("TripPlanner's caps and the app budgets are on Budgets only", () => {
  assert.match(read("../app/admin/ai-gateway/BudgetsTab.tsx"), /<AppBudgets \/>/);
  const budgets = read("../app/admin/ai-gateway/AppBudgets.tsx");
  assert.match(budgets, /<AppProfilesCard \/>/);
  assert.match(budgets, /<TripPlannerCapsSection \/>/);
  for (const f of ["spend/page.tsx", "ai-gateway/ProvidersTab.tsx"]) {
    assert.doesNotMatch(read(`../app/admin/${f}`), /<(AppProfilesCard|TripPlannerCapsSection)/, f);
  }
});

test("a statement opens on the last closed month of the bills and says when it is provisional", () => {
  const months = (...m) => ({ months: m.map(([month, status]) => ({ month, status })) });
  const bills = { accounts: [months(["2026-12", "estimated"], ["2026-11", "final"], ["2026-10", "closed"]),
    months(["2026-11", "estimated"], ["2026-10", "final"])] };
  assert.equal(lastClosedMonth(bills), "2026-10");          // one account of November is still an estimate
  assert.equal(lastClosedMonth({ accounts: [months(["2026-12", "estimated"])] }), null);
  assert.equal(lastClosedMonth(undefined), null);
  const gap = months(["2026-10", "final"]);                 // no bill stored for November yet
  assert.equal(lastClosedMonth({ accounts: [months(["2026-11", "final"], ["2026-10", "closed"]), gap] }), "2026-10");
  const young = months(["2026-11", "final"]);               // an account that did not exist in October
  assert.equal(lastClosedMonth({ accounts: [young, months(["2026-10", "closed"])] }), "2026-10");
  assert.match(read("../app/admin/ai-gateway/AiGateway.tsx"), /replaceState\(null,/);   // else ?notice= never clears
  assert.equal(isProvisional({ month: "2026-11", rows: [{ status: "final" }, { status: "estimated" }], missing_accounts: [] }, "2026-12"), true);
  assert.equal(isProvisional({ month: "2026-12", rows: [], missing_accounts: [] }, "2026-12"), true);
  assert.equal(isProvisional({ month: "2026-10", rows: [{ status: "closed" }, { status: null }], missing_accounts: [] }, "2026-12"), false);
  const missing = (reason) => ({ month: "2026-10", rows: [{ status: "final" }], missing_accounts: [{ reason }] });
  assert.equal(isProvisional(missing("no_bill"), "2026-12"), true);            // a whole account is not in the total
  assert.equal(isProvisional(missing("not_configured"), "2026-12"), false);
  assert.match(read("../app/admin/spend/CostStatement.tsx"), /lastClosedMonth\(bills\.data\)/);
  assert.match(read("../app/admin/spend/AwsBills.tsx"), /lastClosedMonth\(data\)/);
});
