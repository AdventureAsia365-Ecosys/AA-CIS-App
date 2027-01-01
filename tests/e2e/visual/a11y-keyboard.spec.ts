// tests/e2e/visual/a11y-keyboard.spec.ts
// AA-1131 (S283 UI audit, batch K1) — the keyboard half of the kit fixes, on the kit gallery's "Table and drawer" entry
// (core/KitGallery.tsx TableDemo), in the visual job's per-PR run (a KIT_GALLERY=1 build, no session, no backend) at
// 1440 and 390 (390 is the DataTable's phone card mode: the card is the keyboard target there):
//   - the page-size select is named "Rows per page";
//   - Tab reaches a row (tabindex 0) and it shows a focus ring; Enter opens the row's Drawer;
//   - the Drawer is a dialog named by its title, the focus starts inside it (the note field, initialFocusRef);
//   - Tab and Shift+Tab never leave it (more presses than it has controls);
//   - Escape closes it and the focus is back on the row that opened it.
// AA-1243, entries "table-selection" and "filterbar": Enter on a header sorts and keeps the focus, Shift+Enter adds a
// second sort (1440); "Select all" ticks every card (390); two filter changes in one go both count, and a click back
// to the value still in the URL is not dropped.
// Screenshots (tests/e2e/results/visual/shots/a11y-*.png): the focused row and the open drawer, the evidence the issue
// asks for. Runs only where the gallery exists (VISUAL_GALLERY=1, public, not the self-test).
import path from 'path';
import { expect, test, type Page } from '@playwright/test';

const GALLERY = process.env.VISUAL_GALLERY === '1';
const PUBLIC = process.env.VISUAL_AUTH !== 'staff';
const SELFTEST = process.env.VISUAL_SELFTEST === '1';
const SLUGS = (process.env.VISUAL_SLUGS ?? 'all').trim();
const SHOT_DIR = 'tests/e2e/results/visual/shots';

test('kit table rows and drawer work from the keyboard', async ({ page }, info) => {
  test.skip(!GALLERY || !PUBLIC || SELFTEST, 'the kit gallery exists only in the per-PR gallery build');
  test.skip(SLUGS !== 'all' && !SLUGS.split(',').includes('kit-gallery'), 'the kit gallery is not in this run');
  const viewport = info.project.name.replace(/^visual-(staff-)?/, '');
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/kit-gallery', { waitUntil: 'load' });
  const entry = page.locator('[data-kit-gallery="table"]');
  await entry.scrollIntoViewIfNeeded();

  await expect(entry.getByRole('combobox', { name: 'Rows per page' })).toBeVisible();

  // Tab into the table from the entry's title: the toolbar's Columns button comes first, then the first row.
  const firstRow = entry.locator('[data-kit-row-open]').first();
  await expect(firstRow).toHaveAttribute('tabindex', '0');
  await entry.evaluate((el) => {
    const title = el.firstElementChild as HTMLElement | null;
    title?.setAttribute('tabindex', '-1');
    title?.focus();
  });
  let reached = false;
  for (let i = 0; i < 6 && !reached; i += 1) {
    await page.keyboard.press('Tab');
    reached = await firstRow.evaluate((el) => el === document.activeElement);
  }
  expect(reached, 'Tab reaches the first row within a few presses').toBe(true);
  const ring = await firstRow.evaluate((el) => getComputedStyle(el).outlineStyle);
  expect(ring, 'the focused row shows the kit focus ring').toBe('solid');
  await page.screenshot({ path: path.join(SHOT_DIR, `a11y-row-focus__${viewport}.png`) });

  await page.keyboard.press('Enter');
  const dialog = page.getByRole('dialog', { name: 'Lantern Valley Walk' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('textbox', { name: 'Note for the operator' })).toBeFocused();
  // The slide-in animation (0.18 s) ends before the capture.
  await dialog.evaluate((el) => Promise.all(el.getAnimations().map((a) => a.finished)));
  await page.screenshot({ path: path.join(SHOT_DIR, `a11y-drawer-open__${viewport}.png`) });

  const inside = () => page.evaluate(() => !!document.activeElement?.closest('[role="dialog"]'));
  for (let i = 0; i < 6; i += 1) {
    await page.keyboard.press('Tab');
    expect(await inside(), `Tab ${i + 1} stays in the drawer`).toBe(true);
  }
  for (let i = 0; i < 6; i += 1) {
    await page.keyboard.press('Shift+Tab');
    expect(await inside(), `Shift+Tab ${i + 1} stays in the drawer`).toBe(true);
  }

  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
  await expect(firstRow).toBeFocused();
});

async function openEntry(page: Page, id: string) {
  test.skip(!GALLERY || !PUBLIC || SELFTEST, 'the kit gallery exists only in the per-PR gallery build');
  test.skip(SLUGS !== 'all' && !SLUGS.split(',').includes('kit-gallery'), 'the kit gallery is not in this run');
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/kit-gallery', { waitUntil: 'load' });
  const entry = page.locator(`[data-kit-gallery="${id}"]`);
  await entry.scrollIntoViewIfNeeded();
  // A click before React has the entry does nothing, and "load" does not wait for that: the shell's own marker first, then
  // the entry's control, which may sit in a Suspense part that hydrates later.
  await expect(page.getByTestId('kit-gallery-app-shell-side')).toHaveAttribute('data-hydrated', 'true', { timeout: 15_000 });
  await expect.poll(() => entry.locator('button, input, [role="radio"]').first()
    .evaluate((el) => Object.keys(el).some((k) => k.startsWith('__reactProps'))), { timeout: 15_000 }).toBe(true);
  return entry;
}

test('kit table headers sort from the keyboard; on a phone "Select all" ticks every card', async ({ page }, info) => {
  const entry = await openEntry(page, 'table-selection');
  const rows = entry.locator('[data-kit-row]');
  await expect(rows).toHaveCount(5);

  if (info.project.name.endsWith('390')) {
    const all = entry.getByRole('checkbox', { name: 'Select all (5)' });
    expect(await all.evaluate((el: HTMLInputElement) => el.indeterminate), 'one card is ticked').toBe(true);
    expect((await entry.getByTestId('kit-datatable-select-all').boundingBox())?.height).toBeGreaterThanOrEqual(44);
    await all.check();
    await expect(rows.locator('input:checked')).toHaveCount(5);
    await expect(entry.getByText('5 selected')).toBeVisible();
    await all.uncheck();
    await expect(rows.locator('input:checked')).toHaveCount(0);
    return;
  }

  const trip = entry.getByRole('columnheader', { name: 'Trip' });
  const status = entry.getByRole('columnheader', { name: 'Status' });
  await entry.getByRole('checkbox', { name: 'Select all' }).focus();
  await page.keyboard.press('Tab');
  await expect(trip.getByRole('button')).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(trip).toHaveAttribute('aria-sort', 'ascending');
  await expect(trip.getByRole('button')).toBeFocused();
  await expect(rows.first()).toContainText('Coral Bay Kayak');
  await status.getByRole('button').focus();
  await page.keyboard.press('Shift+Enter');
  await expect(status).toHaveAttribute('aria-sort', 'ascending');
  await expect(trip, 'Shift adds a second sort').toHaveAttribute('aria-sort', 'ascending');
  // A click beside the words still sorts, once.
  await trip.click({ position: { x: 3, y: 3 } });
  await expect(trip).toHaveAttribute('aria-sort', 'descending');
  await expect(status).not.toHaveAttribute('aria-sort');
});

test('kit filters: quick changes in one go all count', async ({ page }, info) => {
  const entry = await openEntry(page, 'filterbar');
  test.skip(info.project.name.endsWith('390'), 'the controls are in the phone sheet');
  const week = entry.getByRole('radio', { name: 'This week' });
  const any = entry.getByRole('radio', { name: 'Any time' });

  // Two clicks one task apart, before the router has moved the URL: the second, back to the URL's own value, counts.
  const quick = (names: string[]) => entry.evaluate(async (el, labels) => {
    const checked: (string | null)[] = [];
    for (const label of labels) {
      const radio = [...el.querySelectorAll<HTMLElement>('[role="radio"]')].find((r) => r.textContent === label);
      radio?.click();
      await new Promise((done) => setTimeout(done, 0));
      checked.push(el.querySelector('[role="radio"][aria-checked="true"]')?.textContent ?? null);
    }
    return checked;
  }, names);
  expect(await quick(['This week', 'Any time']), 'each click shows at once').toEqual(['This week', 'Any time']);
  await page.waitForTimeout(1000); // the router has settled: neither write may come back
  await expect(any).toBeChecked();
  expect(new URL(page.url()).searchParams.get('kg_when')).toBeNull();

  // Two different keys: the second builds on the first.
  await quick(['This week']);
  await entry.getByRole('combobox', { name: 'Status' }).selectOption('open');
  await expect(page).toHaveURL(/kg_when=week/);
  await expect(page).toHaveURL(/kg_status=open/);

  // The search box keeps a trailing space while its own write comes back.
  const box = entry.getByPlaceholder('Search by name or code');
  await box.pressSequentially('lantern ');
  await expect(page).toHaveURL(/kg_q=lantern(&|$)/);
  await expect(box).toHaveValue('lantern ');
  await expect(week).toBeChecked();
});
