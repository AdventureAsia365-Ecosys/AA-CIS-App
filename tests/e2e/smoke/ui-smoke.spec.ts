// tests/e2e/smoke/ui-smoke.spec.ts
// AA-732 — UI smoke run against a PR's Vercel preview. For each key page, logged in as an admin:
//   • navigation returns an OK status
//   • 0 console errors (CONSOLE_ALLOWLIST is empty by default — see smoke-helpers.ts)
//   • no 4xx/5xx on the page's own SAME-ORIGIN /api/ calls (failure message carries URL + status
//     + first 300 chars of the body — S212: read the body, a 500 once looked like a 401)
//   • the main content shows ≥1 kit/table row OR the kit empty state (not a blank/broken shell)
// and screenshots are captured at desktop 1440 + mobile 390, light + dark.
//
// The admin login happens once in auth.setup.ts (storageState). Each test opens its OWN context
// from that state, so the tests are independent — one red page does not skip the others.
// This spec is its own Playwright project ("smoke"), so legacy specs are not run by CI.
//
// AA-878 — viewer mode. When the smoke account is the read-only `viewer` (auth.setup.ts records the session's
// role), the same list runs as: the pages the viewer may read get the full page check;
// the pages it may not open (`viewerRefused`) must be refused (the proxy sends it to its landing page); one
// write through the BFF must answer 403, and the staff list API must answer 403. Admin mode is unchanged.
//
// AA-816 S2 path — the authenticated describes carry the tag @staff: only the `smoke` project (after smoke-setup)
// runs them, on the two Cognito callback hosts (the fixed Preview host as the capped viewer, Production as the
// Cognito E2E user, content since CIS 375). Per-PR previews run the `smoke-public` project, which skips @staff. Any other
// non-admin role (content, the desk roles) runs the page list against frontend/lib/rbac.ts PAGE_RULES: a page it may not
// open must be refused like the viewer's; it does no write and no admin-only check (Production stays read-only).
//
// S251 (AA-835, AA-916) — also: Supply content (Booking) list + a made-up id's not-found card; the Review Queue's
// Reject / Dismiss / Regenerate modals opened and cancelled (reason chips in a screenshot, every admin write blocked
// and asserted absent); the sidebar labels fit at 1440; /login follows the colour scheme (public, no session).
import { randomUUID } from 'crypto';
import { test, expect, type Locator } from '@playwright/test';
import { can } from '../../../frontend/lib/rbac';
import {
  ADMIN_STATE,
  SMOKE_RESULTS_DIR,
  backgroundLuminance,
  baseOrigin,
  baseUrl,
  installBypassRoute,
  ensureResultsDir,
  assertNavOk,
  isAdminRun,
  isViewerRun,
  landingPathFor,
  roleMaySeePage,
  runPageCheck,
  smokeRole,
  waitForSkeletonGone,
  watchPage,
  describeApiFailures,
  type PageSpec,
} from './smoke-helpers';
import { recordAxe } from './axe';

ensureResultsDir();

// ── Admin pages — all 15 routes under frontend/app/admin/*/page.tsx (AA-601, AA-722 retired
// dashboard). Add a page = add one line here. `readySelector` is set only for pages whose loaded
// content is neither a kit/table row nor the kit empty state; it marks real content that renders
// only after data has loaded. ──
// AA-878 — `viewerRefused`: a page the read-only viewer may not open (admin-only, or Upload / S1, which only
// write). A new admin-only page must carry it, or viewer mode fails on it (the proxy redirects it away).
const ADMIN_PAGES: PageSpec[] = [
  { id: 'atom-curation', label: 'Atoms & routes', path: '/admin/atom-curation', readySelector: '[data-testid="admin-content-ready"]', viewerRefused: true },
  { id: 'decisions', label: 'Jev Decisions', path: '/admin/decisions', viewerRefused: true },
  { id: 'jobs', label: 'Jobs', path: '/admin/jobs', viewerRefused: true },
  // AA-839 — Jobs › Data erasure (admin only; DRY RUN by default, apply needs the env flag + a Cognito sign-in).
  { id: 'data-erasure', label: 'Data erasure', path: '/admin/tenants/data-erasure', readySelector: '[data-testid="data-erasure-ready"]', viewerRefused: true },
  // AA-1039 R6 slice 3 — AI & spend › Spend (was Cost Operations at /admin/cost-ops and Cost per app at
  // /admin/platform/cost; both 307s, aa1039-admin-ia-redirects.spec.ts).
  { id: 'spend', label: 'Spend', path: '/admin/spend', viewerRefused: true },
  // AA-804 — AI & spend › AI gateway (was "AI providers"; admin only; backend spend.read). The tiles and three provider
  // tables render once the providers answer; `ai-gateway-ready` marks that.
  { id: 'ai-gateway', label: 'AI gateway', path: '/admin/ai-gateway', readySelector: '[data-testid="ai-gateway-ready"]', viewerRefused: true },
  // AA-1045 — AI & spend › Usage explorer (AI & spend roles; backend spend.read). `usage-explorer-ready` once the
  // explorer query answered (or failed: the page then says why).
  { id: 'usage-explorer', label: 'Usage explorer', path: '/admin/usage', readySelector: '[data-testid="usage-explorer-ready"]', viewerRefused: true },
  { id: 'master-content', label: 'Master Content', path: '/admin/master-content' },
  { id: 'overview', label: 'Overview', path: '/admin/overview', viewerRefused: true },
  // AA-1156: My work (queues by capability); the viewer holds no tile capability, so it is refused. AA-1254: My work
  // is now Today (/admin/my-work redirects there); `today-ready` renders only once the open-items summary answered
  // (never on the loading skeleton)
  { id: 'today', label: 'Today', path: '/admin/today', readySelector: '[data-testid="today-ready"]', viewerRefused: true },
  // AA-883 — Platform › People & access › Staff (backend live on Dev since CIS main c2f9e919).
  { id: 'platform-staff', label: 'Staff', path: '/admin/platform/staff', viewerRefused: true },
  // AA-884 — Platform › Apps, Audit log, Cost per app. ADMIN-ONLY pages (viewer refused, AA-878) (PAGE_RULES /admin/platform; backend
  // ops.read / audit.read / spend.read): a non-admin smoke account must be refused here, never pass. The
  // Apps and Cost pages are cards / a custom table, so their ready marker renders only once data loaded.
  { id: 'platform-apps', label: 'Apps', path: '/admin/platform/apps', readySelector: '[data-testid="platform-apps-ready"]', viewerRefused: true },
  { id: 'platform-audit', label: 'Audit log', path: '/admin/platform/audit', viewerRefused: true },
  // AA-1039 R6 slice 3: Cost per app is the By app tab of Spend (was /admin/platform/cost).
  { id: 'spend-by-app', label: 'Spend · By app', path: '/admin/spend?tab=apps', readySelector: '[data-testid="platform-cost-ready"]', viewerRefused: true },
  // AA-1039 R6 slice 3 — Writing Lab: one stage end to end (eval gate tab; `writing-lab-ready` once the stage read
  // answered) and the Writing memory tools (was /admin/writing-memory). Admin only.
  { id: 'lab-stage', label: 'Writing Lab · A1 rewrite', path: '/admin/lab/a1-s1', readySelector: '[data-testid="writing-lab-ready"]', viewerRefused: true },
  { id: 'lab-writing-memory', label: 'Writing memory', path: '/admin/lab/writing-memory', viewerRefused: true },
  // AA-1039 R6 rest (S268): the Releases and Metrics tabs of a stage (their own reads of the Writing memory API).
  { id: 'lab-releases', label: 'Writing Lab · Releases', path: '/admin/lab/t2-rewrite?tab=releases', readySelector: '[data-testid="lab-releases-ready"]', viewerRefused: true },
  { id: 'lab-metrics', label: 'Writing Lab · Metrics', path: '/admin/lab/a1-s1?tab=metrics', readySelector: '[data-testid="lab-metrics-ready"]', viewerRefused: true },
  // AA-913 — Platform › People & access › Alert recipients (admin only; changes need a Cognito sign-in).
  { id: 'platform-alerts', label: 'Alert recipients', path: '/admin/platform/alerts?tab=recipients', readySelector: '[data-testid="alert-recipients-ready"]', viewerRefused: true },
  // AA-1171 — Platform › Alerts › Catalogue (admin only, read only; the default tab of the page).
  { id: 'platform-alerts-catalogue', label: 'Alerts catalogue', path: '/admin/platform/alerts', readySelector: '[data-testid="alerts-catalogue-ready"]', viewerRefused: true },
  // AA-1096 — Platform › Infra limits: the limits that stay in Terraform, read-only (admin only).
  { id: 'platform-infra', label: 'Infra limits', path: '/admin/platform/infra', viewerRefused: true },
  // AA-941 — Tenants › CRM agencies (AA-1039: was /admin/platform/agencies): the partner CRM's L1 console (admin only;
  // needs a Cognito sign-in).
  { id: 'tenants-agencies', label: 'CRM agencies', path: '/admin/tenants/agencies', viewerRefused: true },
  { id: 'photos', label: 'Photos', path: '/admin/photos', viewerRefused: true },
  // AA-977 — CIS Content › Assets › AA content (CRM): every staff role reads (the viewer too; write controls hidden).
  { id: 'aa-content', label: 'AA content', path: '/admin/aa-content' },
  // AA-814 — CIS Content › Assets › Facts: every staff role reads (write controls hidden; writes admin only).
  { id: 'facts', label: 'Facts', path: '/admin/facts' },
  // AA-835 — CIS Content › Assets › Supply (Booking): every staff role reads (lib/rbac.ts PAGE_RULES ALL_STAFF).
  { id: 'supply-content', label: 'Supply copy', path: '/admin/supply-content' },
  // AA-1039 — Tenant content QA (was /admin/platform-stats, /admin/content-quality, /admin/tenant-activity and the
  // atom-curation Slate section; the old URLs are 307s, aa1039-admin-ia-redirects.spec.ts).
  { id: 'tenant-qa-review-log', label: 'Review log', path: '/admin/tenant-qa/review-log', readySelector: '[data-testid="admin-content-ready"]', viewerRefused: true },
  // AA-769 — Content quality (T2/T9 quality signals for every tenant; tenants never see them).
  { id: 'tenant-qa-quality', label: 'Content quality', path: '/admin/tenant-qa/quality', readySelector: '[data-testid="content-quality-ready"]', viewerRefused: true },
  // AA-1039 R6 rest (tech lead, option A): Place cards, was Content quality's Cards tab (?tab=cards is a 307 here, see
  // aa1039-admin-ia-redirects.spec.ts); TENANT_QA roles, the viewer refused. `place-cards-ready` wraps the table.
  { id: 'place-cards', label: 'Place cards', path: '/admin/places/cards', readySelector: '[data-testid="place-cards-ready"]', viewerRefused: true },
  { id: 'tenant-qa-slate', label: 'Slate', path: '/admin/tenant-qa/slate', readySelector: '[data-testid="tenant-qa-slate-ready"]', viewerRefused: true },
  { id: 'review', label: 'Review Queue', path: '/admin/review' },
  { id: 's1-rewrite', label: 'S1 Rewrite', path: '/admin/s1-rewrite', viewerRefused: true },
  { id: 'seo-intelligence', label: 'SEO Intelligence', path: '/admin/seo-intelligence', viewerRefused: true },
  { id: 'settings', label: 'Catalogue settings', path: '/admin/settings', readySelector: '[data-testid="admin-content-ready"]' },
  // AA-1039 R6 rest: the UI kit reference moved from Settings to Platform (admin only, like every Platform page), and
  // Tenant 360 is a route (the AA internal tenant always exists; `tenant360-ready` once its row and details loaded).
  { id: 'platform-ui-kit', label: 'UI kit', path: '/admin/platform/ui-kit', readySelector: '[data-testid="admin-content-ready"]', viewerRefused: true },
  { id: 'tenant-360', label: 'Tenant 360', path: '/admin/tenants/00000000-0000-0000-0000-000000000001', readySelector: '[data-testid="tenant360-ready"]', viewerRefused: true },
  // AA-686 / AA-804 UI part 2 — the stage route editor moved from Settings › LLM Models to AI providers › Routing.
  // The row opens the new tab itself: the page matrix (roleMaySeePage) reads only the asked pathname, and
  // /admin/settings is open to every staff role, so the old `?tab=models` link cannot stand here. That redirect
  // is checked by aa663-admin-ia REDIRECTS and aa660-jev-decisions. `ai-gateway-routing-ready` renders only once
  // the stage routes loaded. The page is admin only (viewer refused).
  { id: 'ai-gateway-routing', label: 'AI gateway · Routing', path: '/admin/ai-gateway?tab=routing', readySelector: '[data-testid="ai-gateway-routing-ready"]', viewerRefused: true },
  // AA-1042: the Route control tab (`route-control` renders once its read settled: the editor, or the not-set-up notice
  // before CIS 370 is applied).
  { id: 'ai-gateway-controls', label: 'AI gateway · Route control', path: '/admin/ai-gateway?tab=controls', readySelector: '[data-testid="route-control"]', viewerRefused: true },
  { id: 'ai-gateway-models', label: 'AI gateway · Models & trials', path: '/admin/ai-gateway?tab=models', readySelector: '[data-testid="ai-gateway-models-ready"]', viewerRefused: true },
  { id: 'ai-gateway-budgets', label: 'AI gateway · Budgets', path: '/admin/ai-gateway?tab=budgets', readySelector: '[data-testid="ai-gateway-budgets-ready"]', viewerRefused: true },
  // AA-804 UI part 3: the Calls tab (every logged paid call; `ai-gateway-calls-ready` once the first page answered) and
  // Spend's merged "AI & data spend" tab (`cost-spend-view` is its view switch). AA-1310: TripPlanner's caps
  // (`cost-tp-caps`) are on AI gateway › Budgets, and the budget-health strip is on top of both pages.
  { id: 'ai-gateway-tp-caps', label: 'AI gateway · TripPlanner caps', path: '/admin/ai-gateway?tab=budgets', readySelector: '[data-testid="cost-tp-caps"]', viewerRefused: true },
  { id: 'ai-gateway-budget-health', label: 'AI gateway · Budget health', path: '/admin/ai-gateway', readySelector: '[data-testid="budget-health-answer"]', viewerRefused: true },
  // S262 C4: the Experiments section of Models & trials (prompt versions + evaluation runs, read-only) and the
  // "Re-queue refused jobs" card of the Providers tab (no click here: the dry run is a write route).
  { id: 'ai-gateway-experiments', label: 'AI gateway · Experiments', path: '/admin/ai-gateway?tab=models', readySelector: '[data-testid="ai-gateway-experiments"]', viewerRefused: true },
  { id: 'ai-gateway-requeue', label: 'AI gateway · Re-queue refused jobs', path: '/admin/ai-gateway?tab=providers', readySelector: '[data-testid="ai-gateway-requeue"]', viewerRefused: true },
  { id: 'ai-gateway-calls', label: 'AI gateway · Calls', path: '/admin/ai-gateway?tab=calls', readySelector: '[data-testid="ai-gateway-calls-ready"]', viewerRefused: true },
  { id: 'spend-ai-data', label: 'Spend · AI & data spend', path: '/admin/spend?tab=spend', readySelector: '[data-testid="cost-spend-view"]', viewerRefused: true },
  { id: 'tenant-qa-trace', label: 'Content Trace', path: '/admin/tenant-qa/trace', readySelector: '[data-testid="admin-content-ready"]', viewerRefused: true },
  { id: 'tenants', label: 'Tenants', path: '/admin/tenants', viewerRefused: true },
  { id: 'upload', label: 'Upload', path: '/admin/upload', viewerRefused: true },
  { id: 'upload-reconcile', label: 'Sheet reconcile', path: '/admin/upload/reconcile', readySelector: '[data-testid="sheet-reconcile-ready"]', viewerRefused: true },   // AA-1415
];

// AA-878 — viewer mode: an admin-only page must not render for the viewer. The proxy answers with a redirect
// to the role's landing page (/admin/review), so the final URL is that page, never the asked one. AA-816: the same
// for any non-admin role (content on Production).
async function assertViewerRefused(browser: import('@playwright/test').Browser, spec: PageSpec): Promise<void> {
  const context = await browser.newContext({ baseURL: baseUrl(), storageState: ADMIN_STATE, viewport: { width: 1440, height: 900 } });
  await installBypassRoute(context);
  const page = await context.newPage();
  try {
    const landing = landingPathFor(smokeRole());
    await page.goto(spec.path, { waitUntil: 'domcontentloaded' });
    await page.waitForURL((u) => u.pathname === landing, { timeout: 15000 }).catch(() => {});
    const asked = new URL(spec.path, baseUrl()).pathname;
    expect(new URL(page.url()).pathname, `${spec.label}: ${smokeRole()} was not refused (stayed on ${page.url()})`)
      .toBe(landing);
    expect(new URL(page.url()).pathname).not.toBe(asked);
    await page.screenshot({ path: `${SMOKE_RESULTS_DIR}/${smokeRole()}-refused-${spec.id}-desktop-light.png` });
  } finally {
    await context.close();
  }
}

/** AA-878 — a same-origin BFF call from the page (so the Vercel bypass route applies), status + body head. */
async function bffCall(browser: import('@playwright/test').Browser, method: string, path: string) {
  const context = await browser.newContext({ baseURL: baseUrl(), storageState: ADMIN_STATE });
  await installBypassRoute(context);
  const page = await context.newPage();
  try {
    await assertNavOk(page, '/admin/review');
    return await page.evaluate(async ({ method, path }) => {
      const r = await fetch(path, {
        method, credentials: 'same-origin',
        headers: method === 'GET' ? {} : { 'Content-Type': 'application/json' },
        body: method === 'GET' ? undefined : '{}',
      });
      return { status: r.status, text: (await r.text()).slice(0, 300) };
    }, { method, path });
  } finally {
    await context.close();
  }
}

// AA-883 — the Staff deep link /admin/platform/staff/{id} opens the drawer. A made-up id answers
// 404 (a real failure for this smoke), so the test reads the first account id from the list API in
// the browser (same cookie + bypass route as the page) and checks the deep link with that id.
async function firstStaffId(browser: import('@playwright/test').Browser): Promise<string> {
  const context = await browser.newContext({ baseURL: baseUrl(), storageState: ADMIN_STATE });
  await installBypassRoute(context);
  const page = await context.newPage();
  try {
    await assertNavOk(page, '/admin/platform/staff');
    const res = await page.evaluate(async () => {
      const r = await fetch('/api/admin/platform/staff', { credentials: 'same-origin' });
      return { ok: r.ok, status: r.status, text: await r.text() };
    });
    // Two separate checks so a failure says which one broke: the API call itself (status + body
    // snippet), or a 200 whose payload has no usable account id.
    expect(res.ok, `GET /api/admin/platform/staff → HTTP ${res.status}: ${res.text.slice(0, 300)}`).toBe(true);
    let id = '';
    try {
      const body = JSON.parse(res.text) as { staff?: { id?: string }[] };
      id = body.staff?.[0]?.id ?? '';
    } catch {
      id = '';
    }
    expect(id, `Staff list API (HTTP ${res.status}) returned no account id: ${res.text.slice(0, 300)}`)
      .toMatch(/^[0-9a-f-]{36}$/i);
    return id;
  } finally {
    await context.close();
  }
}

/** Screenshot / id prefix of a non-admin run (the page list does the same with `${smokeRole()}-`). */
function rolePrefix(): string {
  return isAdminRun() ? '' : `${smokeRole()}-`;
}

// S251 — /login follows the colour scheme like the admin (it pinned light before). No session: runs in smoke-public on
// every per-PR preview. Dark: background luminance < 0.2; light: > 0.8 (same thresholds as assertThemeSwitches).
test.describe('UI smoke — /login follows the colour scheme', () => {
  for (const scheme of ['light', 'dark'] as const) {
    test(`/login renders ${scheme} under prefers-color-scheme: ${scheme}`, async ({ browser }) => {
      const context = await browser.newContext({ baseURL: baseUrl(), colorScheme: scheme, viewport: { width: 1440, height: 900 } });
      await installBypassRoute(context);
      const page = await context.newPage();
      try {
        await assertNavOk(page, '/login');
        await expect(page.getByTestId('login-page')).toBeVisible({ timeout: 15000 });
        const lum = await backgroundLuminance(page, '[data-testid="login-page"]');
        if (scheme === 'dark') expect(lum, `/login background luminance ${lum.toFixed(3)} under dark`).toBeLessThan(0.2);
        else expect(lum, `/login background luminance ${lum.toFixed(3)} under light`).toBeGreaterThan(0.8);
        await page.screenshot({ path: `${SMOKE_RESULTS_DIR}/login-desktop-${scheme}.png` });
        // AA-1201 scope 4: axe in both schemes (contrast differs), recorded for the post-deploy accessibility gate.
        await recordAxe(page, '/login', scheme === 'dark' ? 'dark' : '');
      } finally {
        await context.close();
      }
    });
  }
});

// AA-816 S2 path — no session needed (runs in smoke-public too): the viewer flags on the page list say exactly
// what the frontend page matrix says, so viewer mode and the rbac-driven reviewer mode never disagree.
test.describe('UI smoke — page list matches the page matrix', () => {
  test('viewerRefused equals !canSeePage(viewer) for every listed page', () => {
    const mismatched = ADMIN_PAGES.filter((p) => !!p.viewerRefused === roleMaySeePage('viewer', p.path))
      .map((p) => `${p.path} (viewerRefused=${!!p.viewerRefused})`);
    expect(mismatched, 'fix viewerRefused or frontend/lib/rbac.ts PAGE_RULES').toEqual([]);
  });
});

test.describe('UI smoke — admin', { tag: '@staff' }, () => {
  for (const spec of ADMIN_PAGES) {
    test(`admin: ${spec.label} (${spec.path})`, async ({ browser }) => {
      if (!isAdminRun()) {
        const refused = isViewerRun() ? !!spec.viewerRefused : !roleMaySeePage(smokeRole(), spec.path);
        if (refused) {
          await assertViewerRefused(browser, spec);
          return;
        }
        const readySelector = spec.viewerReadySelector ?? spec.readySelector;
        await runPageCheck(browser, ADMIN_STATE, { ...spec, id: `${smokeRole()}-${spec.id}`, readySelector },
          { checkMobileLayout: true });
        return;
      }
      await runPageCheck(browser, ADMIN_STATE, spec, { checkMobileLayout: true });
    });
  }

  test('admin: Staff · detail (/admin/platform/staff/{id}, first account)', async ({ browser }) => {
    test.skip(!isAdminRun(), 'AA-878: the staff directory is admin-only; viewer mode checks its 403 below');
    const id = await firstStaffId(browser);
    await runPageCheck(browser, ADMIN_STATE, {
      id: 'platform-staff-detail',
      label: 'Staff · detail',
      path: `/admin/platform/staff/${id}`,
      readySelector: '[data-testid="staff-detail-ready"]',
    }, { checkMobileLayout: true });
  });

  // AA-835 — Booking's "Edit in CIS" link lands on /admin/supply-content/<id>; an id CIS does not know answers 404
  // and the page shows its not-found card (not a blank page, not an error). Every staff role may open it.
  test('admin: Supply content · unknown id shows the not-found card', async ({ browser }) => {
    const id = randomUUID();
    const detailPath = `/api/admin/supply-content/${id}`;
    await runPageCheck(browser, ADMIN_STATE, {
      id: `${rolePrefix()}supply-content-not-found`,
      label: 'Supply content · not found',
      path: `/admin/supply-content/${id}`,
      readySelector: '[data-testid="supply-error"]',
    }, {
      checkMobileLayout: true,
      // the one expected failure: this page's own detail read of the made-up id
      expectApiFailure: (f) => f.status === 404 && new URL(f.url).pathname === detailPath,
      afterChecks: async (page) => {
        await expect(page.getByTestId('supply-error')).toContainText('No hotel or service with this id');
      },
    });
  });

  // S251 — every visible sidebar label fits at 1440 (the kit cuts a long one with an ellipsis: "Supply content
  // (Booking)" was cut). Checked on the Supply content page, which opens the CIS Content section.
  test('admin: sidebar labels are not cut at 1440 (CIS Content section)', async ({ browser }) => {
    const context = await browser.newContext({ baseURL: baseUrl(), storageState: ADMIN_STATE, viewport: { width: 1440, height: 900 } });
    await installBypassRoute(context);
    const page = await context.newPage();
    try {
      await assertNavOk(page, '/admin/supply-content');
      await expect(page.locator('.aa-sidebar-label').first()).toBeVisible({ timeout: 15000 });
      const cut = await page.evaluate(() => Array.from(document.querySelectorAll<HTMLElement>('.aa-sidebar-label'))
        .filter((el) => el.offsetParent !== null && el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 1)
        .map((el) => `"${(el.textContent ?? '').trim()}" (${el.scrollWidth}px in ${el.clientWidth}px)`));
      expect(cut, `sidebar labels cut with an ellipsis at 1440:\n  ${cut.join('\n  ')}`).toEqual([]);
      await page.screenshot({ path: `${SMOKE_RESULTS_DIR}/${rolePrefix()}sidebar-cis-desktop-light.png` });
    } finally {
      await context.close();
    }
  });

  // AA-1154 (A1) — the status page's assistant asks the AI (Analyse, the automatic analysis, Phrase with AI) only for
  // a session that may write: the API refuses every POST of a read-only one (the Dev E2E identity, a viewer, view-as),
  // so such a session must send none (a 403 there would also fail every page check of /admin/overview).
  test('admin: Overview · a read-only session sends no assistant AI request', async ({ browser }) => {
    test.skip(!isAdminRun(), 'the Ecosystem status page is admin-only');
    const context = await browser.newContext({ baseURL: baseUrl(), storageState: ADMIN_STATE, viewport: { width: 1440, height: 900 } });
    await installBypassRoute(context);
    const origin = baseOrigin();
    const asks: string[] = [];
    context.on('request', (req) => {
      const url = new URL(req.url());
      if (url.origin === origin && req.method() === 'POST' && url.pathname.startsWith('/api/admin/ops-assist/')) {
        asks.push(`${req.method()} ${url.pathname}`);
      }
    });
    const page = await context.newPage();
    try {
      const session = page.waitForResponse((r) => new URL(r.url()).pathname === '/api/admin/session', { timeout: 30000 });
      await assertNavOk(page, '/admin/overview');
      const hint = await (await session).json().catch(() => null);
      test.skip(!hint?.read_only, 'this session may write: the automatic analysis is expected to run');
      await waitForSkeletonGone(page);
      await page.waitForTimeout(3000);
      expect(asks, 'a read-only session sent an assistant AI request').toEqual([]);
    } finally {
      await context.close();
    }
  });

  // AA-916 WM-07 — Reject, Dismiss and Regenerate open a modal with the reason chip row (one chip preselected). Each
  // is opened, captured (light + dark) and CANCELLED. Every same-origin non-GET /api/admin/ call is aborted and the
  // test fails if one was attempted, so the run can never act on the queue (Production stays read-only).
  test('admin: Review Queue · Reject / Dismiss / Regenerate modals show the reason chips and cancel', async ({ browser }) => {
    test.skip(!can(smokeRole(), 'review.act'), `${smokeRole()} has no review.act: the queue shows no action buttons`);
    const context = await browser.newContext({ baseURL: baseUrl(), storageState: ADMIN_STATE, viewport: { width: 1440, height: 900 } });
    await installBypassRoute(context);
    const writes: string[] = [];
    const origin = baseOrigin();
    await context.route('**/api/admin/**', async (route) => {
      const req = route.request();
      if (new URL(req.url()).origin === origin && !['GET', 'HEAD', 'OPTIONS'].includes(req.method())) {
        writes.push(`${req.method()} ${req.url()}`);
        await route.abort();
        return;
      }
      await route.fallback(); // on to the bypass route (installed first)
    });
    const page = await context.newPage();
    const watcher = watchPage(page);
    try {
      await assertNavOk(page, '/admin/review');
      await waitForSkeletonGone(page);
      const rows = page.locator('[data-testid="kit-datatable-row"]');
      const rowCount = await rows.count();
      test.skip(rowCount === 0, 'the Review Queue has no rows to open the modals on');

      const opened: string[] = [];
      const openAndCancel = async (name: string, button: Locator) => {
        if ((await button.count()) === 0) {
          test.info().annotations.push({ type: 'note', description: `${name}: no row offers this action now` });
          return;
        }
        await button.first().click();
        const dialog = page.getByRole('dialog');
        await expect(dialog, `${name}: the modal did not open`).toBeVisible({ timeout: 10000 });
        const chips = dialog.getByTestId('wm-reason-chips');
        await expect(chips, `${name}: no reason chip row in the modal`).toBeVisible();
        await expect(chips.locator('[role="radio"][aria-checked="true"]'), `${name}: no chip preselected`).toHaveCount(1);
        for (const scheme of ['light', 'dark'] as const) {
          await page.emulateMedia({ colorScheme: scheme });
          await page.waitForTimeout(300);
          await page.screenshot({ path: `${SMOKE_RESULTS_DIR}/${rolePrefix()}review-modal-${name.toLowerCase()}-desktop-${scheme}.png` });
        }
        await page.emulateMedia({ colorScheme: 'light' });
        await dialog.getByRole('button', { name: 'Cancel', exact: true }).click();
        await expect(dialog, `${name}: Cancel did not close the modal`).toHaveCount(0);
        opened.push(name);
      };

      // enabled buttons only (a row being regenerated disables its actions)
      const actions = rows.locator('button:not([disabled])');
      const reject = actions.filter({ hasText: /^\s*Reject\s*$/ });
      const dismiss = actions.and(page.locator('[title^="Dismiss"]'));
      // every row busy (being regenerated) leaves no enabled action: nothing to open, not a failure
      test.skip((await reject.count()) + (await dismiss.count()) === 0,
        'every Review Queue row is busy (regenerating): no enabled Reject / Dismiss to open');
      await openAndCancel('Reject', reject);
      await openAndCancel('Dismiss', dismiss);
      await openAndCancel('Regenerate', actions.and(page.locator('[title^="Regenerate"]')));

      expect(opened, 'Reject and Dismiss are on every actionable row').toEqual(expect.arrayContaining(['Reject', 'Dismiss']));
      expect(writes, 'a modal sent a write although it was cancelled').toEqual([]);
      await watcher.settle();
      expect(watcher.apiFailures, `Review Queue: failing same-origin /api/ responses:\n${describeApiFailures(watcher.apiFailures)}`)
        .toEqual([]);
      expect(watcher.consoleErrors.map((e) => e.text), 'Review Queue: console errors').toEqual([]);
    } finally {
      await context.close();
    }
  });

  // AA-722 — the legacy /admin/dashboard page is retired. As an admin, a request to it must land
  // on /admin/overview (middleware's role-aware redirect). Bounded wait; keep this independent of
  // the per-page checks above.
  test('admin: /admin/dashboard redirects to the landing page (/admin/overview for an admin)', async ({ browser }) => {
    const landing = landingPathFor(smokeRole());
    const context = await browser.newContext({
      baseURL: baseUrl(),
      storageState: ADMIN_STATE,
      viewport: { width: 1440, height: 900 },
    });
    await installBypassRoute(context);
    const page = await context.newPage();
    try {
      await page.goto('/admin/dashboard', { waitUntil: 'domcontentloaded' });
      await page.waitForURL((u) => u.pathname === landing, { timeout: 15000 });
      expect(new URL(page.url()).pathname).toBe(landing);
    } finally {
      await context.close();
    }
  });
});

// AA-878 — viewer mode only: the read-only account is refused on a write and on the staff list, through the
// same BFF the pages use. The write is harmless even if a gate ever failed open: trashing a tour id that does
// not exist (the backend's content.write policy and the 404 stop it too).
test.describe('UI smoke — viewer (read-only)', { tag: '@staff' }, () => {
  test('viewer: a BFF write answers 403', async ({ browser }) => {
    test.skip(!isViewerRun(), 'runs only when the smoke account is the read-only viewer');
    const res = await bffCall(browser, 'PATCH', '/api/admin/tours/00000000-0000-0000-0000-000000000878/trash');
    expect(res.status, `viewer write → HTTP ${res.status}: ${res.text}`).toBe(403);
  });

  test('viewer: the staff list API answers 403', async ({ browser }) => {
    test.skip(!isViewerRun(), 'runs only when the smoke account is the read-only viewer');
    const res = await bffCall(browser, 'GET', '/api/admin/platform/staff');
    expect(res.status, `viewer GET staff list → HTTP ${res.status}: ${res.text}`).toBe(403);
  });

  test('viewer: an open content read answers 200', async ({ browser }) => {
    test.skip(!isViewerRun(), 'runs only when the smoke account is the read-only viewer');
    const res = await bffCall(browser, 'GET', '/api/admin/review-queue?status=pending&page=1&page_size=1');
    expect(res.status, `viewer GET review queue → HTTP ${res.status}: ${res.text}`).toBe(200);
  });
});

// AA-885 — the tenant portal is its own app (portal/, its own host); its smoke is the
// portal smoke moved to AA-Partner with the portal (AA-979: e2e/smoke-portal/, ui-smoke-portal.yml there).
