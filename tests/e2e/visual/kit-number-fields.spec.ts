// tests/e2e/visual/kit-number-fields.spec.ts
// AA-1243 — the kit number, percentage, day-of-year and search fields in a real browser, on the kit gallery's
// "number-fields" entry, in the visual job's per-PR run (a KIT_GALLERY=1 build, no session, no backend) at 1440 and 390:
//   - the arrow keys and the buttons step inside the limits and keep the focus in the box; a click on the label too;
//   - a typed out-of-range number stays as typed and is marked invalid;
//   - a month and a day are one value: one part alone is marked, a shorter month clears the day, both cleared is empty;
//   - Escape clears the search and stops there, an empty box lets it through.
import { expect, test, type Page } from '@playwright/test';

const GALLERY = process.env.VISUAL_GALLERY === '1';
const PUBLIC = process.env.VISUAL_AUTH !== 'staff';
const SELFTEST = process.env.VISUAL_SELFTEST === '1';
const SLUGS = (process.env.VISUAL_SLUGS ?? 'all').trim();

async function open(page: Page) {
  await page.goto('/kit-gallery', { waitUntil: 'load' });
  const entry = page.locator('[data-kit-gallery="number-fields"]');
  await entry.scrollIntoViewIfNeeded();
  // Month names come with the first client render, so they also say the page takes input.
  await expect(entry.getByLabel('Month').first().locator('option', { hasText: 'February' })).toHaveCount(1);
  return entry;
}

test.describe('kit number, day and search fields', () => {
  test.skip(!GALLERY || !PUBLIC || SELFTEST, 'the kit gallery exists only in the per-PR gallery build');
  test.skip(SLUGS !== 'all' && !SLUGS.split(',').includes('kit-gallery'), 'the kit gallery is not in this run');

  test('the number box steps with keys and buttons and never changes what is typed', async ({ page }) => {
    const entry = await open(page);
    const box = entry.getByRole('spinbutton', { name: 'Free cancellation', exact: true }).first();
    const more = entry.getByRole('button', { name: 'Increase Free cancellation' }).first();
    await entry.getByText('Free cancellation', { exact: true }).first().click();
    await expect(box).toBeFocused();
    await expect(box).toHaveValue('14');
    await box.press('ArrowUp');
    await expect(box).toHaveValue('15');
    await box.press('ArrowDown');
    await more.click();
    await expect(box).toHaveValue('15');
    await expect(box).toBeFocused();
    await box.fill('89');
    await more.click();
    await expect(box).toHaveValue('90');
    await expect(more).toBeDisabled();
    await expect(box).toBeFocused();
    await box.fill('95');
    await box.blur();
    await expect(box).toHaveValue('95');
    await expect(box).toHaveAttribute('aria-invalid', 'true');
    await box.press('ArrowDown');
    await expect(box).toHaveValue('90');
    await expect(box).not.toHaveAttribute('aria-invalid', 'true');
    const percent = entry.getByRole('spinbutton', { name: 'Deposit', exact: true }).first();
    await percent.press('ArrowUp');
    await expect(percent).toHaveValue('13');
  });

  test('a month and a day are one value', async ({ page }) => {
    const entry = await open(page);
    const group = entry.getByRole('group', { name: 'High season starts' }).first();
    const month = group.getByLabel('Month');
    const day = group.getByLabel('Day');
    await expect(day.locator('option')).toHaveCount(30); // "Day" and 29 days
    await month.selectOption({ label: 'March' });
    await expect(day).toHaveValue('29');
    await day.selectOption('31');
    await month.selectOption({ label: 'April' });
    await expect(day).toHaveValue('');
    await expect(day).toHaveAttribute('aria-invalid', 'true');
    await expect(month).not.toHaveAttribute('aria-invalid', 'true');
    await day.selectOption('30');
    await expect(group.locator('[aria-invalid="true"]')).toHaveCount(0);
    await month.selectOption('');
    await expect(month).toHaveAttribute('aria-invalid', 'true');
    await day.selectOption('');
    await expect(group.locator('[aria-invalid="true"]')).toHaveCount(0);
    // A stored value that is no day is shown until another one is chosen.
    const bad = entry.getByRole('group', { name: 'High season starts' }).nth(1);
    await expect(bad.getByLabel('Month').locator('option:checked')).toHaveText('02-30 (not a day)');
    await bad.getByLabel('Month').selectOption({ label: 'May' });
    await bad.getByLabel('Day').selectOption('2');
    await expect(bad.locator('[aria-invalid="true"]')).toHaveCount(0);
    await expect(bad.getByText('not a day')).toHaveCount(0);
  });

  test('Escape clears the search and stops there; the clear button gives the focus back', async ({ page }) => {
    const entry = await open(page);
    await page.evaluate(() => {
      const w = window as unknown as { escapes: number };
      w.escapes = 0;
      window.addEventListener('keydown', (e) => { if (e.key === 'Escape') w.escapes += 1; });
    });
    const escapes = () => page.evaluate(() => (window as unknown as { escapes: number }).escapes);
    const box = entry.getByRole('searchbox', { name: 'Find a boat' }).first();
    await expect(box).toHaveValue('River Lantern');
    await box.press('Escape');
    await expect(box).toHaveValue('');
    expect(await escapes()).toBe(0);
    await box.press('Escape');
    expect(await escapes()).toBe(1);
    await box.fill('Lotus');
    await entry.getByRole('button', { name: 'Clear search' }).first().click();
    await expect(box).toHaveValue('');
    await expect(box).toBeFocused();
  });
});
