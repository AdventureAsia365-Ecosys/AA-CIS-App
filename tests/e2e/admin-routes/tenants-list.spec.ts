// tests/e2e/admin-routes/tenants-list.spec.ts
// AA-1308 — the tenant list and Tenant 360 in a real browser as the administrator on the stub API. Measured here because
// only a browser can: at 390 px the first tenant is on the first screen, and the tabs of a tenant are too. Every tenant
// below is invented.

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const INTERNAL = "00000000-0000-0000-0000-000000000001";
const id = (n: number) => `00000000-0000-4000-8000-00000000000${n}`;
type Over = Record<string, unknown>;
const tenant = (n: number, name: string, over: Over = {}) => ({
  tenant_id: id(n), name, slug: name.toLowerCase().replace(/ /g, "-"), plan_tier: "starter", posts_per_week: 3,
  country: "Velmora", rate_limit_rpm: 60, daily_publish_limit: null, daily_publish_limit_effective: 12,
  daily_publish_limit_default: 12, is_active: true, status: "active", cancelled_at: null,
  created_at: "2026-10-12T08:00:00Z", plan_attached: true,
  plan: { tours_quota_monthly: 50, api_calls_quota_monthly: 10000, price_usd_monthly: 299 },
  this_month: { tours_rewritten: 12, api_calls_used: 340, quota_tours_pct: 24, quota_calls_pct: 3.4, tours_overage: 0,
    overage_usd: 0, llm_cost_usd: 1.2 },
  lifecycle: { source_active: 121, source_superseded: 4, source_trashed: 0, master_active: 12, master_inactive: 1, master_trashed: 0 },
  ...over,
});
const NO_QUOTA = { tours_quota_monthly: null, api_calls_quota_monthly: null, price_usd_monthly: null };
const TENANTS = [
  tenant(1, "Velmora House Tours", { tenant_id: INTERNAL, plan_tier: "internal", plan: NO_QUOTA }),
  tenant(2, "Corran Ridge Travel"),
  tenant(3, "Tessaly Journeys With A Rather Long Company Name", { plan_attached: false, plan: NO_QUOTA }),
  tenant(4, "Osmere Trails", { is_active: false, status: "suspended" }),
  tenant(5, "Quillan Voyages", { is_active: false, status: "offboarded", cancelled_at: "2026-12-01T00:00:00Z" }),
];
const MARKETS = { requests: ["JP", "KR", "BR"].map((country_code) => ({ country_code, tenant_count: 1, first_seen_at: null,
  last_requested_at: null, tenant_ids: [id(2)] })) };
const DETAILS = {
  summary: { total_rewrites: 31, total_llm_cost_usd: 9.5, api_calls_this_month: 340, quota_pct: 3.4, plan_name: "Starter",
    member_since: "2026-10-12", tours_view: "rewrites", pipeline_note: null, pipeline_runs_shown: 20 },
  pagination: { page: 1, page_size: 25, total: 31 },
  rewritten_tours: [{ version_id: "v1", tour_name: "Osmere canal walk", country: "Velmora", quality_score: 8.4,
    version_number: 2, status: "approved", created_at: "2026-12-02T08:00:00Z" }],
  pipeline_runs: [], api_usage: { total_calls: 340, quota_used: 340, quota_total: 10000, rate_limit_per_min: 60 },
  brand_rules: { system_prompt: null, style_guide: null, forbidden_words: [], version_count: 1, last_updated: null,
    brand_name: "Corran Ridge", brand_type: "", core_idea: "", customer_segment: "", customer_mindset: "", voice_examples: [],
    good_examples: "", target_markets: [], default_cta: "" },
};

/** The tenant reads of the pages; every other read stays the stub's 503. Returns the API paths the page asked for. */
async function serve(page: Page) {
  const asked: string[] = [];
  page.on("request", (r) => {
    const { pathname } = new URL(r.url());
    if (pathname.startsWith("/api/")) asked.push(pathname);
  });
  await page.route("**/api/admin/tenants?*", (r) => r.fulfill({ json: { tenants: TENANTS, total: TENANTS.length } }));
  await page.route("**/api/admin/unmapped-market-requests", (r) => r.fulfill({ json: MARKETS }));
  await page.route("**/api/admin/tenants/*/details*", (r) => r.fulfill({ json: DETAILS }));
  await page.route("**/api/admin/tenants/*/audit*", (r) => r.fulfill({ json: { events: [] } }));
  return asked;
}

const noSideways = async (page: Page) => expect(await page.evaluate(() =>
  document.documentElement.scrollWidth - document.documentElement.clientWidth), "the page does not scroll sideways").toBeLessThanOrEqual(0);
const noAxe = async (page: Page, where: string) => {
  const { violations } = await new AxeBuilder({ page }).include(where).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(" ")}`)).toEqual([]);
};

test.beforeEach(async ({ context, baseURL }) => {
  const url = baseURL ?? "http://localhost:3001";
  await context.addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url, sameSite: "Lax" },
  ]);
});

test("at 390 px the whole first tenant is on the first screen, with the market notice above it", async ({ page }, info) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await serve(page);
  await page.goto("/admin/tenants", { waitUntil: "load" });
  await expect(page.getByTestId("tenant-unmapped-markets")).toBeVisible({ timeout: 20_000 });
  const first = page.getByTestId("tenant-row").first();
  await expect(first).toContainText("Velmora House Tours");
  // The bottom navigation covers the end of the screen: the card ends above it.
  const nav = await page.locator("nav").evaluateAll((els) => els.map((e) => e.getBoundingClientRect())
    .filter((r) => r.height > 0 && r.bottom >= window.innerHeight - 1 && r.top > window.innerHeight / 2).map((r) => r.top));
  const box = (await first.boundingBox())!;
  info.annotations.push({ type: "first tenant", description: `${Math.round(box.y)} to ${Math.round(box.y + box.height)} px of ${Math.min(844, ...nav)}` });
  expect(box.y + box.height).toBeLessThanOrEqual(Math.min(844, ...nav));
  await noSideways(page);
  await noAxe(page, "main");
});

test("the status tabs count, filter and live in the URL; usage says when there is no quota", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await serve(page);
  await page.goto("/admin/tenants?status=suspended", { waitUntil: "load" });
  const tabs = page.getByTestId("tenant-status-tabs");
  await expect(tabs.getByRole("tab")).toHaveText([/All\s*5/, /Active\s*3/, /Suspended\s*1/, /Offboarded\s*1/], { timeout: 20_000 });
  const rows = page.getByTestId("tenant-row");
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText("Osmere Trails");
  await tabs.getByRole("tab", { name: /^Active/ }).click();
  await expect(page).toHaveURL(/[?&]status=active/);
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0).getByTestId("tenant-usage")).toContainText("12, no quota");
  await expect(rows.nth(1).getByTestId("tenant-usage")).toContainText("12 of 50 (24%)");
  await expect(rows.nth(1).getByTestId("tenant-usage")).toContainText("340 of 10,000 (3.4%)");
  await expect(rows.nth(2).getByTestId("tenant-usage")).toHaveText("No plan, so no quota");
  await noSideways(page);
  await noAxe(page, "main");
});

test("one menu per row: AA's own tenant is not offered Offboard; suspend asks first and sends the reason", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await serve(page);
  const sent: unknown[] = [];
  await page.route(`**/api/admin/tenants/${id(2)}`, (r) => { sent.push(r.request().postDataJSON()); return r.fulfill({ json: {} }); });
  await page.route(`**/api/admin/tenants/${id(2)}/offboard`, (r) => { sent.push(r.request().postDataJSON()); return r.fulfill({ json: {} }); });
  await page.goto("/admin/tenants", { waitUntil: "load" });
  const menu = (name: string) => page.getByRole("button", { name: `Actions for ${name}` });
  const items = page.getByRole("menuitem");
  await menu("Velmora House Tours").click({ timeout: 20_000 });
  await expect(items).toHaveText(["Open", "Suspend…"]);
  await page.keyboard.press("Escape");
  await menu("Quillan Voyages").click();
  await expect(items).toHaveText(["Open", "Restore…"]);
  await page.keyboard.press("Escape");

  await menu("Corran Ridge Travel").click();
  await expect(items).toHaveText(["Open", "Suspend…", "Offboard…"]);
  await items.filter({ hasText: "Suspend" }).click();
  const confirm = page.getByTestId("tenant-status-confirm");
  await expect(confirm).toContainText("Corran Ridge Travel");
  await confirm.getByLabel(/why is it suspended/i).fill("Invoice check");
  await confirm.getByRole("button", { name: "Suspend", exact: true }).click();
  await expect.poll(() => sent).toEqual([{ is_active: false, reason: "Invoice check" }]);
  await expect(confirm).toBeHidden();

  await menu("Corran Ridge Travel").click();
  await items.filter({ hasText: "Offboard" }).click();
  const offboard = page.getByTestId("tenant-offboard-modal");
  await offboard.getByRole("button", { name: "Offboard", exact: true }).click();
  await expect(offboard).toContainText("A reason is required.");
  await noAxe(page, '[data-testid="tenant-offboard-modal"]');
  await offboard.getByLabel(/reason/i).fill("Contract ended");
  await offboard.getByRole("button", { name: "Offboard", exact: true }).click();
  await expect.poll(() => sent).toHaveLength(2);
  expect(sent[1]).toEqual({ reason: "Contract ended" });
  await expect(page, "a menu or dialog never opens the row").toHaveURL(/\/admin\/tenants$/);
});

test("the list says it could not load, and Retry brings it", async ({ page }) => {
  let fail = true;
  await page.route("**/api/admin/tenants?*", (r) => fail ? r.fulfill({ status: 503, json: {} }) : r.fulfill({ json: { tenants: TENANTS } }));
  await page.goto("/admin/tenants", { waitUntil: "load" });
  const error = page.getByTestId("tenant-panel-error");
  await expect(error).toBeVisible({ timeout: 20_000 });
  fail = false;
  await error.getByRole("button", { name: /retry/i }).click();
  await expect(page.getByTestId("tenant-row")).toHaveCount(5);
});

// Every `?tab=` value of the page before the five tabs, and where it opens now (the pipeline is AA's own tenant's).
const OLD_LINKS: [string, string, string][] = [
  ["tours", "Content", "tours"], ["pipeline", "Content", "pipeline"], ["activity", "Content", "activity"],
  ["social_content", "Content", "social_content"], ["quality", "Content", "quality"], ["api", "Usage & money", "api"],
  ["billing", "Usage & money", "billing"], ["subscription", "Usage & money", "subscription"],
  ["cost", "Usage & money", "cost"], ["settings", "Usage & money", "settings"], ["brand", "Brand & markets", "brand"],
  ["markets", "Brand & markets", "markets"], ["members", "People", "members"], ["audit", "Audit", "audit"],
];
test("old tab links open their panel in one of the five tabs", async ({ page }) => {
  await serve(page);
  for (const [value, tab, section] of OLD_LINKS) {
    await page.goto(`/admin/tenants/${value === "pipeline" ? INTERNAL : id(2)}?tab=${value}`, { waitUntil: "load" });
    await expect(page.getByTestId("tenant-tabs").getByRole("tab", { selected: true }), value).toHaveText(tab, { timeout: 20_000 });
    await expect(page.getByTestId(`tenant-section-${section}`), value).toBeVisible();
    await expect(page.getByTestId("tenant-tabs").getByRole("tab")).toHaveCount(5);
  }
});

for (const [width, height] of [[1440, 900], [390, 844]] as const) {
  test(`Tenant 360: facts, five tabs, and a section asks for its data when it opens (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const asked = await serve(page);
    await page.goto(`/admin/tenants/${id(2)}`, { waitUntil: "load" });
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Corran Ridge Travel", { timeout: 20_000 });
    await expect(page.getByTestId("tenant-total-rewrites")).toContainText("31");
    await expect(page.locator("main").getByRole("link", { name: "Tenants", exact: true })).toHaveAttribute("href", "/admin/tenants");
    const strip = (await page.getByTestId("tenant-sections").boundingBox())!;
    expect(strip.y + strip.height, "tabs and sections are on the first screen").toBeLessThanOrEqual(height * 0.6);
    const own = () => [...new Set(asked.filter((p) => p.startsWith(`/api/admin/tenants/${id(2)}/`) || p === "/api/admin/billing"))];
    expect(own()).toEqual([`/api/admin/tenants/${id(2)}/details`]);
    await noSideways(page);
    await noAxe(page, "main");
    await page.getByTestId("tenant-tabs").getByRole("tab", { name: "Audit" }).click();
    await expect(page).toHaveURL(/[?&]tab=audit/);
    await expect(page.getByTestId("tenant-section-audit")).toContainText("No audit events");
    expect(own()).toEqual([`/api/admin/tenants/${id(2)}/details`, `/api/admin/tenants/${id(2)}/audit`]);
  });
}

test("the API quota has one colour in the list, the facts, API Usage and Usage & Billing, from the levels of the answer", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await serve(page);
  const levels = { warn_pct: 70, red_pct: 90 };
  for (const [pct, tone] of [[70, "ok"], [75.4, "warning"], [95, "danger"]] as const) {
    const used = pct * 100;
    const row = tenant(2, "Corran Ridge Travel");
    await page.route("**/api/admin/tenants?*", (r) => r.fulfill({ json: { quota_levels: levels,
      tenants: [{ ...row, this_month: { ...row.this_month, api_calls_used: used, quota_calls_pct: pct, quota_tours_pct: 95 } }] } }));
    await page.route("**/api/admin/tenants/*/details*", (r) => r.fulfill({ json: { ...DETAILS,
      summary: { ...DETAILS.summary, api_calls_this_month: used, quota_pct: pct },
      api_usage: { ...DETAILS.api_usage, total_calls: used, quota_used: used, quota_levels: levels } } }));
    await page.goto("/admin/tenants", { waitUntil: "load" });
    const shown = page.getByTestId("tenant-usage").locator("[data-tone]");
    await expect(shown, `list at ${pct}%`).toHaveCount(2, { timeout: 20_000 });
    await expect(shown.nth(0), "tours: marked only when all of the quota is used").toHaveAttribute("data-tone", "ok");
    await expect(shown.nth(1), `list at ${pct}%`).toHaveAttribute("data-tone", tone);
    await noAxe(page, '[data-testid="tenant-usage"]');
    await page.goto(`/admin/tenants/${id(2)}?tab=api`, { waitUntil: "load" });
    const section = page.getByTestId("api-quota");
    await expect(section, `section at ${pct}%`).toHaveAttribute("data-tone", tone, { timeout: 20_000 });
    const fact = page.getByTestId("tenant-record").locator("[data-tone]").filter({ hasText: "of 10,000" })
      .and(page.locator(':not([data-testid="api-quota"])'));
    await expect(fact, `facts at ${pct}%`).toHaveAttribute("data-tone", tone);
    if (tone !== "ok") {
      const color = (l: typeof fact) => l.evaluate((e) => getComputedStyle(e).color);
      expect(await color(fact)).toBe(await color(section));
    }
    await page.route("**/api/admin/billing?*", (r) => r.fulfill({ json: { plan_attached: true, plan_tier: "starter",
      price_usd_monthly: 299, llm_cost_usd: 1.2, overage_usd: 0, tours_overage: 0, tours_quota_monthly: 50, tours_rewritten: 47,
      quota_tours_pct: 95, api_calls_quota_monthly: 10000, api_calls_used: used, quota_calls_pct: pct } }));
    await page.goto(`/admin/tenants/${id(2)}?tab=billing`, { waitUntil: "load" });
    const meter = page.getByTestId("billing-meter-calls");
    await expect(meter, `billing at ${pct}%`).toHaveAttribute("data-tone", tone, { timeout: 20_000 });
    await expect(meter, "the state is said in words too").toContainText(
      { ok: `(${pct}%)`, warning: `(${pct}%), high use`, danger: `(${pct}%), almost used up` }[tone]);
    await expect(page.getByTestId("billing-meter-tours"), "no levels for tours").toHaveAttribute("data-tone", "ok");
  }
});

test("Brand & voice: a second edit right after a save starts from the saved values", async ({ page }) => {
  await serve(page);
  let brand = DETAILS.brand_rules;
  let hold: Promise<void> | null = null;
  let release = () => {};
  await page.route("**/api/admin/tenants/*/details*", async (r) => {
    const answer = brand;
    await hold;
    await r.fulfill({ json: { ...DETAILS, brand_rules: answer } });
  });
  await page.route("**/api/admin/tenants/*/brand-identity", async (r) => {
    brand = { ...brand, core_idea: r.request().postDataJSON().core_idea };
    hold = new Promise((done) => { release = done; });   // the read after the save is slow
    await r.fulfill({ json: {} });
  });
  await page.goto(`/admin/tenants/${id(2)}?tab=brand`, { waitUntil: "load" });
  const section = page.getByTestId("tenant-section-brand");
  const edit = section.getByRole("button", { name: "Edit", exact: true });
  await edit.click({ timeout: 20_000 });
  await section.getByLabel(/core idea/i).fill("Slow walks by the canal");
  await section.getByRole("button", { name: "Save", exact: true }).click();
  await expect(section.getByRole("button", { name: /saving/i })).toBeDisabled();
  await expect(edit, "no Edit over the old text").toHaveCount(0);

  // Leaving the section and coming back while the read still runs: the old text is there, Edit waits.
  await page.getByTestId("tenant-sections").getByRole("tab", { name: "Markets" }).click();
  await page.getByTestId("tenant-sections").getByRole("tab", { name: /brand/i }).click();
  await expect(edit).toBeDisabled();
  release();
  await edit.click();
  await expect(section.getByLabel(/core idea/i)).toHaveValue("Slow walks by the canal");

  // Staying on the page: "Saved" comes with the new text.
  hold = null;
  await section.getByLabel(/core idea/i).fill("Quiet mornings");
  await section.getByRole("button", { name: "Save", exact: true }).click();
  await expect(section.getByRole("button", { name: /saving/i })).toBeDisabled();
  release();
  await expect(section.getByRole("status").filter({ hasText: /saved/i })).toBeVisible();
  await expect(section).toContainText("Quiet mornings");
  await edit.click();
  await expect(section.getByLabel(/core idea/i)).toHaveValue("Quiet mornings");
});
