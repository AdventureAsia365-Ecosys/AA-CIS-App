// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/axe-gate.mjs — the accessibility ratchet of the UI smoke runs (AA-1201 scope 4, S300 UI audit M15).
// Dependency-free Node (>= 18) module + CLI, vendored with the core into every consumer app (tokens profile too).
//
// Each app's UI smoke runs axe (@axe-core/playwright, WCAG 2.x A + AA rules) on the pages it already opens, with
// `axeRunOptions()` (the tags + `ancestry: true`), and writes one record per page with `writeAxeRecord`. A finding is
// kept only when axe rates it serious or critical, and is keyed by rule id + page + a hash of the element's STRUCTURAL
// path: axe's `ancestry` (`html > body > div:nth-child(2) > main > a:nth-child(5)`) with every sibling position
// dropped (`html > body > div > main > a`). That path depends on the page's markup only, not on its data: axe's
// readable `target` selector is built from the classes, attributes and tags that are least common in the whole
// document, so its very shape changes when the number of cards or rows or their labels change (S304 review); it is
// kept as a label (`selector`, normalised) only. A node without an ancestry (axe run without the option) falls back
// to its normalised target. The app's axe-baseline.json lists the known findings per page; it can only shrink:
//
//   node <core>/axe-gate.mjs check --baseline <axe-baseline.json> --results <dir> [--summary <file.md>] [--strict]
//       the post-deploy gate: exit 1 when a checked page that the baseline lists has a finding the baseline does not
//       hold. A finding the baseline holds but the page no longer has is reported as fixed (prune it with `update`).
//       A checked page the baseline does not list yet is "unseeded": reported with its findings; without --strict it
//       never fails (the first run of a smoke whose signed-in pages only CI can open), with --strict an unseeded page
//       with a finding fails too (every page the smoke opens is then under the ratchet: switch it on once the
//       baseline is seeded). --summary appends the Markdown report (GitHub $GITHUB_STEP_SUMMARY).
//   node <core>/axe-gate.mjs update --baseline <axe-baseline.json> --results <dir>
//       rewrites the baseline from a run's records: prunes fixed findings and seeds unseeded pages. It never adds a
//       finding to a page the baseline already lists (a new finding there is a regression to fix, not to freeze).
//   node <core>/axe-gate.mjs shrink <base.json> <head.json>
//       the pull-request ratchet: exit 1 when a page of the base file gains a finding in the head file. A page new in
//       the head file may start its baseline once (like a lint rule switched on, AA-994 S6a); dropping a page is
//       allowed (the smoke stopped opening it).
//   node <core>/axe-gate.mjs counts <axe-baseline.json>
//       pages, findings and findings per rule (the counts the PR body records).
// Exit codes: 0 fine, 1 problems found, 2 usage error.

import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readdirSync, readFileSync, appendFileSync, writeFileSync } from "node:fs";
import { basename, join } from "node:path";

/** The axe rule tags the smoke runs: WCAG 2.0 / 2.1 / 2.2 level A and AA (no best-practice or AAA rules). */
export const AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
/** The axe impact levels that count; minor and moderate findings are not gated. */
export const GATED_IMPACTS = ["serious", "critical"];
/** 2: keys hash the structural ancestry path (1 hashed the target selector; a version 1 file must be re-seeded). */
export const BASELINE_VERSION = 2;
export const BASELINE_ABOUT =
  "Known serious/critical axe findings per page of the UI smoke. Only shrinks: fix a finding, then run " +
  "`node <kit core>/axe-gate.mjs update --baseline <this file> --results <a11y records>`. Never add an entry by hand.";

/** The axe run options of every smoke: the WCAG A/AA tags and `ancestry` (the structural path the keys hash). Pass
 *  them whole (`new AxeBuilder({ page }).options(axeRunOptions())`): AxeBuilder.options() replaces earlier options,
 *  so a later `.withTags()` would be needed again. A fresh object per call (AxeBuilder keeps a reference). */
export function axeRunOptions() {
  return { ancestry: true, runOnly: { type: "tag", values: [...AXE_TAGS] } };
}

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi;

/** A stable page key: path + sorted query, UUIDs -> `:id`, numeric path segments -> `:n`, an optional variant
 *  (`/login [dark]`). Accepts a full URL or a path. */
export function pageKey(urlOrPath, variant = "") {
  const u = new URL(String(urlOrPath), "http://page.invalid");
  const path = u.pathname
    .replace(UUID, ":id")
    .split("/")
    .map((s) => (/^\d+$/.test(s) ? ":n" : s))
    .join("/")
    .replace(/\/+$/, "") || "/";
  const params = [...u.searchParams.entries()]
    .map(([k, v]) => [k, v.replace(UUID, ":id")])
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
  const query = params.length ? `?${params.map(([k, v]) => `${k}=${v}`).join("&")}` : "";
  return `${path}${query}${variant ? ` [${variant}]` : ""}`;
}

/** One selector part with the data-driven pieces blanked (see the header). */
function normalizePart(sel) {
  return String(sel)
    .replace(/:nth-(child|last-child|of-type|last-of-type)\(\d+\)/g, ":nth-$1(n)")
    // React useId / Radix / any id with a digit, an escaped colon or the «» guillemets is generated.
    .replace(/#((?:\\.|[^\s>+~.#:[\]()\\])+)/g, (m, id) => (/[0-9«»]|\\:/.test(id) ? "#<id>" : m))
    // CSS-module class names carry a content hash (`page-module__AbC12__title`, `styles_title__x1Y2z`).
    .replace(/(\.[A-Za-z0-9_-]+?-module__)[A-Za-z0-9_-]+?(__[A-Za-z0-9_-]+)/g, "$1*$2")
    .replace(/(\.[A-Za-z][A-Za-z0-9-]*_[A-Za-z0-9-]+__)[A-Za-z0-9_-]{5}\b/g, "$1*")
    // An attribute value names content (a tour slug in an href, an image file, a label): keep the attribute only.
    .replace(/\[(href|src|alt|title|aria-label|value|data-[A-Za-z0-9_-]+)([~|^$*]?=)("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\]]*)\]/g, "[$1]")
    .replace(UUID, "<uuid>")
    .replace(/\d{3,}/g, "<n>")
    .trim();
}

/** axe's `node.target` (a string, or nested arrays across frames and shadow roots) as one normalised selector. */
export function normalizeSelector(target) {
  const flat = Array.isArray(target) ? target.flat(Infinity) : [target];
  return flat.map(normalizePart).join(" >>> ");
}

/** axe's `node.ancestry` (one string per frame / shadow root, nested arrays allowed) as a structural path: every
 *  `:nth-child(k)` dropped (axe writes it only when the parent has more than one child, so even its presence follows
 *  the data), whitespace collapsed. Empty when the node has no ancestry (axe without the option reports `:root`). */
export function normalizeAncestry(ancestry) {
  const flat = Array.isArray(ancestry) ? ancestry.flat(Infinity) : ancestry ? [ancestry] : [];
  if (!flat.length || flat.every((part) => String(part).trim() === ":root")) return "";
  return flat
    .map((part) => String(part).replace(/:nth-child\(\d+\)/g, "").replace(/\s+/g, " ").trim())
    .join(" >>> ");
}

/** What a node's key hashes: its structural path, else (no ancestry) its normalised target. */
export function nodeKeySource(node) {
  return normalizeAncestry(node && node.ancestry) || normalizeSelector(node && node.target);
}

/** The baseline key of a selector: the first 16 hex of its sha256. */
export function selectorHash(selector) {
  return createHash("sha256").update(selector).digest("hex").slice(0, 16);
}

const byRuleThenHash = (a, b) => (a.rule === b.rule ? (a.hash < b.hash ? -1 : a.hash > b.hash ? 1 : 0) : a.rule < b.rule ? -1 : 1);

/** The gated nodes of one axe violation as entries (a node rated below the gate inside a gated rule is dropped). */
function violationEntries(v) {
  if (!GATED_IMPACTS.includes(v.impact)) return [];
  return (v.nodes || [])
    .filter((node) => !node.impact || GATED_IMPACTS.includes(node.impact))
    .map((node) => ({
      rule: v.id,
      impact: node.impact || v.impact,
      hash: selectorHash(nodeKeySource(node)),
      selector: normalizeSelector(node.target),
    }));
}

/** The gated findings of one axe run (its `violations`), one per rule + structural path, sorted. Nodes that share a
 *  key keep the alphabetically first label, so the record does not depend on the order axe lists them in. */
export function entriesFromAxe(axeResults) {
  const seen = new Map();
  for (const v of (axeResults && axeResults.violations) || []) {
    for (const e of violationEntries(v)) {
      const k = `${e.rule}|${e.hash}`;
      if (!seen.has(k) || e.selector < seen.get(k).selector) seen.set(k, e);
    }
  }
  return [...seen.values()].sort(byRuleThenHash);
}

/** A file name for a page key (readable part + a short hash, so two keys never share a file). */
export function recordFileName(page) {
  const slug = page.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) || "root";
  return `${slug}.${selectorHash(page).slice(0, 8)}.json`;
}

/** Write one page's record (only rule, impact, hash and the normalised selector: no HTML, no page text). Two runs of
 *  the same page in one smoke (another test, a retry) merge into the one file. Returns the record. */
export function writeAxeRecord(dir, page, axeResults) {
  mkdirSync(dir, { recursive: true });
  const file = join(dir, recordFileName(page));
  let entries = entriesFromAxe(axeResults);
  if (existsSync(file)) {
    const before = JSON.parse(readFileSync(file, "utf8"));
    const keys = new Set(entries.map((e) => `${e.rule}|${e.hash}`));
    entries = [...entries, ...(before.entries || []).filter((e) => !keys.has(`${e.rule}|${e.hash}`))].sort(byRuleThenHash);
  }
  const record = { page, entries };
  writeFileSync(file, `${JSON.stringify(record, null, 2)}\n`);
  return record;
}

/** Every record of a results folder, merged per page: Map(page -> entries). */
export function readResults(dir) {
  const out = new Map();
  if (!existsSync(dir)) return out;
  for (const f of readdirSync(dir).filter((n) => n.endsWith(".json")).sort()) {
    const rec = JSON.parse(readFileSync(join(dir, f), "utf8"));
    if (!rec || typeof rec.page !== "string" || !Array.isArray(rec.entries)) continue;
    const have = out.get(rec.page) || [];
    const keys = new Set(have.map((e) => `${e.rule}|${e.hash}`));
    out.set(rec.page, [...have, ...rec.entries.filter((e) => !keys.has(`${e.rule}|${e.hash}`))].sort(byRuleThenHash));
  }
  return out;
}

/** An empty baseline. */
export function emptyBaseline() {
  return { _about: BASELINE_ABOUT, version: BASELINE_VERSION, impacts: [...GATED_IMPACTS], pages: {} };
}

/** Throws when `b` (read from `path`) is not a baseline of this kit's version. */
function assertBaseline(path, b) {
  if (!b || typeof b !== "object" || typeof b.pages !== "object" || Array.isArray(b.pages)) {
    throw new Error(`${path}: not an axe baseline (no "pages" object)`);
  }
  if (b.version !== undefined && b.version !== BASELINE_VERSION) {
    throw new Error(
      `${path}: baseline version ${b.version}, this kit reads version ${BASELINE_VERSION} (its keys hash another ` +
        "path): delete the file and run `update` on a fresh run's records",
    );
  }
  for (const [page, list] of Object.entries(b.pages)) {
    if (!Array.isArray(list) || list.some((e) => !e || typeof e.rule !== "string" || typeof e.hash !== "string")) {
      throw new Error(`${path}: page "${page}" must list { rule, hash } entries`);
    }
  }
}

/** Read a baseline file (a missing file is an empty baseline). Throws on a malformed one. */
export function readBaseline(path) {
  if (!existsSync(path)) return emptyBaseline();
  const b = JSON.parse(readFileSync(path, "utf8"));
  assertBaseline(path, b);
  return b;
}

/** The baseline as stable text: pages sorted, entries sorted by rule then hash, one field per line. */
export function baselineText(baseline) {
  const pages = {};
  for (const page of Object.keys(baseline.pages).sort()) {
    pages[page] = baseline.pages[page]
      .map((e) => ({ rule: e.rule, hash: e.hash, selector: e.selector || "" }))
      .sort(byRuleThenHash);
  }
  return `${JSON.stringify({ _about: BASELINE_ABOUT, version: BASELINE_VERSION, impacts: [...GATED_IMPACTS], pages }, null, 2)}\n`;
}

const keyOf = (e) => `${e.rule}|${e.hash}`;

/** Compare one run (Map page -> entries) with the baseline. `strict`: an unseeded page with a finding fails too
 *  (listed in `unseededFailures`). */
export function compare(baseline, results, { strict = false } = {}) {
  const regressions = [];
  const fixed = [];
  const unseeded = [];
  let checked = 0;
  for (const [page, entries] of [...results.entries()].sort(([a], [b]) => (a < b ? -1 : 1))) {
    checked += 1;
    const known = baseline.pages[page];
    if (!known) {
      unseeded.push({ page, entries });
      continue;
    }
    const knownKeys = new Set(known.map(keyOf));
    const foundKeys = new Set(entries.map(keyOf));
    for (const e of entries) if (!knownKeys.has(keyOf(e))) regressions.push({ page, ...e });
    for (const e of known) if (!foundKeys.has(keyOf(e))) fixed.push({ page, ...e });
  }
  const unchecked = Object.keys(baseline.pages).filter((p) => !results.has(p)).sort();
  const unseededFailures = strict
    ? unseeded.flatMap((u) => u.entries.map((e) => ({ page: u.page, ...e })))
    : [];
  return { checked, regressions, fixed, unseeded, unchecked, strict, unseededFailures };
}

/** The baseline after a run: fixed findings pruned, unseeded pages seeded; never a new finding on a listed page. */
export function updatedBaseline(baseline, results) {
  const pages = {};
  for (const [page, list] of Object.entries(baseline.pages)) {
    const found = results.get(page);
    if (!found) {
      pages[page] = list;
      continue;
    }
    const foundKeys = new Set(found.map(keyOf));
    pages[page] = list.filter((e) => foundKeys.has(keyOf(e)));
  }
  for (const [page, entries] of results) {
    if (!(page in pages)) pages[page] = entries.map(({ rule, hash, selector }) => ({ rule, hash, selector }));
  }
  return { ...baseline, pages };
}

/** The pull-request ratchet: a page of the base gains no finding in the head. */
export function shrinkProblems(base, head) {
  const out = [];
  for (const [page, list] of Object.entries(head.pages)) {
    const before = base.pages[page];
    if (!before) continue; // a newly seeded page starts its baseline once
    const keys = new Set(before.map(keyOf));
    for (const e of list) {
      if (!keys.has(keyOf(e))) out.push(`${page}: new baseline entry ${e.rule} ${e.hash} (${e.selector || "?"}): fix it instead`);
    }
  }
  return out;
}

/** Pages, findings and findings per rule of a baseline. */
export function baselineCounts(baseline) {
  const perRule = {};
  let findings = 0;
  for (const list of Object.values(baseline.pages)) {
    for (const e of list) {
      findings += 1;
      perRule[e.rule] = (perRule[e.rule] || 0) + 1;
    }
  }
  const pages = Object.keys(baseline.pages).length;
  const clean = Object.values(baseline.pages).filter((l) => l.length === 0).length;
  return { pages, clean, findings, perRule };
}

const row = (e) => `| \`${e.page}\` | ${e.rule} | ${e.impact || ""} | \`${(e.selector || "").replace(/\\/g, "\\\\").replace(/\|/g, "\\|")}\` | ${e.hash} |`;

/** The Markdown report of a comparison (job summary). */
export function reportMarkdown(cmp) {
  const failing = cmp.regressions.length + (cmp.unseededFailures || []).length;
  const lines = [
    `### Accessibility (axe, WCAG A/AA, serious + critical): ${failing ? "new findings" : "no new finding"}`,
    "",
    `Pages checked: ${cmp.checked}. New: ${cmp.regressions.length}. Fixed (prune the baseline): ${cmp.fixed.length}. ` +
      `Pages not in the baseline yet: ${cmp.unseeded.length}. Baseline pages not opened in this run: ${cmp.unchecked.length}.`,
    "",
  ];
  const table = (title, list) => {
    if (!list.length) return;
    lines.push(`#### ${title}`, "", "| Page | Rule | Impact | Target | Hash |", "|---|---|---|---|---|", ...list.map(row), "");
  };
  table("New findings (fix them; the baseline only shrinks)", cmp.regressions);
  table("Findings on pages not in the baseline (--strict: fix them, or seed the page with `axe-gate.mjs update` in a change)",
    cmp.unseededFailures || []);
  table("Fixed since the baseline (run `axe-gate.mjs update` to prune)", cmp.fixed);
  for (const u of cmp.strict ? [] : cmp.unseeded) {
    lines.push(`- Not in the baseline yet: \`${u.page}\` (${u.entries.length} finding(s)); seed it with \`axe-gate.mjs update\`.`);
  }
  if (!cmp.strict && cmp.unseeded.length) lines.push("");
  return lines.join("\n");
}

function usage() {
  console.error(
    "usage: axe-gate.mjs check --baseline <file> --results <dir> [--summary <file>] [--strict]\n" +
      "       axe-gate.mjs update --baseline <file> --results <dir>\n" +
      "       axe-gate.mjs shrink <base.json> <head.json>\n" +
      "       axe-gate.mjs counts <baseline.json>",
  );
  return 2;
}

const FLAGS = new Set(["strict"]);

/** `--name value` options, `--flag` switches and positional arguments; null when an option has no value. */
function parseArgs(rest) {
  const opt = {};
  const pos = [];
  for (let i = 0; i < rest.length; i += 1) {
    if (!rest[i].startsWith("--")) {
      pos.push(rest[i]);
      continue;
    }
    if (FLAGS.has(rest[i].slice(2))) {
      opt[rest[i].slice(2)] = true;
      continue;
    }
    if (i + 1 >= rest.length) return null;
    opt[rest[i].slice(2)] = rest[i + 1];
    i += 1;
  }
  return { opt, pos };
}

function cmdUpdate({ opt }) {
  if (!opt.baseline || !opt.results) return usage();
  writeFileSync(opt.baseline, baselineText(updatedBaseline(readBaseline(opt.baseline), readResults(opt.results))));
  const c = baselineCounts(readBaseline(opt.baseline));
  console.log(`axe-gate: wrote ${opt.baseline}: ${c.pages} page(s), ${c.findings} finding(s)`);
  return 0;
}

function cmdCheck({ opt }) {
  if (!opt.baseline || !opt.results) return usage();
  const cmp = compare(readBaseline(opt.baseline), readResults(opt.results), { strict: opt.strict === true });
  const md = reportMarkdown(cmp);
  console.log(md);
  if (opt.summary) appendFileSync(opt.summary, `${md}\n`);
  if (cmp.checked === 0) console.log("::warning::axe-gate: no accessibility record in the results folder (the smoke wrote none)");
  for (const r of cmp.regressions) console.log(`::error::axe ${r.rule} (${r.impact}) on ${r.page}: ${r.selector}`);
  for (const r of cmp.unseededFailures) {
    console.log(`::error::axe ${r.rule} (${r.impact}) on ${r.page} (not in the baseline, --strict): ${r.selector}`);
  }
  return cmp.regressions.length || cmp.unseededFailures.length ? 1 : 0;
}

function cmdShrink({ pos }) {
  if (pos.length !== 2) return usage();
  const problems = shrinkProblems(readBaseline(pos[0]), readBaseline(pos[1]));
  for (const p of problems) console.error(`axe-gate: ${p}`);
  if (!problems.length) console.log("axe-gate: the accessibility baseline does not grow: OK");
  return problems.length ? 1 : 0;
}

function cmdCounts({ pos }) {
  if (pos.length !== 1) return usage();
  const c = baselineCounts(readBaseline(pos[0]));
  console.log(`pages ${c.pages} (clean ${c.clean}), findings ${c.findings}`);
  for (const [rule, n] of Object.entries(c.perRule).sort(([a], [b]) => (a < b ? -1 : 1))) console.log(`  ${rule}: ${n}`);
  return 0;
}

const COMMANDS = { check: cmdCheck, update: cmdUpdate, shrink: cmdShrink, counts: cmdCounts };

/** The CLI (exported for the unit test). Returns the exit code. */
export function main(argv) {
  const [cmd, ...rest] = argv;
  const args = parseArgs(rest);
  const run = Object.hasOwn(COMMANDS, cmd) ? COMMANDS[cmd] : null;
  if (!run || !args) return usage();
  try {
    return run(args);
  } catch (err) {
    console.error(`axe-gate: ${err.message}`);
    return 2;
  }
}

// No `import.meta` here: Playwright's TypeScript loader (CJS in CIS and Booking) also loads this file for the specs.
if (process.argv[1] && basename(process.argv[1]) === "axe-gate.mjs") {
  process.exit(main(process.argv.slice(2)));
}
