// tests/e2e/visual/kit-app-shell.spec.ts
// AA-1297 — the kit AppShell (gallery entries "app-shell" and "bottom-bar") in a real browser: the visual job's per-PR
// run (a KIT_GALLERY=1 build, no session, no backend) at 1440 and 390:
//   - the account menu by keyboard and by mouse: focus in, arrow keys, Esc and a pick give the focus back;
//   - what the width changes: the search box, the crumb, the menu button and the bottom bar; the drawer opens from both;
//   - axe on each state.
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

const GALLERY = process.env.VISUAL_GALLERY === '1';
const PUBLIC = process.env.VISUAL_AUTH !== 'staff';
const SELFTEST = process.env.VISUAL_SELFTEST === '1';
const SLUGS = (process.env.VISUAL_SLUGS ?? 'all').trim();

async function open(page: Page) {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/kit-gallery', { waitUntil: 'load' });
  await expect(page.getByTestId('kit-gallery-app-shell-side')).toHaveAttribute('data-hydrated', 'true', { timeout: 15_000 });
  const entry = page.locator('[data-kit-gallery="app-shell"]');
  await entry.scrollIntoViewIfNeeded();
  return { entry, account: page.getByTestId('kit-gallery-account'), panel: page.getByTestId('kit-gallery-account-panel') };
}

async function expectNoAxeFinding(page: Page) {
  const { violations } = await new AxeBuilder({ page })
    .include('[data-kit-gallery="app-shell"]').include('[data-kit-gallery="bottom-bar"]').analyze();
  expect(violations.filter((v) => ['serious', 'critical'].includes(v.impact ?? '')).map((v) => v.id)).toEqual([]);
}

test.describe('kit app shell', () => {
  test.skip(!GALLERY || !PUBLIC || SELFTEST, 'the kit gallery exists only in the per-PR gallery build');
  test.skip(SLUGS !== 'all' && !SLUGS.split(',').includes('kit-gallery'), 'the kit gallery is not in this run');

  test('the account menu: keys, focus, and every way out', async ({ page }) => {
    const { account, panel } = await open(page);
    const item = (name: string) => panel.getByRole('menuitem', { name });
    await account.focus();
    await page.keyboard.press('Enter');
    await expect(account).toHaveAttribute('aria-expanded', 'true');
    await expect(item('Settings')).toBeFocused();
    await page.keyboard.press('ArrowDown');
    await expect(item('Plan and billing')).toBeFocused();
    await page.keyboard.press('End');
    await expect(item('Sign out')).toBeFocused();
    await page.keyboard.press('ArrowDown');
    await expect(item('Settings')).toBeFocused();
    await expect(item('Website (opens in a new tab)')).toHaveAttribute('target', '_blank');
    await expectNoAxeFinding(page);
    await page.keyboard.press('Escape');
    await expect(panel).toBeHidden();
    await expect(account).toBeFocused();

    await account.click();
    await item('Sign out').click();
    await expect(panel).toBeHidden();
    await expect(account).toBeFocused();

    await account.click();
    await page.getByTestId('kit-gallery-topbar').getByTitle('Requests').click();
    await expect(panel, 'a press outside').toBeHidden();

    await account.click();
    await page.keyboard.press('End');
    await page.keyboard.press('Tab');
    await expect(panel.getByRole('link', { name: 'Terms of use' }), 'what is not an action is the next tab stop').toBeFocused();
    await page.keyboard.press('Tab');
    await expect(panel, 'the focus went on').toBeHidden();

    await account.click();
    await item('Settings').click();
    await expect(panel).toBeHidden();
    await expect(page, 'the link is followed').toHaveURL(/#kit-gallery-shell-settings$/);
  });

  test('the theme switch goes round', async ({ page }) => {
    await open(page);
    const theme = page.getByTestId('kit-gallery-theme');
    for (const name of ['System', 'Light', 'Dark', 'System']) {
      await expect(theme).toHaveAccessibleName(new RegExp(`^Theme: ${name}\\.`));
      await theme.click();
    }
  });

  test('desktop: the search box and the crumb, no menu button, no bottom bar', async ({ page }) => {
    test.skip((page.viewportSize()?.width ?? 0) < 768, 'the desktop project');
    const { entry } = await open(page);
    const bar = page.getByTestId('kit-gallery-topbar');
    expect(await bar.evaluate((el) => el.getBoundingClientRect().height)).toBe(60);
    await expect(page.getByTestId('kit-gallery-search')).toBeVisible();
    await expect(bar.getByText('Work')).toBeVisible();
    await expect(bar.getByTestId('density-switch')).toBeVisible();
    await expect(page.getByTestId('kit-gallery-menu')).toBeHidden();
    await expect(page.getByTestId('kit-gallery-app-shell-bottom')).toBeHidden();
    await expect(entry.getByRole('button', { name: 'Search', exact: true })).toBeHidden();
    await expectNoAxeFinding(page);
  });

  test('phone: the bar fits, and the drawer opens from the top bar and from the bottom bar', async ({ page }) => {
    test.skip((page.viewportSize()?.width ?? 0) >= 768, 'the phone project');
    const { entry } = await open(page);
    const bar = page.getByTestId('kit-gallery-topbar');
    const side = page.getByTestId('kit-gallery-app-shell-side');
    const bottom = page.getByTestId('kit-gallery-app-shell-bottom');
    expect(await bar.evaluate((el) => el.scrollWidth - el.clientWidth), 'nothing sticks out').toBeLessThanOrEqual(0);
    await expect(page.getByTestId('kit-gallery-search')).toBeHidden();
    await expect(entry.getByRole('button', { name: 'Search', exact: true })).toBeVisible();
    await expect(bar.getByText('Work')).toBeHidden();
    await expect(bar.getByTitle('Requests')).toBeVisible();
    await expect(bottom.getByRole('link', { name: 'Requests 12 waiting' })).toHaveAttribute('aria-current', 'page');
    await expectNoAxeFinding(page);
    for (const button of [page.getByTestId('kit-gallery-menu'), bottom.getByRole('button', { name: 'Menu' })]) {
      await button.click();
      await expect(side).toBeVisible();
      await page.keyboard.press('Escape');
      await expect(side).toBeHidden();
    }
    // A bar in a box keeps no room on the page around it.
    expect(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--kit-bottom-inset'))).toBe('');
  });
});
