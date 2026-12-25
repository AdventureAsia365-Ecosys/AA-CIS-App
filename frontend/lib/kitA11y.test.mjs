// frontend/lib/kitA11y.test.mjs
// AA-1131 (S283 UI audit, batch K1) — the accessibility fixes in the kit core (app/_kit/core), the copy every app
// vendors. Run: npm run test:unit. Same harness as kitDataTableRows.test.mjs (transpiled core, react-dom/server); the
// browser half (Tab to a row, Enter, the trap, Escape and the focus return) is the visual job's keyboard check on the
// kit gallery (tests/e2e/visual/a11y.spec.ts).
// Checks:
//   1. DataTable (+ dataTableRows.tsx): the page-size select is named ("Rows per page", EN + VI) and marked data-kit-page-size; rows are
//      keyboard targets (tabindex 0, data-kit-row-open) only when the table has onRowClick; the focus ring rule;
//      rowKeyOpens (Enter / Space on the row itself, never a key on a control inside the row);
//   2. Drawer: named by its title (aria-labelledby = the title's id), else ariaLabel, else "Dialog"; focusable as a
//      whole (tabindex -1) for the no-control case; trapTarget (the Tab cycle) and focusables (hidden and nested-dialog
//      elements left out);
//   3. PageFrame: the <main> of both variants is position: relative (an sr-only child cannot grow the document);
//   4. PageHeader: the kit's own layout CSS (text basis 420 px when description AND actions, stack below 768 px);
//   5. CIS shell sidebar (app/_kit/Sidebar.tsx, not core): the Collapse toggle sits outside the scrolling part;
//   6. LangSwitch: each button's accessible name is its visible code (no aria-label), the endonym is its title
//      (WCAG 2.5.3 label in name, axe label-content-name-mismatch; AA-1394).
//   7. CIS admin shell (Topbar, Sidebar, NotificationsBell; not core) and the Photos page (AA-1393 axe follow-up): every
//      aria-label holds the control's visible words in order, checked the way axe does (tokens, contiguous), EN + VI;
//      the Photos drop-downs are named and its in-text job links are underlined.
//   8. AA-1230 (S300 audit P1-07): the DataTable loader is a role="status" region (axe aria-prohibited-attr), a blank
//      header (an actions column) reads "Actions" to a screen reader (empty-table-header), the NavGroup header is 32 px
//      or more (target-size), the CIS sidebar logo and items and the bottom nav items are links, and the bottom nav
//      Review count sits after its label inside the name (label-content-name-mismatch).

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
let R; // dataTableRows (the keyboard half of a clickable row)
let H; // PageHeaderStyles
let Dr; // Drawer
let F; // PageFrame
let P; // primitives
let I; // useI18n (the provider)
let M; // kit.messages
let L; // LangSwitch
let SH; // the CIS shell messages (app/_kit/shell.messages.ts)
let PHM; // the Photos page messages (app/admin/photos/messages.ts)
let React;
let render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-a11y-");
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
  D = await load("DataTable.mjs");
  R = await load("dataTableRows.mjs");
  H = await load("PageHeaderStyles.mjs");
  Dr = await load("Drawer.mjs");
  F = await load("PageFrame.mjs");
  P = await load("primitives.mjs");
  I = await load("useI18n.mjs");
  M = await load("kit.messages.mjs");
  L = await load("LangSwitch.mjs");
  // Two app (non-core) dictionaries, transpiled beside the core with their i18n import pointed at it (and the shell's
  // product name, lib/productName.ts, beside them).
  writeFileSync(join(dir, "productName.mjs"), ts.transpileModule(readFileSync(join(FRONTEND, "lib", "productName.ts"), "utf8"),
    { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText);
  for (const [rel, out] of [[["shell.messages.ts"], "shell.messages.mjs"], [["..", "admin", "photos", "messages.ts"], "photos.messages.mjs"]]) {
    const src = readFileSync(join(FRONTEND, "app", "_kit", ...rel), "utf8").replace(/(["'])(?:\.\/|\.\.\/\.\.\/_kit\/)core\/i18n\1/, '"./i18n.mjs"')
      .replace(/(["'])\.\.\/\.\.\/lib\/productName\1/, '"./productName.mjs"');
    writeFileSync(join(dir, out), ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText);
  }
  SH = (await load("shell.messages.mjs")).SHELL_MESSAGES;
  PHM = (await load("photos.messages.mjs")).PH;
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const h = (...a) => React.createElement(...a);
const ROWS = [{ id: "a1", name: "Lantern Valley Walk" }, { id: "b2", name: "Misty Ridge Cycle" }];
const COLUMNS = [{ id: "name", header: "Trip", accessorFn: (r) => r.name }];

function table(extra = {}) {
  return render(h(D.DataTable, { data: ROWS, columns: COLUMNS, tableId: "t", getRowId: (r) => r.id, searchable: false, ...extra }));
}

// ── 1. DataTable ─────────────────────────────────────────────────────────────────────────────────────────────────

test("the page-size select has an accessible name and the kit hook", () => {
  // AA-1236: more rows than the smallest page size, so the table keeps its pager (light chrome hides it otherwise).
  const html = table({ data: Array.from({ length: 12 }, (_, i) => ({ id: `r${i}`, name: `Invented trip ${i}` })) });
  const select = html.match(/<select[^>]*>/)?.[0] ?? "";
  assert.match(select, /aria-label="Rows per page"/);
  assert.match(select, /data-kit-page-size=""/);
});

test("the page-size name is translated (kit messages, VI)", () => {
  assert.equal(M.KIT_MESSAGES.en.rowsPerPage, "Rows per page");
  assert.equal(M.KIT_MESSAGES.vi.rowsPerPage, "Số dòng mỗi trang");
  assert.equal(M.KIT_MESSAGES.vi.dialog, "Hộp thoại");
});

test("rows are keyboard targets only when the table opens them (onRowClick)", () => {
  const off = table();
  assert.doesNotMatch(off, /<tr[^>]*data-kit-row-open/);
  assert.doesNotMatch(off, /<tr[^>]*tabindex/i);
  const on = table({ onRowClick: () => {} });
  const rows = on.match(/<tr[^>]*data-kit-row=""[^>]*>/g) ?? [];
  assert.equal(rows.length, 2);
  for (const tr of rows) {
    assert.match(tr, /tabindex="0"/i);
    assert.match(tr, /data-kit-row-open=""/);
  }
  // The header row is never a target.
  assert.doesNotMatch(on.match(/<thead>.*<\/thead>/s)?.[0] ?? "", /tabindex/i);
});

test("a clickable row shows the kit focus ring on :focus-visible (inset, accent-deep)", () => {
  assert.match(R.DATATABLE_CSS, /\[data-kit-row-open\]:focus-visible\{outline:2px solid var\(--aa-accent-deep\);outline-offset:-2px\}/);
});

test("rowOpenProps: nothing without onRowClick; with it a tab stop, the ring hook, click and keys", () => {
  assert.deepEqual(R.rowOpenProps(undefined, { id: 1 }), {});
  const opened = [];
  const props = R.rowOpenProps((r) => opened.push(r.id), { id: 7 });
  assert.equal(props.tabIndex, 0);
  assert.equal(props["data-kit-row-open"], "");
  props.onClick();
  const row = {};
  let prevented = 0;
  const key = (k, target = row) => props.onKeyDown({ key: k, target, currentTarget: row, preventDefault: () => { prevented += 1; } });
  key("Enter");
  key(" ");
  key("Enter", {}); // a control inside the row
  key("Tab");
  assert.deepEqual(opened, [7, 7, 7]);
  assert.equal(prevented, 2);
});

test("rowKeyOpens: Enter or Space on the row itself; a key inside the row stays that control's", () => {
  assert.equal(R.rowKeyOpens("Enter", true), true);
  assert.equal(R.rowKeyOpens(" ", true), true);
  assert.equal(R.rowKeyOpens("Spacebar", true), true);
  assert.equal(R.rowKeyOpens("Enter", false), false); // a button, link or checkbox in the row
  assert.equal(R.rowKeyOpens(" ", false), false);
  for (const key of ["Tab", "Escape", "ArrowDown", "a"]) assert.equal(R.rowKeyOpens(key, true), false, key);
});

// ── 2. Drawer ────────────────────────────────────────────────────────────────────────────────────────────────────

function drawer(props = {}) {
  return render(h(Dr.Drawer, { open: true, onClose: () => {}, ...props }, h("p", null, "Body")));
}

test("a drawer with a title is named by it (aria-labelledby = the title's id)", () => {
  const html = drawer({ title: "Pine Hollow Trek" });
  const dialog = html.match(/<div[^>]*role="dialog"[^>]*>/)?.[0] ?? "";
  assert.match(dialog, /aria-modal="true"/);
  const id = dialog.match(/aria-labelledby="([^"]+)"/)?.[1];
  assert.ok(id, "aria-labelledby is set");
  assert.doesNotMatch(dialog, /aria-label="/);
  assert.match(html, new RegExp(`<div id="${id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}"[^>]*>Pine Hollow Trek</div>`));
  assert.match(dialog, /tabindex="-1"/i);
});

test("a drawer without a title takes ariaLabel, else the kit word", () => {
  assert.match(drawer({ ariaLabel: "Trip detail" }), /role="dialog"[^>]*aria-label="Trip detail"/);
  assert.match(drawer(), /role="dialog"[^>]*aria-label="Dialog"/);
  // The server render reads initialLang (the store's server snapshot).
  const store = { subscribe: () => () => {}, getSnapshot: () => "vi", setLang: () => {} };
  const vi = render(h(I.I18nProvider, { store, initialLang: "vi" }, h(Dr.Drawer, { open: true, onClose: () => {} }, "x")));
  assert.match(vi, /aria-label="Hộp thoại"/);
  assert.doesNotMatch(drawer(), /aria-labelledby/);
});

test("a closed drawer renders nothing", () => {
  assert.equal(render(h(Dr.Drawer, { open: false, onClose: () => {}, title: "x" }, "x")), "");
});

test("trapTarget: Tab from the last wraps to the first, Shift+Tab from the first to the last", () => {
  assert.equal(Dr.trapTarget(3, 2, false), 0);
  assert.equal(Dr.trapTarget(3, 0, true), 2);
  assert.equal(Dr.trapTarget(3, 1, false), null); // the browser's own move stays inside
  assert.equal(Dr.trapTarget(3, 1, true), null);
  assert.equal(Dr.trapTarget(3, -1, false), 0); // focus on the panel or outside: back in at the start
  assert.equal(Dr.trapTarget(3, -1, true), 2);
  assert.equal(Dr.trapTarget(1, 0, false), 0); // one control: it keeps the focus
  assert.equal(Dr.trapTarget(1, 0, true), 0);
  assert.equal(Dr.trapTarget(0, -1, false), -1); // nothing focusable: the panel itself
});

test("focusables leaves out hidden elements and those of a nested dialog", () => {
  const root = { querySelectorAll: () => list };
  const nested = { id: "confirm" };
  const el = (name, { shown = true, dialog = root } = {}) => ({
    name,
    getClientRects: () => (shown ? [{}] : []),
    closest: () => dialog,
  });
  const list = [el("close"), el("hidden", { shown: false }), el("confirm-button", { dialog: nested }), el("save")];
  assert.deepEqual(Dr.focusables(root).map((e) => e.name), ["close", "save"]);
  assert.match(Dr.FOCUSABLE, /button:not\(\[disabled\]\)/);
  assert.match(Dr.FOCUSABLE, /\[tabindex\]:not\(\[tabindex="-1"\]\)/);
});

// ── 3. PageFrame ─────────────────────────────────────────────────────────────────────────────────────────────────

test("the PageFrame <main> is the containing block of absolutely positioned children (both variants)", () => {
  for (const variant of ["page", "split"]) {
    const html = render(h(F.PageFrame, { variant }, h("p", null, "x")));
    const main = html.match(/<main[^>]*>/)?.[0] ?? "";
    assert.match(main, /position:relative/, variant);
  }
  // A page's own style still wins (a page that wants another position says so).
  const own = render(h(F.PageFrame, { style: { position: "static" } }, "x"));
  assert.match(own, /position:static/);
});

// ── 4. PageHeader ────────────────────────────────────────────────────────────────────────────────────────────────

test("the PageHeader layout CSS is the kit's: a 420 px text basis beside actions, a stack below 768 px", () => {
  const css = H.PAGE_HEADER_CSS;
  assert.ok(css.includes(".aa-page-header-text{flex:1 1 240px}"));
  assert.ok(css.includes(".aa-page-header--stack>.aa-page-header-text{flex:1 1 420px}"));
  const phone = css.slice(css.indexOf("@media (max-width: 767px)"));
  assert.ok(phone.includes(".aa-page-header--stack>.aa-page-header-text{flex-basis:100%}"));
  assert.ok(phone.includes(".aa-page-header--stack>.aa-page-header-actions{justify-content:flex-start;flex-basis:100%;min-width:0}"));
  // The phone rule comes after the desktop one (same specificity: the later wins).
  assert.ok(css.indexOf("flex:1 1 420px") < css.indexOf("flex-basis:100%"));
});

test("a PageHeader with a description and actions is the stacking kind and loads the kit CSS", () => {
  const html = render(h(P.PageHeader, { title: "Writing memory", description: "Long text", actions: h("button", null, "Run") }));
  assert.match(html, /class="aa-page-header aa-page-header--stack"/);
  assert.match(html, /aa-kit-page-header/); // the hoisted style element
  const plain = render(h(P.PageHeader, { title: "Jobs" }));
  assert.match(plain, /class="aa-page-header"/);
});

// ── 5. CIS shell sidebar (not core) ──────────────────────────────────────────────────────────────────────────────

test("the CIS sidebar keeps the Collapse toggle outside the scrolling part", () => {
  const src = readFileSync(join(FRONTEND, "app", "_kit", "Sidebar.tsx"), "utf8");
  const aside = src.slice(src.indexOf("<aside"), src.indexOf("{/* Brand"));
  assert.match(aside, /overflow: "hidden"/);
  assert.doesNotMatch(aside, /overflowY: "auto"/);
  const scroll = src.indexOf('data-testid="sidebar-scroll"');
  assert.ok(scroll > 0, "a scrolling wrapper");
  assert.match(src.slice(scroll, scroll + 200), /minHeight: 0, overflowY: "auto"/);
  assert.ok(src.indexOf('data-testid="admin-nav"') > scroll && src.indexOf('data-testid="sidebar-apps"') > scroll);
  assert.ok(src.indexOf('data-testid="sidebar-collapse"') > src.indexOf('data-testid="sidebar-apps"'));
});

// ── 6. LangSwitch ────────────────────────────────────────────────────────────────────────────────────────────────

function langSwitch(lang) {
  // The server render reads initialLang (the store's server snapshot).
  const store = { subscribe: () => () => {}, getSnapshot: () => lang, setLang: () => {} };
  return render(h(I.I18nProvider, { store, initialLang: lang }, h(L.LangSwitch, {})));
}

test("each language button is named by its visible code; the endonym is only its title", () => {
  for (const lang of ["en", "vi"]) {
    const html = langSwitch(lang);
    const buttons = [...html.matchAll(/<button([^>]*)>([^<]*)<\/button>/g)];
    assert.equal(buttons.length, 2, `two buttons (${lang})`);
    const byLang = Object.fromEntries(buttons.map(([, attrs, text]) => [attrs.match(/data-lang="([^"]+)"/)?.[1], { attrs, text }]));
    for (const [code, short, name] of [["en", "EN", "English"], ["vi", "VI", "Tiếng Việt"]]) {
      const b = byLang[code];
      assert.ok(b, `a ${code} button (${lang})`);
      assert.equal(b.text, short, "the visible code is the button's text, so it is its name");
      assert.doesNotMatch(b.attrs, /aria-label=/, "no aria-label hides the visible word from the name");
      assert.match(b.attrs, new RegExp(`title="${name}"`));
      assert.match(b.attrs, new RegExp(`lang="${code}"`));
      assert.match(b.attrs, new RegExp(`aria-pressed="${code === lang}"`));
    }
  }
  assert.match(langSwitch("en"), /role="group"[^>]*aria-label="Language"/);
});

// ── 7. CIS admin shell + Photos (AA-1393 axe follow-up) ────────────────────────────────────────────────────────────

/** axe label-content-name-mismatch, reduced: lower case, parentheticals and non letters/digits dropped, the visible
 *  words must appear in the name as a contiguous run. */
function words(text) {
  let t = text.normalize("NFKD").toLowerCase();
  for (let prev = ""; prev !== t;) { prev = t; t = t.replace(/\([^()]*\)/g, ""); }
  return t.replace(/[^\p{L}\p{N}]+/gu, " ").trim().split(/\s+/).filter(Boolean);
}
function labelInName(visible, name) {
  const v = words(visible);
  const n = words(name);
  return n.some((_, i) => v.every((w, j) => n[i + j] === w));
}
const SHELL_SRC = (file) => readFileSync(join(FRONTEND, "app", "_kit", file), "utf8");

test("the word check matches axe on the findings it fixed (a name without the visible words fails)", () => {
  assert.equal(labelInName("Search tours, tenants, jobs…", "Open global search"), false);
  assert.equal(labelInName("RRoute Check Admin", "Account menu"), false);
  assert.equal(labelInName("Review Queue12", "Review Queue"), false);
  assert.equal(labelInName("Adventure AsiaCIS Admin", "Adventure Asia CIS Admin — go to your start page"), false);
  assert.equal(labelInName("Collapse", "Collapse sidebar"), true);
});

test("the shell's composed names hold the visible words first, in both languages", () => {
  for (const lang of ["en", "vi"]) {
    const m = SH[lang];
    assert.ok(labelInName("Route Check Admin", m.accountMenuFor("Route Check Admin")), `account menu (${lang})`);
    for (const n of ["5", "99+"]) assert.ok(labelInName(n, m.notificationsUnread(n)), `bell ${n} (${lang})`);
    assert.ok(labelInName("Review Queue 12", m.navItemCount("Review Queue", "12")), `nav item (${lang})`);
    assert.ok(labelInName("12", m.navItemCount("Review Queue", "12")), `nav item in the icon rail (${lang})`);
    assert.ok(labelInName(`Adventure Asia ${m.adminSubtitle}`, m.logoAria), `logo (${lang})`);
    assert.ok(labelInName(m.collapse, m.collapseSidebar), `collapse (${lang})`);
  }
});

test("the topbar: the search pill is named by its words, the avatar initial is not a text node", () => {
  const src = SHELL_SRC("Topbar.tsx");
  const pill = src.slice(src.indexOf('className="aa-topbar-search"'), src.indexOf("</button>", src.indexOf('className="aa-topbar-search"')));
  assert.doesNotMatch(pill, /aria-label=/, "the search pill takes its name from its visible words");
  assert.match(pill, /<kbd aria-hidden="true"/);
  assert.match(pill, /aria-keyshortcuts=/);
  assert.match(src, /aria-label=\{t\("accountMenuFor", userName\)\}/);
  assert.match(src, /className="aa-topbar-avatar" aria-hidden="true" data-initial=\{[^}]+\}[^>]*\/>/s);
  assert.match(readFileSync(join(FRONTEND, "app", "globals.css"), "utf8"), /\.aa-topbar-avatar::before \{ content: attr\(data-initial\); \}/);
});

test("the sidebar and the bell put their visible count in the name", () => {
  const side = SHELL_SRC("Sidebar.tsx");
  assert.match(side, /aria-label=\{name\}/);
  assert.match(side, /t\("navItemCount", label, badgeText\)/);
  assert.match(side, /\{badge != null && " "\}/, "a space keeps the label and the count two words");
  assert.match(side, /<img src=\{LOGO_SRC\} alt="" /);
  const bell = SHELL_SRC("NotificationsBell.tsx");
  assert.match(bell, /aria-label=\{unread > 0 \? t\("notificationsUnread", unreadText\) : t\("notifications"\)\}/);
});

test("the Photos page names its drop-downs and underlines its in-text links", () => {
  const src = readFileSync(join(FRONTEND, "app", "admin", "photos", "page.tsx"), "utf8");
  const selects = [...src.matchAll(/<Select\b[^>]*>/g)].map(([tag]) => tag);
  assert.ok(selects.length >= 4);
  for (const tag of selects) assert.match(tag, /aria-label=\{t\("[a-zA-Z]+"\)\}/, tag);
  for (const key of ["countryFilter", "folderFilter", "tourPicker", "statusFilter"]) {
    for (const lang of ["en", "vi"]) assert.ok(typeof PHM[lang][key] === "string" && PHM[lang][key].length > 0, `${key} (${lang})`);
  }
  assert.match(src, /const inTextLink = \{[^}]*textDecoration: "underline"/);
  assert.doesNotMatch(src, /<a href=\{`\/admin\/jobs[^>]*style=\{\{ color: K\.accentDeep/, "no colour-only job link");
});

// ── 8. AA-1230 kit-level defects ─────────────────────────────────────────────────────────────────────────────────

test("the DataTable loader is a status region, so its name is allowed (both layouts' markup)", () => {
  const html = table({ loading: true });
  const loader = html.match(/<div[^>]*aria-busy="true"[^>]*>/)?.[0] ?? "";
  assert.match(loader, /role="status"/, loader);
  assert.match(loader, /aria-label="Loading"/);
  // AA-1236: the loaders moved to dataTableCards.tsx (DataTableLoading).
  const src = readFileSync(join(CORE, "dataTableCards.tsx"), "utf8");
  const busy = [...src.matchAll(/<div[^>]*aria-busy="true"[^>]*>/g)].map(([m]) => m);
  assert.equal(busy.length, 2, "the phone card loader and the table loader");
  for (const tag of busy) assert.match(tag, /role="status"/, tag);
});

test("a blank header (an actions column) reads Actions to a screen reader; a named header is unchanged", () => {
  const cols = [...COLUMNS, { id: "act", header: "", cell: () => h("button", { type: "button" }, "Open") }];
  const html = table({ columns: cols });
  const ths = [...html.matchAll(/<th[^>]*>([\s\S]*?)<\/th>/g)].map(([, inner]) => inner);
  assert.equal(ths.length, 2);
  assert.match(ths[0], />Trip</);
  assert.match(ths[1], /<span style="[^"]*position:absolute[^"]*clip:rect\(0, 0, 0, 0\)[^"]*">Actions<\/span>/, ths[1]);
  assert.equal(D.columnLabel("", "act", "Actions"), "Actions");
  assert.equal(D.columnLabel("  ", "act", "Actions"), "Actions");
  assert.equal(D.columnLabel("Trip", "name", "Actions"), "Trip");
  assert.equal(D.columnLabel(undefined, "name", "Actions"), "name");
  assert.equal(M.KIT_MESSAGES.vi.actionsColumn, "Thao tác");
  const store = { subscribe: () => () => {}, getSnapshot: () => "vi", setLang: () => {} };
  const vi = render(h(I.I18nProvider, { store, initialLang: "vi" }, h(D.DataTable, { data: ROWS, columns: cols, tableId: "t", getRowId: (r) => r.id, searchable: false })));
  assert.match(vi, />Thao tác<\/span><\/span><\/th>/);
});

test("grouped rows: each group is its own tbody headed by a rowgroup cell, never a colgroup header", () => {
  const rows = [{ id: "a1", name: "Lantern Valley Walk", zone: "Upland" }, { id: "b2", name: "Misty Ridge Cycle", zone: "Coast" }];
  const html = table({ data: rows, groupBy: (r) => r.zone });
  const bodies = [...html.matchAll(/<tbody[^>]*>([\s\S]*?)<\/tbody>/g)].map(([, inner]) => inner);
  assert.equal(bodies.length, 2);
  for (const b of bodies) {
    // The first row of each tbody is its header: one th, scope="rowgroup", spanning every column.
    assert.match(b, /^<tr><th colSpan="1" scope="rowgroup"/);
    assert.equal(b.match(/data-kit-row=""/g)?.length, 1);
  }
  assert.doesNotMatch(html, /scope="colgroup"/);
});

test("the nav group header is a 32 px target (WCAG 2.5.8), whatever padding an app gives it", async () => {
  const N = await import(pathToFileURL(join(dir, "NavGroup.mjs")).href);
  assert.ok(N.NAV_GROUP_HEADER_MIN_HEIGHT >= 24);
  assert.equal(N.NAV_GROUP_HEADER_MIN_HEIGHT, 32);
  const html = render(h(N.NavGroupHeader, { label: "Pipeline", open: true, onToggle: () => {}, style: { padding: "14px 20px 4px" } }));
  assert.match(html, /min-height:32px/);
  assert.match(html, /box-sizing:border-box/);
  assert.match(html, /padding:14px 20px 4px/, "an app's padding still applies");
});

test("the CIS sidebar logo and nav items are links; an outside page is a plain same-tab <a>", () => {
  const side = SHELL_SRC("Sidebar.tsx");
  assert.match(side, /import Link from "next\/link";/);
  assert.doesNotMatch(side, /useRouter|router\.push/, "no router push behind a button");
  assert.match(side, /<Link\s+href=\{landingPage\(role\)\}/);
  assert.match(side, /return external \? <a href=\{href\} \{\.\.\.rest\} \/> : <Link href=\{href\} \{\.\.\.rest\} \/>;/);
  assert.match(side, /<NavAnchor\s+external=\{entry\.external\}\s+href=\{entry\.href\}/);
  assert.doesNotMatch(side.slice(side.indexOf("<NavAnchor")), /^\s*target=/m, "an outside nav item opens in the same tab");
  const css = readFileSync(join(FRONTEND, "app", "globals.css"), "utf8");
  assert.match(css, /\.aa-shell-sidebar\[data-collapsed="true"\] nav a,/, "the icon rail centres link items too");
});

test("the bottom nav items are links and the Review count follows its label inside the name", () => {
  const src = SHELL_SRC("BottomNav.tsx");
  assert.match(src, /<Link\s+key=\{it\.href\}\s+href=\{it\.href\}/);
  assert.doesNotMatch(src, /router\.push/);
  assert.match(src, /aria-label=\{count \? t\("navItemCount", label, count\) : undefined\}/);
  const order = ["{label}</span>", '{count && " "}', "{count && <span"].map((x) => src.indexOf(x));
  assert.ok(order.every((i) => i > 0) && order[0] < order[1] && order[1] < order[2], "label, space, count in DOM order");
  for (const lang of ["en", "vi"]) {
    const m = SH[lang];
    assert.ok(labelInName("Review 12", m.navItemCount("Review", "12")), `bottom nav (${lang})`);
    assert.ok(labelInName(m.more, m.moreNavigation), `more (${lang})`);
  }
});
