// tests/e2e/visual/pages.ts
// AA-1008 (S1d/S2c, root ADR 0016 decision 9, guard G16) — the pages of the visual run. Pure data (no Playwright
// import), so frontend/lib/visualPages.test.mjs can check that every frontend/app/**/page.tsx route is listed here or
// excluded with a reason, and changed-pages.mjs can map a diff to the pages it touches.
//
// auth "public": captured by the per-PR run (`next build && next start` in the runner, no session, no backend) and
//   after the production deploy; "staff": only after the production deploy, signed in as the Cognito E2E user (a
//   reviewer: a page its role may not open is skipped, lib/rbac.ts PAGE_RULES).
// gallery: the gated kit gallery route (frontend/app/kit-gallery), served only by a KIT_GALLERY=1 build (the per-PR
//   run); selftest: the planted-overflow pages of the same route, run only by the self-test step, which must FAIL.

export interface VisualPage {
  /** File-name-safe id, used in the screenshot names: `<slug>__<1440|390>__<light|dark>.png`. */
  slug: string;
  /** The app route (`frontend/app/<route>/page.tsx`); dynamic segments in brackets. */
  route: string;
  /** The path to open. */
  path: string;
  auth: "public" | "staff";
  /** The page renders the kit frame (`[data-kit-frame]`, PageFrame); default true. */
  frame?: boolean;
  /** The document's expected HTTP status (default 200). */
  status?: number;
  gallery?: boolean;
  /** "document" or "frame": the planted overflow the self-test expects the run to catch. */
  selftest?: "document" | "frame";
  /** A dynamic route (its id differs per env): the run opens `path`, opens the first element matching this selector
   *  and captures the page it lands on, loaded on its own. A link is followed by its href; a list row that opens by
   *  router push (a kit DataTable `onRowClick` row, `rowTestId` naming it) is focused and opened with Enter (never a
   *  click: a row's own controls, e.g. a status switch, must not be hit), and the address it moves to is loaded.
   *  No match, or a row that opens nothing = the test is skipped with the reason (nothing to open on this env). */
  openFirst?: string;
}

export const PAGES: VisualPage[] = [
  { slug: "login", route: "/login", path: "/login", auth: "public", frame: false },
  // AA-1366: the self-service Security page; without a step-up session it shows "Confirm it's you" (no API call).
  { slug: "security", route: "/security", path: "/security", auth: "public" },
  // app/not-found.tsx (no page.tsx of its own): the 404 page of an unknown path (the kit PageNotFound in a PageFrame).
  { slug: "not-found", route: "(not-found)", path: "/this-page-does-not-exist", auth: "public", status: 404 },
  { slug: "kit-gallery", route: "/kit-gallery", path: "/kit-gallery", auth: "public", gallery: true },
  { slug: "selftest-document", route: "/kit-gallery", path: "/kit-gallery?plant=overflow", auth: "public", gallery: true, selftest: "document" },
  { slug: "selftest-frame", route: "/kit-gallery", path: "/kit-gallery?plant=frame", auth: "public", gallery: true, selftest: "frame" },
  { slug: "aa-content", route: "/admin/aa-content", path: "/admin/aa-content", auth: "staff" },
  { slug: "content-workspace", route: "/admin/content-workspace", path: "/admin/content-workspace", auth: "staff" },
  // AA-1148: a hand-made tour's editor, reached from the first row of the list (the tour ids differ per env).
  { slug: "content-workspace-tour", route: "/admin/content-workspace/[tourId]", path: "/admin/content-workspace",
    auth: "staff", openFirst: '[data-testid="cw-tour-link"]' },
  { slug: "content-workspace-new", route: "/admin/content-workspace/new", path: "/admin/content-workspace/new",
    auth: "staff" },
  { slug: "content-workspace-supplier-links", route: "/admin/content-workspace/supplier-links",
    path: "/admin/content-workspace/supplier-links", auth: "staff" },
  { slug: "content-workspace-skus", route: "/admin/content-workspace/skus", path: "/admin/content-workspace/skus",
    auth: "staff" },
  { slug: "ai-gateway", route: "/admin/ai-gateway", path: "/admin/ai-gateway", auth: "staff" },
  { slug: "api-docs", route: "/admin/api-docs", path: "/admin/api-docs", auth: "staff" },
  { slug: "atom-curation", route: "/admin/atom-curation", path: "/admin/atom-curation", auth: "staff" },
  { slug: "data-coverage", route: "/admin/data-coverage", path: "/admin/data-coverage", auth: "staff" },
  { slug: "data-model", route: "/admin/data-model", path: "/admin/data-model", auth: "staff" },
  { slug: "decisions", route: "/admin/decisions", path: "/admin/decisions", auth: "staff" },
  { slug: "docs", route: "/admin/docs", path: "/admin/docs", auth: "staff" },
  { slug: "facts", route: "/admin/facts", path: "/admin/facts", auth: "staff" },
  { slug: "reference-prices", route: "/admin/reference-prices", path: "/admin/reference-prices", auth: "staff" },   // AA-1091
  { slug: "jobs", route: "/admin/jobs", path: "/admin/jobs", auth: "staff" },
  { slug: "lab", route: "/admin/lab", path: "/admin/lab", auth: "staff" },
  { slug: "lab-writing-memory", route: "/admin/lab/writing-memory", path: "/admin/lab/writing-memory", auth: "staff" },
  { slug: "lab-eval-runs", route: "/admin/lab/eval-runs", path: "/admin/lab/eval-runs", auth: "staff" },   // AA-1169
  // AA-1148: a Writing Lab stage. The stage slugs are code (lib/writingLab.ts LAB_STAGES), the same on every env, so a
  // fixed path; "lab" above lands on the first stage (/admin/lab redirects there), this one on the T2 rewrite.
  { slug: "lab-stage", route: "/admin/lab/[stage]", path: "/admin/lab/t2-rewrite", auth: "staff" },
  { slug: "master-content", route: "/admin/master-content", path: "/admin/master-content", auth: "staff" },
  { slug: "overview", route: "/admin/overview", path: "/admin/overview", auth: "staff" },
  // AA-1300: the two other tabs of the Ecosystem status page
  { slug: "overview-trends", route: "/admin/overview", path: "/admin/overview?tab=trends", auth: "staff" },
  { slug: "overview-reference", route: "/admin/overview", path: "/admin/overview?tab=reference", auth: "staff" },
  { slug: "today", route: "/admin/today", path: "/admin/today", auth: "staff" },   // AA-1254 (was My work)
  { slug: "today-to-publish", route: "/admin/today/to-publish", path: "/admin/today/to-publish", auth: "staff" },   // AA-1406
  { slug: "notifications", route: "/admin/notifications", path: "/admin/notifications", auth: "staff" },   // AA-1254
  { slug: "not-allowed", route: "/admin/not-allowed", path: "/admin/not-allowed", auth: "staff" },   // AA-1431: a tab the role does not have
  { slug: "photos", route: "/admin/photos", path: "/admin/photos", auth: "staff" },
  { slug: "places", route: "/admin/places", path: "/admin/places", auth: "staff" },
  { slug: "places-cards", route: "/admin/places/cards", path: "/admin/places/cards", auth: "staff" },
  { slug: "platform", route: "/admin/platform", path: "/admin/platform", auth: "staff" },
  { slug: "platform-alerts", route: "/admin/platform/alerts", path: "/admin/platform/alerts", auth: "staff" },
  { slug: "platform-apps", route: "/admin/platform/apps", path: "/admin/platform/apps", auth: "staff" },
  { slug: "platform-audit", route: "/admin/platform/audit", path: "/admin/platform/audit", auth: "staff" },
  { slug: "platform-infra", route: "/admin/platform/infra", path: "/admin/platform/infra", auth: "staff" },
  { slug: "platform-catalogue", route: "/admin/platform/catalogue", path: "/admin/platform/catalogue", auth: "staff" },
  { slug: "platform-delivery", route: "/admin/platform/delivery", path: "/admin/platform/delivery", auth: "staff" },
  { slug: "platform-web-vitals", route: "/admin/platform/web-vitals", path: "/admin/platform/web-vitals", auth: "staff" },
  { slug: "platform-delivery-queue", route: "/admin/platform/delivery", path: "/admin/platform/delivery?app=merge-queue", auth: "staff" },
  { slug: "platform-delivery-git", route: "/admin/platform/delivery", path: "/admin/platform/delivery?app=git-map", auth: "staff" },
  // AA-1135: an app tab on the 7-day preset (flow diagram, DORA trend) and a queue repo on 90 days (queue charts)
  { slug: "platform-delivery-app-7d", route: "/admin/platform/delivery", path: "/admin/platform/delivery?app=cis&range=7d", auth: "staff" },
  { slug: "platform-delivery-queue-90d", route: "/admin/platform/delivery", path: "/admin/platform/delivery?app=merge-queue&repo=cis&range=90d", auth: "staff" },
  // AA-1170: Platform › Compliance, the Overview and the Controls tab
  { slug: "platform-compliance", route: "/admin/platform/compliance", path: "/admin/platform/compliance", auth: "staff" },
  { slug: "platform-compliance-controls", route: "/admin/platform/compliance", path: "/admin/platform/compliance?tab=controls", auth: "staff" },
  { slug: "platform-compliance-obligations", route: "/admin/platform/compliance", path: "/admin/platform/compliance?tab=obligations", auth: "staff" },
  { slug: "platform-settings", route: "/admin/platform/settings", path: "/admin/platform/settings", auth: "staff" },
  // AA-1127 (S285): the search view (Area column, long TripPlanner keys) ran 58 px past a phone frame
  { slug: "platform-settings-search", route: "/admin/platform/settings", path: "/admin/platform/settings?app=tripplanner&key=tripplanner.spend", auth: "staff" },
  { slug: "platform-staff", route: "/admin/platform/staff", path: "/admin/platform/staff", auth: "staff" },
  // AA-1148: one staff account (the directory with its drawer open), from the directory's first row.
  { slug: "platform-staff-account", route: "/admin/platform/staff/[id]", path: "/admin/platform/staff", auth: "staff",
    openFirst: '[data-testid="staff-row"]' },
  { slug: "platform-roles", route: "/admin/platform/roles", path: "/admin/platform/roles", auth: "staff" },   // AA-1155
  { slug: "platform-ui-kit", route: "/admin/platform/ui-kit", path: "/admin/platform/ui-kit", auth: "staff" },
  { slug: "reports", route: "/admin/reports", path: "/admin/reports", auth: "staff" },
  { slug: "review", route: "/admin/review", path: "/admin/review", auth: "staff" },
  // AA-1376: one review as a full-width workspace, from the queue's first row.
  { slug: "review-item", route: "/admin/review/[id]", path: "/admin/review", auth: "staff",
    openFirst: '[data-testid="review-row"]' },
  // AA-1436: one tour's workspace, from the first Master Content row's "Tour page" link (the keys differ per env).
  { slug: "tours-missing-data", route: "/admin/tours", path: "/admin/tours", auth: "staff" },   // AA-1316
  { slug: "tour-workspace", route: "/admin/tours/[key]", path: "/admin/master-content", auth: "staff",
    openFirst: '[data-testid="tour-workspace-link"]' },
  { slug: "s1-rewrite", route: "/admin/s1-rewrite", path: "/admin/s1-rewrite", auth: "staff" },
  { slug: "seo-intelligence", route: "/admin/seo-intelligence", path: "/admin/seo-intelligence", auth: "staff" },
  { slug: "settings", route: "/admin/settings", path: "/admin/settings", auth: "staff" },
  { slug: "spend", route: "/admin/spend", path: "/admin/spend", auth: "staff" },
  { slug: "supply-content", route: "/admin/supply-content", path: "/admin/supply-content", auth: "staff" },
  // AA-1148: one supplier content item, from the list's first row.
  { slug: "supply-content-item", route: "/admin/supply-content/[id]", path: "/admin/supply-content", auth: "staff",
    openFirst: '[data-testid="supply-content-row"]' },
  { slug: "tenant-qa", route: "/admin/tenant-qa", path: "/admin/tenant-qa", auth: "staff" },
  { slug: "tenant-qa-compliance", route: "/admin/tenant-qa/compliance", path: "/admin/tenant-qa/compliance", auth: "staff" },
  { slug: "tenant-qa-quality", route: "/admin/tenant-qa/quality", path: "/admin/tenant-qa/quality", auth: "staff" },
  { slug: "tenant-qa-review-log", route: "/admin/tenant-qa/review-log", path: "/admin/tenant-qa/review-log", auth: "staff" },
  { slug: "tenant-qa-slate", route: "/admin/tenant-qa/slate", path: "/admin/tenant-qa/slate", auth: "staff" },
  { slug: "tenants", route: "/admin/tenants", path: "/admin/tenants", auth: "staff" },
  // AA-1148: Tenant 360 of one agency, from the Directory's first row.
  { slug: "tenants-360", route: "/admin/tenants/[id]", path: "/admin/tenants", auth: "staff",
    openFirst: '[data-testid="tenant-row"]' },
  { slug: "tenants-agencies", route: "/admin/tenants/agencies", path: "/admin/tenants/agencies", auth: "staff" },
  { slug: "tenants-assignments", route: "/admin/tenants/assignments", path: "/admin/tenants/assignments", auth: "staff" },
  { slug: "tenants-data-erasure", route: "/admin/tenants/data-erasure", path: "/admin/tenants/data-erasure", auth: "staff" },
  { slug: "tenants-plans", route: "/admin/tenants/plans", path: "/admin/tenants/plans", auth: "staff" },
  { slug: "tenants-view-as", route: "/admin/tenants/view-as", path: "/admin/tenants/view-as", auth: "staff" },
  { slug: "upload", route: "/admin/upload", path: "/admin/upload", auth: "staff" },
  { slug: "upload-reconcile", route: "/admin/upload/reconcile", path: "/admin/upload/reconcile", auth: "staff" },   // AA-1415
  { slug: "usage", route: "/admin/usage", path: "/admin/usage", auth: "staff" },
];

/** The pages one run captures (visual.spec.ts; pure, so the unit guard tests it too). */
export function selectPages(pages: VisualPage[], opts: { auth: "public" | "staff"; slugs: string; gallery: boolean; selftest: boolean }): VisualPage[] {
  if (opts.selftest) return pages.filter((p) => p.selftest);
  const wanted = opts.slugs === "all" ? null : new Set(opts.slugs.split(",").map((s) => s.trim()).filter(Boolean));
  return pages.filter((p) => {
    if (p.selftest) return false;
    if (p.gallery) return opts.gallery && opts.auth === "public"; // the gallery is always captured where it exists
    if (p.auth !== opts.auth) return false;
    return wanted === null || wanted.has(p.slug);
  });
}

/** Routes with a page.tsx that the run does not open, each with its reason (none today: AA-1148 brought the last four
 *  dynamic admin routes in through `openFirst` or a fixed path). */
export const EXCLUDED: Record<string, string> = {};
