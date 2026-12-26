// tests/e2e/visual/kit-record-layout.spec.ts
// S300 UI audit P2-13 (RecordLayout) — where the columns of a record page sit, on the kit gallery's record entries
// (core/KitGalleryRecord.tsx), in the visual job's per-PR run (a KIT_GALLERY=1 build, no session, no backend):
//   - 1440: facts | tab | side; with a wide tab the side sits under the facts;
//   - 1100: facts | tab with the side under the facts; a wide tab gets one column;
//   - 390: one column; the facts are folded into a short strip above the tabs ("Show all facts" opens them), so the
//     open tab starts on the first screen.
// Runs only where the gallery exists (VISUAL_GALLERY=1, public, not the self-test).
import { expect, test, type Locator, type Page } from '@playwright/test';

const GALLERY = process.env.VISUAL_GALLERY === '1';
const PUBLIC = process.env.VISUAL_AUTH !== 'staff';
const SELFTEST = process.env.VISUAL_SELFTEST === '1';
const SLUGS = (process.env.VISUAL_SLUGS ?? 'all').trim();

async function open(page: Page, width: number) {
  await page.setViewportSize({ width, height: 844 });
  await page.goto('/kit-gallery', { waitUntil: 'load' });
}

type Box = { x: number; y: number; width: number; height: number };
type Part = 'record' | 'facts' | 'tabs' | 'tab' | 'side';

/** Every part's box in one read, so a late layout shift of the page above never lands between two measurements. */
const boxes = (record: Locator): Promise<Record<Part, Box>> =>
  record.evaluate((el) => {
    const box = (e: Element) => {
      const { x, y, width, height } = e.getBoundingClientRect();
      return { x, y, width, height };
    };
    const part = (selector: string) => box(el.querySelector(selector)!);
    return {
      record: box(el),
      facts: part('[data-kit-record-part="facts"]'),
      tabs: part('[role="tablist"]'),
      tab: part('[role="tabpanel"]'),
      side: part('[data-kit-record-part="side"]'),
    };
  });

test('kit RecordLayout: columns by width, folded facts on a phone', async ({ page }) => {
  test.skip(!GALLERY || !PUBLIC || SELFTEST, 'the kit gallery exists only in the per-PR gallery build');
  test.skip(SLUGS !== 'all' && !SLUGS.split(',').includes('kit-gallery'), 'the kit gallery is not in this run');
  const normal = page.getByTestId('kit-gallery-record');
  const wide = page.getByTestId('kit-gallery-record-wide');

  await open(page, 1440);
  let b = await boxes(normal);
  expect(b.facts.x + b.facts.width).toBeLessThan(b.tab.x);
  expect(b.tab.x + b.tab.width).toBeLessThan(b.side.x);
  expect(b.side.y).toBe(b.facts.y);
  b = await boxes(wide);
  expect(b.side.x).toBe(b.facts.x);
  expect(b.side.y).toBeGreaterThan(b.facts.y);
  expect(b.tab.x).toBeGreaterThan(b.facts.x);

  await open(page, 1100);
  b = await boxes(normal);
  expect(b.side.x).toBe(b.facts.x);
  expect(b.tab.x).toBeGreaterThan(b.facts.x + b.facts.width);
  b = await boxes(wide);
  expect(b.tab.x).toBe(b.facts.x);

  await open(page, 390);
  b = await boxes(normal);
  expect(b.facts.y).toBeLessThan(b.tabs.y);
  expect(b.side.y).toBeGreaterThan(b.tab.y);
  expect(b.tab.y - b.record.y).toBeLessThan(422); // half of the 844 px screen
  const all = normal.locator('.aa-kit-record__facts');
  await expect(all).toBeHidden();
  await normal.getByRole('button', { name: 'Show all facts' }).click();
  await expect(all).toBeVisible();
  await expect(normal.getByRole('button', { name: 'Hide facts' })).toHaveAttribute('aria-expanded', 'true');
});
