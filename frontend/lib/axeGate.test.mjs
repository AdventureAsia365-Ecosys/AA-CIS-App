// frontend/lib/axeGate.test.mjs
// AA-1201 scope 4 (accessibility in CI): the kit core accessibility ratchet (app/_kit/core/axe-gate.mjs). Page keys
// and finding keys are stable across live data (the key hashes the structural ancestry path, not axe's data-shaped
// target selector), only serious / critical findings count, the post-deploy check fails on a finding the baseline
// does not hold (on an unseeded page only with --strict), `update` only prunes and seeds, and the pull-request ratchet
// refuses growth. Dependency-free: CI runs it in the kit core self-check, before npm ci.
// Run: npm run test:unit (or node --test lib/axeGate.test.mjs).

import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

import {
  AXE_TAGS, BASELINE_VERSION, GATED_IMPACTS, axeRunOptions, baselineCounts, baselineText, compare, emptyBaseline,
  entriesFromAxe, main, nodeKeySource, normalizeAncestry, normalizeSelector, pageKey, readBaseline, readResults, recordFileName, reportMarkdown, selectorHash,
  shrinkProblems, updatedBaseline, writeAxeRecord,
} from "../app/_kit/core/axe-gate.mjs";

function scratch(t) {
  const d = mkdtempSync(join(tmpdir(), "axe-gate-"));
  t.after(() => rmSync(d, { recursive: true, force: true }));
  return d;
}

/** A made-up axe run: [rule, impact, target][] (one node per triple). */
function run(...nodes) {
  const byRule = new Map();
  for (const [id, impact, target] of nodes) {
    if (!byRule.has(id)) byRule.set(id, { id, impact, nodes: [] });
    byRule.get(id).nodes.push({ target: [target], impact });
  }
  return { violations: [...byRule.values()] };
}

function quiet(t) {
  const log = console.log;
  const err = console.error;
  const out = [];
  console.log = (...a) => out.push(a.join(" "));
  console.error = (...a) => out.push(a.join(" "));
  t.after(() => {
    console.log = log;
    console.error = err;
  });
  return out;
}

test("WCAG A/AA tags only, serious and critical gated", () => {
  assert.deepEqual(AXE_TAGS, ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]);
  assert.deepEqual(GATED_IMPACTS, ["serious", "critical"]);
});

test("pageKey: path + sorted query, ids blanked, variant suffix", () => {
  assert.equal(pageKey("https://admin.example.test/admin/tenants/3f2c1d4e-0000-4000-8000-00000000abcd?tab=billing"),
    "/admin/tenants/:id?tab=billing");
  assert.equal(pageKey("/admin/ai-gateway?tab=routing&b=2"), "/admin/ai-gateway?b=2&tab=routing");
  assert.equal(pageKey("/orders/12345/"), "/orders/:n");
  assert.equal(pageKey("/"), "/");
  assert.equal(pageKey("/login", "dark"), "/login [dark]");
});

test("normalizeSelector blanks row indexes, generated ids, hashed classes and data-driven attribute values", () => {
  assert.equal(normalizeSelector(["tr:nth-child(7) > td:nth-of-type(2) > a"]), "tr:nth-child(n) > td:nth-of-type(n) > a");
  assert.equal(normalizeSelector(["#\\«r1\\» > button"]), "#<id> > button");
  assert.equal(normalizeSelector(["#radix-\\:r3\\:"]), "#<id>");
  assert.equal(normalizeSelector(["#main-nav > a"]), "#main-nav > a", "a hand-written id stays");
  assert.equal(normalizeSelector([".page-module__Xy12a__title"]), ".page-module__*__title");
  assert.equal(normalizeSelector([".styles_card__a1B2c"]), ".styles_card__*");
  assert.equal(normalizeSelector(['a[href="/tours/river-lantern-walk"]']), "a[href]");
  assert.equal(normalizeSelector(['img[alt="Lantern street"]']), "img[alt]");
  assert.equal(normalizeSelector(["iframe", "#inner > p"]), "iframe >>> #inner > p", "frames and shadow roots join");
  assert.equal(normalizeSelector([["host-el", "span"]]), "host-el >>> span");
  // Same element on a page with other rows: the same hash.
  assert.equal(selectorHash(normalizeSelector(["tr:nth-child(3) > td"])), selectorHash(normalizeSelector(["tr:nth-child(9) > td"])));
  assert.match(selectorHash("x"), /^[0-9a-f]{16}$/);
});

test("axeRunOptions: the WCAG tags + ancestry, a fresh object each call", () => {
  const a = axeRunOptions();
  assert.deepEqual(a, { ancestry: true, runOnly: { type: "tag", values: AXE_TAGS } });
  a.runOnly.values.push("best-practice");
  assert.deepEqual(axeRunOptions().runOnly.values, AXE_TAGS, "a caller cannot change the next run's options");
});

test("normalizeAncestry drops sibling positions; no ancestry falls back to the target", () => {
  assert.equal(normalizeAncestry(["html > body > div:nth-child(2) > main > ul > li:nth-child(14) > a"]),
    "html > body > div > main > ul > li > a");
  assert.equal(normalizeAncestry(["html > body > iframe:nth-child(3)", "html > body > p"]),
    "html > body > iframe >>> html > body > p", "frames join");
  assert.equal(normalizeAncestry([":root"]), "", "axe without the option reports :root");
  assert.equal(normalizeAncestry(undefined), "");
  assert.equal(nodeKeySource({ target: ["#search"], ancestry: [":root"] }), "#search");
  assert.equal(nodeKeySource({ target: ["#search"], ancestry: ["html > body > input:nth-child(1)"] }), "html > body > input");
});

test("the same element keeps one key when live data changes its target shape (S304 review)", () => {
  // A catalog card link: axe's target picks the least common feature of the document, so with other cards on the
  // page the same link is `a[href="..."]`, `a[aria-label="..."]` or `.aspect-card.lift[href]`; its ancestry differs
  // only in sibling positions (and whether a position is written at all: one card vs several).
  const shapes = [
    ['a[href="/tours/lantern-river-walk"]', "html > body > div:nth-child(1) > main > section:nth-child(2) > div > a:nth-child(1)"],
    ['a[aria-label="Open Lantern River Walk"]', "html > body > div:nth-child(1) > main > section:nth-child(2) > div > a:nth-child(7)"],
    [".aspect-card.lift[href]", "html > body > div:nth-child(1) > main > section:nth-child(4) > div > a"],
  ];
  const keys = shapes.map(([target, ancestry]) =>
    entriesFromAxe({ violations: [{ id: "label-content-name-mismatch", impact: "serious",
      nodes: [{ target: [target], ancestry: [ancestry], impact: "serious" }] }] }));
  assert.equal(new Set(keys.map((k) => k[0].hash)).size, 1, "one key for the three target shapes");
  assert.equal(keys.length, 3);
  // All three in one run: one entry, the alphabetically first label.
  const one = entriesFromAxe({ violations: [{ id: "label-content-name-mismatch", impact: "serious",
    nodes: shapes.map(([target, ancestry]) => ({ target: [target], ancestry: [ancestry], impact: "serious" })) }] });
  assert.equal(one.length, 1);
  assert.equal(one[0].selector, ".aspect-card.lift[href]");
  // Another place in the markup is another key.
  const other = entriesFromAxe({ violations: [{ id: "label-content-name-mismatch", impact: "serious",
    nodes: [{ target: ["a[href]"], ancestry: ["html > body > div > footer > a"], impact: "serious" }] }] });
  assert.notEqual(other[0].hash, one[0].hash);
});

test("entriesFromAxe keeps serious/critical, one entry per rule + selector, sorted", () => {
  const entries = entriesFromAxe(run(
    ["color-contrast", "serious", "tr:nth-child(1) > td"],
    ["color-contrast", "serious", "tr:nth-child(2) > td"],
    ["label", "critical", "#search"],
    ["region", "moderate", "main"],
    ["heading-order", "minor", "h4"],
  ));
  assert.deepEqual(entries.map((e) => [e.rule, e.impact, e.selector]), [
    ["color-contrast", "serious", "tr:nth-child(n) > td"],
    ["label", "critical", "#search"],
  ]);
  assert.deepEqual(entriesFromAxe({}), []);
  // A node rated below the gate inside a serious rule is not counted.
  assert.deepEqual(entriesFromAxe({ violations: [{ id: "x", impact: "serious", nodes: [{ target: ["p"], impact: "minor" }] }] }), []);
});

test("writeAxeRecord merges two runs of one page; readResults merges files per page", (t) => {
  const dir = scratch(t);
  writeAxeRecord(dir, "/login", run(["label", "critical", "#email"]));
  writeAxeRecord(dir, "/login", run(["color-contrast", "serious", ".hint"]));
  writeAxeRecord(dir, "/help", run());
  const res = readResults(dir);
  assert.deepEqual([...res.keys()].sort(), ["/help", "/login"]);
  assert.deepEqual(res.get("/login").map((e) => e.rule), ["color-contrast", "label"]);
  assert.deepEqual(res.get("/help"), []);
  const text = readFileSync(join(dir, recordFileName("/login")), "utf8");
  assert.doesNotMatch(text, /html|failureSummary/, "no page HTML or text in a record");
  assert.notEqual(recordFileName("/a?b"), recordFileName("/a-b"), "two keys never share a file");
  assert.equal(readResults(join(dir, "missing")).size, 0);
});

function baselineWith(pages) {
  return { ...emptyBaseline(), pages };
}
const E = (rule, sel) => ({ rule, hash: selectorHash(sel), selector: sel });

test("compare: new finding on a listed page fails; fixed, unseeded and unchecked are reported", () => {
  const base = baselineWith({ "/login": [E("label", "#email")], "/gone": [E("label", "#x")], "/clean": [] });
  const results = new Map([
    ["/login", [E("color-contrast", ".hint")]],
    ["/clean", []],
    ["/new-page", [E("label", "#q")]],
  ]);
  const cmp = compare(base, results);
  assert.equal(cmp.checked, 3);
  assert.deepEqual(cmp.regressions.map((r) => [r.page, r.rule]), [["/login", "color-contrast"]]);
  assert.deepEqual(cmp.fixed.map((r) => [r.page, r.rule]), [["/login", "label"]]);
  assert.deepEqual(cmp.unseeded.map((u) => u.page), ["/new-page"]);
  assert.deepEqual(cmp.unchecked, ["/gone"]);
  const md = reportMarkdown(cmp);
  assert.match(md, /New findings/);
  assert.match(md, /Not in the baseline yet: `\/new-page`/);
  // A clean run against the same baseline: nothing new.
  assert.equal(compare(base, new Map([["/login", [E("label", "#email")]]])).regressions.length, 0);
});

test("compare --strict: an unseeded page with a finding fails, a clean unseeded page passes", () => {
  const base = baselineWith({ "/login": [] });
  const results = new Map([["/login", []], ["/clean-new", []], ["/new-page", [E("label", "#q")]]]);
  assert.deepEqual(compare(base, results).unseededFailures, [], "off by default");
  const cmp = compare(base, results, { strict: true });
  assert.deepEqual(cmp.regressions, []);
  assert.deepEqual(cmp.unseededFailures.map((r) => [r.page, r.rule]), [["/new-page", "label"]]);
  const md = reportMarkdown(cmp);
  assert.match(md, /new findings/);
  assert.match(md, /Findings on pages not in the baseline/);
});

test("updatedBaseline prunes fixed, seeds unseeded, never adds to a listed page; text is stable", () => {
  const base = baselineWith({ "/login": [E("label", "#email"), E("color-contrast", ".hint")], "/gone": [E("label", "#x")] });
  const results = new Map([
    ["/login", [E("label", "#email"), E("aria-hidden-focus", "#late")]],
    ["/seeded", [E("label", "#q")]],
  ]);
  const next = updatedBaseline(base, results);
  assert.deepEqual(next.pages["/login"].map((e) => e.rule), ["label"], "fixed pruned, the new one not frozen");
  assert.deepEqual(next.pages["/seeded"].map((e) => e.rule), ["label"]);
  assert.deepEqual(next.pages["/gone"].map((e) => e.rule), ["label"], "a page not opened keeps its entries");
  const text = baselineText(next);
  assert.equal(text, baselineText(JSON.parse(text)), "idempotent");
  assert.ok(text.indexOf('"/gone"') < text.indexOf('"/login"'), "pages sorted");
});

test("shrinkProblems: growth on a base page refused, a new page may seed once, a page may go", () => {
  const base = baselineWith({ "/login": [E("label", "#email")], "/old": [E("label", "#x")] });
  assert.deepEqual(shrinkProblems(base, baselineWith({ "/login": [E("label", "#email")] })), []);
  assert.deepEqual(shrinkProblems(base, baselineWith({ "/login": [], "/new": [E("label", "#n")] })), []);
  const grown = shrinkProblems(base, baselineWith({ "/login": [E("label", "#email"), E("color-contrast", ".hint")] }));
  assert.equal(grown.length, 1);
  assert.match(grown[0], /\/login: new baseline entry color-contrast/);
});

test("readBaseline: a missing file is empty, a malformed one throws", (t) => {
  const dir = scratch(t);
  assert.deepEqual(readBaseline(join(dir, "none.json")).pages, {});
  writeFileSync(join(dir, "bad.json"), JSON.stringify({ pages: { "/x": [{ rule: "label" }] } }));
  assert.throws(() => readBaseline(join(dir, "bad.json")), /rule, hash/);
  writeFileSync(join(dir, "list.json"), JSON.stringify({ pages: [] }));
  assert.throws(() => readBaseline(join(dir, "list.json")), /not an axe baseline/);
  // A version 1 file hashed the target selector: its keys mean something else, re-seed it.
  assert.equal(BASELINE_VERSION, 2);
  writeFileSync(join(dir, "v1.json"), JSON.stringify({ version: 1, pages: { "/x": [] } }));
  assert.throws(() => readBaseline(join(dir, "v1.json")), /version 1.*delete the file/);
  assert.equal(readBaseline(join(dir, "none.json")).version, 2);
});

test("baselineCounts per page and rule", () => {
  const c = baselineCounts(baselineWith({ "/a": [E("label", "#1x"), E("color-contrast", ".b")], "/b": [] }));
  assert.deepEqual(c, { pages: 2, clean: 1, findings: 2, perRule: { "color-contrast": 1, label: 1 } });
});

test("CLI: check exit codes, update writes, shrink and counts", (t) => {
  const out = quiet(t);
  const dir = scratch(t);
  const results = join(dir, "a11y");
  const baseline = join(dir, "axe-baseline.json");
  writeAxeRecord(results, "/login", run(["label", "critical", "#email"]));
  // No baseline yet: the page is unseeded, the check passes.
  assert.equal(main(["check", "--baseline", baseline, "--results", results]), 0);
  assert.equal(main(["update", "--baseline", baseline, "--results", results]), 0);
  assert.deepEqual(Object.keys(readBaseline(baseline).pages), ["/login"]);
  assert.equal(main(["check", "--baseline", baseline, "--results", results]), 0);
  // A new finding on the seeded page fails, and the summary file gets the report.
  writeAxeRecord(results, "/login", run(["color-contrast", "serious", ".hint"]));
  const summary = join(dir, "summary.md");
  assert.equal(main(["check", "--baseline", baseline, "--results", results, "--summary", summary]), 1);
  assert.match(readFileSync(summary, "utf8"), /color-contrast/);
  assert.ok(out.some((l) => l.startsWith("::error::axe color-contrast")));
  // shrink: the head grown against the base is refused.
  const grown = join(dir, "grown.json");
  const g = readBaseline(baseline);
  g.pages["/login"].push(E("color-contrast", ".hint"));
  writeFileSync(grown, baselineText(g));
  assert.equal(main(["shrink", baseline, grown]), 1);
  assert.equal(main(["shrink", grown, baseline]), 0);
  assert.equal(main(["counts", baseline]), 0);
  // --strict: an unseeded page with a finding fails; the seeded page alone (no new finding) passes.
  const strictResults = join(dir, "a11y-strict");
  writeAxeRecord(strictResults, "/login", run(["label", "critical", "#email"]));
  assert.equal(main(["check", "--baseline", baseline, "--results", strictResults, "--strict"]), 0);
  writeAxeRecord(strictResults, "/help", run(["label", "critical", "#q"]));
  assert.equal(main(["check", "--baseline", baseline, "--results", strictResults]), 0);
  assert.equal(main(["check", "--strict", "--baseline", baseline, "--results", strictResults]), 1);
  assert.ok(out.some((l) => l.includes("not in the baseline, --strict")));
  assert.equal(main(["check", "--baseline", baseline]), 2);
  assert.equal(main(["nope"]), 2);
  writeFileSync(join(dir, "bad.json"), "{");
  assert.equal(main(["counts", join(dir, "bad.json")]), 2);
});

test("axe-gate.mjs stays loadable by Playwright's CommonJS spec loader (no import.meta)", () => {
  // S304: the CIS and Booking specs run under Playwright's CJS transform, which fails on `import.meta` in an imported
  // .mjs ("Cannot use 'import.meta' outside a module"); the CLI guard compares the script's base name instead.
  const src = readFileSync(new URL("../app/_kit/core/axe-gate.mjs", import.meta.url), "utf8");
  assert.doesNotMatch(src.replace(/^\s*\/\/.*$/gm, ""), /import\.meta/);
});
