// AA-1198 item 3 (root ADR 0006a A10h): the Dev-only E2E owner e2e-owner@ (cis-admin, ops.write, not the business
// owner) declares, updates and closes ONE synthetic incident on the Ecosystem status page, through the UI and the API,
// and records the timeline. The A10b E2E admin and the E2E viewer are read-only by design (POST
// /admin/overview/incidents answers 403 for them: api/core/e2e_staff.py, no allow-list entry), so this is the identity
// the live check uses.
//
//   1. CIS sign-in by e-mail code (codes in inbound-admin/);
//   2. /admin/overview > Incidents > Declare (UI): title "SYNTHETIC incident live check ..." (AA-1220: no issue ID in data a page shows), SEV3, saved (201);
//   3. update through the API: status identified + a note, then monitoring (200 each);
//   4. close through the UI drawer or the API: status resolved + a note (200);
//   5. GET the incident: its timeline (declared, status changes, notes) and the lesson draft; drawer screenshots.
//
// Agent-only, NEVER CI (gated on E2EOWNER=1 like owner-live.spec.ts; tests/unit/test_aa1198_status_leftovers.py checks
// that no workflow sets E2EOWNER):
//
//   cd apps/AA-CIS-App && AWS_PROFILE=aa365-admin E2EOWNER=1 E2EOWNER_INCIDENT=1 \
//     npx playwright test --project=admin-evidence incident-live
//
// E2EOWNER_INCIDENT_ID=<id> re-records an incident declared earlier (steps 2-4 skipped, nothing written): the timeline
// screenshot of a run that stopped after closing it.
//
// Writes on Dev: one acp_shared.ops_incident row and its updates (title starts with SYNTHETIC; audit rows name the E2E
// owner). Output: tests/e2e/results/admin-evidence/incident-live-*.png and incident-live.json (ids and statuses only).
import { test, expect, type Page } from '@playwright/test';
import fs from 'fs';
import { E2E_OWNER_EMAIL, MAILBOX_ADMIN_PREFIX } from '../helpers/mailbox';
import { STAFF_AUTH_HOST, signInByEmailCode } from '../helpers/cognitoSignIn';

const CIS = 'https://aa-cis.lumiguides.it.com';
const SHOTS = 'tests/e2e/results/admin-evidence';
const STAMP = new Date().toISOString().slice(0, 16).replace(/[-:T]/g, '');
const TITLE = `SYNTHETIC incident live check ${STAMP}`;

async function shot(page: Page, name: string): Promise<void> {
  await page.screenshot({ path: `${SHOTS}/incident-live-${name}.png`, fullPage: true });
}

test('A10h E2E owner: declare, update and close one synthetic incident', async ({ page }) => {
  test.skip(process.env.E2EOWNER !== '1' || process.env.E2EOWNER_INCIDENT !== '1',
    'opt-in: E2EOWNER=1 E2EOWNER_INCIDENT=1');
  test.setTimeout(300000);
  fs.mkdirSync(SHOTS, { recursive: true });
  const report: Record<string, unknown> = { title: TITLE };
  await page.setViewportSize({ width: 1440, height: 900 });

  // 1. sign in
  await page.goto(`${CIS}/login`, { waitUntil: 'domcontentloaded' });
  await page.getByRole('link', { name: /sign in with company email/i }).click({ timeout: 15000 });
  await page.waitForURL((u) => u.host === STAFF_AUTH_HOST, { timeout: 20000 });
  await signInByEmailCode(page, { email: E2E_OWNER_EMAIL, prefix: MAILBOX_ADMIN_PREFIX });
  await page.waitForURL((u) => u.origin === CIS && u.pathname.startsWith('/admin'), { timeout: 30000 });

  const reuse = Number(process.env.E2EOWNER_INCIDENT_ID || 0);
  const id = reuse || await declareUpdateClose(page, report);
  report.incident_id = id;

  // 5. the record and its timeline
  const detail = await page.request.get(`${CIS}/api/admin/overview/incidents/${id}`);
  expect(detail.status()).toBe(200);
  const body = await detail.json();
  report.title = body.title ?? body.incident?.title ?? report.title;
  report.final_status = body.status ?? body.incident?.status;
  const timeline = (body.timeline ?? body.incident?.timeline ?? []) as { kind?: string }[];
  report.timeline_rows = timeline.length;
  report.timeline_kinds = [...new Set(timeline.map((r) => r.kind))];
  fs.writeFileSync(`${SHOTS}/incident-live.json`, JSON.stringify(report, null, 2));
  await page.goto(`${CIS}/admin/overview?range=24h`, { waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('status-incidents')).toBeVisible({ timeout: 45000 });
  const open = page.getByTestId(`status-incident-open-${id}`);
  if (!(await open.isVisible().catch(() => false))) {
    // a resolved incident is listed only after "Show resolved"
    await page.getByTestId('status-incidents').getByRole('button', { name: /show resolved/i }).click();
  }
  await expect(open).toBeVisible({ timeout: 20000 });
  await open.click();
  await expect(page.getByTestId('status-incident-timeline')).toBeVisible({ timeout: 20000 });
  await page.waitForTimeout(1000);
  await shot(page, '3-timeline');
});

async function declareUpdateClose(page: Page, report: Record<string, unknown>): Promise<number> {
  // 2. declare through the UI
  await page.goto(`${CIS}/admin/overview?range=24h`, { waitUntil: 'domcontentloaded' });
  const declare = page.getByTestId('status-incident-declare');
  await expect(declare).toBeVisible({ timeout: 45000 });
  await shot(page, '1-before');
  await declare.click();
  const dialog = page.getByTestId('status-incident-declare-dialog');
  await expect(dialog).toBeVisible();
  await page.getByTestId('status-incident-title').fill(TITLE);
  await page.getByTestId('status-incident-sev').selectOption('sev3').catch(() => undefined);
  const created = page.waitForResponse((r) => r.request().method() === 'POST'
    && /\/api\/admin\/overview\/incidents$/.test(new URL(r.url()).pathname), { timeout: 30000 });
  await page.getByTestId('status-incident-declare-save').click();
  const res = await created;
  report.declare_status = res.status();
  expect(res.status(), await res.text()).toBeLessThan(300);
  const declared = await res.json();
  const id = declared.incident_id as number;
  await page.waitForTimeout(1500);
  await shot(page, '2-declared');

  // 3. updates through the API (the same BFF route the drawer uses)
  const upd = async (body: Record<string, unknown>) => {
    const r = await page.request.post(`${CIS}/api/admin/overview/incidents/${id}`, { data: body });
    expect(r.status(), await r.text()).toBe(200);
    return r.status();
  };
  report.update_identified = await upd({ status: 'identified',
    note: 'SYNTHETIC: cause identified for the incident live check (no real impact).' });
  report.update_monitoring = await upd({ status: 'monitoring', note: 'SYNTHETIC: watching for one tick.' });

  // 4. close
  report.update_resolved = await upd({ status: 'resolved',
    note: 'SYNTHETIC: closed; this incident only proves declare, update and close on Dev.' });

  return id;
}
