// tests/e2e/admin-evidence/ux-morning-check.spec.ts — AA-1299 (S309 decision D11): the tech lead's morning check
// (journey T1 of the S300 UI audit; the Today target of 3 clicks after the sign-in), walked on the deployed admin and
// measured with the UX measurement recorder (../ux-measure/journey.ts).
//
// Agent-only, NEVER CI: the identity is the Dev-only read-only E2E CIS admin (e2e-cis-admin@, root ADR 0006a A10b),
// whose code mail lands under inbound-admin/, readable by the admin profile only (no workflow sets E2EADMIN; unit guard
// tests/unit/test_aa816_e2e_cis_admin.py). Run:
//
//   cd apps/AA-CIS-App && AWS_PROFILE=aa365-sso E2EADMIN=1 npx playwright test --project admin-evidence ux-morning-check
//
// Path: the sign-in lands on Today (not counted) → the Today platform row ("Platform: needs you", or the open item by
// name) → Ecosystem status → the bell → "View all" → the notifications list. Today with no open platform item skips the
// status page (variant "platform-clear": nothing to open there). The numbers each surface shows are kept as
// `observed` (Today's platform count, the status page's "N things need you", the bell's unread badge), so the table
// shows whether the surfaces agree (S300 F1). Writes are watched (guardWrites): any non-read request fails the test.
//
// Output: tests/e2e/results/ux-measure/cis-morning-check.{json,md} (gitignored), "ux-measure.v1"; the agent copies the
// JSON into the root report (tools/ux/ux_report.py).
import { test, expect, type Page } from '@playwright/test';
import { E2E_CIS_ADMIN_EMAIL, MAILBOX_ADMIN_PREFIX } from '../helpers/mailbox';
import { STAFF_AUTH_HOST, signInByEmailCode } from '../helpers/cognitoSignIn';
import { allOk, guardWrites, measure, writeResults, type JourneyRun, type UxJourneyDef } from '../ux-measure/journey';

const CIS = 'https://aa-cis.lumiguides.it.com';
const OUT = 'tests/e2e/results/ux-measure';

const DEF: UxJourneyDef = {
  id: 'cis.morning_check',
  title: 'Morning check: Today, status, alerts',
  app: 'cis',
  role: 'tech lead',
  identity: 'E2E CIS admin (read-only)',
  start: '/admin/today (where the sign-in lands)',
  end: 'the notifications list (/admin/notifications)',
};

/** The first whole number in a text ("Platform: needs you 6" → 6), or the text itself when there is none. */
function firstNumber(text: string | null): number | string {
  const m = (text ?? '').replace(/,/g, '').match(/\d+/);
  return m ? Number(m[0]) : (text ?? '').trim().slice(0, 40);
}

async function walk(page: Page, j: JourneyRun): Promise<void> {
  const platform = page.locator('[data-testid^="kit-needs-row-platform"]');
  await j.land('Today is ready', `${CIS}/admin/today`, page.getByTestId('kit-needs-summary'));
  // The platform rows come from the status page's own answer, which may load a moment after the CIS rows.
  await platform.first().waitFor({ state: 'visible', timeout: 10_000 }).catch(() => {});
  const items = await platform.count();
  if (items > 0) {
    j.variant = 'platform-open';
    const folded = page.getByTestId('kit-needs-row-platform_needs_you');
    j.observed.today_platform = (await folded.count()) > 0 ? firstNumber(await folded.textContent()) : items;
    await j.click('Open Ecosystem status from Today', platform.first().getByRole('link').first(),
      page.getByText(/\d+ things? needs? you/).first(), { url: /\/admin\/overview/ });
    j.observed.status_needs_you = firstNumber(await page.getByText(/\d+ things? needs? you/).first().textContent());
  } else {
    j.variant = 'platform-clear';
    j.observed.today_platform = 0;
  }
  const badge = page.getByTestId('bell-unread');
  j.observed.bell_unread = (await badge.count()) > 0 ? firstNumber(await badge.textContent()) : 0;
  await j.click('Open the bell', page.getByTestId('bell-toggle'), page.getByTestId('bell-panel'));
  await j.click('View all notifications', page.getByTestId('bell-view-all'),
    page.locator('main').getByRole('heading', { level: 1 }), { url: /\/admin\/notifications/ });
}

test.describe('AA-1299 — UX measurement: the tech lead morning check (agent-only)', () => {
  test.skip(process.env.E2EADMIN !== '1', 'opt-in, agent-only: E2EADMIN=1 with AWS_PROFILE=aa365-sso (the admin profile)');

  test('T1: Today → Ecosystem status → bell → notifications', async ({ page }) => {
    test.setTimeout(300_000);
    await page.goto(`${CIS}/login`, { waitUntil: 'domcontentloaded' });
    const companyEmail = page.getByRole('link', { name: /sign in with company email/i });
    await expect(companyEmail).toBeVisible({ timeout: 15_000 });
    await companyEmail.click();
    await page.waitForURL((u) => u.host === STAFF_AUTH_HOST, { timeout: 20_000 });
    await signInByEmailCode(page, { email: E2E_CIS_ADMIN_EMAIL, prefix: MAILBOX_ADMIN_PREFIX });
    await page.waitForURL((u) => u.origin === CIS && u.pathname.startsWith('/admin'), { timeout: 30_000 });

    const writes = await guardWrites(page, CIS);
    await page.setViewportSize({ width: 1440, height: 900 });
    const journey = await measure(page, DEF, (j) => walk(page, j));
    writeResults(OUT, 'cis-morning-check', 'AA-CIS-App', CIS, [journey]);
    expect(writes, 'the measurement made no write').toEqual([]);
    expect(allOk([journey]), JSON.stringify(journey.runs.map((r) => r.error ?? 'ok'))).toBe(true);
  });
});
