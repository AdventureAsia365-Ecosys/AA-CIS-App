// tests/e2e/visual/kit-combobox.spec.ts
// AA-1243 — the kit Combobox, as the TourPicker of the gallery's "tour-picker" entry, in a real browser: the visual job's
// per-PR run (a KIT_GALLERY=1 build, no session, no backend) at 1440 and 390:
//   - typing searches after a pause, the arrows wrap, Enter picks; changing the text after a pick forgets the pick;
//   - a late answer to older words never replaces a newer one; a failed search has Retry;
//   - Escape closes the list and not the drawer around it; a second Escape closes the drawer;
//   - a press picks and leaves the focus in the box, a press on the label does not open the list, no sideways scroll,
//     and the open list has no serious axe finding;
//   - the list of tours (entry "tour-list"): picks, duplicates, removing chips and where the focus goes.
// The demo search answers two letters after 900 ms, anything longer at once, and fails "offline" every other time.
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

const GALLERY = process.env.VISUAL_GALLERY === '1';
const PUBLIC = process.env.VISUAL_AUTH !== 'staff';
const SELFTEST = process.env.VISUAL_SELFTEST === '1';
const SLUGS = (process.env.VISUAL_SLUGS ?? 'all').trim();

async function open(page: Page) {
  await page.goto('/kit-gallery', { waitUntil: 'load' });
  await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {});
  const entry = page.locator('[data-kit-gallery="tour-picker"]');
  await entry.scrollIntoViewIfNeeded();
  const box = page.getByTestId('kit-gallery-tour-box');
  // The page takes input once a typed letter opens the list (React has hydrated).
  await expect(async () => {
    await box.fill('');
    await box.fill('x');
    await expect(page.getByTestId('kit-gallery-tour-status')).toHaveText('Type at least 2 letters.', { timeout: 500 });
  }).toPass({ timeout: 15_000 });
  await box.fill('');
  return {
    entry, box, options: page.getByTestId('kit-gallery-tour-option'), list: page.getByTestId('kit-gallery-tour-list'),
    status: page.getByTestId('kit-gallery-tour-status'), chosen: page.getByTestId('kit-gallery-tour-chosen'),
  };
}

test.describe('kit combobox and tour picker', () => {
  test.skip(!GALLERY || !PUBLIC || SELFTEST, 'the kit gallery exists only in the per-PR gallery build');
  test.skip(SLUGS !== 'all' && !SLUGS.split(',').includes('kit-gallery'), 'the kit gallery is not in this run');

  test('keys: the arrows wrap, Enter picks, and changed text forgets the pick', async ({ page }) => {
    const { box, options, list, status, chosen } = await open(page);
    await box.fill('lan');
    await expect(options).toHaveCount(4);
    await expect(status).toHaveText('4 results');
    await expect(box).toHaveAttribute('aria-expanded', 'true');
    const active = () => box.getAttribute('aria-activedescendant');
    const idOf = (i: number) => options.nth(i).getAttribute('id');
    expect(await active()).toBe(await idOf(0));
    await box.press('ArrowUp');
    expect(await active(), 'up from the first is the last').toBe(await idOf(3));
    await expect(options.nth(3)).toHaveAttribute('aria-selected', 'true');
    await box.press('ArrowDown');
    await box.press('ArrowDown');
    expect(await active()).toBe(await idOf(1));
    await box.press('Enter');
    await expect(list).toHaveCount(0);
    await expect(chosen).toHaveText('Chosen: lantern-river');
    await expect(box).toHaveValue(/^Lantern River by Boat/);
    await expect(box).toBeFocused();
    await expect(box).toHaveAttribute('aria-expanded', 'false');
    await box.press('End');
    await box.press('Backspace');
    await expect(chosen, 'the box no longer names the tour').toHaveText('Chosen: nothing');
    await expect(options).toHaveCount(1);
    // Leaving the box closes the list and keeps the text.
    await box.press('Tab');
    await expect(list).toHaveCount(0);
    // The arrows open it again, from the text that is there.
    await box.press('ArrowDown');
    await expect(options).toHaveCount(1);
  });

  test('a late answer to older words is dropped', async ({ page }) => {
    const { box, options, status } = await open(page);
    await box.fill('la');   // 4 tours, 900 ms after the search starts
    await page.waitForTimeout(450);   // the pause is over: that search is on its way
    await expect(status).toHaveText('Searching…');
    await box.fill('misty');
    await expect(options).toHaveCount(1);
    await expect(options).toContainText('Misty Ridge Cycle');
    await page.waitForTimeout(1_000);
    await expect(options).toHaveCount(1);
    await expect(options).toContainText('Misty Ridge Cycle');
  });

  test('no result and a failed search are said in the list; Retry searches again', async ({ page }) => {
    const { entry, box, status } = await open(page);
    await box.fill('zzz');
    await expect(status).toHaveText('Nothing matches. Try other words.');
    await expect(box).toHaveAttribute('aria-expanded', 'false');
    await box.fill('offline');
    await expect(status).toHaveText('The search did not work.');
    const retry = entry.getByRole('button', { name: 'Retry' });
    await box.press('Tab');
    await expect(retry, 'the keyboard reaches Retry').toBeFocused();
    await page.keyboard.press('Enter');
    await expect(status).toHaveText('Nothing matches. Try other words.');
    await expect(box).toBeFocused();
    await box.fill('offline ');
    await expect(status).toHaveText('The search did not work.');
    await box.press('Enter');
    await expect(status).toHaveText('Nothing matches. Try other words.');
  });

  test('a press picks; the label and a picked name do not open the list; nothing overflows', async ({ page }) => {
    const { entry, box, options, list, chosen } = await open(page);
    await box.blur();
    await entry.getByText('Tour', { exact: true }).first().click();
    await expect(box).toBeFocused();
    await expect(list).toHaveCount(0);
    await box.fill('lan');
    await expect(options).toHaveCount(4);
    const room = await page.evaluate(() => {
      const panel = document.querySelector('[data-kit-combobox-panel]') as HTMLElement;
      return {
        sideways: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        inside: panel.scrollWidth - panel.clientWidth, height: panel.offsetHeight, most: Math.min(320, window.innerHeight / 2),
      };
    });
    expect(room.sideways).toBeLessThanOrEqual(0);
    expect(room.inside).toBeLessThanOrEqual(0);
    expect(room.height).toBeLessThanOrEqual(room.most);
    const { violations } = await new AxeBuilder({ page }).include('[data-kit-gallery="tour-picker"]').analyze();
    expect(violations.filter((v) => ['serious', 'critical'].includes(v.impact ?? '')).map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
    await options.nth(2).click();
    await expect(chosen).toHaveText('Chosen: island-lanes');
    await expect(box).toBeFocused();
    await expect(list, 'the press does not open the list again').toHaveCount(0);
    await box.click();   // selects the name, so the next letters replace it
    await page.keyboard.type('tea');
    await expect(box).toHaveValue('tea');
    await expect(options).toHaveCount(1);
  });

  test('Escape closes the list, then the drawer', async ({ page }) => {
    const { entry } = await open(page);
    await entry.getByRole('button', { name: 'Open in a drawer' }).click();
    const drawer = page.getByTestId('kit-gallery-tour-drawer');
    const box = drawer.getByRole('combobox', { name: 'Tour' });
    await box.fill('lan');
    await expect(drawer.getByRole('option')).toHaveCount(4);
    await box.press('Escape');
    await expect(drawer.getByRole('option')).toHaveCount(0);
    await expect(drawer).toBeVisible();
    await expect(box).toBeFocused();
    await expect(box).toHaveValue('lan');
    await box.press('Escape');
    await expect(drawer).toBeHidden();
  });

  test('a list of tours: a pick empties the box, a chip takes its tour off and hands the focus on', async ({ page }) => {
    await open(page);
    const box = page.getByTestId('kit-gallery-list-box');
    const options = page.getByTestId('kit-gallery-list-option');
    const chips = page.getByTestId('kit-gallery-list-chips').getByRole('button');
    await expect(chips).toHaveCount(3);
    await box.fill('tea');
    await expect(options).toHaveCount(1);
    await box.press('Enter');
    await expect(box).toHaveValue('');
    await expect(box).toBeFocused();
    await expect(chips).toHaveCount(4);
    await box.fill('tea');
    await expect(options).toHaveCount(1);
    await box.press('Enter');
    await expect(chips, 'a tour is on the list once').toHaveCount(4);
    await chips.nth(1).focus();
    await page.keyboard.press('Enter');
    await expect(chips).toHaveText([/^Lantern Valley/, /^00000000/, 'Highland Tea']);
    await expect(chips.nth(1)).toBeFocused();
    for (const left of [2, 1]) {
      await chips.last().click();
      await expect(chips).toHaveCount(left);
      await expect(chips.last()).toBeFocused();
    }
    await chips.last().press('Enter');
    await expect(chips).toHaveCount(0);
    await expect(box).toBeFocused();
    const { violations } = await new AxeBuilder({ page }).include('[data-kit-gallery="tour-list"]').analyze();
    expect(violations.filter((v) => ['serious', 'critical'].includes(v.impact ?? '')).map((v) => v.id)).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  });
});
