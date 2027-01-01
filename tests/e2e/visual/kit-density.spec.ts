// tests/e2e/visual/kit-density.spec.ts
// AA-1295 — the table density (gallery entry "density") in a real browser: the visual job's per-PR run (a KIT_GALLERY=1
// build, no session, no backend):
//   - the switch makes the table that follows the density compact, and leaves the one with its own `compact`;
//   - every row and control of both densities is at least 24 px high (WCAG 2.5.8), axe on each;
//   - a stored choice reaches <html data-density> and the page's tables before React runs.
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

const GALLERY = process.env.VISUAL_GALLERY === '1';
const PUBLIC = process.env.VISUAL_AUTH !== 'staff';
const SELFTEST = process.env.VISUAL_SELFTEST === '1';
const SLUGS = (process.env.VISUAL_SLUGS ?? 'all').trim();

const heights = (page: Page, id: string) =>
  page.getByTestId(id).locator('tr').evaluateAll((rows) => rows.map((r) => r.getBoundingClientRect().height));

async function expectTargets(page: Page) {
  const box = page.getByTestId('kit-gallery-density');
  const small = await box.locator('tr, [data-density-option]').evaluateAll((els) =>
    els.map((e) => e.getBoundingClientRect()).filter((r) => r.height < 24 || r.width < 24).length);
  expect(small, 'rows and controls under 24 px').toBe(0);
  const { violations } = await new AxeBuilder({ page }).include('[data-kit-gallery="density"]').analyze();
  expect(violations.filter((v) => ['serious', 'critical'].includes(v.impact ?? '')).map((v) => v.id)).toEqual([]);
}

test.describe('kit table density', () => {
  test.skip(!GALLERY || !PUBLIC || SELFTEST, 'the kit gallery exists only in the per-PR gallery build');
  test.skip(SLUGS !== 'all' && !SLUGS.split(',').includes('kit-gallery'), 'the kit gallery is not in this run');
  test.beforeEach(({ page }) => {
    test.skip((page.viewportSize()?.width ?? 0) < 768, 'a phone shows cards, not a table');
  });

  test('the switch: one table follows, the one with its own compact stays', async ({ page }) => {
    await page.goto('/kit-gallery', { waitUntil: 'load' });
    const group = page.getByTestId('kit-gallery-density-switch');
    const compact = group.getByRole('button', { name: 'Compact' });
    await expect(compact).toHaveAttribute('aria-pressed', 'false');
    const [before, fixed] = [await heights(page, 'kit-gallery-density-follows'), await heights(page, 'kit-gallery-density-fixed')];
    await expectTargets(page);

    await expect(async () => {
      await compact.click();
      await expect(compact).toHaveAttribute('aria-pressed', 'true', { timeout: 500 });
    }).toPass({ timeout: 15_000 });
    const after = await heights(page, 'kit-gallery-density-follows');
    expect(after).toHaveLength(before.length);
    after.forEach((h, i) => expect(h).toBeLessThan(before[i]));
    expect(await heights(page, 'kit-gallery-density-fixed')).toEqual(fixed);
    await expectTargets(page);
  });

  test('a stored choice is on the page before React runs', async ({ page }) => {
    await page.addInitScript(() => window.localStorage.setItem('cis_density', 'compact'));
    await page.route('**/_next/static/**/*.js', (r) => r.abort());
    await page.goto('/kit-gallery', { waitUntil: 'domcontentloaded' });
    await expect(page.locator('html')).toHaveAttribute('data-density', 'compact');
    const padding = (sel: string) => page.locator(sel).first().evaluate((e) => getComputedStyle(e).padding);
    expect(await padding('[data-kit-gallery="table"] td')).toBe('6px 10px');
    expect(await padding('[data-testid="kit-gallery-density-follows"] td'), 'the demo box keeps its own').toBe('13px 16px');
  });
});
