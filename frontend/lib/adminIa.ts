// frontend/lib/adminIa.ts
// AA-1039 R6 slice 1 (S266) — the CIS admin information architecture as plain data: the seven nav groups (root ADR 0019
// d13: Home, Tenants, AA Catalogue, Tenant content QA, AI & spend, Writing Lab, Platform), the pages that moved and
// where their old URLs go. Dependency-free (no React, no Node APIs) so next.config.ts (redirects), app/_kit/adminNav.tsx
// (the sidebar, breadcrumb, ⌘K palette), the unit test (lib/adminIa.test.mjs) and the smoke spec
// (tests/e2e/smoke/aa1039-admin-ia-redirects.spec.ts) all read the same table.
//
// Visibility still follows lib/rbac.ts PAGE_RULES (an item shows only when the role may open its page). An item marked
// `hidden` is a reserved slot: it is in the model (so its place is decided) but no sidebar, palette or breadcrumb shows
// it until its page ships.
//
// AA-1037 (root ADR 0019 d9 "Screens now"): an eighth group, Trade, next to the seven of d13. Its items are `external`:
// pages of AA-Booking's admin (same WORKFORCE sign-in), `href` being the path in that app; adminNav.tsx builds the URL
// through the app registry (lib/apps.ts appPageUrl) and opens it in the same tab; an external item never matches the
// current route. It has no CIS page rule, so it shows to a role holding one of its `capabilities` (lib/rbac.ts
// canSeeNavItem); Booking checks its own grant (shared.staff_app_grant is not in the CIS session) and answers 403 to a
// person without one.
//
// AA-1366 follow-up (S303): one `personal` item, Platform › Security (/security, the signed-in person's own password and
// authenticator app). It is nobody's capability: every staff member (built-in role or custom role with a capability)
// sees it (lib/rbac.ts canSeeNavItem). The page itself stays outside /admin and the admin shell on purpose (an
// administrator refused with mfa_required reaches it from the sign-in page to enrol), so it has no PAGE_RULE.

import type { Capability } from "./rbac";

/** Icon keys; app/_kit/adminNav.tsx maps each to a lucide icon (TypeScript checks the map is complete). */
export type NavIcon =
  | "overview" | "myWork" | "appHealth" | "reports" | "dataCoverage"
  | "tenants" | "agencies" | "erasure" | "plans" | "assignments"
  | "upload" | "sheetReconcile" | "rewrite" | "review" | "master" | "toursMissing" | "atoms" | "places" | "placeCards" | "photos" | "facts" | "supply"
  | "aaContent" | "referencePrices" | "contentWorkspace"
  | "seo" | "settings"
  | "quality" | "reviewLog" | "slate" | "compliance"
  | "aiGateway" | "spend" | "usage"
  | "lab" | "writingMemory" | "evalRuns" | "decisions"
  | "staff" | "roles" | "security" | "audit" | "jobs" | "alerts" | "infra" | "apiDocs" | "dataModel" | "docs" | "uiKit" | "productMap"
  | "delivery" | "readiness" | "webVitals"
  | "bookingAdmin" | "agencyBilling" | "agencyTiers" | "b2bDesk";

export interface IaItem {
  href: string;
  label: string;
  icon: NavIcon;
  /** Other routes that belong to this entry (its sub-pages), for the active state. */
  also?: string[];
  /** A reserved slot: kept in the model, shown nowhere until its page ships. */
  hidden?: boolean;
  /** AA-1037: a page of another app of the registry (lib/apps.ts AppId); `href` is its path in that app. */
  external?: "booking";
  /** AA-1037: an external item shows to a role holding any of these (it has no CIS page rule). */
  capabilities?: readonly Capability[];
  /** AA-1366 follow-up: the signed-in person's own page (outside /admin, no PAGE_RULE): shown to every staff member. */
  personal?: boolean;
  /** AA-1316: this page has no tab of its own (lib/roleTabs.ts): it shows to the roles that see the tab named here. */
  withTab?: string;
}

export interface IaGroup {
  label: string;
  items: IaItem[];
}

/** AA-1037: who sees the Trade group: billing.read (admin, finance) or tenant.book.account.read (customer_success), the
 *  roles that read Tenant 360 › Billing. Booking admin decides the rest from its own grant. */
export const TRADE_CAPABILITIES: readonly Capability[] = ["billing.read", "tenant.book.account.read"];

/** The groups in display order: the seven of root ADR 0019 d13, plus Trade (d9 "Screens now", AA-1037) before
 *  Platform. */
export const ADMIN_GROUP_LABELS = [
  "Home", "Tenants", "AA Catalogue", "Tenant content QA", "AI & spend", "Writing Lab", "Trade", "Platform",
] as const;

export const ADMIN_IA: IaGroup[] = [
  { label: "Home", items: [
    // AA-1156 My work, AA-1254 Today (root ADR 0025): what waits on the signed-in person, first in the menu; the
    // landing page of every role that has queues (admin included)
    { href: "/admin/today", label: "Today", icon: "myWork" },
    { href: "/admin/overview", label: "Overview", icon: "overview" },
    // Health and running commit of every app (until the Home health strip replaces it).
    { href: "/admin/platform/apps", label: "App health", icon: "appHealth" },
    { href: "/admin/reports", label: "Reports", icon: "reports" },
    { href: "/admin/data-coverage", label: "Data coverage", icon: "dataCoverage" },
  ] },
  { label: "Tenants", items: [
    // The directory; a row opens the Tenant 360 drawer (?tenant=<id>).
    { href: "/admin/tenants", label: "Directory", icon: "tenants" },
    // AA-1035 R2 slice 2: who looks after which tenant (owner, backup, support; the scope of the tenant desk roles).
    { href: "/admin/tenants/assignments", label: "Assignments", icon: "assignments" },
    { href: "/admin/tenants/agencies", label: "CRM agencies", icon: "agencies" },
    { href: "/admin/tenants/data-erasure", label: "Data erasure", icon: "erasure" },
    // The plans and add-ons catalogue (AA-1028 R1 slice 3, tenant control plane).
    { href: "/admin/tenants/plans", label: "Plans & add-ons", icon: "plans" },
  ] },
  { label: "AA Catalogue", items: [
    { href: "/admin/upload", label: "Import tours", icon: "upload" },
    // AA-1415: the content team's sheet tours next to the tours in CIS (read only; PAGE_RULES of /admin/upload)
    { href: "/admin/upload/reconcile", label: "Sheet reconcile", icon: "sheetReconcile" },
    // AA-1148: hand-made tours tied to an AA supplier, and the supplier links of the old tours
    { href: "/admin/content-workspace", label: "Content workspace", icon: "contentWorkspace" },
    { href: "/admin/s1-rewrite", label: "Rewrite (S1)", icon: "rewrite" },
    { href: "/admin/review", label: "Review Queue", icon: "review" },
    { href: "/admin/master-content", label: "Master Content", icon: "master" },
    // AA-1316: which live tours miss data, by country; each row opens its workspace (/admin/tours/<key>, AA-1436)
    { href: "/admin/tours", label: "Tours missing data", icon: "toursMissing", withTab: "master-content" },
    { href: "/admin/atom-curation", label: "Atoms & routes", icon: "atoms" },
    { href: "/admin/places", label: "Places", icon: "places" },
    // AA-1039 R6 rest (IA §6.2, Places & photos): the place cards (was the Cards tab of Content quality), TENANT_QA
    // roles on their own route (lib/rbac.ts), so content_lead and tenant_qa keep the card review.
    { href: "/admin/places/cards", label: "Place cards", icon: "placeCards" },
    { href: "/admin/photos", label: "Photos", icon: "photos" },
    { href: "/admin/facts", label: "Facts", icon: "facts" },
    // AA-1091: the tours' structured reference prices (the customer-service team enters and reviews them)
    { href: "/admin/reference-prices", label: "Reference prices", icon: "referencePrices" },
    { href: "/admin/supply-content", label: "Supply copy", icon: "supply" },
    { href: "/admin/aa-content", label: "AA content", icon: "aaContent" },
    { href: "/admin/seo-intelligence", label: "SEO Intelligence", icon: "seo" },
    // AA-1039 R6 rest: the catalogue's own settings (pipeline gates, the AA house style, SEO config); the aa_internal
    // tenant row went to its Tenant 360 and the UI kit reference to Platform (IA §6.2).
    { href: "/admin/settings", label: "Catalogue settings", icon: "settings" },
  ] },
  { label: "Tenant content QA", items: [
    { href: "/admin/tenant-qa/quality", label: "Content quality", icon: "quality" },
    { href: "/admin/tenant-qa/review-log", label: "Review log", icon: "reviewLog" },
    { href: "/admin/tenant-qa/slate", label: "Slate", icon: "slate" },
    // AA-1039 R6 slice 2: the AA-subject gate holds and the retired-tour flags of live posts (root ADR 0019 d20 / d21).
    { href: "/admin/tenant-qa/compliance", label: "Compliance", icon: "compliance" },
  ] },
  { label: "AI & spend", items: [
    // AA-1039 R6 slice 3: the AI gateway (tabs Providers with its Connections / credit views, Routing, Models &
    // trials, Budgets with app profiles, Calls, Guide; was "AI providers") and one Spend page (was Cost Operations and
    // Cost per app; /admin/cost-ops and /admin/platform/cost redirect).
    { href: "/admin/ai-gateway", label: "AI gateway", icon: "aiGateway" },
    { href: "/admin/spend", label: "Spend", icon: "spend" },
    // AA-1045: requests, tokens, cost and latency of every paid AI and data provider by any one or two dimensions.
    { href: "/admin/usage", label: "Usage explorer", icon: "usage" },
  ] },
  { label: "Writing Lab", items: [
    // AA-1039 R6 slice 3: one page per pipeline stage (/admin/lab/<stage>; /admin/lab opens the first) over the
    // existing learning tables, then the Writing memory tools (moved from /admin/writing-memory) and Jev Decisions.
    { href: "/admin/lab", label: "Stages", icon: "lab" },
    { href: "/admin/lab/writing-memory", label: "Writing memory", icon: "writingMemory" },
    // AA-1169: read an evaluation run by hand (runs, a run's items, one item's output beside its source and flags),
    // and the quality lineage reads (coverage, one object, one tour's fan-out).
    { href: "/admin/lab/eval-runs", label: "Eval runs", icon: "evalRuns" },
    { href: "/admin/decisions", label: "Jev Decisions", icon: "decisions" },
  ] },
  // AA-1037 (root ADR 0019 d9 "Screens now"): Booking admin's B2B screens, opened through the app registry (same tab).
  // Merging them into this frontend is deferred to R8 (d9).
  { label: "Trade", items: [
    { href: "/", label: "Booking admin", icon: "bookingAdmin", external: "booking", capabilities: TRADE_CAPABILITIES },
    { href: "/agency-billing", label: "Agency billing", icon: "agencyBilling", external: "booking",
      capabilities: TRADE_CAPABILITIES },
    { href: "/pricing/agency-tiers", label: "Agency tiers", icon: "agencyTiers", external: "booking",
      capabilities: TRADE_CAPABILITIES },
    { href: "/b2b-desk", label: "B2B desk", icon: "b2bDesk", external: "booking", capabilities: TRADE_CAPABILITIES },
  ] },
  { label: "Platform", items: [
    { href: "/admin/platform/staff", label: "Staff & access", icon: "staff" },
    // AA-1155 (R5.4): every app's staff roles and their permissions, read-only (built-in from code, custom from data).
    { href: "/admin/platform/roles", label: "Roles & permissions", icon: "roles" },
    // AA-1366 follow-up (S303): the person's own password and authenticator app, next to the access pages; every staff
    // member sees it (`personal`), so a content worker's Platform group reads Security, Docs.
    { href: "/security", label: "Security", icon: "security", personal: true },
    { href: "/admin/platform/audit", label: "Audit log", icon: "audit" },
    { href: "/admin/jobs", label: "Jobs", icon: "jobs" },
    // AA-1171: Platform › Alerts, tabs Catalogue (every alert condition) and Recipients (AA-913).
    { href: "/admin/platform/alerts", label: "Alerts", icon: "alerts" },
    // S279 thresholds L1: every threshold, limit and cap, editable by the administrator (the settings registry).
    { href: "/admin/platform/settings", label: "Settings", icon: "settings" },
    // AA-1096: the limits that stay in Terraform (WAF, API Gateway throttles, Lambda concurrency, AWS budgets, alarm
    // thresholds), read-only, each with where it is changed.
    { href: "/admin/platform/infra", label: "Infra limits", icon: "infra" },
    // AA-1108: CI/CD and DORA per app (deploys, lead time, failures, recovery, CI health), from the root collector.
    { href: "/admin/platform/delivery", label: "Delivery", icon: "delivery" },
    // AA-1201: Web Vitals p75 per app, route and day from the kit reporter of the four Next.js apps (0 USD).
    { href: "/admin/platform/web-vitals", label: "Web Vitals", icon: "webVitals" },
    // AA-1170: readiness per security / AI framework (Evidenced %), the controls and their evidence (Dev, not a
    // certification).
    { href: "/admin/platform/compliance", label: "Compliance readiness", icon: "readiness" },
    { href: "/admin/api-docs", label: "API Docs", icon: "apiDocs" },
    { href: "/admin/data-model", label: "Data model", icon: "dataModel" },
    { href: "/admin/docs", label: "Docs", icon: "docs" },
    // AA-1106: what each app can do, how the apps link and what each link needs (the root repo product catalogue).
    { href: "/admin/platform/catalogue", label: "Product map", icon: "productMap" },
    // AA-1039 R6 rest: the design-system reference (was the UI Kit tab of Settings).
    { href: "/admin/platform/ui-kit", label: "UI kit", icon: "uiKit" },
  ] },
];

/** The AA internal tenant (shared.tenants, the catalogue's own tenant row). */
export const AA_INTERNAL_TENANT_ID = "00000000-0000-0000-0000-000000000001";

/** A page that moved: `from` (exact path, optionally only with `query`) answers 307 to `to`; the query string carries
 *  over (Next.js passes it through, merged with a query of `to`, whose own keys win). */
export interface RouteMove {
  from: string;
  to: string;
  query?: { key: string; value: string };
}

// 307 (permanent: false), not 308: browsers cache a 308 for good, and the later R6 slices may move these again.
export const ADMIN_ROUTE_MOVES: RouteMove[] = [
  // AA-1039 R6 rest: the Cards tab of Content quality is AA Catalogue › Place cards (tech lead, option A, 05/11/2026).
  // The old Content quality URL with that tab goes there in one hop too (the first matching move wins).
  { from: "/admin/content-quality", query: { key: "tab", value: "cards" }, to: "/admin/places/cards" },
  { from: "/admin/tenant-qa/quality", query: { key: "tab", value: "cards" }, to: "/admin/places/cards" },
  { from: "/admin/content-quality", to: "/admin/tenant-qa/quality" },
  // AA-1309: Content Trace became the drawer of Content quality; its links keep their query (tenant, q, channel, …).
  { from: "/admin/tenant-activity", to: "/admin/tenant-qa/quality" },
  { from: "/admin/tenant-qa/trace", to: "/admin/tenant-qa/quality" },
  { from: "/admin/platform-stats", to: "/admin/tenant-qa/review-log" },
  // Slate was section 05 of the atom-curation page; it is tenant content, so it moved to Tenant content QA.
  { from: "/admin/atom-curation", query: { key: "section", value: "slate" }, to: "/admin/tenant-qa/slate" },
  { from: "/admin/platform/agencies", to: "/admin/tenants/agencies" },
  { from: "/admin/data-erasure", to: "/admin/tenants/data-erasure" },
  // AA-1039 R6 slice 3: Writing memory moved under the Writing Lab; Cost Operations and Cost per app became one
  // Spend page (Cost per app is its By app tab).
  { from: "/admin/writing-memory", to: "/admin/lab/writing-memory" },
  { from: "/admin/cost-ops", to: "/admin/spend" },
  { from: "/admin/platform/cost", to: "/admin/spend?tab=apps" },
  // AA-1039 R6 rest (IA §6.2, AA Catalogue): SEO Intelligence's Spend tab folded into Spend › DataForSEO (the same
  // dfs_call_log rollup, by endpoint and tenant, plus balance, runs and markets); the tab never had a URL of its own,
  // so `?tab=spend` is the one a link would carry. Settings lost its tenant and UI kit tabs: the aa_internal tenant
  // row is its Tenant 360 (Settings tab: plan, limits), the UI kit reference is a Platform page.
  { from: "/admin/seo-intelligence", query: { key: "tab", value: "spend" }, to: "/admin/spend?tab=spend&view=dfs" },
  { from: "/admin/settings", query: { key: "tab", value: "tenant" },
    to: `/admin/tenants/${AA_INTERNAL_TENANT_ID}?tab=settings` },
  { from: "/admin/settings", query: { key: "tab", value: "ui-kit" }, to: "/admin/platform/ui-kit" },
];

/** Tenant 360 of one tenant (AA-1039 R6 rest: a route, /admin/tenants/<id>; was the Directory drawer at
 *  /admin/tenants?tenant=<id>), optionally on one of its tabs (`?tab=cost`). */
export function tenant360Href(tenantId: string, tab?: string): string {
  const path = `/admin/tenants/${encodeURIComponent(tenantId)}`;
  return tab ? `${path}?tab=${encodeURIComponent(tab)}` : path;
}

/** Where an old Directory deep link (`/admin/tenants?tenant=<id>[&tab=…]`, query string without "?") goes now: its
 *  Tenant 360 route with the other keys kept; null when the query names no tenant. A client-side replace in the
 *  Directory page, because a Next.js redirect cannot move a query value into the path through this table. */
export function legacyTenantLinkTarget(query: string): string | null {
  const params = new URLSearchParams(query);
  const tenantId = params.get("tenant");
  if (!tenantId) return null;
  params.delete("tenant");
  const rest = params.toString();
  const path = tenant360Href(tenantId);
  return rest ? `${path}?${rest}` : path;
}

/** The Next.js redirect entries of ADMIN_ROUTE_MOVES (next.config.ts `redirects()`). */
export function adminIaRedirects(): {
  source: string; destination: string; permanent: false; has?: { type: "query"; key: string; value: string }[];
}[] {
  return ADMIN_ROUTE_MOVES.map((m) => ({
    source: m.from,
    destination: m.to,
    permanent: false as const,
    ...(m.query ? { has: [{ type: "query" as const, key: m.query.key, value: m.query.value }] } : {}),
  }));
}

/** Where `url` (path + optional query) lands after the moves, as Next.js would answer it (query kept; a key the
 *  destination sets itself keeps the destination's value). */
export function resolveAdminRoute(url: string): string {
  let current = url;
  for (let hop = 0; hop < 5; hop += 1) {
    const [rawPath, query = ""] = current.split("?", 2);
    const path = rawPath.length > 1 ? rawPath.replace(/\/+$/, "") : rawPath;
    const params = new URLSearchParams(query);
    const move = ADMIN_ROUTE_MOVES.find((m) => m.from === path && (!m.query || params.get(m.query.key) === m.query.value));
    if (!move) return current;
    // Next.js prepareDestination: { ...request query, ...destination query } (the destination's keys win).
    const [toPath, toQuery = ""] = move.to.split("?", 2);
    new URLSearchParams(toQuery).forEach((v, k) => params.set(k, v));
    const q = params.toString();
    current = q ? `${toPath}?${q}` : toPath;
  }
  return current;
}

/** Every admin page URL the S265 navigation linked (sidebar, footer Settings, the atom-curation sub-nav). Each must
 *  still open a page after the moves (lib/adminIa.test.mjs). Frozen: add to it, never remove. */
export const PRE_R6_ADMIN_ROUTES: readonly string[] = [
  "/admin/overview", "/admin/data-coverage", "/admin/reports",
  "/admin/platform/staff", "/admin/platform/audit", "/admin/platform/alerts", "/admin/platform/apps",
  "/admin/tenants", "/admin/platform/agencies",
  "/admin/jobs", "/admin/data-erasure",
  "/admin/ai-gateway", "/admin/cost-ops", "/admin/platform/cost", "/admin/decisions",
  "/admin/api-docs", "/admin/data-model", "/admin/docs",
  "/admin/upload", "/admin/s1-rewrite", "/admin/review", "/admin/master-content",
  "/admin/photos", "/admin/places", "/admin/aa-content", "/admin/facts", "/admin/supply-content",
  "/admin/atom-curation", "/admin/seo-intelligence",
  "/admin/tenant-activity", "/admin/platform-stats", "/admin/content-quality", "/admin/writing-memory",
  "/admin/settings",
  "/admin/atom-curation?section=atomize", "/admin/atom-curation?section=segment",
  "/admin/atom-curation?section=score", "/admin/atom-curation?section=route_hub",
  "/admin/atom-curation?section=slate",
];
