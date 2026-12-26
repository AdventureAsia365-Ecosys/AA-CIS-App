// frontend/lib/tenant360Tabs.test.mjs
// AA-1308: Tenant 360 has five tabs; every `?tab=` value of the fourteen-tab page before it still opens its panel, and
// a role sees the same sections as before (lib/tenant360Tabs.ts). Run: npm run test:unit.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { TENANT_TABS, openTenantTab, tenantAccess, tenantTabs } from "./tenant360Tabs.ts";

// The tab values of the page before AA-1308 (TenantDetail.tsx DETAIL_TABS) and the tab each one lives in now.
const OLD = {
  tours: "content", pipeline: "content", activity: "content", social_content: "content", quality: "content",
  api: "usage", billing: "usage", subscription: "usage", cost: "usage", settings: "usage",
  brand: "brand", markets: "brand",
  members: "people",
  audit: "audit",
};
const tabsOf = (role, internal = false) => tenantTabs(tenantAccess(role), internal);
const viewsOf = (role, internal = false) => tabsOf(role, internal).flatMap((x) => x.views);

test("five tabs hold every panel of the old page, each once", () => {
  assert.deepEqual(TENANT_TABS.map((x) => x.key), ["content", "usage", "brand", "people", "audit"]);
  assert.deepEqual(TENANT_TABS.flatMap((x) => x.views).sort(), Object.keys(OLD).sort());
});

test("an old tab link opens the same panel, in its new tab", () => {
  for (const [value, tab] of Object.entries(OLD)) {
    const internal = value === "pipeline";
    assert.deepEqual(openTenantTab(value, tabsOf("admin", internal)), { tab, view: value }, value);
  }
});

test("a tab opens its first section; an unknown or missing value opens Tours", () => {
  const tabs = tabsOf("admin");
  assert.deepEqual(openTenantTab("usage", tabs), { tab: "usage", view: "billing" });
  assert.deepEqual(openTenantTab("people", tabs), { tab: "people", view: "members" });
  for (const v of [null, "", "nope"]) assert.deepEqual(openTenantTab(v, tabs), { tab: "content", view: "tours" }, String(v));
});

test("a section the tenant or the role does not get opens the first one of its tab, or of the page", () => {
  assert.deepEqual(openTenantTab("pipeline", tabsOf("admin")), { tab: "content", view: "tours" });
  assert.deepEqual(openTenantTab("cost", tabsOf("support")), { tab: "usage", view: "api" });
  assert.deepEqual(openTenantTab("tours", tabsOf("finance")), { tab: "usage", view: "billing" });
});

test("who sees what is as before the five tabs", () => {
  const partner = Object.keys(OLD).filter((v) => v !== "pipeline").sort();
  assert.deepEqual(viewsOf("admin").sort(), partner);
  assert.deepEqual(viewsOf("customer_success").sort(), partner);
  assert.deepEqual(viewsOf("admin", true).sort(), Object.keys(OLD).filter((v) => v !== "activity").sort());
  assert.deepEqual(viewsOf("support").sort(), partner.filter((v) => !["billing", "subscription", "cost", "quality"].includes(v)));
  assert.deepEqual(viewsOf("finance"), ["billing", "subscription"]);
  assert.deepEqual(viewsOf("").sort(), partner, "a role not read yet hides nothing");
});

test("the page draws every section, and no section is loaded by the page itself", () => {
  const src = readFileSync(new URL("../app/admin/tenants/_components/TenantDetail.tsx", import.meta.url), "utf8");
  for (const v of Object.keys(OLD)) assert.match(src, new RegExp(`\\n  ${v}: \\(.*\\) =>`), v);
  assert.doesNotMatch(src, /useQuery|fetch\(|useTenantDetails/);
});
