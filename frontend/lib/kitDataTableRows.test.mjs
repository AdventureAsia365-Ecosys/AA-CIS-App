// frontend/lib/kitDataTableRows.test.mjs
// AA-1008 (S6f, root ADR 0016 decision 7) — the kit DataTable's row hooks (app/_kit/core/DataTable.tsx): `rowTestId`
// names each row (AA-Partner's trip ledger `line-<id>`, which replaced its raw <table>), every row keeps the kit's own
// `data-kit-row` hook, and without `rowTestId` the rows stay "kit-datatable-row" (the smoke helpers count those).
// Run: npm run test:unit. Same harness as kitModal.test.mjs (transpiled core, react-dom/server).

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
let D; // DataTable module
let S; // dataTableSearch module (S280)
let L; // dataTableSelection module (AA-1243)
let V; // dataTableView module
let H; // dataTableHeader module
let React;
let render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-dtrows-");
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
  D = await import(pathToFileURL(join(dir, "DataTable.mjs")).href);
  S = await import(pathToFileURL(join(dir, "dataTableSearch.mjs")).href);
  L = await import(pathToFileURL(join(dir, "dataTableSelection.mjs")).href);
  V = await import(pathToFileURL(join(dir, "dataTableView.mjs")).href);
  H = await import(pathToFileURL(join(dir, "dataTableHeader.mjs")).href);
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const h = (...a) => React.createElement(...a);
const ROWS = [{ id: "a1", name: "Alpha" }, { id: "b2", name: "Beta" }];
const COLUMNS = [{ id: "name", header: "Name", accessorFn: (r) => r.name }];

function table(extra = {}) {
  return render(h(D.DataTable, { data: ROWS, columns: COLUMNS, tableId: "t", getRowId: (r) => r.id, searchable: false, ...extra }));
}

test("rowTestId names every row; data-kit-row stays on each", () => {
  const html = table({ rowTestId: (r) => `line-${r.id}` });
  assert.match(html, /<tr data-testid="line-a1" data-kit-row=""/);
  assert.match(html, /<tr data-testid="line-b2" data-kit-row=""/);
  assert.doesNotMatch(html, /kit-datatable-row/);
});

test("without rowTestId the rows keep the kit test id", () => {
  const html = table();
  assert.equal((html.match(/data-testid="kit-datatable-row" data-kit-row=""/g) ?? []).length, 2);
});

// S280 (AA-1096): the search box has an accessible name; `searchText` lets it match what the cells do not show (a
// tenant slug, a request id); `initialSearch` opens the table filtered.

test("the search box is named for a screen reader", () => {
  const html = table({ searchable: true });
  assert.match(html, /<input[^>]*aria-label="Search this table"/);
  assert.match(table({ searchable: true, searchLabel: "Search requests" }), /aria-label="Search requests"/);
});

test("searchText matches values the cells do not show", () => {
  const rows = (html) => (html.match(/data-kit-row=""/g) ?? []).length;
  const extra = (r) => (r.id === "b2" ? "beta-slug req-42" : "alpha-slug");
  assert.equal(rows(table({ searchable: true, initialSearch: "req-42", searchText: extra })), 1);
  assert.equal(rows(table({ searchable: true, initialSearch: "beta", searchText: extra })), 1);
  assert.equal(rows(table({ searchable: true, initialSearch: "req-42" })), 0);   // without it the slug is not searched
  assert.equal(rows(table({ searchable: true, initialSearch: "", searchText: extra })), 2);
});

test("dataTableSearchMatch: extra text or a text/number cell, case-insensitive", () => {
  assert.equal(S.dataTableSearchMatch("Lotus lotus-trails", "x", "LOTUS-T"), true);
  assert.equal(S.dataTableSearchMatch(null, 42, "4"), true);
  assert.equal(S.dataTableSearchMatch(null, { a: 1 }, "a"), false);
  assert.equal(S.dataTableSearchMatch(undefined, undefined, "  "), true);
});

test("searchFilterState keys the filter on the rows' search texts, by value", () => {
  const extra = (r) => r.slug;
  const rows = [{ slug: "lotus" }, { slug: "mekong" }];
  assert.equal(S.searchFilterState(rows, undefined, "lo"), "lo");          // no searchText: the plain query
  assert.equal(S.searchFilterState(rows, extra, "  "), "  ");              // no query: nothing to key
  const a = S.searchFilterState(rows, extra, "lo");
  assert.equal(a, S.searchFilterState(rows.map((r) => ({ ...r })), extra, "lo"));   // same texts: same state
  assert.notEqual(a, S.searchFilterState([{ slug: "lotus-trails" }, { slug: "mekong" }], extra, "lo"));
  assert.equal(S.searchQueryOf(a), "lo");
  assert.equal(S.searchQueryOf("plain"), "plain");
  assert.equal(S.searchQueryOf(undefined), "");
  assert.equal(S.dataTableSearchMatch("lotus", "x", a), true);            // the match reads the query only
  assert.equal(S.dataTableSearchMatch("mekong", "x", a), false);
});

test("a row text that changes after the query re-runs the search (a lookup loaded late)", () => {
  const rows = (html) => (html.match(/data-kit-row=""/g) ?? []).length;
  const before = (r) => r.id;                                   // the tenant map has not loaded yet
  const after = (r) => (r.id === "b2" ? "b2 lotus-trails" : r.id);
  assert.equal(rows(table({ searchable: true, initialSearch: "lotus", searchText: before })), 0);
  assert.equal(rows(table({ searchable: true, initialSearch: "lotus", searchText: after })), 1);
});

// AA-1243: the page size of the first HTML, the pager's sizes, the sort button, "select all", controlled selection.
const THIRTY = Array.from({ length: 30 }, (_, i) => ({ id: `r${i}`, name: `Row ${i}` }));
const rowCount = (html) => (html.match(/data-kit-row=""/g) ?? []).length;
const sortButtons = (html) => html.match(/<button[^>]*data-kit-sort=""[^>]*>/g) ?? [];

test("the first HTML has the page's own number of rows, not 10", () => {
  assert.equal(rowCount(table({ data: THIRTY })), 25);
  assert.equal(rowCount(table({ data: THIRTY, pageSize: 14 })), 14);
  assert.equal(rowCount(table({ data: THIRTY, paginate: false })), 30);
});

test("the pager offers the size in use when it is not one of the options", () => {
  assert.match(table({ data: THIRTY, pageSize: 14 }), /<option value="14" selected="">/);
  assert.deepEqual(V.pageSizeChoices([10, 25, 50], 14), [10, 14, 25, 50]);
  assert.deepEqual(V.pageSizeChoices([10, 25], 25), [10, 25]);
});

test("setClientPageSize: with server paging the size is remembered, the table is not told", () => {
  const calls = [];
  const o = { remember: (n) => calls.push(["remember", n]), table: (n) => calls.push(["table", n]) };
  V.setClientPageSize(50, { ...o, server: false });
  V.setClientPageSize(10, { ...o, server: true });
  assert.deepEqual(calls, [["remember", 50], ["table", 50], ["remember", 10]]);
});

test("a sortable string header is a button; blank and unsortable headers have none", () => {
  const html = table();
  assert.match(html, /<th[^>]*><span[^>]*><button type="button" data-kit-sort=""[^>]*>Name<\/button><\/span><\/th>/);
  assert.equal(sortButtons(table({ columns: [{ ...COLUMNS[0], enableSorting: false }] })).length, 0);
  assert.equal(sortButtons(table({ columns: [{ ...COLUMNS[0], header: "" }] })).length, 0);
  assert.equal(sortButtons(table({ columns: [{ id: "x", header: "Actions" }] })).length, 0);   // no accessor
  assert.match(table({ sorting: [{ id: "name", desc: true }], onSortingChange: () => {} }), /<th aria-sort="descending"/);
});

test("a function header keeps its own button and gets a named sort button after it", () => {
  const html = table({ columns: [{ ...COLUMNS[0], header: () => h("span", null, "Name ", h("button", { id: "tip" }, "i")) }] });
  assert.equal(sortButtons(html).length, 1);
  assert.match(html, /<button id="tip">i<\/button><\/span><button type="button" data-kit-sort="" aria-label="Sort by name"/);
});

test("headerClickSorts: the sort button and the plain header sort, another button or its tip does not", () => {
  const inside = (control) => ({ closest: () => control });
  assert.equal(H.headerClickSorts(inside(null)), true);
  assert.equal(H.headerClickSorts(inside({ hasAttribute: (a) => a === "data-kit-sort" })), true);
  assert.equal(H.headerClickSorts(inside({ hasAttribute: () => false })), false);
});

test("selectAllState counts only the rows it covers", () => {
  const rows = [{ id: "a" }, { id: "b" }];
  assert.deepEqual(L.selectAllState(rows, { z: true }), { total: 2, selected: 0, all: false, some: false });
  assert.deepEqual(L.selectAllState(rows, { a: true, z: true }), { total: 2, selected: 1, all: false, some: true });
  assert.deepEqual(L.selectAllState(rows, { a: true, b: true }), { total: 2, selected: 2, all: true, some: false });
  assert.equal(L.selectAllState([], { a: true }).all, false);
});

test("controlled selection: the caller's ids tick the rows; an id with no row is not counted", () => {
  const seen = [];
  const bulkActions = ({ selectedRows }) => { seen.push(selectedRows.map((r) => r.id)); return null; };
  const html = table({ enableSelection: true, selectedIds: ["b2", "gone"], onSelectedIdsChange: () => {}, bulkActions });
  assert.equal((html.match(/type="checkbox"[^>]*checked=""/g) ?? []).length, 1);
  assert.deepEqual(seen.at(-1), ["b2"]);
  assert.match(html, /1 selected/);
  assert.deepEqual(L.idsOf({ a: true, b: false, c: true }), ["a", "c"]);
  assert.deepEqual(L.selectionOf(["a"]), { a: true });
});
