// frontend/lib/kitFilterTable.test.mjs
// AA-1235 / AA-1236 (S300 UI audit P2-02, P2-03) — the kit list patterns:
//   filterState.ts      the active-filter chips and the phone "Filters (n)" count (selects, segments, date range, page keys)
//   FilterChips.tsx     a named list of removable chips (the name holds the visible words) + a neutral "Clear filters"
//   dataTableView.ts    body state (empty / no match / rows), light chrome, groups, phone card columns by priority
//   DataTable.tsx       the no-match state and its Clear button, group header rows, caption + region, light chrome
// Run: npm run test:unit. Same harness as kitDataTableRows.test.mjs (transpiled core, react-dom/server).

import assert from "node:assert/strict";
import { readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { createRequire } from "node:module";
import { scratchDir } from "./testScratch.mjs";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const CORE = join(FRONTEND, "app", "_kit", "core");
const require = createRequire(join(FRONTEND, "package.json"));
const ts = require("typescript");

let dir;
let D; // DataTable
let V; // dataTableView
let F; // filterState
let C; // FilterChips
let M; // kit messages
let React;
let render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-filtertable-");
  for (const name of readdirSync(CORE).filter((n) => /\.(ts|tsx)$/.test(n))) {
    const src = readFileSync(join(CORE, name), "utf8");
    const out = ts.transpileModule(src, {
      compilerOptions: {
        module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
        verbatimModuleSyntax: false, isolatedModules: true,
      },
      fileName: name,
    }).outputText.replace(/(from\s+|import\s*\(\s*|import\s+)(["'])(\.\/[^"']+)\2/g, "$1$2$3.mjs$2");
    writeFileSync(join(dir, name.replace(/\.(ts|tsx)$/, ".mjs")), out);
  }
  const load = (n) => import(pathToFileURL(join(dir, n)).href);
  [D, V, F, C, M] = await Promise.all([
    load("DataTable.mjs"), load("dataTableView.mjs"), load("filterState.mjs"), load("FilterChips.mjs"),
    load("kit.messages.mjs"),
  ]);
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const h = (...a) => React.createElement(...a);
const getter = (q) => (k) => q[k] ?? "";

// Invented names only.
const SPEC = {
  selects: [{ key: "country", label: "Country", options: [{ value: "vl", label: "Veloria" }, { value: "ms", label: "Mistland" }] }],
  segments: [{ key: "when", label: "Uploaded", options: [{ value: "", label: "All time" }, { value: "week", label: "Last 7 days" }] }],
  dateRange: { fromKey: "from", toKey: "to", label: "Created" },
  extraChips: [{ key: "owner", label: "Owner", valueLabel: (v) => (v === "u1" ? "Ada Lantern" : v) }],
  extraKeys: ["owner", "step"],
};

// ── filterState ───────────────────────────────────────────────────────────────────────────────────────────────────


/** The markup without <style> elements, repeated until stable (CodeQL js/incomplete-multi-character-sanitization). */
function withoutStyles(html) {
  for (let prev = ""; prev !== html; ) {
    prev = html;
    html = html.replace(/<style[\s\S]*?<\/style>/g, "");
  }
  return html;
}

test("no filter set: no chip and a zero count", () => {
  assert.deepEqual(F.filterChips(SPEC, getter({})), []);
  assert.equal(F.activeFilterCount(SPEC, getter({})), 0);
});

test("a chip per active filter, in the bar's order, with option labels", () => {
  const chips = F.filterChips(SPEC, getter({ owner: "u1", when: "week", country: "vl", q: "lantern" }));
  assert.deepEqual(chips.map((c) => [c.id, c.label, c.value]), [
    ["country", "Country", "Veloria"],
    ["when", "Uploaded", "Last 7 days"],
    ["owner", "Owner", "Ada Lantern"],
  ]);
  assert.equal(F.chipText(chips[0]), "Country: Veloria");
});

test("the search box never makes a chip; an unknown value still shows, raw, so it can be removed", () => {
  const chips = F.filterChips(SPEC, getter({ q: "lantern", country: "zz" }));
  assert.deepEqual(chips.map((c) => c.value), ["zz"]);
});

test("the date range is one chip that clears both keys; one side reads as a bound", () => {
  const both = F.filterChips(SPEC, getter({ from: "2026-10-01", to: "2026-10-31" }), (v) => v.split("-").reverse().join("/"));
  assert.equal(both.length, 1);
  assert.equal(both[0].value, "01/10/2026 – 31/10/2026");
  assert.deepEqual(both[0].keys, ["from", "to"]);
  assert.equal(F.filterChips(SPEC, getter({ from: "2026-10-01" }))[0].value, "≥ 2026-10-01");
  assert.equal(F.filterChips(SPEC, getter({ to: "2026-10-31" }))[0].value, "≤ 2026-10-31");
});

test("the phone count adds the page's keys that have no chip, once each", () => {
  assert.equal(F.activeFilterCount(SPEC, getter({ country: "vl", owner: "u1", step: "s3" })), 3);
  assert.equal(F.activeFilterCount(SPEC, getter({ step: "s3" })), 1);
});

// ── FilterChips ───────────────────────────────────────────────────────────────────────────────────────────────────

test("the search box follows an outside URL change (Clear filters, back/forward), not the echo of its own write", () => {
  const next = F.searchBoxAfterUrlChange;
  // A table's Clear filters (or a chip) empties the URL value: the box empties too.
  assert.equal(next({ url: "", written: null, typed: "lantern" }), "");
  assert.equal(next({ url: "", written: "lantern", typed: "lantern" }), "");
  // Back/forward to another search: the box shows it.
  assert.equal(next({ url: "ridge", written: null, typed: "lantern" }), "ridge");
  assert.equal(next({ url: "ridge", written: "lantern", typed: "lantern" }), "ridge");
  // The echo of the box's own write keeps what is typed: a trailing space, or letters typed since the write.
  assert.equal(next({ url: "lantern", written: "lantern", typed: "lantern " }), "lantern ");
  assert.equal(next({ url: "lant", written: "lant", typed: "lantern" }), "lantern");
  // FilterBar wires the rule in render (previous-value pattern) and records each write it makes.
  const src = readFileSync(join(CORE, "FilterBar.tsx"), "utf8");
  assert.match(src, /if \(urlQ !== seenUrlQ\) \{[\s\S]*?setQ\(searchBoxAfterUrlChange\(/);
  assert.match(src, /setWritten\(value\);\s*set\(searchKey, value \|\| null\)/);
});

test("chips are a named list; each name holds its visible words; Clear filters is a muted text button", () => {
  const html = render(h(C.FilterChips, {
    chips: [{ id: "country", label: "Country", value: "Veloria" }], onRemove: () => {}, onClear: () => {},
  }));
  assert.match(html, /<ul aria-label="Active filters"/);
  assert.match(html, /aria-label="Remove Country: Veloria"/);
  assert.match(html, /data-kit-filter-chip="country"/);
  assert.match(html, /aa-kit-link--muted[^>]*data-testid="kit-filter-chips-clear"|data-testid="kit-filter-chips-clear"[^>]*aa-kit-link--muted/);
  assert.match(html, />Clear filters</);
  assert.doesNotMatch(withoutStyles(html), /danger|--aa-red/);
});

test("no chip: nothing drawn; no onClear: no clear button", () => {
  assert.equal(render(h(C.FilterChips, { chips: [], onRemove: () => {} })), "");
  const html = render(h(C.FilterChips, { chips: [{ id: "a", label: "A", value: "b" }], onRemove: () => {} }));
  assert.doesNotMatch(html, /kit-filter-chips-clear/);
});

test("the filter words exist in both languages; Clear filters replaced the red Reset filters", () => {
  const { en, vi } = M.KIT_MESSAGES;
  assert.equal(en.resetFilters, "Clear filters");
  assert.equal(vi.resetFilters, "Xoá bộ lọc");
  assert.equal(en.filtersButton(0), "Filters");
  assert.equal(en.filtersButton(2), "Filters (2)");
  assert.equal(vi.filtersButton(2), "Bộ lọc (2)");
  for (const k of ["filtersTitle", "showResults", "activeFilters", "noMatchTitle", "noMatchDescription"]) {
    assert.ok(typeof en[k] === "string" && en[k] && typeof vi[k] === "string" && vi[k], k);
  }
  const bar = readFileSync(join(CORE, "FilterBar.tsx"), "utf8");
  assert.doesNotMatch(bar, /aa-kit-filter-reset\{color:\$\{K\.danger\}/);
});

// ── dataTableView ─────────────────────────────────────────────────────────────────────────────────────────────────

test("bodyState: rows, empty, and no match from the search box or the page's filters", () => {
  const base = { total: 0, shown: 0, dataCount: 0, searchActive: false, filtered: false };
  assert.equal(V.bodyState(base), "empty");
  assert.equal(V.bodyState({ ...base, filtered: true }), "nomatch");
  assert.equal(V.bodyState({ ...base, dataCount: 5, searchActive: true }), "nomatch");
  assert.equal(V.bodyState({ ...base, total: 5, shown: 5, dataCount: 5 }), "rows");
  // Server paging: the page has rows, the box hides them all: still no match (not a blank body).
  assert.equal(V.bodyState({ total: 120, shown: 0, dataCount: 20, searchActive: true, filtered: false }), "nomatch");
  // A search on an empty list is the empty state (nothing to match).
  assert.equal(V.bodyState({ ...base, searchActive: true }), "empty");
});

test("lightChrome: only when no page size could add a second page", () => {
  assert.equal(V.lightChrome(8, 25, [10, 25, 50]), true);
  assert.equal(V.lightChrome(10, 25, [10, 25, 50]), true);
  assert.equal(V.lightChrome(11, 25, [10, 25, 50]), false);
  assert.equal(V.lightChrome(5, 3, [3, 10]), false);
  assert.equal(V.lightChrome(4, 3, [10]), false);
});

test("groupRows: groups in first-row order, rows keep their order", () => {
  const rows = [{ g: "b", n: 1 }, { g: "a", n: 2 }, { g: "b", n: 3 }, { g: "a", n: 4 }];
  assert.deepEqual(V.groupRows(rows, (r) => r.g).map((x) => [x.key, x.rows.map((r) => r.n)]), [["b", [1, 3]], ["a", [2, 4]]]);
});

test("phoneCardColumns: all without priority; with it, priorities first, then unlabelled cells", () => {
  const cols = [
    { id: "name" }, { id: "agency", meta: { priority: 2 } }, { id: "notes" }, { id: "status", meta: { priority: 1 } },
    { id: "menu", meta: { hideLabelOnCard: true } }, { id: "pax", meta: { priority: 3, align: "right" } },
  ];
  assert.deepEqual(V.phoneCardColumns(cols, "name"), ["status", "agency", "pax", "menu"]);
  assert.deepEqual(V.phoneCardColumns([{ id: "name" }, { id: "a" }, { id: "b" }], "name"), ["a", "b"]);
});

// ── DataTable ─────────────────────────────────────────────────────────────────────────────────────────────────────

const ROWS = [
  { id: "a1", name: "Lantern Valley Walk", region: "North" },
  { id: "b2", name: "Misty Ridge Cycle", region: "South" },
  { id: "c3", name: "Coral Bay Kayak", region: "North" },
];
const COLUMNS = [
  { id: "name", header: "Trip", accessorFn: (r) => r.name },
  { id: "region", header: "Region", accessorFn: (r) => r.region },
];
function table(extra = {}) {
  return render(h(D.DataTable, { data: ROWS, columns: COLUMNS, tableId: "t", getRowId: (r) => r.id, searchable: false, ...extra }));
}

test("a search that hides every row shows the no-match state with Clear filters, not the empty state", () => {
  const html = table({ searchable: true, initialSearch: "zzz-nothing", emptyTitle: "No trips yet" });
  assert.match(html, /data-testid="kit-datatable-nomatch"/);
  assert.match(html, /No rows match/);
  assert.match(html, /data-testid="kit-datatable-clear-filters"/);
  assert.doesNotMatch(html, /No trips yet/);
});

test("filtered + no row: the page's no-match words; Clear only when the page can clear", () => {
  const withClear = table({ data: [], filtered: true, noMatchTitle: "No trip matches", onClearFilters: () => {} });
  assert.match(withClear, /No trip matches/);
  assert.match(withClear, /kit-datatable-clear-filters/);
  assert.doesNotMatch(table({ data: [], filtered: true }), /kit-datatable-clear-filters/);
  const empty = table({ data: [], emptyTitle: "No trips yet" });
  assert.match(empty, /No trips yet/);
  assert.doesNotMatch(empty, /kit-datatable-nomatch/);
});

test("light chrome: rows that fit one smallest page draw no pager, no Columns button, no empty toolbar", () => {
  const html = table();
  assert.doesNotMatch(html, /data-kit-page-size/);
  assert.doesNotMatch(html, / Columns</);
  const forced = table({ columnPicker: true });
  assert.match(forced, / Columns</);
  const many = Array.from({ length: 30 }, (_, i) => ({ id: `r${i}`, name: `Trip ${i}`, region: "North" }));
  const full = table({ data: many });
  assert.match(full, /data-kit-page-size/);
  assert.match(full, / Columns</);
});

test("groupBy: one tbody per group headed by a rowgroup cell, in first-row order, with its count", () => {
  const html = table({ groupBy: (r) => r.region });
  const heads = [...html.matchAll(
    /<tbody data-testid="kit-datatable-group" data-kit-group="([^"]+)"><tr><th colSpan="2" scope="rowgroup"/g,
  )].map((m) => m[1]);
  assert.deepEqual(heads, ["North", "South"]);
  assert.doesNotMatch(html, /scope="colgroup"/);
  // The body test id moves to the table (one per table); each group's rows sit in that group's tbody.
  assert.equal(html.match(/data-testid="kit-datatable-body"/g)?.length, 1);
  assert.match(html, /<table data-testid="kit-datatable-body"/);
  const north = html.slice(html.indexOf('data-kit-group="North"'), html.indexOf('data-kit-group="South"'));
  assert.equal(north.match(/data-kit-row=""/g)?.length, 2);
  // Ungrouped: one tbody, no group header cell.
  const flat = table();
  assert.equal(flat.match(/<tbody/g)?.length, 1);
  assert.match(flat, /<tbody data-testid="kit-datatable-body">/);
  assert.doesNotMatch(flat, /scope="rowgroup"/);
  // North's two rows come before South's header.
  const iNorth2 = html.indexOf("Coral Bay Kayak");
  const iSouth = html.indexOf('data-kit-group="South"');
  assert.ok(iNorth2 > 0 && iNorth2 < iSouth);
  assert.match(table({ groupBy: (r) => r.region, groupLabel: (k, rows) => `Region ${k} (${rows.length})` }), /Region North \(2\)/);
});

test("caption: a hidden caption and a named region", () => {
  const html = table({ caption: "Trips waiting for review" });
  assert.match(html, /<caption style="[^"]*position:absolute[^"]*">Trips waiting for review<\/caption>/);
  assert.match(html, /role="region" aria-label="Trips waiting for review"/);
  assert.doesNotMatch(table(), /<caption/);
});
