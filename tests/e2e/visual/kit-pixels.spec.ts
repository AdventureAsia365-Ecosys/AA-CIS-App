// tests/e2e/visual/kit-pixels.spec.ts
// AA-1229 (root ADR 0016 decision 9, UI audit P1-06) — the pixel baselines of the kit gallery. Every gallery entry
// (`[data-kit-gallery]` of core/KitGallery.tsx, read from the page, so a new entry needs a baseline the day it lands)
// and every opened state (STATES: menu, dialogs, toasts, drawer, info tip, retried source, Tabs "More"; each marked in
// the gallery with `data-kit-gallery-state`) at 1440 x 900, light and dark, is compared with its committed PNG in
// tests/e2e/visual/kit-baselines/ (`toHaveScreenshot`, PIXELS below). A kit change that moves a picture is red until
// its author runs the explicit update command and commits the new PNGs, so the reviewer sees the change as an image
// diff in the pull request (docs/context/kit-pixel-baselines.md).
//
// Run it only through tests/e2e/visual/kit-pixels.sh (check: `--update-snapshots=none`; update: `--update-snapshots=changed`):
// it renders inside the pinned mcr.microsoft.com/playwright image, so fonts, Chromium and anti-aliasing are the same on
// every machine and in CI. Without KIT_PIXELS=1 (set by the script) the spec skips itself, so a plain `playwright test`
// on a laptop never writes or compares a baseline.
//
// Guards of the gate itself:
//   - a baseline whose entry or state no longer exists is stale: red in check mode, deleted in update mode;
//   - every `data-kit-gallery-state` marker of the gallery is in STATES and the reverse, so a click-only state needs a
//     baseline the day it lands;
//   - SELF-TESTS (check mode only, project kit-pixels-selftest): a planted radius change and a planted 6-step colour
//     shift must each be reported as changed pixels, which proves the threshold catches a small kit change.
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
 *  maxDiffPixels = how many pixels may differ. Both small: the render is deterministic inside the pinned image, so the
 *  pixel count only absorbs stray anti-aliasing. At 0.02 a grey moved by about 6 RGB steps is caught (0.05 would let
 *  about 13 steps through: a quiet border or surface token edit); SELF-TEST "colour" plants such a shift. */
const PIXELS = { animations: 'disabled', caret: 'hide', scale: 'css', threshold: 0.02, maxDiffPixels: 25 } as const;

/** The opened states the gallery shows only after a click. Each gallery control (or region) that opens one carries
 *  `data-kit-gallery-state="<id>"` (core/KitGallery.tsx); the test "every gallery state has a baseline" checks that the
 *  markers and this list name the same ids, so a new click-only state is red until it is listed here. Each state loads
 *  a fresh page (a busy dialog cannot be closed). `open` gets the marker. */
type State = { id: string; open: (marker: Locator) => Promise<void>; target: (page: Page) => Locator };
const click = (marker: Locator) => marker.click();
const STATES: State[] = [
  {
    id: 'rowmenu-open',
    open: (m) => m.locator('button[aria-haspopup="menu"]').click(),
    target: (page) => page.locator('[data-testid="kit-gallery-rowmenu"] [role="menu"]'),
  },
  { id: 'confirm-plain', open: click, target: (page) => page.locator('[data-kit-modal="box"]') },
  { id: 'confirm-reason', open: click, target: (page) => page.locator('[data-kit-modal="box"]') },
  { id: 'confirm-busy-error', open: click, target: (page) => page.locator('[data-kit-modal="box"]') },
  // useConfirm(): the awaited dialog (its own reason field and destructive action).
  { id: 'confirm-await', open: click, target: (page) => page.getByTestId('kit-gallery-await-confirm') },
  { id: 'toast-success', open: click, target: (page) => page.locator('[data-kit-toast="success"]') },
  { id: 'toast-error', open: click, target: (page) => page.locator('[data-kit-toast="error"]') },
  // The undoable toast: a success toast with the Undo action (6 s on screen, far longer than the capture).
  { id: 'toast-undo', open: click, target: (page) => page.locator('[data-kit-toast="success"]') },
  // The Drawer (core/Drawer.tsx) the table opens on a row click: the panel, its title, body, field and footer.
  {
    id: 'drawer-open',
    open: (m) => m.locator('tbody tr').first().click(),
    target: (page) => page.getByTestId('kit-gallery-drawer'),
  },
  // The InfoTip bubble next to a KPI label, pinned open by the click.
  {
    id: 'infotip-open',
    open: (m) => m.getByTestId('kpi-info-button').click(),
    target: (page) => page.getByTestId('kpi-info-text'),
  },
  // Tabs v2: the "More" list of the track strip, open (its first item focused, as a keyboard user sees it).
  {
    id: 'tabs-more-open',
    open: (m) => m.locator('[data-kit-tabs-more] > button').click(),
    target: (page) => page.locator('[data-kit-gallery-state="tabs-more-open"] [data-kit-tabs-more] ul'),
  },
  // NeedsYouNow after Retry on the failed source: both sources answered, so the total is no longer a floor.
  {
    id: 'needs-retried',
    open: (m) => m.getByTestId('kit-needs-retry-booking').click(),
    target: (page) => page.getByTestId('kit-gallery-needs-full'),
  },
  // AA-1241: the ProposeDrawer opened from "Propose a change" (object band, fields, preview, reason, approver, footer).
  { id: 'propose-open', open: click, target: (page) => page.getByTestId('kit-gallery-propose') },
  // AA-1241: the PendingBand's Withdraw confirm (it names the proposal).
  {
    id: 'pending-withdraw',
    open: (m) => m.getByTestId('kit-gallery-pending-row-withdraw').first().click(),
    target: (page) => page.locator('[data-kit-modal="box"]'),
  },
  // AA-1238: the settings page after a Save with an empty name: the error at its field, the footer with the one Save.
  {
    id: 'settings-invalid',
    open: async (m) => {
      await m.locator('[name="name"]').fill('');
      await m.getByTestId('kit-settings-save').click();
    },
    target: (page) => page.getByTestId('kit-gallery-settings'),
  },
  // AA-1243: the tour picker's open list (country, length, supplier, price, badge; the first option active).
  {
    id: 'tour-picker-open',
    open: (m) => m.getByTestId('kit-gallery-tour-box').fill('lan'),
    target: (page) => page.locator('[data-kit-combobox-panel]:has([role="option"])'),
  },
  // AA-1293: the command palette with results: two tours and a supplier, the first row marked.
  {
    id: 'palette-open',
    open: async (m) => {
      await m.getByRole('button').click();
      await m.page().getByTestId('kit-gallery-palette-box').fill('lantern');
      await expect(m.page().getByTestId('kit-gallery-palette-row')).toHaveCount(3);
    },
    target: (page) => page.getByTestId('kit-gallery-palette'),
  },
  // AA-1294: the list of keyboard shortcuts, with the switch for the single keys.
  {
    id: 'shortcuts-open',
    open: (m) => m.getByRole('button').click(),
    target: (page) => page.getByTestId('kit-shortcuts'),
  },
  // AA-1297: the sidebar as the icon rail, after Collapse (every item shown, counts on the icons).
  {
    id: 'side-nav-rail',
    open: (m) => m.getByTestId('kit-gallery-side-nav-collapse').click(),
    target: (page) => page.getByTestId('kit-gallery-side-nav'),
  },
  // AA-1297: the account menu of the top bar: the name and its line, the actions, and what stands under them.
  {
    id: 'account-menu-open',
    open: (m) => m.getByTestId('kit-gallery-account').click(),
    target: (page) => page.getByTestId('kit-gallery-account-panel'),
  },
  // AA-1297: the same menu on a phone that has the language and theme switches in it.
  {
    id: 'phone-account-menu-open',
    open: (m) => m.getByTestId('kit-gallery-phone-account-menu').click(),
    target: (page) => page.getByTestId('kit-gallery-phone-account-menu-panel'),
  },
  // AA-1295: the same demo after "Compact": the first table is denser, the one with its own `compact` is as before.
  {
    id: 'density-compact',
    open: (m) => m.locator('[data-density-option="compact"]').click(),
    target: (page) => page.getByTestId('kit-gallery-density'),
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

async function stateMarkers(page: Page): Promise<string[]> {
  return page
    .locator('[data-kit-gallery-state]')
    .evaluateAll((els) => els.map((e) => e.getAttribute('data-kit-gallery-state') ?? ''));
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
        const marker = page.locator(`[data-kit-gallery-state="${state.id}"]`);
        await expect(marker, `the gallery marks state ${state.id}`).toHaveCount(1);
        await state.open(marker);
        await page.mouse.move(0, 0);
        const target = state.target(page);
        await expect(target).toBeVisible({ timeout: 10_000 });
        await expect(target).toHaveScreenshot(stateName(state.id, theme), PIXELS);
      });
    }
  }

  test('every gallery state has a baseline (markers and STATES name the same ids)', async ({ page }) => {
    await openGallery(page, 'light');
    const marked = await stateMarkers(page);
    const listed = STATES.map((s) => s.id);
    expect(marked.filter((id, i) => marked.indexOf(id) !== i), 'each state is marked once').toEqual([]);
    expect(marked.filter((id) => !listed.includes(id)), 'marked in the gallery, missing from STATES').toEqual([]);
    expect(listed.filter((id) => !marked.includes(id)), 'in STATES, no longer marked in the gallery').toEqual([]);
    expect(listed.filter((id) => !/^[a-z0-9-]+$/.test(id)), 'state ids are file-name safe').toEqual([]);
  });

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

  // SELF-TESTS (check mode only; their own project `kit-pixels-selftest`, so their actual / diff PNGs land in
  // tests/e2e/results/kit-pixels-selftest/, never in the kit-pixels-diff artifact of a real failure). Each plants a
  // small, realistic kit change and the comparison must report changed pixels. Only that counts: a timeout or a missing
  // entry is red too (a bare `test.fail` would take any error as the expected one).
  const PLANTS: { id: string; entry: string; css: string; probe: { selector: string; property: string; value: string } }[] = [
    // A radius token edit: square corners on the buttons entry.
    {
      id: 'radius',
      entry: 'buttons',
      css: '[data-kit-gallery="buttons"] button, [data-kit-gallery="buttons"] a { border-radius: 0px !important; }',
      probe: { selector: '[data-kit-gallery="buttons"] button', property: 'border-top-left-radius', value: '0px' },
    },
    // A quiet colour token edit: the light line grey (#E1D9CB since the S308 visual refresh v2) moved by 6 RGB steps on
    // the table entry.
    {
      id: 'colour',
      entry: 'table',
      css: '[data-kit-gallery="table"] { --aa-line: #DBD3C5 !important; }',
      probe: { selector: '[data-kit-gallery="table"]', property: '--aa-line', value: '#DBD3C5' },
    },
  ];
  for (const plant of PLANTS) {
    test(`SELF-TEST: a planted ${plant.id} change fails the comparison`, async ({ page }, info) => {
      // Only when comparing: in an update run the planted picture would become the baseline.
      test.skip(info.config.updateSnapshots !== 'none', 'the self-test runs only in check mode');
      await openGallery(page, 'light');
      await growViewportToContent(page, WIDTH, 900).catch(() => 0);
      await page.addStyleTag({ content: plant.css });
      const { selector, property, value } = plant.probe;
      const applied = await page
        .locator(selector)
        .first()
        .evaluate((el, prop) => getComputedStyle(el).getPropertyValue(prop).trim(), property);
      expect(applied.toLowerCase(), `the planted ${plant.id} change is applied`).toBe(value.toLowerCase());
      await page.mouse.move(0, 0);
      let caught = '';
      try {
        await expect(page.locator(`[data-kit-gallery="${plant.entry}"]`)).toHaveScreenshot(entryName(plant.entry, 'light'), {
          ...PIXELS,
          timeout: 20_000,
        });
      } catch (e) {
        caught = e instanceof Error ? e.message : String(e);
      }
      expect(caught, 'the comparison reports changed pixels (a pass here means it is broken)').toMatch(
        /\d+ pixels \(ratio [\d.]+ of all image pixels\) are different/,
      );
    });
  }
});
