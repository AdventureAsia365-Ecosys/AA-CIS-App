// tests/e2e/visual/kit-palette.spec.ts
// AA-1293 / AA-1294 — the kit CommandPalette and the list of shortcuts (gallery entry "command-palette") in a real
// browser: the visual job's per-PR run (a KIT_GALLERY=1 build, no session, no backend) at 1440 and 390:
//   - open: the box has the focus, actions then pages; typing finds, the arrows wrap, Enter opens; Escape closes, and the
//     focus is back on the button; Tab stays inside;
//   - a late answer to older words never shows; one failed or refused search is one line and the others stay;
//   - an action closes the palette first and keeps the focus it takes;
//   - the list of shortcuts and its switch, axe on both, nothing scrolls sideways;
//   - the shell of the entry is embedded: no key opens anything. The keys in a real shell: admin-routes/shortcuts.spec.ts.
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

const GALLERY = process.env.VISUAL_GALLERY === '1';
const PUBLIC = process.env.VISUAL_AUTH !== 'staff';
const SELFTEST = process.env.VISUAL_SELFTEST === '1';
const SLUGS = (process.env.VISUAL_SLUGS ?? 'all').trim();

async function open(page: Page) {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/kit-gallery', { waitUntil: 'load' });
  const opener = page.getByTestId('kit-gallery-palette-open');
  const dialog = page.getByTestId('kit-gallery-palette');
  await opener.scrollIntoViewIfNeeded();
  // A press opens it once React has hydrated.
  await expect(async () => {
    await opener.click({ timeout: 1_000 });
    await expect(dialog).toBeVisible({ timeout: 1_000 });
  }).toPass({ timeout: 15_000 });
  return {
    opener, dialog, box: page.getByTestId('kit-gallery-palette-box'), rows: page.getByTestId('kit-gallery-palette-row'),
    status: page.getByTestId('kit-gallery-palette-status'), done: page.getByTestId('kit-gallery-palette-done'),
    refusal: page.getByTestId('kit-gallery-palette-refusal'),
  };
}

async function expectNoAxeFinding(page: Page, selector: string) {
  const { violations } = await new AxeBuilder({ page }).include(selector).analyze();
  expect(violations.filter((v) => ['serious', 'critical'].includes(v.impact ?? '')).map((v) => v.id)).toEqual([]);
  const sideways = () => document.documentElement.scrollWidth - document.documentElement.clientWidth;
  expect(await page.evaluate(sideways), 'no sideways scroll').toBe(0);
}

test.describe('kit command palette', () => {
  test.skip(!GALLERY || !PUBLIC || SELFTEST, 'the kit gallery exists only in the per-PR gallery build');
  test.skip(SLUGS !== 'all' && !SLUGS.split(',').includes('kit-gallery'), 'the kit gallery is not in this run');

  test('keys: open, type, arrows, Enter; Escape gives the focus back', async ({ page }) => {
    const { opener, dialog, box, rows, status, done } = await open(page);
    await expect(box).toBeFocused();
    await expect(rows).toHaveText([/^New trip/, /^Write a trip note/, /^Keyboard shortcuts/, /^Trips/, /^Clients/]);
    await box.press('Tab');
    await expect(box, 'Tab stays inside').toBeFocused();

    await box.fill('lantern');
    await expect(rows).toHaveText([/^Lantern Valley Walk/, /^Lantern River/, /^Lantern House/]);
    await expect(status).toHaveText('3 results');
    const marked = () => box.getAttribute('aria-activedescendant');
    const idOf = (i: number) => rows.nth(i).getAttribute('id');
    expect(await marked()).toBe(await idOf(0));
    await box.press('ArrowUp');
    expect(await marked(), 'up from the first is the last').toBe(await idOf(2));
    await expect(rows.nth(2)).toHaveAttribute('aria-selected', 'true');
    await expectNoAxeFinding(page, '[data-testid="kit-gallery-palette"]');
    await box.press('Enter');
    await expect(dialog).toHaveCount(0);
    await expect(done).toHaveText('Last: Lantern House');
    await expect(opener).toBeFocused();

    await opener.click();
    await expect(box, 'every opening starts empty').toHaveValue('');
    await box.press('Escape');
    await expect(dialog).toHaveCount(0);
    await expect(opener).toBeFocused();
  });

  test('searching: too few letters, a late answer, a failed and a refused source', async ({ page }) => {
    const { box, rows, status, refusal } = await open(page);
    await box.fill('l');
    await expect(status).toHaveText('Type at least 2 letters.');
    await box.fill('la');
    await expect(status).toHaveText('Searching…');
    await page.waitForTimeout(400);   // the slow search of "la" is on its way
    await box.fill('misty');
    await expect(rows).toHaveText([/^Misty Ridge Cycle/]);
    await page.waitForTimeout(1_000);
    await expect(rows, 'the answer to "la" stays away').toHaveText([/^Misty Ridge Cycle/]);

    await box.fill('offline');
    await expect(refusal).toHaveText(/^Guides: the search did not work/);
    await box.fill('coral@');
    await expect(refusal).toHaveText('Type the whole e-mail address.');
    await box.fill('zzz');
    await expect(status).toHaveText('Nothing matches. Try other words.');
    await box.press('Enter');
    await expect(box, 'Enter without a row does nothing').toBeVisible();
  });

  test('an action closes the palette first and keeps the focus it takes', async ({ page }) => {
    const { opener, dialog, box, rows, done } = await open(page);
    await box.fill('add');
    await expect(rows).toHaveText([/^New trip/]);
    await rows.first().click();
    await expect(dialog).toHaveCount(0);
    await expect(done).toHaveText('Last: New trip');
    await expect(opener).toBeFocused();
    await opener.click();
    await box.fill('trip note');
    await box.press('Enter');
    await expect(dialog).toHaveCount(0);
    await expect(page.getByTestId('kit-gallery-palette-note')).toBeFocused();
  });

  test('the list of shortcuts opens from the palette, and its switch is kept', async ({ page }) => {
    const { opener, dialog, box } = await open(page);
    await box.fill('shortcuts');
    await box.press('Enter');
    await expect(dialog).toHaveCount(0);
    const list = page.getByTestId('kit-shortcuts');
    await expect(list.getByTestId('kit-shortcut')).toHaveText(['Next recordJ', 'Previous recordK', 'Fold or open the menu[', /^Save.+S$/]);
    const single = list.getByRole('switch', { name: 'Single-key shortcuts' });
    await expect(single).toBeFocused();
    await expectNoAxeFinding(page, '[data-testid="kit-shortcuts"]');
    await single.click();
    await expect(single).toHaveAttribute('aria-checked', 'false');
    await page.keyboard.press('Tab');
    await expect(list.getByRole('button', { name: 'Close' })).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(list).toHaveCount(0);
    await expect(opener).toBeFocused();
    await page.reload({ waitUntil: 'load' });
    await expect(async () => {
      await page.getByTestId('kit-gallery-shortcuts-open').click({ timeout: 1_000 });
      await expect(single).toHaveAttribute('aria-checked', 'false', { timeout: 1_000 });
    }).toPass({ timeout: 15_000 });
  });

  test('an embedded shell listens to no key', async ({ page }) => {
    const { opener, box, dialog, done } = await open(page);
    await box.press('Escape');
    await expect(opener).toBeFocused();
    for (const key of ['?', 'Control+k', 'j', '[']) await page.keyboard.press(key);
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(dialog).toHaveCount(0);
    await expect(done).toHaveText('Last: nothing yet');
  });
});
