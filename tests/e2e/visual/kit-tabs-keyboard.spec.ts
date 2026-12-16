// tests/e2e/visual/kit-tabs-keyboard.spec.ts
// S300 UI audit P2-04 (Tabs v2) — the keyboard and the "More" list of the kit Tabs, on the kit gallery's "Tabs v2" entry
// (core/KitGalleryNav.tsx), in the visual job's per-PR run (a KIT_GALLERY=1 build, no session, no backend) at 1440 and
// 390:
//   - the track strip is a tablist of the visible tabs only (the "More" button sits beside it, not in it);
//   - ArrowRight on the active tab moves the focus and the selection to the next tab;
//   - "More" opens its list with the focus on the first entry, ArrowDown moves inside it, Escape closes it and gives the
//     focus back to the button; Tab past the last entry closes it (the focus left it) and a later ArrowDown no longer
//     pulls the focus back into it; a scroll that moves the button closes it too (a fixed list would come loose);
//     picking an entry selects that tab and the button then names it ("More: History");
//   - the links strip is a <nav> of links with exactly one aria-current="page".
// Runs only where the gallery exists (VISUAL_GALLERY=1, public, not the self-test).
import { expect, test } from '@playwright/test';

const GALLERY = process.env.VISUAL_GALLERY === '1';
const PUBLIC = process.env.VISUAL_AUTH !== 'staff';
const SELFTEST = process.env.VISUAL_SELFTEST === '1';
const SLUGS = (process.env.VISUAL_SLUGS ?? 'all').trim();

test('kit Tabs v2: arrow keys, the More list and the link strip', async ({ page }) => {
  test.skip(!GALLERY || !PUBLIC || SELFTEST, 'the kit gallery exists only in the per-PR gallery build');
  test.skip(SLUGS !== 'all' && !SLUGS.split(',').includes('kit-gallery'), 'the kit gallery is not in this run');
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/kit-gallery', { waitUntil: 'load' });
  const entry = page.locator('[data-kit-gallery="tabs-v2"]');
  await entry.scrollIntoViewIfNeeded();

  const track = entry.locator('[data-kit-gallery-state="tabs-more-open"]');
  const list = track.getByRole('tablist', { name: 'Demo sections' });
  await expect(list.getByRole('tab')).toHaveCount(4);
  await expect(list.locator('[data-kit-tabs-more]')).toHaveCount(0);

  // Arrow keys: from the active tab (Coverage) to the next one.
  const coverage = list.getByRole('tab', { name: 'Coverage' });
  await coverage.focus();
  await page.keyboard.press('ArrowRight');
  const validity = list.getByRole('tab', { name: 'Content validity' });
  await expect(validity).toBeFocused();
  await expect(validity).toHaveAttribute('aria-selected', 'true');

  // The More list: open, move, close with Escape (the focus goes back), then pick.
  const more = track.locator('[data-kit-tabs-more] > button');
  await expect(more).toHaveAttribute('aria-expanded', 'false');
  await more.click();
  await expect(more).toHaveAttribute('aria-expanded', 'true');
  const items = track.locator('[data-kit-tabmore-item]');
  await expect(items.first()).toBeFocused();
  await page.keyboard.press('ArrowDown');
  await expect(items.nth(1)).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(more).toHaveAttribute('aria-expanded', 'false');
  await expect(more).toBeFocused();

  // Tab out of the list: it closes, and ArrowDown outside it is the page's again (the focus stays put).
  await more.click();
  await expect(more).toHaveAttribute('aria-expanded', 'true');
  await items.last().focus();
  await page.keyboard.press('Tab');
  await expect(more).toHaveAttribute('aria-expanded', 'false');
  await expect(items).toHaveCount(0);
  const outside = await page.evaluate(() => document.activeElement?.outerHTML ?? '');
  await page.keyboard.press('ArrowDown');
  expect(await page.evaluate(() => document.activeElement?.outerHTML ?? '')).toBe(outside);

  // That ArrowDown can also scroll the page after the key press resolved, and a scroll closes an open list. Wait until
  // the button has stood still for 300 ms before the next open. Likely cause of one red merge queue run (PR 1914, S314);
  // not reproduced in 60 local runs.
  await more.evaluate((el) => new Promise<void>((resolve) => {
    let top = el.getBoundingClientRect().top;
    let since = performance.now();
    const step = (now: number) => {
      const next = el.getBoundingClientRect().top;
      if (next !== top) { top = next; since = now; }
      if (now - since >= 300) resolve(); else requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }));

  // A scroll that moves the button closes an open list.
  await more.click();
  await expect(more).toHaveAttribute('aria-expanded', 'true');
  // A real scroll of the box that scrolls the gallery (the admin frame, or the document), by 40px whichever way it can.
  await more.evaluate((el) => {
    let box: HTMLElement | null = el.parentElement;
    while (box && !(box.scrollHeight > box.clientHeight && /auto|scroll/.test(getComputedStyle(box).overflowY))) {
      box = box.parentElement;
    }
    const scroller = box ?? (document.scrollingElement as HTMLElement);
    scroller.scrollTop += scroller.scrollTop > 0 ? -40 : 40;
  });
  await expect(more).toHaveAttribute('aria-expanded', 'false');

  await more.click();
  await track.getByRole('button', { name: 'History', exact: true }).click();
  await expect(more).toHaveText(/More: History/);
  await expect(list.locator('[aria-selected="true"]')).toHaveCount(0);

  // The link strip.
  const nav = entry.getByRole('navigation', { name: 'Demo pages' });
  await expect(nav.getByRole('link')).toHaveCount(4);
  await expect(nav.locator('[aria-current="page"]')).toHaveCount(1);
  await expect(nav.locator('[aria-current="page"]')).toHaveText('Coverage');
});
