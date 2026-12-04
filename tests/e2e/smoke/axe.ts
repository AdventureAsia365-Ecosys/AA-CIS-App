// tests/e2e/smoke/axe.ts
// AA-1201 scope 4 (accessibility in CI) — axe on the pages the UI smoke already opens. The smoke records; it never
// fails on a finding: the post-deploy step "Accessibility gate (axe)" in ui-smoke.yml compares the records with
// tests/e2e/smoke/axe-baseline.json through the kit core ratchet (frontend/app/_kit/core/axe-gate.mjs), and a new
// serious / critical finding turns the deploy run red without rolling the deploy back (deploy-admin-dev.yml job
// `a11y`). Records hold rule, impact, a normalised selector and its hash only (no page HTML, no text).
// SMOKE_AXE=0 skips the recording (a local run that only wants the functional checks).
import AxeBuilder from '@axe-core/playwright';
import type { Page } from '@playwright/test';
import { axeRunOptions, pageKey, writeAxeRecord } from '../../../frontend/app/_kit/core/axe-gate.mjs';

/** The records folder the gate step reads (SMOKE_RESULTS_DIR/a11y, uploaded with the smoke artifacts). A literal, not
 *  an import: smoke-helpers.ts imports this file. */
export const A11Y_DIR = 'tests/e2e/results/smoke/a11y';
/** The app's baseline (only shrinks; CI "Accessibility baseline only shrinks" and the post-deploy gate read it). */
export const AXE_BASELINE = 'tests/e2e/smoke/axe-baseline.json';

/** Run axe (WCAG 2.x A + AA rules, with the ancestry paths the baseline keys hash: `axeRunOptions()`) on the open
 *  page and record it under the page key of `pagePath` (the path the smoke asked for, so a redirect or a saved view's
 *  query does not move the key). `variant` names a second rendering of the same page (`dark`). An axe error is
 *  logged, never thrown: the page is then simply not checked this run. */
export async function recordAxe(page: Page, pagePath: string, variant = ''): Promise<void> {
  if (process.env.SMOKE_AXE === '0') return;
  try {
    const results = await new AxeBuilder({ page }).options(axeRunOptions()).analyze();
    writeAxeRecord(A11Y_DIR, pageKey(pagePath, variant), results);
  } catch (err) {
    console.warn(`axe: ${pagePath}${variant ? ` [${variant}]` : ''} not checked: ${(err as Error).message}`);
  }
}
