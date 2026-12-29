// tests/e2e/admin-routes/unsaved-close.spec.ts
// AA-1238, AA-1484 — an admin editor asks before it closes with typed changes that are not saved (kit core/useUnsavedClose.tsx):
// each editor below closes at once while nothing changed, asks once it did, keeps the text on "Stay" and closes on
// "Leave". The question itself (focus, Enter, a link, both widths) and the saves are tested once, on the shapes they come
// in. A real browser as the administrator on the stub API; every answer below is invented.

import { expect, test, type Locator, type Page } from "@playwright/test";
import {
  moreReads, PIECE_ID, routePreview, settingProposal, sourcePreview, staffRow, SUPPLY_ID, VERSION_ID,
} from "./fixtures/unsaved-editors";

const TENANT = "00000000-0000-4000-8000-000000000402";
const AT = "2026-12-02T08:00:00Z";
const AUTHOR = { updated_at: AT, updated_by: "person-1@example.com" };

const preset = { code: "desk", label: "Desk crew", description: "An invented preset.", cis_role: "content", booking_mode: "keep",
  booking_role: null, crm_mode: "keep", crm_roles: [], additive_only: false, cis_keep_roles: [], booking_keep_roles: [],
  sort_order: 10, archived: false };
const cisRoles = { builtin: [{ code: "admin", label: "Administrator", capabilities: ["content.read"], assignable: true },
  { code: "content", label: "Content Team", capabilities: ["content.read"], assignable: true }], custom: [], custom_available: true };
const roles = { cis: cisRoles, booking: { builtin: [{ code: "sales", label: "Sales" }], custom: [], custom_available: true },
  crm: { groups: [{ code: "ops", label: "Operations" }] }, tripplanner: { staff_roles: false }, can_view_as: true };
const roleEditor = { builtin: [{ code: "content", label: "Content Team", capabilities: ["content.read"], assignable: true, clonable: true }],
  custom: [{ code: "custom_desk", label: "Desk crew", based_on: "content", archived: false, capabilities: ["content.read"], holders: 0 }],
  custom_available: true, capabilities: [{ name: "content.read", assignable: true }], can_edit: true };
const plan = { plan_key: "content_example", product: "content", name: "Example plan", tier: "starter", price_usd_monthly: "100.00",
  price_unit: "tenant", seats_included: null, price_extra_seat_usd: null, is_public: true, version: 1, notes: null, ...AUTHOR,
  retired_at: null, live_subscriptions: 0, features: [] };
const crmPlan = { ...plan, plan_key: "crm_example", product: "crm", name: "Example CRM", tier: null, price_unit: "seat" };
const feature = { feature_key: "content.example_limit", product: "content", value_kind: "limit", unit: "tours", description: "Example limit" };
const tenant = { tenant_id: TENANT, name: "Corran Ridge Travel", slug: "corran-ridge", plan_tier: "starter", posts_per_week: 3,
  country: "Velmora", rate_limit_rpm: 60, daily_publish_limit: null, daily_publish_limit_effective: 12, daily_publish_limit_default: 12,
  is_active: true, status: "active", cancelled_at: null, created_at: AT, plan_attached: true,
  plan: { tours_quota_monthly: 50, api_calls_quota_monthly: 10000, price_usd_monthly: 299 },
  this_month: { tours_rewritten: 1, api_calls_used: 3, quota_tours_pct: 2, quota_calls_pct: 0, tours_overage: 0, overage_usd: 0, llm_cost_usd: 1 },
  lifecycle: { source_active: 1, source_superseded: 0, source_trashed: 0, master_active: 1, master_inactive: 0, master_trashed: 0 } };
const subscription = { tenant: { tenant_id: TENANT, name: tenant.name, plan_tier: "starter", account_status: "active", suspend_reason: null,
  kind: "agency", is_pilot: false, pilot_ends_at: null, in_service: true }, subscriptions: [], entitlements: [], overrides: [],
  add_on_plans: [{ plan_key: "crm_example", product: "crm", name: "Example CRM", seats_included: 3 }] };
const billing = { tenant_id: TENANT, name: tenant.name, legal_entity_name: "Corran Ridge Example Ltd", tax_id: null, billing_email: null,
  billing_address: null, billing_country: null, billing_currency: "USD", founding_offer_from: null, founding_offer_until: null };
const quote = { currency: "USD", lines: [], subtotal: "100.00", discount_kind: null, discount_pct: "0", discount: "0", pilot_free: false,
  monthly_total: "100.00", annual_paid_months: 10, annual_total: "1000.00", reference: null, subscriptions: [{ product: "content",
    plan_key: "content_example", status: "active", billing_interval: "month", agreed_price_monthly: "90.00", agreed_currency: "USD",
    agreed_until: null, price_floor_usd_monthly: null }] };
const tenantBudget = { ready: true, tenant_id: TENANT, tenant_name: tenant.name, budget: null, effective: null, month_spent_usd: 1,
  month_calls: 4, month_start: "2026-12-01", defaults: { monthly_usd: null, alert_pct: 80, approval_pct: 90, hard_stop: true, notes: null } };
const cost = { tenant_id: TENANT, billing_month: "2026-12", total_cost_usd: 0, by_stage: [], by_channel: [], by_kind: [],
  unattributed_to_piece_usd: 0, per_tour: { t2_cost_usd: 0, tours_rewritten: 0, cost_per_tour_usd: null }, margin: { plan_attached: false,
    plan_price_usd: null, overage_usd: null, revenue_usd: null, llm_cost_usd: 0, margin_usd: null, margin_pct: null, revenue_basis: "" },
  definition: "" };
const agency = { tenant_id: TENANT, agency_name: "Osmere Trails", state: "active", is_synthetic: true, has_owner: false,
  holds_travellers: false, created_at: AT };
const connection = { connection_key: "example_direct", kind: "openai", auth_mode: "api_key", label: "Example connection", enabled: true,
  data_scope: "public", account_id: null, region: null, role_name: null, credential_source: "secret", secret_name: null, credential_env: null,
  credential_env_set: null, base_url: null, timeout_s: 60, max_retries: 2, max_concurrency: 4, rpm_limit: null, monthly_budget_usd: null,
  policy_problems: [], notes: null, ...AUTHOR, deployments: [{ model_key: "example-model", wire_id: "example-model", priority: 1,
    enabled: true, origin: "seed", batch_capable: false, price_in_override: null, price_out_override: null, notes: null }] };
const policy = { fallback_alert_pct: 20, min_requests: 10, alert_last_rung: true, cost_shift_usd: 5, hold_fallback_writes: false };
const profile = { app: "cis", ai_enabled: true, bulk_paused: false, default_daily_budget_usd: 10, degrade_mode: "none",
  disabled_reason: null, ...AUTHOR, central_cap: null, enforced_here: true };
const spendRow = { provider: "openai", scope: "global", job_kind: null, day_scope: "provider", per_run_usd: 1, per_day_usd: 5, hard_stop: true,
  alert_pct: 80, ...AUTHOR, spent_today_usd: 0, used_pct: 0, state: "ok" };
const centralRow = { provider: "all", scope: "app:cis", scope_kind: "app", target: "cis", per_run_usd: null, per_day_usd: 5, per_month_usd: 50,
  hard_stop: true, alert_pct: 80, ...AUTHOR, spent_today_usd: 0, spent_month_usd: 0, used_pct: 0, state: "ok" };
const budgets = { generated_at: AT, day_start: AT, month_start: AT, providers: ["openai"], tenant_ready: true, coverage: [], errors: [],
  spent_today_usd: {}, tiers: { provider: [spendRow], job: [], connection: [], tenant: [], central: [centralRow] }, call_sites: [] };
const incident = { incident_id: 7, title: "Example outage", severity: "sev2", status: "investigating", app: "shared", item_id: null,
  owner: "person-1", owner_name: "Example Person", summary: null, declared_by: "person-1", declared_by_name: "Example Person",
  declared_at: AT, updated_at: AT, resolved_at: null };
const incidentDetail = { ...incident, window: { start: AT, end: AT, lookback_min: 60, lookback_key: "1h" }, timeline: [],
  lesson_draft: "example", lessons_url: "https://example.com/lessons" };
const setting = { key: "cis.example.one", app: "cis", area: "publish", label: "Example limit", description: "An invented setting.",
  value_type: "int", unit: null, min_value: 1, max_value: 10, allowed_values: null, default_value: 5, scope_kind: "platform", impact: "high",
  approval: "single", evidence_required: false, env_override: null, cache_s: 30, enforced: true, guide: null, value: 5, source: "default",
  version: null, overridden_by_env: false, env_ignored: null, refused: null, last_change: null, proposals: [], tenant_overrides: [] };
const settingToDecide = { ...setting, key: "cis.example.two", label: "Second example limit", proposals: [settingProposal] };
const fact = { fact_id: "fact-1", scope: "platform", kind: "award", title: "Example award", body: "An invented fact.",
  provenance: "Example register", country: null, stated_on: null, valid_until: null, updated_by: null, created_at: AT, updated_at: AT, expired: false };
const pack = { content_id: "c-1", kind: "prep_pack", locale: "en", group_key: "example-pack", state: "draft", published_version: null,
  draft_version: 1, retired_at: null, retired_by: null, created_at: AT, created_by: null, updated_at: AT, versions: [{ version: 1,
    status: "draft", title: "Example pack", body_markdown: "Example text.", applies_to: {}, content_hash: null, published_at: null,
    published_by: null, created_at: AT, created_by: null, updated_at: AT }] };
const month = (n: number) => ({ bill_id: n, account_key: "acc2", month: `2026-1${n}`, revision: 1, status: "final", estimated: false,
  fetched_at: AT, final_at: AT, closed_at: null, closed_by: null, unblended_total: 12, net_unblended_total: 12, tax_total: 0, credit_total: 0,
  refund_total: 0, marketplace_total: 0 });
const bills = { accounts: [{ account_key: "acc2", label: "Example account", account_id: null, configured: true, refreshed: true,
  months: [month(1), month(0)] }], settings: { refresh_enabled: true, close_day: 5, accounts: ["acc2"] } };
const claimSet = { set_id: "example", set_version: "v1", rows: 1, claims: 1, relabels: 0,
  evidence_sources: { tech_lead: 1, prefilter: 0, panel_agreed: 0, none: 0 }, labels: { ok: 1 }, panel_states: {},
  audit: { audited: 0, flipped: 0, panel_error_rate: null }, splits: {}, writers: {}, last_change: null, queue: { open: 0, resolved: 0 } };
const claim = { claim_hash: "h1", anchor_label_id: "l1", writer: "a1", field: "body", claim_text: "An invented sentence.", split: "train",
  stratum: "s", sample_id: null, claim_class: "example_class", label: "ok", source: "tech_lead", relabelled: false, head_relabel_id: null,
  panel_state: null, decided_by: "person-1", decided_at: AT, why: null, panel: [], history: [] };

/** GET answers by path; a test may change one, and a write answers from `writes`. Anything else stays the stub's 503. */
type Api = { reads: Record<string, unknown>; writes: Record<string, unknown>; sent: { path: string; body: unknown }[] };
const READS: Record<string, unknown> = {
  ...moreReads(TENANT),
  "platform/staff": { staff: [staffRow], total: 1, active: 1, active_by_role: { content: 1 }, crm_roles_available: true,
    viewer: { auth: "cognito", admin_id: "a", is_owner: true, can_write: true } },
  "platform/presets": { presets: [preset], available: true, can_edit: true }, "platform/roles": roles, "platform/roles/cis": roleEditor,
  "plans": { plans: [plan, crmPlan], assignable_tiers: ["starter"], enabled_currencies: ["USD"] }, "plans/features": { features: [feature] },
  "tenants": { tenants: [tenant], total: 1 }, [`tenants/${TENANT}/subscription`]: subscription,
  [`tenants/${TENANT}/billing-details`]: billing, [`tenants/${TENANT}/quote`]: quote,
  [`ai-gateway/tenant-budgets/${TENANT}`]: tenantBudget, [`tenants/${TENANT}/cost`]: cost,
  "platform/crm/console": { can_write: true, environment: "dev" }, "platform/crm/agencies": { items: [agency], next_cursor: null },
  [`platform/crm/agencies/${TENANT}`]: agency, [`platform/crm/agencies/${TENANT}/members`]: { members: [], active_owners: 0, recovery: null },
  [`platform/crm/agencies/${TENANT}/entitlements`]: { plan: "core", seats_allowed: 3, features_allowed: [], insights_opt_out: false },
  "llm-connections": { schema_ready: true, routing_uses_registry: true, connections: [connection] }, "llm-availability": { connections: [] },
  "llm-connections/costs": { schema_ready: true, connections: [], tolerance: null }, "llm-catalog": { models: [] },
  "ai-gateway/route-policy": { ready: true, defaults: { stage: "default", ...policy }, default_row: null,
    stages: [{ stage: "example_stage", row: null, effective: { stage: "example_stage", ...policy } }] },
  "ai-gateway/spend-controls": { settings: [], missing: [], settings_href: "/admin/platform/settings", connection_cap_mode: "fails_over",
    anomaly: { mode: "off", policy: null, apps: [] }, errors: [] },
  "ai-gateway/app-profiles": { profiles: [profile], degrade_modes: ["none"] }, "ai-gateway/budgets": budgets,
  "platform/compliance/exceptions": { exceptions: [], counts: {}, max_days: 90, two_person_approval: true, viewer: "a" },
  "platform/compliance/reviews": { reviews: [], current_period: "2026-12-01", current_recorded: false, max_age_days: 35 },
  "overview/incidents": { incidents: [incident], open: 1, lessons_url: "https://example.com/lessons" }, "overview/incidents/7": incidentDetail,
  "settings/registry": { app: "cis", areas: ["publish"], settings: [setting, settingToDecide], two_person_approval: false, reader_error: null },
  "facts": { facts: [fact], kinds: ["award"], count: 1 }, "facts/fact-1/history": { history: [] },
  "aa-content": { items: [], total: 0, limit: 25, offset: 0 }, "aa-content/groups/example-pack": { group_key: "example-pack", items: [pack] },
  "aws-bills": bills, "writing-memory/claim-labels/sets": { sets: [claimSet] },
  "writing-memory/claim-labels/example/v1/claims": { set: "example@v1", total: 1, limit: 25, offset: 0, classes: ["example_class"],
    summary: claimSet, claims: [claim] },
};
for (const n of [0, 1]) {
  READS[`aws-bills/acc2/2026-1${n}`] = { ...month(n), label: "Example account", account_id: null, by_service: [], by_billing_entity: [] };
  READS[`aws-bills/acc2/2026-1${n}/invoices`] = { account_key: "acc2", month: `2026-1${n}`, invoices: [], estimate_usd: 12,
    bill_status: "final", two_person_approval: true };
}

async function serve(page: Page, base: string, writes: Api["writes"] = {}): Promise<Api> {
  await page.context().addCookies([
    { name: "cis_admin_token", value: "admin-route-check-stand-in", url: base, httpOnly: true, sameSite: "Lax" },
    { name: "cis_role", value: "admin", url: base, sameSite: "Lax" },
    { name: "cis_user", value: "Route%20Check%20Admin", url: base, sameSite: "Lax" },
  ]);
  const api: Api = { reads: { ...READS }, writes, sent: [] };
  await page.route("**/api/admin/**", (r) => {
    const path = decodeURIComponent(new URL(r.request().url()).pathname.split("/api/admin/")[1]);
    const read = r.request().method() === "GET";
    if (!read) api.sent.push({ path, body: r.request().postDataJSON() });
    const json = (read ? api.reads : api.writes)[path];
    return json === undefined ? r.fallback() : r.fulfill({ status: 200, json });
  });
  return api;
}

const TEXT = "Typed by the check, long enough for a rule.";

type Editor = {
  name: string; url: string;
  open: (page: Page) => Promise<void>;
  /** The field the test types in, inside the editor. */
  field: (page: Page) => Locator;
  typed?: string;
  /** For a field that is not typed in: how the test fills it, and the value it then shows. */
  put?: { go: (field: Locator) => Promise<unknown>; value: string | RegExp };
  /** Saves what was typed; the answer of the write is `writes`. */
  /** `staysOpen`: the message shown once it is saved, for an editor that stays open. */
  save?: { writes: Record<string, unknown>; go: (page: Page) => Promise<void>; staysOpen?: RegExp };
};
const byId = (id: string) => (page: Page) => page.getByTestId(id);
const click = (id: string) => (page: Page) => page.getByTestId(id).click();
const button = (name: string, exact = true) => (page: Page) => page.getByRole("button", { name, exact }).first().click();
const label = (name: string | RegExp) => (page: Page) => page.getByRole("dialog").last().getByLabel(name).first();
const row = (text: string) => (page: Page) => page.getByRole("cell", { name: text }).first().click();
const text = (value: string) => (page: Page) => page.getByText(value, { exact: true }).filter({ visible: true }).first().click();   // a table is cards on a phone
const inDialog = (name: string) => (page: Page) => page.getByRole("dialog").last().getByRole("button", { name, exact: true }).click();
const FILE = { name: "example.xlsx", mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", buffer: Buffer.from("example") };
const T360 = `/admin/tenants/${TENANT}?tab=`;

const EDITORS: Editor[] = [
  { name: "a plan", url: "/admin/tenants/plans", open: row("Example plan"), field: byId("plan-name") },
  { name: "a new plan", url: "/admin/tenants/plans", open: click("plan-new"), field: byId("plan-key"), typed: "content_new" },
  { name: "a staff preset", url: "/admin/platform/staff", open: click("preset-editor-edit-desk"), field: byId("preset-editor-description"),
    save: { writes: { "platform/presets/desk": preset }, go: click("preset-editor-submit") } },
  { name: "a custom role", url: "/admin/platform/staff", open: click("role-editor-edit-custom_desk"), field: byId("role-editor-label") },
  { name: "a new staff account", url: "/admin/platform/staff", open: button("Add staff", false), field: (p) => p.locator("#staff-create-name") },
  { name: "an add-on", url: `${T360}subscription`, open: click("addon-add"), field: label(/seats/i), typed: "4" },
  { name: "an entitlement override", url: `${T360}subscription`, open: click("override-add"), field: label(/reason/i) },
  { name: "billing details", url: `${T360}subscription`, open: button("Edit"), field: label("Legal entity"),
    save: { writes: { [`tenants/${TENANT}/billing-details`]: billing }, go: inDialog("Save") } },
  { name: "agreed terms", url: `${T360}subscription`, open: row("content_example"), field: label(/Agreed monthly price/), typed: "80" },
  { name: "a tenant's AI budget", url: `${T360}cost`, open: (p) => p.getByTestId("tenant-ai-budget-edit").getByRole("button").click(),
    field: byId("tenant-ai-budget-monthly"), typed: "25" },
  { name: "a new tenant", url: "/admin/tenants", open: button("New Tenant", false), field: label("Company name") },
  { name: "a new agency", url: "/admin/tenants/agencies", open: button("Create agency", false), field: (p) => p.locator("#crm-create-name") },
  { name: "a connection", url: "/admin/ai-gateway?tab=providers&view=connections",
    open: (p) => p.getByTestId("conn-details-example_direct").getByRole("button").click(), field: label("Notes"),
    save: { writes: { "llm-connections/example_direct": connection }, go: inDialog("Save"), staysOpen: /Example connection.* saved$/ } },
  { name: "a route alert policy", url: "/admin/ai-gateway?tab=trace", open: (p) => p.getByTestId("route-alerts").getByRole("button", { name: "Edit" }).first().click(),
    field: byId("route-policy-pct"), typed: "35" },
  { name: "an app's AI profile", url: "/admin/ai-gateway?tab=budgets", open: click("app-profile-edit-cis"), field: byId("app-profile-budget"), typed: "12" },
  { name: "a provider budget", url: "/admin/ai-gateway?tab=budgets", open: click("budget-edit-openai-global"), field: byId("budget-per-run"), typed: "2" },
  { name: "a central budget", url: "/admin/ai-gateway?tab=budgets", open: click("central-edit-app:cis"), field: byId("central-per-day"), typed: "7" },
  { name: "a compliance exception", url: "/admin/platform/compliance?tab=exceptions", open: click("compliance-exception-propose"), field: label(/^Title/) },
  { name: "a compliance review", url: "/admin/platform/compliance?tab=reviews", open: click("compliance-review-record"), field: label(/^Notes/) },
  { name: "a new incident", url: "/admin/overview", open: click("status-incident-declare"), field: byId("status-incident-title") },
  { name: "an incident", url: "/admin/overview", open: click("status-incident-open-7"), field: byId("status-incident-note"),
    save: { writes: { "overview/incidents/7": incidentDetail }, go: click("status-incident-save"), staysOpen: /^Saved$/ } },
  { name: "a setting proposal", url: "/admin/platform/settings?app=cis&key=cis.example.one", open: button("Change"), field: byId("settings-propose-reason") },
  { name: "a new fact", url: "/admin/facts", open: button("New fact", false), field: (p) => p.getByTestId("admin-fact-create").getByLabel(/^Subject|^Title/).first() },
  { name: "a fact", url: "/admin/facts", open: row("Example award"), field: (p) => p.getByTestId("admin-fact-drawer").locator("textarea").first() },
  { name: "AA content", url: "/admin/aa-content?group=example-pack", open: async () => {},
    field: (p) => p.getByTestId("aa-content-panel-en").getByLabel("Title"),
    save: { writes: { "aa-content/c-1/draft": { ...pack, updated_at: "2026-12-03T08:00:00Z" } },
      go: (p) => p.getByRole("button", { name: /^Save draft/ }).click(), staysOpen: /^EN: draft v1 saved/ } },
  { name: "the other language of AA content", url: "/admin/aa-content?group=example-pack", open: async () => {},
    field: (p) => p.locator("#aa-missing-vi") },
  { name: "a bill's invoice", url: "/admin/spend?tab=bills", open: async (p) => { await row("November 2026")(p); await button("Record invoice", false)(p); },
    field: label(/Invoice number/) },
  { name: "a claim label", url: "/admin/lab/writing-memory?tab=claims",
    open: async (p) => { await p.getByText("Label sets", { exact: true }).click(); await row("example@v1")(p); await row("An invented sentence.")(p); },
    field: (p) => p.getByRole("dialog").locator("textarea"),
    save: { writes: { "writing-memory/claim-labels/example/v1/claims/h1/relabel": { ok: true } }, go: inDialog("Save the change") } },
  // AA-1484: the editors the first part did not check
  { name: "a connection budget", url: "/admin/ai-gateway?tab=budgets", open: click("conn-budget-edit-example_direct"), field: byId("conn-budget-reason") },
  { name: "a route control preset", url: "/admin/ai-gateway?tab=controls", open: click("route-control-preset-apply-prefer_aws"), field: byId("route-control-note"),
    save: { writes: { "ai-gateway/route-control/preview": routePreview, "ai-gateway/route-control/presets/prefer_aws": { version: 5 } },
      go: click("route-control-confirm-go") } },
  { name: "a supplier link", url: "/admin/content-workspace/supplier-links", open: async (p) => {
    await p.getByRole("row", { name: /Quillmoor Coast/ }).getByRole("checkbox").check();
    await button("Link 1 selected")(p);
  }, field: label(/^Why \(kept/) },
  { name: "the suggested supplier links", url: "/admin/content-workspace/supplier-links", open: button("Link suggestions…"), field: label(/^Why \(kept/) },
  { name: "a writing example", url: "/admin/lab/writing-memory?tab=exemplars", open: row("An invented example text."), field: label(/^Reason/),
    save: { writes: { "writing-memory/exemplars/ex-1/pin": {} }, go: inDialog("Pin") } },
  { name: "a writing release", url: "/admin/lab/writing-memory?tab=releases", open: row("#3"), field: label("Reject reason") },
  { name: "an alert recipient", url: "/admin/platform/alerts?tab=recipients", open: button("Add recipient", false), field: label(/^E-mail address/), typed: "person@example.com" },
  { name: "a price file", url: "/admin/reference-prices", open: click("refprice-import"), field: (p) => p.getByTestId("refprice-import-modal").locator('input[type="file"]'),
    put: { go: async (f) => { await f.setInputFiles(FILE); await expect(f.page().getByTestId("refprice-import-check")).toBeEnabled(); }, value: /example\.xlsx$/ } },
  { name: "a rejected review", url: "/admin/review", open: async (p) => { await click("review-row-menu")(p); await p.getByRole("menuitem", { name: /^Reject/ }).click(); },
    field: label(/^What to fix/) },
  { name: "a review assignment", url: "/admin/review", open: async (p) => {
    await p.getByRole("row", { name: /Quillmoor Coast/ }).getByRole("checkbox").check();
    await button("Assign 1 selected")(p);
  }, field: label("Reviewer"), put: { go: (f) => f.selectOption("u-2"), value: "u-2" } },
  { name: "a studio member", url: `${T360}members`, open: (p) => p.getByTestId("tenant360-members-invite").getByRole("button").click(),
    field: byId("tenant360-member-email"), typed: "member@example.com" },
  { name: "a lead route", url: `${T360}subscription`, open: (p) => p.getByTestId("lead-route-edit").getByRole("button").click(),
    field: byId("lead-route-email"), typed: "leads@example.com" },
  { name: "an own domain", url: `${T360}subscription`, open: (p) => p.getByTestId("tp-domain-add").getByRole("button").click(),
    field: byId("tp-domain-input"), typed: "trip.example.com" },
  { name: "an offboarding", url: "/admin/tenants", open: async (p) => { await click("tenant-row-menu")(p); await p.getByRole("menuitem", { name: /^Offboard/ }).click(); },
    field: label(/^Reason/) },
  { name: "a person to assign", url: "/admin/tenants/assignments", open: row("Corran Ridge Travel"), field: label("Staff member"),
    put: { go: (f) => f.selectOption("u-1"), value: "u-1" } },
  { name: "new AA content", url: "/admin/aa-content", open: button("New content", false), field: (p) => p.locator("#aa-create-title") },
  { name: "a compliance flag", url: "/admin/tenant-qa/compliance", open: row("Example piece"), field: label(/^Reason/) },
];

/** AA-1484, the last group: each one at 1440 and at 390 px. */
const LAST_EDITORS: Editor[] = [
  { name: "a batch", url: "/admin/ai-gateway?tab=batches", open: async (p) => { await click("batch-send-open")(p); await click("batch-paste-ids")(p); }, field: byId("batch-send-tours"), typed: "tour-1" },
  { name: "the reason to keep a release", url: "/admin/lab/writing-memory?tab=metrics", open: button("Keep"), field: label(/^Why keep it/),
    save: { writes: { "writing-memory/releases/rel-7/keep": {} }, go: inDialog("Keep") } },
  { name: "the reason to reject a rule", url: "/admin/lab/writing-memory?tab=candidates", open: text("The first invented rule."),
    field: (p) => p.getByRole("dialog").getByPlaceholder(/^Why reject it/) },
  { name: "a status acknowledgement", url: "/admin/overview", open: click("status-att-forecast-actions_cache:AA-CIS-App-ack-btn"), field: byId("status-ack-reason"),
    save: { writes: { "overview/status/acks": {} }, go: click("status-ack-save") } },
  { name: "a photo source", url: "/admin/photos?tab=sources", open: button("Add source"), field: label(/^Drive folder link/) },
  { name: "the facts of a place card", url: "/admin/places/cards?view=all", open: button("Facts"), field: (p) => p.getByRole("dialog").locator("textarea").first() },
  { name: "the note on a setting proposal", url: "/admin/platform/settings?app=cis&key=cis.example.two", open: button("Review"), field: label(/^Note/),
    save: { writes: { "settings/registry/proposals/prop-1/approve": {} }, go: click("settings-approve") } },
  { name: "a sign-in reset", url: `/admin/platform/staff/${staffRow.id}`, open: click("staff-reset-sign-in"), field: byId("staff-reset-reason") },
  { name: "a supply text", url: `/admin/supply-content/${SUPPLY_ID}`, open: button("Edit (new version from v2)"), field: label(/^Description/) },
  { name: "a rejected supply text", url: `/admin/supply-content/${SUPPLY_ID}`, open: (p) => p.getByTestId("supply-reject").getByRole("button").click(),
    field: label(/^Note/) },
  { name: "a declined add-on request", url: `${T360}subscription`, open: (p) => p.getByTestId("addon-request-actions-req-1").getByRole("button", { name: "Decline" }).click(),
    field: label(/^Reason/), save: { writes: { [`tenants/${TENANT}/addon-requests/req-1/decline`]: {} }, go: click("addon-request-decline-submit") } },
  { name: "a saved usage view", url: "/admin/usage", open: button("Save view"), field: label(/^Name/),
    save: { writes: { "usage-explorer/views": { id: "v-1", name: TEXT, query: {}, created_at: AT, updated_at: AT } }, go: inDialog("Save") } },
];
const CASES: { e: Editor; at?: readonly [number, number] }[] = [
  ...EDITORS.map((e) => ({ e })),
  ...LAST_EDITORS.flatMap((e) => ([[1440, 900], [390, 844]] as const).map((at) => ({ e, at }))),
];

const question = (page: Page) => page.getByTestId("unsaved-close-confirm");
const stay = (page: Page) => question(page).getByRole("button", { name: "Stay" }).click();
const leave = (page: Page) => question(page).getByRole("button", { name: "Leave" }).click();

test.setTimeout(90_000);

for (const { e, at } of CASES) {
  test(`${e.name}${at ? ` (${at[0]}px)` : ""}: closes at once unchanged, asks once something is typed`, async ({ page, baseURL }) => {
    if (at) await page.setViewportSize({ width: at[0], height: at[1] });
    await serve(page, baseURL ?? "http://localhost:3001", e.save?.writes);
    await page.goto(e.url, { waitUntil: "load" });
    const field = e.field(page);
    await e.open(page);
    await expect(field).toBeVisible({ timeout: 20_000 });

    await page.keyboard.press("Escape");
    await expect(field, "unchanged: closes at once").toBeHidden();
    await expect(question(page)).toHaveCount(0);

    if (e.url.includes("group=")) await page.reload({ waitUntil: "load" }); else if (e.name === "a bill's invoice") {
      await button("Record invoice", false)(page);
    } else if (e.name === "a claim label") await row("An invented sentence.")(page); else await e.open(page);
    const typed = e.put?.value ?? e.typed ?? TEXT;
    await (e.put ? e.put.go(field) : field.fill(typed as string));
    await page.keyboard.press("Escape");
    await expect(question(page)).toBeVisible();
    await stay(page);
    await expect(question(page)).toHaveCount(0);
    await expect(field, "Stay keeps what was typed").toHaveValue(typed);
    // the x, Cancel and a press outside ask as Escape does
    const buttons = await page.getByRole("dialog").last().getByRole("button", { name: /^(Cancel|Close)$/ }).all();
    expect(buttons.length).toBeGreaterThan(0);
    // a drawer fills a phone; its width, not a point: a point is still beside a drawer that slides in
    const outside = await page.getByRole("dialog").last().evaluate((d) => (d as HTMLElement).offsetWidth < window.innerWidth);
    for (const go of [...buttons.map((b) => () => b.click()), ...(outside ? [() => page.mouse.click(4, 4)] : [])]) {
      await go();
      await stay(page);
      await expect(question(page)).toHaveCount(0);
    }
    await expect(field).toHaveValue(typed);

    if (e.save) {
      await e.save.go(page);
      if (e.save.staysOpen) {
        await expect(field).toBeEnabled();
        await expect(page.getByText(e.save.staysOpen).first()).toBeVisible();
        await page.keyboard.press("Escape");
      }
      await expect(field, "saved: closes at once").toBeHidden();
      await expect(question(page)).toHaveCount(0);
      return;
    }
    await page.keyboard.press("Escape");
    await leave(page);
    await expect(field, "Leave closes").toBeHidden();
    await expect(question(page)).toHaveCount(0);
  });
}

async function openEditor(page: Page, name: string): Promise<Locator> {
  const e = [...EDITORS, ...LAST_EDITORS].find((x) => x.name === name)!;
  await page.goto(e.url, { waitUntil: "load" });
  await e.open(page);
  const field = e.field(page);
  await expect(field).toBeVisible({ timeout: 20_000 });
  return field;
}
const leaveQuestion = (page: Page) => page.getByTestId("kit-leave-confirm");

for (const [width, height] of [[1280, 800], [390, 844]] as const) {
  test(`the question fits and holds the keyboard (${width}px)`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height });
    const api = await serve(page, baseURL ?? "http://localhost:3001");
    for (const name of ["a staff preset", "billing details"]) {   // a modal and a drawer
      const field = await openEditor(page, name);
      await field.fill(TEXT);
      const dialog = page.getByRole("dialog").last();
      for (const close of [() => dialog.getByRole("button", { name: /^(Cancel|Close)$/ }).last().click(), () => page.keyboard.press("Escape")]) {
        await close();
        const stayButton = question(page).getByRole("button", { name: "Stay" });
        await expect(stayButton).toBeFocused();
        const box = (await question(page).getByRole("button", { name: "Leave" }).boundingBox())!;
        expect(box.x).toBeGreaterThanOrEqual(0);
        expect(box.x + box.width).toBeLessThanOrEqual(width);
        expect(box.y + box.height).toBeLessThanOrEqual(height);
        expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
        if (process.env.UNSAVED_SHOTS) await page.screenshot({ path: `${process.env.UNSAVED_SHOTS}/${width}-${name}.png` });
        await page.keyboard.press("Enter");   // on Stay: answers the question, does not send the form under it
        await expect(question(page)).toHaveCount(0);
        await expect(field).toHaveValue(TEXT);
      }
      await field.focus();
      await page.keyboard.press("Escape");
      await expect(question(page)).toBeVisible();
      await page.keyboard.press("Escape");   // Escape is Stay, and does not ask again
      await expect(question(page)).toHaveCount(0);
      await expect(field).toBeFocused();
    }
    expect(api.sent.filter((x) => /presets|billing-details/.test(x.path))).toEqual([]);
  });
}

test("a link asks once, in the same words", async ({ page, baseURL }) => {
  await serve(page, baseURL ?? "http://localhost:3001");
  const field = await openEditor(page, "a plan");
  await field.fill(TEXT);
  const link = page.locator('a[href^="/admin/"]').first();
  await link.dispatchEvent("click");
  await expect(leaveQuestion(page)).toBeVisible();
  await expect(question(page)).toHaveCount(0);
  await leaveQuestion(page).getByRole("button", { name: "Stay" }).click();
  await expect(field).toHaveValue(TEXT);
  await field.fill("Example plan ");   // back to what was opened (spaces around it do not count)
  await page.keyboard.press("Escape");
  await expect(field).toBeHidden();
});

test("an agency: ticked features and a typed owner email are kept until the person leaves", async ({ page, baseURL }) => {
  await serve(page, baseURL ?? "http://localhost:3001");
  await page.goto("/admin/tenants/agencies", { waitUntil: "load" });
  await row("Osmere Trails")(page);
  const drawer = page.getByTestId("crm-agency-drawer");
  const box = page.getByTestId("crm-features").getByRole("checkbox").first();
  await box.check();
  await page.keyboard.press("Escape");
  await stay(page);
  await expect(box).toBeChecked();
  await box.uncheck();
  await page.getByTestId("crm-first-owner").getByRole("button").first().click();
  const email = page.locator("#crm-owner-email");
  await email.fill("owner@example.com");
  await page.keyboard.press("Escape");
  await expect(question(page)).toHaveCount(1);   // the form on top asks, the drawer under it does not
  await leave(page);
  await expect(email).toBeHidden();
  await expect(drawer).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(drawer).toBeHidden();
});

test("an action that uses the stored data waits for the save", async ({ page, baseURL }) => {
  await serve(page, baseURL ?? "http://localhost:3001");
  const price = await openEditor(page, "agreed terms");
  const lock = page.getByRole("button", { name: "Lock today's list price" });
  await expect(lock).toBeEnabled();
  await price.fill("80");
  await expect(lock).toBeDisabled();
  await price.fill("90.00");
  await expect(lock).toBeEnabled();

  const notes = await openEditor(page, "a connection");
  const test_ = page.getByTestId("conn-run-test").getByRole("button");
  await expect(test_).toBeEnabled();
  await notes.fill(TEXT);
  await expect(test_).toBeDisabled();
  await expect(page.getByTestId("conn-test-unsaved")).toBeVisible();
  await notes.fill("");
  await expect(test_).toBeEnabled();
});

test("an incident note does not send back a status somebody else changed", async ({ page, baseURL }) => {
  const api = await serve(page, baseURL ?? "http://localhost:3001", { "overview/incidents/7": incidentDetail });
  const note = await openEditor(page, "an incident");
  await note.fill("First note");
  api.reads["overview/incidents/7"] = { ...incidentDetail, status: "monitoring" };   // a colleague, meanwhile
  await click("status-incident-save")(page);
  await expect(page.getByTestId("status-incident-status")).toHaveValue("monitoring");
  await note.fill("Second note");
  await click("status-incident-save")(page);
  const sent = () => api.sent.filter((x) => x.path === "overview/incidents/7").map((x) => x.body);
  await expect.poll(sent).toHaveLength(2);
  expect(sent()[1]).toMatchObject({ status: null, note: "Second note" });
});

test("what was typed for one bill does not show for the next", async ({ page, baseURL }) => {
  await serve(page, baseURL ?? "http://localhost:3001");
  const field = await openEditor(page, "a bill's invoice");
  await field.fill("INV-EXAMPLE-1");
  await page.keyboard.press("Escape");
  await leave(page);
  await page.keyboard.press("Escape");
  await row("October 2026")(page);
  await button("Record invoice", false)(page);
  await expect(field).toHaveValue("");
});

// ── AA-1484: text typed in the parts of a drawer, in the rows of a list and in a tab ─────────────────────────────

for (const [name, url, flagRow] of [
  ["a piece", `/admin/tenant-qa/quality?piece=${PIECE_ID}`, "cq-flag-row"],
  ["a tour version", `/admin/tenant-qa/quality?tab=versions&version=${VERSION_ID}`, "cq-tv-flag-row"],
] as const) {
  test(`${name}: a rewritten sentence and the label form are kept until the person leaves`, async ({ page, baseURL }) => {
    await serve(page, baseURL ?? "http://localhost:3001");
    await page.goto(url, { waitUntil: "load" });
    const drawer = page.getByRole("dialog").first();
    const first = page.getByTestId(flagRow).filter({ hasText: "The first invented" });
    const second = page.getByTestId(flagRow).filter({ hasText: "The second invented" });
    const text = page.getByLabel("Replacement sentence");
    await first.getByRole("button", { name: "Edit" }).click();
    await second.getByRole("button", { name: "Edit" }).click();   // nothing typed: the next sentence opens at once
    await expect(text).toHaveValue("The second invented sentence.");
    await text.fill(TEXT);

    for (const other of ["Edit", "Cut"]) {
      await first.getByRole("button", { name: other }).click();
      await stay(page);
      await expect(text).toHaveValue(TEXT);
    }
    await page.keyboard.press("Escape");
    await expect(question(page)).toHaveCount(1);
    await stay(page);
    await expect(text).toHaveValue(TEXT);
    await first.getByRole("button", { name: "Edit" }).click();
    await leave(page);
    await expect(text).toHaveValue("The first invented sentence.");

    const why = page.getByTestId("cq-label-form").getByLabel("Reason", { exact: true });
    await why.fill(TEXT);
    await second.getByRole("button", { name: "Edit" }).click();   // the label form stays: nothing to ask
    await expect(text).toHaveValue("The second invented sentence.");
    await page.keyboard.press("Escape");
    await stay(page);
    if (name === "a piece") {                                     // another tab of the drawer drops both
      await page.getByTestId("cq-piece-tabs").getByRole("tab").nth(1).click();
      await stay(page);
    }
    await expect(why).toHaveValue(TEXT);
    await why.fill("");
    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();
    await expect(question(page)).toHaveCount(0);
  });
}

test("typed prices are kept until the person leaves the list", async ({ page, baseURL }) => {
  const api = await serve(page, baseURL ?? "http://localhost:3001", { "reference-prices/ref-1": {} });
  await page.goto("/admin/reference-prices", { waitUntil: "load" });
  const amount = (key: string) => page.locator(`#refprice-${key}-amount`);
  const status = page.getByLabel("Status", { exact: true });
  await expect(amount("ref-1")).toHaveValue("100");
  await status.selectOption("all");
  await expect(question(page)).toHaveCount(0);

  await amount("ref-1").fill("120");
  await amount("ref-2").fill("130");
  await status.selectOption("parsed");
  await stay(page);
  await expect(status).toHaveValue("all");
  await expect(amount("ref-1")).toHaveValue("120");
  await status.selectOption("parsed");
  await leave(page);
  await expect(status).toHaveValue("parsed");
  await expect(amount("ref-1"), "starts again from the saved price").toHaveValue("100");
  await status.selectOption("all");
  await expect(question(page)).toHaveCount(0);

  await amount("ref-1").fill("140");
  await click("refprice-save-ref-1")(page);
  await expect.poll(() => api.sent.length).toBe(1);
  await expect(page.getByText(/^Reference price saved/).first()).toBeVisible();
  await status.selectOption("parsed");
  await expect(status, "saved: asks nothing").toHaveValue("parsed");
});

test("changed routes are kept until the person leaves the tab", async ({ page, baseURL }) => {
  await serve(page, baseURL ?? "http://localhost:3001", { "ai-gateway/route-control/preview": routePreview });
  await page.goto("/admin/ai-gateway?tab=controls", { waitUntil: "load" });
  const order = page.getByTestId("route-control-order-mode");
  await order.selectOption("aws_first");
  await click("route-control-review")(page);
  await expect(page.getByTestId("route-control-note")).toBeVisible();
  await page.keyboard.press("Escape");                            // no note typed: closes, the routes stay
  await expect(page.getByTestId("route-control-note")).toBeHidden();
  await expect(question(page)).toHaveCount(0);
  const budgets = page.getByTestId("ai-gateway-tabs").getByRole("tab").last();
  await budgets.click();
  await stay(page);
  await expect(order).toHaveValue("aws_first");
  await order.selectOption("model_first");
  await budgets.click();
  await expect(order).toBeHidden();
  await expect(question(page)).toHaveCount(0);
});

test("a revert asks before it replaces changed routes", async ({ page, baseURL }) => {
  const api = await serve(page, baseURL ?? "http://localhost:3001", { "ai-gateway/route-control/preview": routePreview });
  await page.goto("/admin/ai-gateway?tab=controls", { waitUntil: "load" });
  const order = page.getByTestId("route-control-order-mode");
  const revert = click("route-version-revert-3");
  const dialog = page.getByTestId("route-control-confirm");
  await revert(page);                                             // nothing changed: the revert dialog opens at once
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await order.selectOption("aws_first");
  await revert(page);
  await stay(page);
  await expect(dialog).toBeHidden();
  await expect(order).toHaveValue("aws_first");
  await revert(page);
  await leave(page);
  await expect(dialog).toBeVisible();
  expect(api.sent.filter((x) => x.path.endsWith("/revert"))).toEqual([]);
});

for (const [what, open, apply, path] of [
  ["an import", async (page: Page) => {
    await click("refprice-import")(page);
    await page.getByTestId("refprice-import-modal").locator('input[type="file"]').setInputFiles(FILE);
    await click("refprice-import-check")(page);
  }, "refprice-import-apply", "reference-prices/import"],
  ["a parse", click("refprice-parse"), "refprice-parse-apply", "reference-prices/parse"],
] as const) {
  test(`${what} asks before it reads the prices again under typed ones`, async ({ page, baseURL }) => {
    const plan = { dry_run: true, applied: 1, summary: { rows: 1, changes: 1, errors: 0 }, rows: [], would_create: 1, would_update: 0,
      unparseable: 0, needs_review: 0, sample: [] };
    const api = await serve(page, baseURL ?? "http://localhost:3001", { [path]: plan });
    const applied = () => api.sent.filter((x) => x.path === path && !(x.body as { dry_run: boolean }).dry_run).length;
    const ask = page.getByTestId("refprice-apply-confirm");
    await page.goto("/admin/reference-prices", { waitUntil: "load" });
    const amount = page.locator("#refprice-ref-1-amount");
    await amount.fill("120");
    await open(page);
    await click(apply)(page);
    await expect(ask).toBeVisible();
    await page.keyboard.press("Escape");                          // answers the question, the dialog under it stays
    await expect(ask).toHaveCount(0);
    await expect(question(page)).toHaveCount(0);
    await expect(page.getByTestId(apply)).toBeVisible();
    await expect(amount).toHaveValue("120");
    expect(applied()).toBe(0);
    await click(apply)(page);
    await ask.getByRole("button", { name: "Apply, lose typed prices" }).click();
    await expect(page.getByTestId(apply)).toBeHidden();
    await expect(amount, "starts again from the saved price").toHaveValue("100");
    expect(applied()).toBe(1);
    await open(page);                                             // nothing typed: applies at once
    await click(apply)(page);
    await expect(page.getByTestId(apply)).toBeHidden();
    await expect(ask).toHaveCount(0);
    expect(applied()).toBe(2);
  });
}

test("a typed reason does not show for the next rule or release", async ({ page, baseURL }) => {
  await serve(page, baseURL ?? "http://localhost:3001");
  const reject = await openEditor(page, "the reason to reject a rule");
  await reject.fill(TEXT);
  await page.keyboard.press("Escape");
  await leave(page);
  await row("The second invented rule.")(page);
  await expect(reject).toHaveValue("");

  // Cancel of the rule text asks as well, and only for the text
  const dialog = page.getByRole("dialog").first();
  await reject.fill(TEXT);
  await dialog.getByRole("button", { name: "Edit", exact: true }).click();
  const text = dialog.getByLabel(/^Rule/);
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(question(page)).toHaveCount(0);
  await dialog.getByRole("button", { name: "Edit", exact: true }).click();
  await text.fill("Another invented rule.");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await stay(page);
  await expect(text).toHaveValue("Another invented rule.");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await leave(page);
  await expect(reject).toHaveValue(TEXT);

  const keep = await openEditor(page, "the reason to keep a release");
  await keep.fill(TEXT);
  await page.keyboard.press("Escape");
  await leave(page);
  await page.getByRole("button", { name: "Keep", exact: true }).nth(1).click();
  await expect(keep).toHaveValue("");
});

test("a photo source: another folder asks before it replaces the typed fields", async ({ page, baseURL }) => {
  await serve(page, baseURL ?? "http://localhost:3001", { "photos/sources/preview": sourcePreview });
  const link = await openEditor(page, "a photo source");
  const drawer = page.getByTestId("sources-add-drawer");
  const name = drawer.getByLabel(/^Name shown here/);
  const child = async () => {
    const use = drawer.getByRole("button", { name: "Use this folder" });
    await expect(drawer.getByText(/^Child folders/)).toBeVisible();
    if (!(await use.isVisible())) await drawer.getByText(/^Child folders/).click();
    await use.click();
  };
  await link.fill("https://drive.google.com/drive/folders/example");
  await drawer.getByRole("button", { name: "Preview" }).click();
  await expect(name).toHaveValue("Example folder");
  await child();                                                  // the fields are the folder's own: nothing to ask
  await expect(question(page)).toHaveCount(0);
  await expect(name).toHaveValue("Inner folder");
  await name.fill("My own name");
  await child();
  await stay(page);
  await expect(name).toHaveValue("My own name");
  await child();
  await leave(page);
  await expect(name).toHaveValue("Inner folder");
});

test("a photo source: a preview answer that arrives after closing does not bring the text back", async ({ page, baseURL }) => {
  await serve(page, baseURL ?? "http://localhost:3001");
  let answer = () => {};
  const held = new Promise<void>((resolve) => { answer = resolve; });
  await page.route("**/api/admin/photos/sources/preview", async (r) => { await held; await r.fulfill({ status: 200, json: sourcePreview }); });
  const link = await openEditor(page, "a photo source");
  const drawer = page.getByTestId("sources-add-drawer");
  await link.fill("https://drive.google.com/drive/folders/example");
  const asked = page.waitForRequest("**/api/admin/photos/sources/preview");
  const answered = page.waitForResponse("**/api/admin/photos/sources/preview");
  await drawer.getByRole("button", { name: "Preview" }).click();
  await asked;
  await page.keyboard.press("Escape");
  await leave(page);
  answer();
  await answered;
  await page.getByRole("button", { name: "Add source" }).first().click();
  await expect(link).toHaveValue("");
  await expect(drawer.getByText(/^Child folders/)).toHaveCount(0);
  await expect(drawer.getByRole("button", { name: "Preview" })).toBeVisible();
  await page.keyboard.press("Escape");                            // nothing was typed: it closes without a question
  await expect(question(page)).toHaveCount(0);
});

test("a read-only session reads the five pages without an edit control", async ({ page, baseURL }) => {
  const api = await serve(page, baseURL ?? "http://localhost:3001");
  // the same pages, read-only and not: the second round shows that the control would be there
  for (const readOnly of [true, false]) {
    api.reads.session = { role: "admin", read_only: readOnly, reason: readOnly ? "role" : null };
    const control = async (target: Locator) => {
      if (readOnly) await expect(target).toHaveCount(0); else await expect(target.first()).toBeVisible();
    };
    await page.goto("/admin/reference-prices", { waitUntil: "load" });
    await expect(page.getByTestId("refprice-row-ref-1")).toBeVisible({ timeout: 20_000 });
    await control(page.locator("#refprice-ref-1-amount"));
    await control(page.getByTestId("refprice-import"));
    await control(page.getByTestId("refprice-parse"));

    await page.goto("/admin/review", { waitUntil: "load" });
    await expect(page.getByTestId("review-open").first()).toBeVisible({ timeout: 20_000 });
    await control(page.getByTestId("review-row-menu"));
    await control(page.getByRole("row", { name: /Quillmoor Coast/ }).getByRole("checkbox"));

    await page.goto("/admin/aa-content?group=example-pack", { waitUntil: "load" });
    const panel = page.getByTestId("aa-content-panel-en");
    await expect(panel).toBeVisible({ timeout: 20_000 });
    await control(panel.getByRole("button", { name: /^Save (draft|as draft)/ }));
    await control(panel.getByRole("button", { name: /^Publish/ }));
    await control(page.getByRole("button", { name: "New content" }));

    await page.goto(`${T360}subscription`, { waitUntil: "load" });
    await expect(page.getByTestId("tenant-overrides")).toBeVisible({ timeout: 20_000 });
    await control(page.getByTestId("lead-route-edit"));
    await control(page.getByTestId("tp-domain-add"));
  }
});

test("a failed save keeps the text and asks again", async ({ page, baseURL }) => {
  await serve(page, baseURL ?? "http://localhost:3001");           // no write answers: every save fails
  const field = await openEditor(page, "an own domain");
  await field.fill("trip.example.com");
  await page.getByTestId("tp-domain-save").getByRole("button").click();
  await expect(page.getByTestId("tp-domain-drawer").getByRole("alert")).toBeVisible();
  await page.keyboard.press("Escape");
  await stay(page);
  await expect(field).toHaveValue("trip.example.com");
});
