// tests/e2e/visual/kit-settings.spec.ts
// AA-1238 — the kit settings page (core/SettingsPage.tsx, core/useKitForm.ts) in a real browser, on the kit gallery's
// "settings-page" entry, in the visual job's per-PR run (a KIT_GALLERY=1 build, no session, no backend) at 1440 and 390:
//   - a field is checked when it is left; a Save with an error sends nothing and focuses the first invalid field;
//   - a refusal from the server shows at its own field and takes the focus;
//   - one Save for both sections, only while something changed; Discard and a save take the footer away and put the
//     focus back in the section;
//   - the footer never lies over the focused field or message, also when it appears while the person types at the
//     window's edge and when it grows;
//   - a call that breaks is said in its section, keeps what was typed, and the other section is still sent;
//   - a read-only session has no footer and Enter saves nothing;
//   - leaving by a link asks once; staying keeps the values, and nothing asks after a save.
import { expect, test, type Locator, type Page } from '@playwright/test';

const GALLERY = process.env.VISUAL_GALLERY === '1';
const PUBLIC = process.env.VISUAL_AUTH !== 'staff';
const SELFTEST = process.env.VISUAL_SELFTEST === '1';
const SLUGS = (process.env.VISUAL_SLUGS ?? 'all').trim();

async function open(page: Page, query = '') {
  await page.goto(`/kit-gallery${query}`, { waitUntil: 'load' });
  await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {});
  // The page frame scrolls inside itself, as in the app shell. On this shell-less page it is as tall as its content, so a
  // sticky footer has nothing to stick to and every "not covered" check below would pass whatever the kit does.
  await page.addStyleTag({ content: '.aa-admin-main { height: 100vh; }' });
  const demo = page.getByTestId('kit-gallery-settings');
  await demo.scrollIntoViewIfNeeded();
  return {
    demo, name: demo.locator('[name="name"]'), code: demo.locator('[name="code"]'), weekly: demo.locator('[name="weekly"]'),
    footer: page.getByTestId('kit-settings-footer'), save: page.getByTestId('kit-settings-save'),
  };
}

test.describe('kit settings page and form hook', () => {
  test.skip(!GALLERY || !PUBLIC || SELFTEST, 'the kit gallery exists only in the per-PR gallery build');
  test.skip(SLUGS !== 'all' && !SLUGS.split(',').includes('kit-gallery'), 'the kit gallery is not in this run');

  test('errors show at their field and the first one takes the focus', async ({ page }) => {
    const { demo, name, code, footer, save } = await open(page);
    await expect(footer).toHaveCount(0);
    await code.fill('');
    await expect(demo.getByText('Enter a short code.')).toHaveCount(0);
    await code.blur();
    await expect(demo.getByText('Enter a short code.')).toBeVisible();
    await name.fill('');
    await save.click();
    await expect(name).toBeFocused();
    await expect(name).toHaveAttribute('aria-invalid', 'true');
    await name.fill('Riverside Travel');
    await code.fill('TAKEN');
    await code.press('Enter');
    await expect(demo.getByText('Another agency uses this code.')).toBeVisible();
    await expect(code).toBeFocused();
    await expect(footer).toContainText('Not everything was saved');
  });

  test('one Save for both sections, and Discard', async ({ page }) => {
    const { demo, name, weekly, footer, save } = await open(page);
    await name.fill('Lotus Travel');
    await weekly.uncheck();
    await expect(save).toHaveCount(1);
    await save.click();
    await expect(footer).toHaveCount(0);
    await expect(demo.getByText('Saved.')).toHaveCount(2);
    await expect(weekly, 'a mouse press leaves the focus in the field').toBeFocused();
    await name.fill('Something else');
    await page.getByTestId('kit-settings-discard').press('Enter');
    await expect(name).toHaveValue('Lotus Travel');
    await expect(footer).toHaveCount(0);
    await expect(demo.locator('form').first(), 'the pressed button is gone: the focus is in its section').toBeFocused();
  });

  test('the footer never covers the focused field', async ({ page }) => {
    const { name, footer } = await open(page);
    // The field at the very bottom of the window, then a first letter: the footer appears under it, not over it.
    await name.evaluate((el) => el.scrollIntoView({ block: 'end' }));
    await name.focus();
    await page.keyboard.type('x');
    await expect(footer).toBeVisible();
    const [field, bar] = [await name.boundingBox(), await footer.boundingBox()];
    expect(field!.y + field!.height, 'the field ends above the footer').toBeLessThanOrEqual(bar!.y);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no sideways scroll').toBe(true);
  });

  /** The gap between an element's end and the footer's start (negative: covered). */
  const gapToFooter = (el: Locator, footer: Locator) => async () => {
    const [box, bar] = [await el.boundingBox(), await footer.boundingBox()];
    return bar!.y - (box!.y + box!.height);
  };

  test('a message that takes the focus ends above the footer', async ({ page }) => {
    const { demo, code, footer } = await open(page);
    await code.fill('DOWN');
    await code.evaluate((el) => el.scrollIntoView({ block: 'end' })); // the message comes right under it
    await code.press('Enter');
    const message = demo.locator('[data-kit-form-message]');
    await expect(message).toHaveText('Could not save this section.');
    await expect(message).toBeFocused();
    await expect(footer).toContainText('Not everything was saved');
    await expect.poll(gapToFooter(message, footer), 'the message is clear of the footer').toBeGreaterThanOrEqual(0);
  });

  test('a footer that grows does not cover the focused field', async ({ page }) => {
    const { name, footer } = await open(page);
    await name.fill('Lotus Travel');
    await name.evaluate((el) => el.scrollIntoView({ block: 'end' }));
    expect(await gapToFooter(name, footer)(), 'the field starts just above the footer').toBeLessThan(60);
    // As a text that wraps does: taller, with no focus move and no window resize.
    await footer.evaluate((el) => { el.style.minHeight = `${el.offsetHeight + 80}px`; });
    await expect.poll(gapToFooter(name, footer), 'the field is clear of the taller footer').toBeGreaterThanOrEqual(0);
    await expect(name).toBeFocused();
  });

  test('a call that breaks is said, keeps what was typed, and the other section is still saved', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(e.message)); // an unhandled rejection too
    const { demo, code, weekly, footer, save } = await open(page);
    await code.fill('BREAK');
    await weekly.uncheck();
    await save.click();
    await expect(demo.getByRole('alert')).toHaveText('Could not save. What you typed is still here. Try again.');
    await expect(demo.getByText('Saved.', { exact: true })).toHaveCount(1);
    await expect(footer).toContainText('Not everything was saved');
    await expect(code).toHaveValue('BREAK');
    await expect(save).toBeEnabled();
    expect(errors).toEqual([]);
    await code.fill('RIVER-02');
    await save.click();
    await expect(footer).toHaveCount(0);
  });

  test('a read-only session has no footer and Enter saves nothing', async ({ page }) => {
    const { demo, name, code, footer } = await open(page, '?readonly=1');
    await name.fill('Lotus Travel');
    await code.fill('LOTUS-1');
    await code.press('Enter');
    await expect(demo.getByText('You have unsaved changes')).toHaveCount(1); // the hidden status line: still unsaved
    await page.waitForTimeout(300);
    await expect(demo.locator('[data-kit-form-message]')).toHaveCount(0);
    await expect(footer).toHaveCount(0);
  });

  test('leaving with unsaved changes asks; nothing asks after a save', async ({ page }) => {
    const { name, save } = await open(page);
    await page.evaluate(() => {
      const link = document.createElement('a');
      link.href = '/?left';
      link.textContent = 'Elsewhere';
      link.dataset.testid = 'elsewhere';
      link.style.cssText = 'position:fixed;top:0;left:0;z-index:99999';
      link.addEventListener('click', (e) => {
        e.preventDefault();
        document.body.dataset.left = 'yes';
      });
      document.body.append(link);
    });
    const ask = page.getByTestId('kit-leave-confirm');
    await name.fill('Lotus Travel');
    await page.getByTestId('elsewhere').click();
    await expect(ask).toBeVisible();
    await ask.getByRole('button', { name: 'Stay on this page' }).click();
    await expect(name).toHaveValue('Lotus Travel');
    expect(await page.evaluate(() => document.body.dataset.left)).toBeUndefined();
    await save.click();
    await expect(page.getByTestId('kit-settings-footer')).toHaveCount(0);
    await page.getByTestId('elsewhere').click();
    await expect(ask).toHaveCount(0);
    expect(await page.evaluate(() => document.body.dataset.left)).toBe('yes');
  });
});
