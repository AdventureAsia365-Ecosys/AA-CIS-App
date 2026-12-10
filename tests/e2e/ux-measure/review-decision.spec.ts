// tests/e2e/ux-measure/review-decision.spec.ts — AA-1299 (S309 decision D11): the content staff journey "Today →
// Review Queue → a review's decision point", walked on the deployed admin and measured (clicks, time per step).
//
// Identity: the E2E content account "E2E Cognito" (root ADR 0006a A10; CIS role content, read-only session), signed in
// once by the smoke setup project (tests/e2e/smoke/auth.setup.ts, E2ECOGNITO=1 + the read-only mailbox role). Run by
// .github/workflows/ux-measure.yml after each admin deploy of main (and on dispatch); locally, as the agent:
//
//   cd apps/AA-CIS-App && AWS_PROFILE=aa365-sso E2ECOGNITO=1 BASE_URL=https://aa-cis.lumiguides.it.com \
//     npx playwright test --project=ux-measure
//
// Path (what a reviewer does in the morning): sign-in lands on Today → the Today row "Held by policy" (the S300 hand
// count, content staff T2) or, when no review is held, "Review Queue: ready to review" → its Open link → the Review
// Queue filtered the same way → the first row → the review page with its decision bar (Steps). It stops there: the
// account is read-only and the journey never presses a decision. Writes are watched: any non-read request fails the
// test (guardWrites; the Web Vitals beacon is answered in the browser).
//
// Output: tests/e2e/results/ux-measure/cis-review-decision.{json,md} (gitignored), "ux-measure.v1"; the workflow
// uploads them as the run's artifact and the root tools/ux/ux_report.py builds the per-release table from them.
import { expect, test } from '@playwright/test';
import { ADMIN_STATE, baseOrigin, baseUrl } from '../smoke/smoke-helpers';
import { allOk, guardWrites, measure, writeResults, type UxJourneyDef } from './journey';

const OUT = 'tests/e2e/results/ux-measure';

const DEF: UxJourneyDef = {
  id: 'cis.review_decision',
  title: 'Today to a review decision',
  app: 'cis',
  role: 'content staff',
  identity: 'E2E content (read-only)',
  start: '/admin/today (where the sign-in lands)',
  end: 'a review page with its decision bar (/admin/review/<id>)',
};

// Today rows that open the Review Queue, in the order a reviewer takes them (queue keys of api/routers/admin_my_work.py).
const QUEUES = ['review_held_by_policy', 'review_waiting'] as const;
const KEYS_HINT = 'Keys: J next finding, K previous';

test.use({ storageState: ADMIN_STATE, locale: 'en-US', viewport: { width: 1440, height: 900 } });

test('content staff: Today → Review Queue → a review decision', async ({ page }) => {
  test.setTimeout(240_000);
  const writes = await guardWrites(page, baseOrigin());
  const todayRow = (key: string) => page.locator(`[data-testid^="kit-needs-row-${key}"]`);
  const anyReviewRow = page.locator(QUEUES.map((k) => `[data-testid^="kit-needs-row-${k}"]`).join(', '));

  const journey = await measure(page, DEF, async (j) => {
    await j.land('Today shows the review rows', `${baseUrl()}/admin/today`, anyReviewRow);
    const key = (await todayRow(QUEUES[0]).count()) > 0 ? QUEUES[0] : QUEUES[1];
    j.variant = key;
    const row = todayRow(key).first();
    await j.click('Open the Review Queue from Today', row.getByRole('link').first(), page.getByTestId('review-row'), {
      url: /\/admin\/review(\?|$)/,
    });
    j.observed.queue_rows = await page.getByTestId('review-row').count();
    // The row opens on a click anywhere but its checkbox: the tour name cell (a span with the full name as its title).
    const first = page.getByTestId('review-row').first();
    const decision = page.locator(`[data-testid="review-action-bar"], [role="group"][aria-label="${KEYS_HINT}"]`);
    await j.click('Open the first review', first.locator('td span[title]').first(), decision, {
      url: /\/admin\/review\/[^/?#]+/,
    });
    j.observed.decision_bar = (await page.getByTestId('review-action-bar').count()) > 0 ? 'shown' : 'read-only';
  });

  writeResults(OUT, 'cis-review-decision', 'AA-CIS-App', baseUrl(), [journey]);
  expect(writes, 'the measurement made no write').toEqual([]);
  expect(allOk([journey]), JSON.stringify(journey.runs.map((r) => r.error ?? 'ok'))).toBe(true);
});
