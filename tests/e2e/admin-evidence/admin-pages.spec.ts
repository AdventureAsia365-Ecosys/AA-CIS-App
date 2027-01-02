// tests/e2e/admin-evidence/admin-pages.spec.ts
// AA-816 A10b (S252, root ADR 0006a A10b) — agent-only evidence run as the Dev-only E2E CIS admin
// (e2e-cis-admin@e2e-mail.lumiguides.it.com, cis-admin only). NEVER CI: the code mail lands under inbound-admin/,
// which only the admin profile can read (bucket policy Deny for every other principal), so this runs on the
// orchestrator's machine with the 8 h MFA session:
//
//   cd apps/AA-CIS-App && AWS_PROFILE=aa365-sso E2EADMIN=1 npx playwright test --project admin-evidence
//
// Steps: /login → "Sign in with company email" → managed login → the admin address → code from inbound-admin/ →
// back under /admin (cis_admin_token cookie, Account menu) → the PAGES below (Tenant QA quality and compliance,
// Writing Lab, AI & spend, the IA moves) at 1440x900 (grown to the inner scroll region) and 390x844, light and dark → AA-898: the docs manifest says owner_read
// true / is_owner false, then docs/glossary.md in EN and VI (the switch), the owner-only docs/legal/register.md, and a
// Mermaid page + a callout page when published, at the same sizes and themes → API checks through the BFF that write
// nothing: a refused write (403 e2e_read_only), the allow-listed sentence apply on a missing piece (404, so it passed
// every auth layer), the same route with mode rewrite (403) → the Booking staff admin refuses the same WORKFORCE user
// (/login?reason=no_booking_role) → sign out.
// Screenshots go to tests/e2e/results/admin-evidence/ (gitignored); copy them to the root repo's docs/audits/ for
// evidence.
//
// Hygiene (same as cognito-login.spec.ts): the code is a live credential, never logged or printed; no screenshot,
// trace or video while on staff-auth after the code is typed (the project sets them off; the failure hook only
// attaches the URL and heading there); retries 0 (a retry asks for another code); one sign-in per run.
import { test, expect, type Page, type TestInfo } from '@playwright/test';
import fs from 'fs';
import path from 'path';
import { E2E_CIS_ADMIN_EMAIL, MAILBOX_ADMIN_PREFIX } from '../helpers/mailbox';
import { STAFF_AUTH_HOST, onStaffAuth, signInByEmailCode } from '../helpers/cognitoSignIn';
import { growViewportToContent } from '../smoke/smoke-helpers';

const CIS_PROD_ORIGIN = 'https://aa-cis.lumiguides.it.com';
const SHOTS_DIR = 'tests/e2e/results/admin-evidence';
// AA-898: + docs reader. AA-1039 R6 slice 3: Writing memory moved to /admin/lab/writing-memory; + one Writing Lab stage
// (T9 social, the first writer of the learning loop) and the AI & spend group (AI gateway, Spend, Spend › By app).
const PAGES = [
  '/admin/tenant-qa/quality', '/admin/lab/writing-memory', '/admin/docs',
  '/admin/lab/t9-social', '/admin/ai-gateway', '/admin/spend', '/admin/spend?tab=apps',
  // AA-1039 R6 rest (S268): the Lab's Releases and Metrics tabs, and the Routing tab (Routing by data class).
  '/admin/lab/t9-social?tab=releases', '/admin/lab/t9-social?tab=metrics', '/admin/ai-gateway?tab=routing',
  // + the IA moves of the fix pass: Tenant 360 route, Catalogue settings, the UI kit page, SEO without Spend, and
  // Spend › DataForSEO (where SEO's Spend tab went).
  '/admin/tenants/00000000-0000-0000-0000-000000000001', '/admin/settings', '/admin/platform/ui-kit',
  '/admin/seo-intelligence', '/admin/spend?tab=spend&view=dfs',
  // AA-1039 R6 rest (option A): AA Catalogue › Place cards (was Content quality's Cards tab).
  '/admin/places/cards',
  // AA-1039 R6 slice 2: Tenant QA › Compliance (lib/rbac.ts prefix /admin/tenant-qa = TENANT_QA, which includes admin;
  // the visual job's E2E reviewer is not in TENANT_QA, so only this run shoots it).
  '/admin/tenant-qa/compliance',
  // AA-1042 (S270): AI gateway › Guide (the gateway page from the docs catalog plus the live tables).
  '/admin/ai-gateway?tab=guide',
  // AA-1174 (S288): Platform › Compliance readiness, Overview and Obligations tabs (a crash here once shipped
  // unnoticed: the post-deploy smoke's content role cannot open the page).
  '/admin/platform/compliance', '/admin/platform/compliance?tab=obligations',
  // AA-1184 (S297): the Calendar tab (the ops calendar as the daily collector published it).
  '/admin/platform/compliance?tab=calendar',
  // AA-1169 (S293): Writing Lab › Eval runs (the run list carries no tenant text; the sample view is not shot).
  '/admin/lab/eval-runs',
  // S294: Platform › Product map (cards, no table rows: its ready marker is the "Catalogue <sha> · built" line, drawn
  // only once the catalogue answered; the generic row wait failed on this page while it rendered fine).
  '/admin/platform/catalogue',
] as const;
// A page whose loaded content is not a table row: its ready marker (rendered only once its data answered).
const READY: Partial<Record<(typeof PAGES)[number], string>> = {
  '/admin/lab/t9-social': '[data-testid="writing-lab-ready"]',
  '/admin/platform/catalogue': 'text=/Catalogue [0-9a-f]+ · built /',
  '/admin/lab/t9-social?tab=releases': '[data-testid="lab-releases-ready"]',
  '/admin/lab/t9-social?tab=metrics': '[data-testid="lab-metrics-ready"]',
  '/admin/ai-gateway?tab=routing': '[data-testid="ai-gateway-data-class"]',
  '/admin/ai-gateway?tab=guide': '[data-testid="ai-gateway-guide-live-ready"]',
  '/admin/spend?tab=apps': '[data-testid="platform-cost-ready"]',
  '/admin/tenants/00000000-0000-0000-0000-000000000001': '[data-testid="tenant360-ready"]',
  '/admin/settings': '[data-testid="admin-content-ready"]',
  '/admin/platform/ui-kit': '[data-testid="admin-content-ready"]',
  '/admin/tenant-qa/compliance': '[data-testid="admin-content-ready"]',
  '/admin/platform/compliance': '[data-testid="compliance-banner"]',
  '/admin/platform/compliance?tab=obligations': '[data-testid="compliance-banner"]',
  // loaded: the KPI tiles, or the empty state before the first collector run (never the error state)
  '/admin/platform/compliance?tab=calendar':
    '[data-testid="compliance-calendar-kpis"], [data-testid="compliance-calendar-empty"]',
};
// A ready marker the page also renders in its error state (Compliance: the API error string or "not available yet" in
// the same element): the marker must also hold the loaded table or the empty text, so an error page fails the run
// instead of being shot as evidence.
const LOADED: Partial<Record<(typeof PAGES)[number], string>> = {
  '/admin/tenant-qa/compliance':
    '[data-testid="admin-content-ready"]:has(table tbody tr), [data-testid="admin-content-ready"]:has-text("Nothing is waiting")',
};
// Ids that do not exist: nothing is ever written by this spec.
const MISSING_CARD = '00000000-0000-4000-8000-00000000a10b';
const MISSING_PIECE = '00000000-0000-4000-8000-00000000a10c';
const BOOKING_ORIGIN = 'https://booking.lumiguides.it.com';
// AA-898 docs reader pages (root repo docs catalog): one with a Vietnamese copy, one owner-only (privacy / legal), and
// two optional ones (shot only when published): a Mermaid diagram and GitHub callouts.
const DOCS_TRANSLATED = 'docs/glossary.md';
const DOCS_OWNER_PAGE = 'docs/legal/register.md';
const DOCS_MERMAID = 'docs/ecosystem-architecture.md';
const DOCS_CALLOUT = 'docs/guides/ceo.md';

/** A same-origin request through the BFF from the page (sends the session cookie and the Origin header). */
async function bff(page: Page, method: string, apiPath: string, body: unknown) {
  return page.evaluate(
    async ({ method, apiPath, body }) => {
      const res = await fetch(apiPath, {
        method,
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body),
      });
      return { status: res.status, body: await res.text() };
    },
    { method, apiPath, body },
  );
}

async function shot(page: Page, name: string, fullPage = false) {
  fs.mkdirSync(SHOTS_DIR, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS_DIR, `${name}.png`), fullPage });
}

async function waitForPageData(page: Page) {
  // The admin shell has no <main> landmark (the content region is a scrolling div): wait for the page heading.
  await expect(page.locator('h1').first()).toBeVisible({ timeout: 20000 });
  // First data row or the kit's empty state (the docs reader opens on "Select a page", AA-898); skeletons gone.
  await expect
    .poll(
      async () => {
        const rows = await page.locator('table tbody tr, [role="row"]').count().catch(() => 0);
        const empty = await page.getByText(/no (results|data|items|pieces|rules|signals)|nothing (here|yet)|select a page/i)
          .first().isVisible().catch(() => false);
        const loading = await page.locator('[aria-busy="true"], .aa-skeleton').count().catch(() => 0);
        return (rows > 0 || empty) && loading === 0 ? 'ready' : 'waiting';
      },
      { timeout: 30000, intervals: [500, 1000, 2000] },
    )
    .toBe('ready');
}

test.describe('AA-816 A10b — admin evidence as the Dev-only E2E CIS admin', () => {
  test.skip(process.env.E2EADMIN !== '1', 'opt-in, agent-only: E2EADMIN=1 with AWS_PROFILE=aa365-sso (the admin profile)');

  test.afterEach(async ({ page }, testInfo: TestInfo) => {
    if (testInfo.status === testInfo.expectedStatus) return;
    const url = page.url();
    if (onStaffAuth(page)) {
      const heading = await page.locator('h1, h2').first().textContent({ timeout: 2000 }).catch(() => '');
      await testInfo.attach('managed-login-state', {
        body: `url=${url.split('?')[0]}\nheading=${(heading ?? '').trim()}`,
        contentType: 'text/plain',
      });
    } else {
      await shot(page, '99-failure').catch(() => {});
    }
  });

  test('signs in as admin, screenshots the admin-only pages, a write is refused', async ({ page }) => {
    test.setTimeout(300000);
    // ── 1. CIS login → managed login ──
    await page.goto('/login', { waitUntil: 'domcontentloaded' });
    const companyEmail = page.getByRole('link', { name: /sign in with company email/i });
    await expect(companyEmail).toBeVisible({ timeout: 15000 });
    await companyEmail.click();
    await page.waitForURL((u) => u.host === STAFF_AUTH_HOST, { timeout: 20000 });

    // ── 2-6. Address → baseline of inbound-admin/ → Next → code from inbound-admin/ → submit ──
    await signInByEmailCode(page, { email: E2E_CIS_ADMIN_EMAIL, prefix: MAILBOX_ADMIN_PREFIX });
    await page.waitForURL((u) => u.origin === CIS_PROD_ORIGIN && u.pathname.startsWith('/admin'), {
      timeout: 30000,
    });
    const cookies = await page.context().cookies(CIS_PROD_ORIGIN);
    expect(cookies.some((c) => c.name === 'cis_admin_token' && c.value !== '')).toBe(true);
    const account = page.getByRole('button', { name: 'Account menu' });
    await expect(account).toBeVisible({ timeout: 15000 });

    // ── 7. Admin-only pages: 1440 (grown to the inner scroll region) + 390, light + dark ──
    for (const pagePath of PAGES) {
      const slug = pagePath.replace(/^\/admin\//, '').replace(/[/?=&]/g, '-');
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto(pagePath, { waitUntil: 'domcontentloaded' });
      expect(new URL(page.url()).pathname).toBe(pagePath.split('?')[0]);   // not bounced: the session is an admin
      const ready = READY[pagePath];
      if (ready) await expect(page.locator(ready).first()).toBeVisible({ timeout: 30000 });
      else await waitForPageData(page);
      const loaded = LOADED[pagePath];
      if (loaded) await expect(page.locator(loaded).first(), `${pagePath} loaded, not its error state`).toBeVisible();
      for (const scheme of ['light', 'dark'] as const) {
        await page.emulateMedia({ colorScheme: scheme });
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.waitForTimeout(300);
        await growViewportToContent(page, 1440, 900);
        await shot(page, `${slug}-desktop-${scheme}`, true);
        await page.setViewportSize({ width: 390, height: 844 });
        await page.waitForTimeout(300);
        await shot(page, `${slug}-mobile-${scheme}`);
      }
      await page.emulateMedia({ colorScheme: 'light' });
    }

    // ── 7a. AA-1035 (directory capability UI) + AA-1215 (read-only sessions): this Dev-only E2E admin is a read-only
    //        session (reason "e2e"), so the Directory offers it no write control: no New tenant, no Offboard /
    //        Restore, the status pill is read-only text. Plans, Compliance and Reports offer it no New plan / Refresh
    //        evidence / Generate now either. Only a report row is clicked (it opens the drawer, a read); each page is
    //        loaded before the zero count. ──
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/admin/tenants', { waitUntil: 'domcontentloaded' });
    await expect(page.locator('table tbody tr').first()).toBeVisible({ timeout: 30000 });
    await page.waitForTimeout(2000);   // the session answer (GET /admin/session) settles the read-only hint
    await expect(page.getByRole('button', { name: /new tenant/i }), 'no create for a read-only session').toHaveCount(0);
    await expect(page.getByRole('button', { name: /^(offboard|restore)$/i }), 'no offboard / restore').toHaveCount(0);
    await expect(page.locator('table tbody').getByRole('button', { name: /^(active|suspended|offboarded)$/i }),
      'status pill read-only').toHaveCount(0);
    await shot(page, 'tenants-directory-readonly-desktop-light', true);
    const readOnlyPages: { path: string; ready: string; hidden: string }[] = [
      { path: '/admin/tenants/plans', ready: 'table tbody tr', hidden: '[data-testid="plan-new"]' },
      { path: '/admin/platform/compliance', ready: '[data-testid="compliance-banner"], table tbody tr',
        hidden: '[data-testid="compliance-refresh"]' },
    ];
    for (const ro of readOnlyPages) {
      await page.goto(ro.path, { waitUntil: 'domcontentloaded' });
      await expect(page.locator(ro.ready).first(), `${ro.path} loaded`).toBeVisible({ timeout: 30000 });
      await page.waitForTimeout(1000);
      await expect(page.locator(ro.hidden), `${ro.path}: no write control for a read-only session`).toHaveCount(0);
    }
    // Reports: Generate now lives in a report's drawer; opening it only reads (the drawer's run list).
    await page.goto('/admin/reports', { waitUntil: 'domcontentloaded' });
    await expect(page.locator('table tbody tr').first()).toBeVisible({ timeout: 30000 });
    await page.locator('table tbody tr').first().click();
    await expect(page.getByTestId('admin-report-drawer')).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId('report-generate-read-only'), 'the kit read-only line instead').toBeVisible();
    await expect(page.getByRole('button', { name: /generate now/i }), 'no Generate now').toHaveCount(0);
    await shot(page, 'reports-drawer-readonly-desktop-light', true);

    // ── 7b. AA-898 docs reader: the EN / VI switch on a translated page, an owner-only page (docs.owner_read: Dev
    //        only, is_owner stays false), and a Mermaid diagram + callouts when such pages are published ──
    const manifestRes = await page.context().request.get(`${CIS_PROD_ORIGIN}/api/admin/docs/manifest`, { timeout: 30000 });
    expect(manifestRes.status()).toBe(200);
    const manifest = await manifestRes.json();
    expect(manifest.owner_read, 'the Dev-only E2E admin reads owner-only docs').toBe(true);
    expect(manifest.is_owner, 'it is still not an owner').toBe(false);
    type Doc = { path: string; access: string; lang?: string; translations?: { lang: string; path: string }[] };
    const docs = new Map((manifest.pages as Doc[]).map((d) => [d.path, d]));
    expect(docs.get(DOCS_TRANSLATED)?.translations?.some((t) => t.lang === 'vi'), `${DOCS_TRANSLATED} has a VI copy`)
      .toBe(true);
    expect(docs.get(DOCS_OWNER_PAGE)?.access, `${DOCS_OWNER_PAGE} is listed as owner-only`).toBe('owner');
    const docShots: { slug: string; path: string; lang: 'en' | 'vi'; testId?: string }[] = [
      { slug: 'docs-translated-en', path: DOCS_TRANSLATED, lang: 'en' },
      { slug: 'docs-translated-vi', path: DOCS_TRANSLATED, lang: 'vi' },
      { slug: 'docs-owner-page', path: DOCS_OWNER_PAGE, lang: 'en' },
      ...(docs.has(DOCS_MERMAID) ? [{ slug: 'docs-mermaid', path: DOCS_MERMAID, lang: 'en' as const, testId: 'mermaid-diagram' }] : []),
      ...(docs.has(DOCS_CALLOUT) ? [{ slug: 'docs-callout', path: DOCS_CALLOUT, lang: 'en' as const, testId: 'md-callout' }] : []),
    ];
    for (const extra of [DOCS_MERMAID, DOCS_CALLOUT]) {
      if (!docs.has(extra)) test.info().annotations.push({ type: 'note', description: `${extra} is not published` });
    }
    for (const d of docShots) {
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto(`/admin/docs?path=${encodeURIComponent(d.path)}`, { waitUntil: 'domcontentloaded' });
      await expect(page.locator('article').first()).toBeVisible({ timeout: 30000 });
      const sw = page.getByTestId('docs-lang-switch');
      if (d.path === DOCS_TRANSLATED) {
        await expect(sw).toBeVisible({ timeout: 15000 });
        await sw.getByRole('button', { name: d.lang === 'vi' ? /^Vietnamese/ : /^English/ }).click();
      } else if (await sw.isVisible().catch(() => false)) {
        await sw.getByRole('button', { name: /^English/ }).click();
      }
      await expect(page.locator(`article[lang="${d.lang}"]`)).toBeVisible({ timeout: 30000 });
      if (d.testId) await expect(page.getByTestId(d.testId).first()).toBeVisible({ timeout: 30000 });
      for (const scheme of ['light', 'dark'] as const) {
        await page.emulateMedia({ colorScheme: scheme });
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.waitForTimeout(d.testId === 'mermaid-diagram' ? 1500 : 300);   // the diagram redraws for the theme
        await growViewportToContent(page, 1440, 900);
        await shot(page, `${d.slug}-desktop-${scheme}`, true);
        await page.setViewportSize({ width: 390, height: 844 });
        await page.waitForTimeout(300);
        await shot(page, `${d.slug}-mobile-${scheme}`);
      }
      await page.emulateMedia({ colorScheme: 'light' });
    }
    // The language choice is remembered per browser: leave English for the next run of this profile.
    await page.evaluate(() => { try { window.localStorage.setItem('aa_docs_lang', 'en'); } catch { /* ignore */ } });

    // ── API checks through the BFF; none of them writes anything ──
    await page.setViewportSize({ width: 1440, height: 900 });
    const refused = await bff(page, 'PATCH', `/api/admin/content-quality/place-cards/${MISSING_CARD}`,
      { status: 'approved' });
    expect(refused.status, 'a write outside the allow-list').toBe(403);
    expect(refused.body).toContain('e2e_read_only');
    const span = { start: 0, end: 5, text: 'Hello', reason_code: null };
    const allowed = await bff(page, 'POST', `/api/admin/content-quality/pieces/${MISSING_PIECE}/sentences/apply`,
      { ...span, mode: 'cut', replacement: '' });
    expect(allowed.status, 'the allow-listed sentence apply reaches the handler').toBe(404);
    expect(allowed.body).toContain('Piece not found');
    const rewrite = await bff(page, 'POST', `/api/admin/content-quality/pieces/${MISSING_PIECE}/sentences/apply`,
      { ...span, mode: 'rewrite', replacement: 'Hi there' });
    expect(rewrite.status, 'mode rewrite is refused').toBe(403);
    expect(rewrite.body).toContain('e2e_read_only');
    const suggest = await bff(page, 'POST', `/api/admin/content-quality/pieces/${MISSING_PIECE}/sentences/suggest`,
      { ...span, problem: 'check' });
    expect(suggest.status, 'the paid suggest call is refused').toBe(403);

    // ── Booking refuses the same WORKFORCE user (no booking-* group) ──
    const cisAdminUrl = page.url();
    await page.goto(`${BOOKING_ORIGIN}/login`, { waitUntil: 'domcontentloaded' });
    await page.getByRole('link', { name: /sign in with company email/i }).click({ timeout: 15000 });
    // Silent: the managed-login session is shared by every WORKFORCE client. If it asks for the address instead,
    // stop here (a second code would be needed): the CIS evidence above is already saved.
    await page.waitForURL((u) => (u.origin === BOOKING_ORIGIN && u.pathname === '/login' && u.searchParams.has('reason'))
      || u.host === STAFF_AUTH_HOST, { timeout: 30000 });
    if (!onStaffAuth(page)) {
      expect(new URL(page.url()).searchParams.get('reason')).toBe('no_booking_role');
      await shot(page, 'booking-refused-no-role');
    } else {
      test.info().annotations.push({ type: 'note', description: 'Booking asked for the address again; not checked' });
    }
    await page.goto(cisAdminUrl, { waitUntil: 'domcontentloaded' });
    await expect(account).toBeVisible({ timeout: 15000 });

    // ── 8. Sign out ──
    await account.click();
    await page.getByRole('menuitem', { name: 'Sign out' }).click({ timeout: 5000 });
    await page.waitForURL((u) => u.origin === CIS_PROD_ORIGIN && u.pathname === '/login', { timeout: 30000 });
  });
});
