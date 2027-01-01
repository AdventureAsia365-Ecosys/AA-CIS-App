// tests/e2e/visual/kit-side-nav.spec.ts
// AA-1297 — the kit SideNav (gallery entry "side-nav") in a real browser: the visual job's per-PR run (a KIT_GALLERY=1
// build, no session, no backend) at 1440 and 390:
//   - Collapse gives the 68 px icon rail with every item, kept after a reload without a wide first paint;
//   - below the breakpoint the same stored choice shows the full drawer, which the close button and a link close;
//   - a section folds and opens, axe on each state.
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

const GALLERY = process.env.VISUAL_GALLERY === '1';
const PUBLIC = process.env.VISUAL_AUTH !== 'staff';
const SELFTEST = process.env.VISUAL_SELFTEST === '1';
const SLUGS = (process.env.VISUAL_SLUGS ?? 'all').trim();

async function open(page: Page) {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/kit-gallery', { waitUntil: 'load' });
  const side = page.getByTestId('kit-gallery-side-nav');
  await expect(side).toHaveAttribute('data-hydrated', 'true', { timeout: 15_000 });
  return { side, collapse: page.getByTestId('kit-gallery-side-nav-collapse'), entry: page.locator('[data-kit-gallery="side-nav"]') };
}

const widthOf = (page: Page) =>
  page.getByTestId('kit-gallery-side-nav').evaluate((el) => Math.round(el.getBoundingClientRect().width));

async function expectNoAxeFinding(page: Page) {
  const { violations } = await new AxeBuilder({ page }).include('[data-kit-gallery="side-nav"]').analyze();
  expect(violations.filter((v) => ['serious', 'critical'].includes(v.impact ?? '')).map((v) => v.id)).toEqual([]);
}

test.describe('kit side navigation', () => {
  test.skip(!GALLERY || !PUBLIC || SELFTEST, 'the kit gallery exists only in the per-PR gallery build');
  test.skip(SLUGS !== 'all' && !SLUGS.split(',').includes('kit-gallery'), 'the kit gallery is not in this run');

  test('desktop: fold a section, collapse to the rail, reload', async ({ page }) => {
    test.skip((page.viewportSize()?.width ?? 0) < 768, 'the desktop project');
    const { side, collapse } = await open(page);
    expect(await widthOf(page)).toBe(236);
    await expect(side.locator('[aria-current="page"]')).toHaveAccessibleName('Review 12 waiting');
    const agreements = side.getByRole('link', { name: 'Agreements 3 waiting' });
    const partners = side.getByTestId('nav-group-partners-toggle');
    await expect(agreements).toBeHidden();
    await partners.click();
    await expect(agreements).toBeVisible();
    await partners.click();
    await expect(agreements).toBeHidden();
    await expect(side.getByRole('button', { name: 'Close menu' })).toBeHidden();
    await expectNoAxeFinding(page);

    await collapse.click();
    await expect.poll(() => widthOf(page)).toBe(68);
    await expect(agreements, 'the rail shows every item').toBeVisible();
    await expect(partners).toHaveCount(0);
    await expect(side.getByText('Agreements', { exact: true })).toBeHidden();
    await expect(side.getByText('Lantern Valley Travel')).toBeHidden();
    await expectNoAxeFinding(page);

    // The width is right before React runs: the layout script sets <html data-sidebar>, and the CSS reads it.
    await page.route('**/_next/static/**/*.js', (r) => r.abort());
    await page.reload({ waitUntil: 'domcontentloaded' });
    expect(await widthOf(page)).toBe(68);
    await page.unroute('**/_next/static/**/*.js');
  });

  test('phone: the full drawer whatever is stored; the close button and a link close it', async ({ page }) => {
    test.skip((page.viewportSize()?.width ?? 0) >= 768, 'the phone project');
    await page.addInitScript(() => window.localStorage.setItem('cis_sidebar', 'collapsed'));
    const { side, collapse, entry } = await open(page);
    await expect(side).toBeHidden();
    const menu = entry.getByRole('button', { name: 'Open the menu' });
    await menu.click();
    await expect(side).toBeVisible();
    expect(await widthOf(page)).toBe(264);
    await expect(side.getByText('Browse tours')).toBeVisible();
    await expect(collapse, 'nothing to collapse here').toBeHidden();
    await expectNoAxeFinding(page);
    await side.getByRole('button', { name: 'Close menu' }).click();
    await expect(side).toBeHidden();
    await menu.click();
    await side.getByRole('link', { name: 'Places' }).click();
    await expect(side).toBeHidden();
  });
});
