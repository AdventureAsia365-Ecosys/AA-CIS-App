// tests/e2e/ux-measure/journey.ts — AA-1299 (S309 decision D11): the click and time recorder of the UX measurement
// harness. A journey is one main staff task walked the way a person does it in the deployed app: the start page, then
// each click and the wait until the next screen is ready. The recorder counts the clicks and typed fields of the
// person, times each step (from the click to the moment the next screen shows what the person needs) and writes one
// result file per spec run in the shared format "ux-measure.v1", which the root repo's tools/ux/ux_report.py merges
// into the per-release table (root docs/guides/ux-measurement.md, its baseline the S300 hand counts).
//
// CANONICAL COPY. AA-Booking frontend/e2e/signed-in/helpers/uxJourney.ts and AA-Partner e2e/ux/journey.ts are copies
// (the e2e helpers are copied, not imported across repos); a change to the file format changes all three and the root
// reader together.
//
// Rules:
// - A step that is not a person's click (the start page, a deep link) counts 0 clicks.
// - Each wait has its own cap (lesson S220: never networkidle, every wait bounded).
// - Read-only: a journey stops at the decision point (the decision bar, the Publish button) and never presses it.
// - The file carries counts, times, step names and page paths only: no names, no e-mail, no query strings, no cookie
//   or token; a path segment with a digit (an id from the data) is written "<id>". An error message is cut to its
//   first line and 300 characters.
import fs from 'fs';
import path from 'path';
import type { Locator, Page } from '@playwright/test';

export const UX_SCHEMA = 'ux-measure.v1';

export type UxStep = { name: string; clicks: number; fields: number; ms: number; path: string };

export type UxRun = {
  ok: boolean;
  clicks: number;
  fields: number;
  ms: number;
  steps: UxStep[];
  /** The path the journey took when the app offers more than one (e.g. which Today row opened the queue). */
  variant?: string;
  /** Numbers the journey read on the way (e.g. the "needs you" count of each surface): counts only. */
  observed?: Record<string, number | string>;
  error?: string;
};

export type UxJourneyDef = {
  /** Stable id, the key of the root baseline (tools/ux/baseline.json): "<app>.<task>". */
  id: string;
  title: string;
  app: 'cis' | 'booking' | 'crm' | 'studio';
  /** The staff role the journey is written for (who does this task). */
  role: string;
  /** Which E2E identity walked it (a label, never the address). */
  identity: string;
  start: string;
  end: string;
};

export type UxJourney = UxJourneyDef & { runs: UxRun[] };

export type UxFile = {
  schema: typeof UX_SCHEMA;
  repo: string;
  release: string;
  host: string;
  measured_at: string;
  runner: 'ci' | 'local';
  journeys: UxJourney[];
};

/** Default caps of one step (ms). A journey may pass its own. */
export const STEP_TIMEOUT_MS = 30_000;

/** The page path without its query string, each segment that carries a digit (an id from the data) as "<id>". */
export function pathOnly(url: string): string {
  let pathname: string;
  try {
    pathname = new URL(url).pathname;
  } catch {
    return '';
  }
  return pathname
    .split('/')
    .map((seg) => (/\d/.test(seg) ? '<id>' : seg))
    .join('/');
}

export function shortError(e: unknown): string {
  const text = e instanceof Error ? e.message : String(e);
  // Playwright messages carry ANSI colours and a call log after the first line.
  const first = text.replace(/\u001b\[[0-9;]*m/g, '').split('\n')[0].trim();
  return first.slice(0, 300);
}

/** Wait until React has attached its handlers to the element (its DOM node carries a __reactProps key). */
export async function hydrated(target: Locator, timeoutMs = STEP_TIMEOUT_MS): Promise<void> {
  const el = await target.first().elementHandle({ timeout: timeoutMs });
  if (!el) throw new Error('hydrated: the element is not on the page');
  await el.evaluate(
    (node, ms) =>
      new Promise<void>((resolve, reject) => {
        const start = Date.now();
        const tick = () => {
          if (Object.keys(node).some((k) => k.startsWith('__reactProps'))) return resolve();
          if (Date.now() - start > ms) return reject(new Error('not hydrated in time'));
          setTimeout(tick, 50);
        };
        tick();
      }),
    timeoutMs,
  );
}

/** One walk of a journey. */
export class JourneyRun {
  private readonly steps: UxStep[] = [];
  variant?: string;
  readonly observed: Record<string, number | string> = {};

  constructor(private readonly page: Page) {}

  /**
   * Open the start page (no click: the sign-in or a link lands there) and wait until `ready` shows. `interactive`: an
   * element the next click needs; the step also waits until React has hydrated it (a click before hydration does
   * nothing, so the person would wait for it too).
   */
  async land(
    name: string, url: string, ready: Locator, opts: { interactive?: Locator; timeoutMs?: number } = {},
  ): Promise<void> {
    const timeoutMs = opts.timeoutMs ?? STEP_TIMEOUT_MS;
    const t0 = Date.now();
    await this.page.goto(url, { waitUntil: 'domcontentloaded', timeout: timeoutMs });
    await ready.first().waitFor({ state: 'visible', timeout: timeoutMs });
    if (opts.interactive) await hydrated(opts.interactive, timeoutMs);
    this.push(name, 0, 0, Date.now() - t0);
  }

  /**
   * One click of the person on `target`, then the wait until `ready` shows. `url`: the click opens another page; the
   * step waits for that address first, so a `ready` element both pages share is not read on the old page.
   */
  async click(
    name: string, target: Locator, ready: Locator, opts: { url?: RegExp; timeoutMs?: number } = {},
  ): Promise<void> {
    const timeoutMs = opts.timeoutMs ?? STEP_TIMEOUT_MS;
    await target.waitFor({ state: 'visible', timeout: timeoutMs });
    const t0 = Date.now();
    await target.click({ timeout: timeoutMs });
    if (opts.url) await this.page.waitForURL(opts.url, { timeout: timeoutMs, waitUntil: 'commit' });
    await ready.first().waitFor({ state: 'visible', timeout: timeoutMs });
    this.push(name, 1, 0, Date.now() - t0);
  }

  result(error?: unknown): UxRun {
    const clicks = this.steps.reduce((n, s) => n + s.clicks, 0);
    const fields = this.steps.reduce((n, s) => n + s.fields, 0);
    const ms = this.steps.reduce((n, s) => n + s.ms, 0);
    const run: UxRun = { ok: error === undefined, clicks, fields, ms, steps: [...this.steps] };
    if (this.variant) run.variant = this.variant;
    if (Object.keys(this.observed).length) run.observed = { ...this.observed };
    if (error !== undefined) run.error = shortError(error);
    return run;
  }

  private push(name: string, clicks: number, fields: number, ms: number): void {
    this.steps.push({ name, clicks, fields, ms, path: pathOnly(this.page.url()) });
  }
}

const READ_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);
const WEB_VITALS = /\/(api\/)?web-vitals(\?|$)/;
/** The session refresh renews the sign-in cookies; it writes no business data. */
const SESSION_REFRESH = /^\/(api\/)?auth\/refresh$/;

/**
 * Read-only guard: returns the list (filled while the page lives) of every request to `origin` that could write
 * ("POST /api/..."). The Web Vitals beacon is answered 204 in the browser and never sent: a measurement run adds no
 * sample to Platform › Web Vitals. The session refresh is not a write. A spec asserts the list is empty at the end.
 */
export async function guardWrites(page: Page, origin: string): Promise<string[]> {
  const writes: string[] = [];
  await page.route(WEB_VITALS, (route) => route.fulfill({ status: 204, body: '' }));
  page.on('request', (req) => {
    if (READ_METHODS.has(req.method())) return;
    let u: URL;
    try {
      u = new URL(req.url());
    } catch {
      return;
    }
    if (u.origin !== origin || WEB_VITALS.test(u.pathname) || SESSION_REFRESH.test(u.pathname)) return;
    writes.push(`${req.method()} ${u.pathname}`);
  });
  return writes;
}

/** How many times each journey is walked in one run (two by default: a click count that differs is a finding). */
export function runsWanted(): number {
  const n = Number.parseInt(process.env.UX_RUNS ?? '', 10);
  return Number.isFinite(n) && n >= 1 && n <= 5 ? n : 2;
}

/**
 * Walk `def` `runs` times on `page`. A failed walk is kept (ok false, the error's first line) and the next walk
 * starts again from the start page. Returns the journey with every run.
 */
export async function measure(
  page: Page,
  def: UxJourneyDef,
  walk: (j: JourneyRun) => Promise<void>,
  runs = runsWanted(),
): Promise<UxJourney> {
  const out: UxRun[] = [];
  for (let i = 0; i < runs; i += 1) {
    const j = new JourneyRun(page);
    try {
      await walk(j);
      out.push(j.result());
    } catch (e) {
      out.push(j.result(e));
    }
  }
  return { ...def, runs: out };
}

function median(values: number[]): number {
  if (!values.length) return 0;
  const s = [...values].sort((a, b) => a - b);
  const mid = Math.floor(s.length / 2);
  return s.length % 2 ? s[mid] : Math.round((s[mid - 1] + s[mid]) / 2);
}

function seconds(ms: number): string {
  return (ms / 1000).toFixed(1);
}

/** The run summary for the job log and the artifact (the root report recomputes it from the JSON). */
export function markdown(file: UxFile): string {
  const lines = [
    `### UX measurement (${file.repo}, release ${file.release.slice(0, 12)}, ${file.runner})`,
    '',
    '| Journey | Role | Runs ok | Clicks | Fields | Time median (s) | Steps (median s) |',
    '|---|---|---|---|---|---|---|',
  ];
  for (const j of file.journeys) {
    const ok = j.runs.filter((r) => r.ok);
    const clicks = [...new Set(ok.map((r) => r.clicks))].join(' / ') || '-';
    const fields = ok.length ? String(ok[0].fields) : '-';
    const time = ok.length ? seconds(median(ok.map((r) => r.ms))) : '-';
    const steps = ok.length
      ? ok[0].steps.map((s, i) => `${s.name} ${seconds(median(ok.map((r) => r.steps[i]?.ms ?? 0)))}`).join('; ')
      : j.runs.map((r) => r.error ?? '').filter(Boolean)[0] ?? '';
    const runs = `${ok.length}/${j.runs.length}`;
    lines.push(`| ${j.title} | ${j.role} | ${runs} | ${clicks} | ${fields} | ${time} | ${steps} |`);
  }
  return `${lines.join('\n')}\n`;
}

/** Write `<dir>/<name>.json` and `<dir>/<name>.md`. */
export function writeResults(dir: string, name: string, repo: string, host: string, journeys: UxJourney[]): UxFile {
  const file: UxFile = {
    schema: UX_SCHEMA,
    repo,
    release: (process.env.UX_RELEASE ?? '').trim() || 'local',
    host: new URL(host).origin,
    measured_at: new Date().toISOString(),
    runner: process.env.CI ? 'ci' : 'local',
    journeys,
  };
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, `${name}.json`), `${JSON.stringify(file, null, 2)}\n`);
  fs.writeFileSync(path.join(dir, `${name}.md`), markdown(file));
  return file;
}

/** True when every walk of every journey reached its end. */
export function allOk(journeys: UxJourney[]): boolean {
  return journeys.every((j) => j.runs.length > 0 && j.runs.every((r) => r.ok));
}
