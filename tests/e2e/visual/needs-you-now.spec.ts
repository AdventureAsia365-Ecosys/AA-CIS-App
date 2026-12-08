// tests/e2e/visual/needs-you-now.spec.ts
// AA-1234 (root D5 "Today inbox") — the visual baseline of the kit NeedsYouNow and KpiTile v2, on the kit gallery's
// "needs-you-now" and "kpi-v2" entries (core/KitGallery.tsx NeedsDemo), in the visual job's per-PR run (a KIT_GALLERY=1
// build, no session, no backend) at 1440 and 390:
//   - no layout shift by design: the skeleton block is exactly as tall as the room the loaded body keeps (the
//     all-clear demo has the same reserveRows), and the full demo's body is at least that tall;
//   - every row has the fixed row height (56 px) and nothing in the entry scrolls sideways (a long title ends in an
//     ellipsis, at 390 too);
//   - the zero with a failed source is not an all clear; Retry on the failed source turns its chip to "checked" and
//     the total stops being a floor;
//   - the folded empty queues open from the keyboard (aria-expanded) and list their links;
//   - the KPI tile link holds no other link (the edit-target link sits outside it).
// Screenshots (tests/e2e/results/visual/shots/needs-*.png, kpi-v2-*.png): the evidence the issue asks for, and what a
// later token refresh (visual direction) is compared against. Runs only where the gallery exists (VISUAL_GALLERY=1,
// public, not the self-test).
import path from 'path';
import { expect, test } from '@playwright/test';

const GALLERY = process.env.VISUAL_GALLERY === '1';
const PUBLIC = process.env.VISUAL_AUTH !== 'staff';
const SELFTEST = process.env.VISUAL_SELFTEST === '1';
const SLUGS = (process.env.VISUAL_SLUGS ?? 'all').trim();
const SHOT_DIR = 'tests/e2e/results/visual/shots';
const ROW_HEIGHT = 56;

test.describe('kit NeedsYouNow and KpiTile v2', () => {
  test.skip(!GALLERY || !PUBLIC || SELFTEST, 'the kit gallery exists only in the per-PR gallery build');
  test.skip(SLUGS !== 'all' && !SLUGS.split(',').includes('kit-gallery'), 'the kit gallery is not in this run');

  test('the skeleton keeps the loaded height, rows are fixed, nothing scrolls sideways', async ({ page }, info) => {
    const viewport = info.project.name.replace(/^visual-(staff-)?/, '');
    await page.goto('/kit-gallery', { waitUntil: 'load' });
    const entry = page.locator('[data-kit-gallery="needs-you-now"]');
    await entry.scrollIntoViewIfNeeded();

    const skeleton = entry.locator('[data-testid="kit-gallery-needs-loading"] [data-kit-needs-skeleton]');
    const clearBody = entry.locator('[data-testid="kit-gallery-needs-clear"] [data-kit-needs-body]');
    const fullBody = entry.locator('[data-testid="kit-gallery-needs-full"] [data-kit-needs-body]');
    const sk = await skeleton.boundingBox();
    const cl = await clearBody.boundingBox();
    const fu = await fullBody.boundingBox();
    expect(sk && cl && fu, 'the three demo blocks render').toBeTruthy();
    expect(Math.abs(sk!.height - cl!.height), 'skeleton height = the loaded body room (no jump)').toBeLessThanOrEqual(1);
    expect(fu!.height, 'a full body is at least the reserved room').toBeGreaterThanOrEqual(sk!.height - 1);

    const heights = await entry.locator('[data-kit-needs-row]').evaluateAll((els) => els.map((e) => e.getBoundingClientRect().height));
    expect(heights.length).toBeGreaterThan(0);
    for (const h of heights) expect(Math.round(h), 'every row has the fixed row height').toBe(ROW_HEIGHT);

    const wide = await entry.locator('[data-kit-needs]').evaluateAll((els) =>
      els.filter((e) => e.scrollWidth > e.clientWidth + 1).map((e) => e.getAttribute('data-testid')));
    expect(wide, 'no NeedsYouNow block scrolls sideways').toEqual([]);

    await entry.screenshot({ path: path.join(SHOT_DIR, `needs-you-now__${viewport}.png`) });
  });

  test('a failed source is a floor, not an all clear; Retry brings it back', async ({ page }) => {
    await page.goto('/kit-gallery', { waitUntil: 'load' });
    const entry = page.locator('[data-kit-gallery="needs-you-now"]');
    const unconfirmed = entry.locator('[data-testid="kit-gallery-needs-unconfirmed"]');
    await expect(unconfirmed.locator('[data-kit-needs-empty="unconfirmed"]')).toBeVisible();
    await expect(unconfirmed).not.toContainText('All clear');
    await expect(entry.locator('[data-testid="kit-gallery-needs-clear"] [data-kit-needs-empty="all-clear"]')).toBeVisible();

    const full = entry.locator('[data-testid="kit-gallery-needs-full"]');
    await expect(full.getByTestId('kit-needs-summary')).toContainText('At least');
    await full.getByRole('button', { name: 'Retry Booking' }).click();
    await expect(full.locator('[data-testid="kit-needs-source-booking"]')).toHaveAttribute('data-kit-needs-source', 'ok');
    await expect(full.getByTestId('kit-needs-summary')).not.toContainText('At least');
  });

  test('the folded empty queues open from the keyboard', async ({ page }) => {
    await page.goto('/kit-gallery', { waitUntil: 'load' });
    const full = page.locator('[data-testid="kit-gallery-needs-full"]');
    const toggle = full.getByTestId('kit-needs-empty-toggle');
    await toggle.scrollIntoViewIfNeeded();
    await expect(toggle).toHaveAttribute('aria-expanded', 'false');
    await toggle.focus();
    await page.keyboard.press('Enter');
    await expect(toggle).toHaveAttribute('aria-expanded', 'true');
    await expect(full.getByTestId('kit-needs-empty-settings')).toBeVisible();
  });

  test('KPI v2: the tile link holds no other link; numbers are grouped', async ({ page }, info) => {
    const viewport = info.project.name.replace(/^visual-(staff-)?/, '');
    await page.goto('/kit-gallery', { waitUntil: 'load' });
    const entry = page.locator('[data-kit-gallery="kpi-v2"]');
    await entry.scrollIntoViewIfNeeded();
    const tile = entry.getByTestId('kit-gallery-kpi-link');
    await expect(tile.getByTestId('kit-gallery-kpi-link-link')).toContainText('4,859');
    expect(await tile.locator('a a').count(), 'no nested link').toBe(0);
    await expect(tile.getByTestId('kit-gallery-kpi-link-edit-target')).toBeVisible();
    await entry.screenshot({ path: path.join(SHOT_DIR, `kpi-v2__${viewport}.png`) });
  });
});
