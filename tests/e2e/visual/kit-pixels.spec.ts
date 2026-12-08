// tests/e2e/visual/kit-pixels.spec.ts
// AA-1229 (root ADR 0016 decision 9, UI audit P1-06) — the pixel baselines of the kit gallery. Every gallery entry
// (`[data-kit-gallery]` of core/KitGallery.tsx, read from the page, so a new entry needs a baseline the day it lands)
// and every opened state (STATES: menu, confirm dialogs, toasts) at 1440 x 900, light and dark, is compared with its
// committed PNG in tests/e2e/visual/kit-baselines/ (`toHaveScreenshot`, PIXELS below). A kit change that moves a
// picture is red until its author runs the explicit update command and commits the new PNGs, so the reviewer sees the
// change as an image diff in the pull request (docs/context/kit-pixel-baselines.md).
//
// Run it only through tests/e2e/visual/kit-pixels.sh (check: `--update-snapshots=none`; update: `--update-snapshots=changed`):
// it renders inside the pinned mcr.microsoft.com/playwright image, so fonts, Chromium and anti-aliasing are the same on
// every machine and in CI. Without KIT_PIXELS=1 (set by the script) the spec skips itself, so a plain `playwright test`
// on a laptop never writes or compares a baseline.
//
// Guards of the gate itself:
//   - a baseline whose entry or state no longer exists is stale: red in check mode, deleted in update mode;
//   - SELF-TEST (check mode only): a planted style change on the buttons entry must fail the comparison (`test.fail`),
//     which proves the threshold catches a small kit change; a self-test that passes is red.
import fs from 'fs';
import path from 'path';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { growViewportToContent } from '../smoke/smoke-helpers';

const ENABLED = process.env.KIT_PIXELS === '1';
const THEMES = ['light', 'dark'] as const;
type Theme = (typeof THEMES)[number];
const WIDTH = 1440;
const BASELINE_DIR = path.join(__dirname, 'kit-baselines');

/** The comparison. threshold = the per-pixel colour distance (YIQ, 0..1) under which two pixels count as equal;
 *  maxDiffPixels = how many pixels may differ. Both small: the render is deterministic inside the pinned image, so any
 *  real kit change (a token, a radius, a spacing) moves far more than 25 pixels or more than 0.05 of colour. */
const PIXELS = { animations: 'disabled', caret: 'hide', scale: 'css', threshold: 0.05, maxDiffPixels: 25 } as const;

/** The opened states the gallery shows only after a click. Each loads a fresh page (a busy dialog cannot be closed). */
const STATES: { id: string; open: (page: Page) => Promise<void>; target: (page: Page) => Locator }[] = [
  {
    id: 'rowmenu-open',
    open: async (page) => page.locator('[data-testid="kit-gallery-rowmenu"] button').click(),
    target: (page) => page.locator('[data-testid="kit-gallery-rowmenu"] [role="menu"]'),
  },
  {
    id: 'confirm-plain',
    open: async (page) => page.locator('[data-kit-gallery="confirm"]').getByRole('button', { name: 'Open confirm' }).click(),
    target: (page) => page.locator('[data-kit-modal="box"]'),
  },
  {
    id: 'confirm-reason',
    open: async (page) =>
      page.locator('[data-kit-gallery="confirm"]').getByRole('button', { name: 'Open with a reason' }).click(),
    target: (page) => page.locator('[data-kit-modal="box"]'),
  },
  {
    id: 'confirm-busy-error',
    open: async (page) =>
      page.locator('[data-kit-gallery="confirm"]').getByRole('button', { name: 'Open busy with an error' }).click(),
    target: (page) => page.locator('[data-kit-modal="box"]'),
  },
  {
    id: 'toast-success',
    open: async (page) => page.locator('[data-kit-gallery="toast"]').getByRole('button', { name: 'Success toast' }).click(),
    target: (page) => page.locator('[data-kit-toast="success"]'),
  },
  {
    id: 'toast-error',
    open: async (page) => page.locator('[data-kit-gallery="toast"]').getByRole('button', { name: 'Error toast' }).click(),
    target: (page) => page.locator('[data-kit-toast="error"]'),
  },
];

// Playwright turns every run of non-alphanumerics in a snapshot name into one '-', so the names use '-' only.
const entryName = (id: string, theme: Theme) => `entry-${id}-${WIDTH}-${theme}.png`;
const stateName = (id: string, theme: Theme) => `state-${id}-${WIDTH}-${theme}.png`;

/** The gallery in one theme, set before the first paint (the app's storage key + the emulated colour scheme), with
 *  the fonts loaded. Every wait has its own ceiling (lesson S220). */
async function openGallery(page: Page, theme: Theme): Promise<void> {
  await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
  await page.addInitScript((t) => {
    try {
      window.localStorage.setItem('cis_theme', t);
    } catch {
      /* storage blocked: the emulated colour scheme gives the same theme */
    }
  }, theme);
  const res = await page.goto('/kit-gallery', { waitUntil: 'load' });
  expect(res?.status(), 'the gallery answers (a KIT_GALLERY=1 server)').toBe(200);
  await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {});
  await page.evaluate(() => document.fonts.ready.then(() => true));
  await expect(page.getByTestId('kit-gallery')).toBeVisible({ timeout: 15_000 });
  expect(await page.evaluate(() => document.documentElement.getAttribute('data-theme')), 'theme applied').toBe(theme);
  // The mouse rests in the top-left corner, over no control, so no capture shows a hover state.
  await page.mouse.move(0, 0);
}

async function entryIds(page: Page): Promise<string[]> {
  return page.locator('[data-kit-gallery]').evaluateAll((els) => els.map((e) => e.getAttribute('data-kit-gallery') ?? ''));
}

test.describe('kit gallery pixel baselines', () => {
  test.skip(!ENABLED, 'run through tests/e2e/visual/kit-pixels.sh (KIT_PIXELS=1, the pinned Playwright image)');

  for (const theme of THEMES) {
    test(`every gallery entry matches its baseline (${theme})`, async ({ page }) => {
      await openGallery(page, theme);
      // The admin document never scrolls (its frame does): grow the viewport to the content so every entry is
      // captured whole and the frame shows no scroll position (lesson S251).
      await growViewportToContent(page, WIDTH, 900).catch(() => 0);
      await page.mouse.move(0, 0);
      const ids = await entryIds(page);
      expect(ids.length, 'the gallery lists its entries').toBeGreaterThan(0);
      expect(ids.filter((id) => !/^[a-z0-9-]+$/.test(id)), 'entry ids are file-name safe').toEqual([]);
      for (const id of ids) {
        await expect.soft(page.locator(`[data-kit-gallery="${id}"]`), `entry ${id}`).toHaveScreenshot(entryName(id, theme), PIXELS);
      }
    });

    for (const state of STATES) {
      test(`state ${state.id} matches its baseline (${theme})`, async ({ page }) => {
        await openGallery(page, theme);
        await state.open(page);
        await page.mouse.move(0, 0);
        const target = state.target(page);
        await expect(target).toBeVisible({ timeout: 10_000 });
        await expect(target).toHaveScreenshot(stateName(state.id, theme), PIXELS);
      });
    }
  }

  test('no stale baseline (every PNG belongs to an entry or a state)', async ({ page }, info) => {
    await openGallery(page, 'light');
    const ids = await entryIds(page);
    const expected = new Set(
      THEMES.flatMap((t) => [...ids.map((id) => entryName(id, t)), ...STATES.map((s) => stateName(s.id, t))]),
    );
    const present = fs.existsSync(BASELINE_DIR) ? fs.readdirSync(BASELINE_DIR).filter((f) => f.endsWith('.png')) : [];
    const stale = present.filter((f) => !expected.has(f)).sort();
    if (info.config.updateSnapshots !== 'none') {
      for (const f of stale) fs.unlinkSync(path.join(BASELINE_DIR, f));
      if (stale.length) console.log(`kit-pixels: deleted ${stale.length} stale baseline(s): ${stale.join(', ')}`);
      return;
    }
    expect(stale, 'baselines with no gallery entry or state: run tests/e2e/visual/kit-pixels.sh --update').toEqual([]);
  });

  test('SELF-TEST: a planted kit change fails the comparison', async ({ page }, info) => {
    // Only when comparing: in an update run the planted picture would become the baseline.
    test.skip(info.config.updateSnapshots !== 'none', 'the self-test runs only in check mode');
    test.fail(true, 'the planted change must be caught; a pass here means the comparison is broken');
    await openGallery(page, 'light');
    await growViewportToContent(page, WIDTH, 900).catch(() => 0);
    // A small, realistic kit change: square corners on the buttons entry (a radius token edit).
    await page.addStyleTag({ content: '[data-kit-gallery="buttons"] button, [data-kit-gallery="buttons"] a { border-radius: 0 !important; }' });
    await page.mouse.move(0, 0);
    await expect(page.locator('[data-kit-gallery="buttons"]')).toHaveScreenshot(entryName('buttons', 'light'), PIXELS);
  });
});
