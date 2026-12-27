// frontend/lib/kitNavPatterns.test.mjs
// S300 UI audit P2-04 / P2-06 — the kit Tabs v2 (core/Tabs.tsx, core/tabsUrl.ts), Callout, PageHeader v2 (core/primitives.tsx
// + core/PageHeaderParts.tsx) and PageNotFound, and the CIS pages that use them. Run: npm run test:unit.
//
// Like kitLoadError.test.mjs, the core TSX is transpiled into a temporary folder inside frontend/ (so react resolves)
// and rendered with react-dom/server. Checks:
//   1. the URL rules: read a known key only, set / remove the param keeping the others, the overflow split;
//   2. Tabs without the v2 props renders the same tablist as before (no "More", no nav); with `overflowAfter` the
//      hidden tabs leave the tablist (it holds only tabs) and a "More" button follows, reading "More: <label>" and marked
//      active while the active tab is behind it; `variant="links"` is a <nav> of links with aria-current="page";
//   3. Callout: role, tone hook, title, actions, a named Dismiss only with onDismiss;
//   4. PageHeader: no title = the IA title of PageIaProvider (and its section for the tab), an explicit title wins, `back`
//      renders "Back to <list>" as a link;
//   5. PageNotFound: one h1, the start page link and the optional way back; the Vietnamese catalogue is complete;
//   6. CIS (S300 audit K-7 / X-4 / X-5): the batch 4 catalogue pages take their h1 from the IA (no `title=` and no
//      in-page crumb trail on their PageHeader), Places and Photos keep the tab in the URL, the shell provides the IA and
//      one product name, and the app has a not-found page.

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
let U; // tabsUrl
let T; // Tabs
let C; // Callout
let P; // primitives
let PH; // PageHeaderParts
let NF; // PageNotFound
let M; // navPatterns.messages
let I; // useI18n
let React;
let render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-navpatterns-");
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
  [U, T, C, P, PH, NF, M, I] = await Promise.all([
    load("tabsUrl.mjs"), load("Tabs.mjs"), load("Callout.mjs"), load("primitives.mjs"), load("PageHeaderParts.mjs"),
    load("PageNotFound.mjs"), load("navPatterns.messages.mjs"), load("useI18n.mjs"),
  ]);
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const h = (...a) => React.createElement(...a);
/** The markup without the kit <style> elements (React puts them first; the tests read the elements). */
const htmlOf = (el) => {
  // Repeat until stable so a nested or split <style> tag cannot survive one pass (CodeQL js/incomplete-multi-character-sanitization).
  let html = render(el);
  for (let prev = ""; prev !== html; ) {
    prev = html;
    html = html.replace(/<style[^>]*>.*?<\/style>/gs, "");
  }
  return html;
};
const noop = () => {};
const TABS = ["coverage", "validity", "lines", "merges", "history", "settings"].map((k) => ({ key: k, label: k.toUpperCase() }));
const count = (html, re) => (html.match(re) ?? []).length;

// ── 1. URL rules ───────────────────────────────────────────────────────────────────────────────────────────────────
test("tabFromSearch: a known key only", () => {
  assert.equal(U.tabFromSearch("?tab=merges&x=1", "tab", ["coverage", "merges"]), "merges");
  assert.equal(U.tabFromSearch("?x=1&tab=nope", "tab", ["coverage", "merges"]), null);
  assert.equal(U.tabFromSearch("", "tab", ["coverage"]), null);
  assert.equal(U.tabFromSearch("?view=merges", "tab", ["merges"]), null);
  assert.equal(U.tabFromSearch("?tab=merges", "", ["merges"]), null);
});

test("searchWithTab: sets or removes the param, keeps the others", () => {
  assert.equal(U.searchWithTab("?x=1", "tab", "merges"), "?x=1&tab=merges");
  assert.equal(U.searchWithTab("?tab=coverage&x=1", "tab", "merges"), "?tab=merges&x=1");
  assert.equal(U.searchWithTab("?x=1&tab=merges", "tab", null), "?x=1");
  assert.equal(U.searchWithTab("?tab=merges", "tab", null), "");
  assert.equal(U.searchWithTab("", "tab", "lines"), "?tab=lines");
});

test("splitOverflow: no limit or one tab behind keeps every tab visible", () => {
  assert.deepEqual(U.splitOverflow([1, 2, 3]), { visible: [1, 2, 3], more: [] });
  assert.deepEqual(U.splitOverflow([1, 2, 3], 2), { visible: [1, 2, 3], more: [] });
  assert.deepEqual(U.splitOverflow([1, 2, 3, 4, 5], 3), { visible: [1, 2, 3], more: [4, 5] });
  assert.deepEqual(U.splitOverflow([1, 2, 3, 4], 0), { visible: [1], more: [2, 3, 4] });
});

test("primitives re-exports Tabs and its helpers (consumer barrels unchanged)", () => {
  assert.equal(P.Tabs, T.Tabs);
  assert.equal(P.tabStripMask, T.tabStripMask);
  assert.equal(P.scrollToShow, T.scrollToShow);
  assert.equal(P.PageIaProvider, PH.PageIaProvider);
});

// ── 2. Tabs ────────────────────────────────────────────────────────────────────────────────────────────────────────
test("without v2 props: one tablist of every tab, no More, no nav", () => {
  for (const variant of ["track", "underline"]) {
    const html = render(h(T.Tabs, { tabs: TABS, active: "validity", onChange: noop, variant, ariaLabel: "Sections" }));
    assert.equal(count(html, /role="tab"/g), TABS.length, variant);
    assert.equal(count(html, /aria-selected="true"/g), 1);
    assert.ok(!html.includes("data-kit-tabs-more"), variant);
    assert.ok(!html.includes("<nav"), variant);
    assert.match(html, /role="tablist" aria-label="Sections"/);
  }
});

test("urlParam alone changes nothing in the server HTML", () => {
  const plain = render(h(T.Tabs, { tabs: TABS, active: "coverage", onChange: noop }));
  const withUrl = render(h(T.Tabs, { tabs: TABS, active: "coverage", onChange: noop, urlParam: "tab" }));
  assert.equal(withUrl, plain);
});

test("overflowAfter: the hidden tabs leave the tablist, a More button follows", () => {
  for (const variant of ["track", "underline"]) {
    const html = htmlOf(h(T.Tabs, { tabs: TABS, active: "coverage", onChange: noop, variant, overflowAfter: 3, testId: "s" }));
    const list = html.slice(html.indexOf('role="tablist"'), html.indexOf("data-kit-tabs-more"));
    assert.equal(count(list, /role="tab"/g), 3, `${variant}: the tablist holds only the visible tabs`);
    assert.match(html, /data-kit-tabs-more=""/);
    assert.match(html, /aria-expanded="false"/);
    assert.ok(html.includes(">More<"), html);
    assert.match(html, /^[^>]*data-testid="s"/, `${variant}: the test id stays on the outer element`);
  }
});

test("the active tab behind More: the button names it and carries the active hook", () => {
  const html = render(h(T.Tabs, { tabs: TABS, active: "history", onChange: noop, variant: "underline", overflowAfter: 3 }));
  assert.ok(html.includes("More: HISTORY"), html);
  assert.equal(count(html, /aria-selected="true"/g), 0, "no visible tab is selected");
  assert.match(html, /data-kit-tab-active="true"[^>]*class="[^"]*aa-kit-tab/);
  // A tab stop is kept in the tablist (the first enabled tab).
  assert.equal(count(html, /tabindex="0"/g), 1, "one tab stop in the tablist (the More button is a plain button)");
});

test('variant="links": a nav of links, the current one with aria-current="page", no tab roles', () => {
  const tabs = TABS.slice(0, 3).map((t) => ({ ...t, href: `/admin/x/${t.key}` }));
  const html = htmlOf(h(T.Tabs, { tabs, active: "validity", variant: "links", ariaLabel: "Place pages" }));
  assert.match(html, /^<nav aria-label="Place pages"/);
  assert.equal(count(html, /<a /g), 3);
  assert.equal(count(html, /aria-current="page"/g), 1);
  assert.match(html, /<a href="\/admin\/x\/validity"[^>]*aria-current="page"/);
  assert.ok(!html.includes('role="tab'), html);
});

test("links with overflow: More follows the nav, the nav keeps only links", () => {
  const tabs = TABS.map((t) => ({ ...t, href: `#${t.key}` }));
  const html = render(h(T.Tabs, { tabs, active: "coverage", variant: "links", overflowAfter: 2 }));
  const nav = html.slice(html.indexOf("<nav"), html.indexOf("</nav>"));
  assert.equal(count(nav, /<a /g), 2);
  assert.ok(html.indexOf("data-kit-tabs-more") > html.indexOf("</nav>"));
});

test("More list: keys on its own box, never on window; it closes when the focus leaves it and when a scroll moves its button", () => {
  // S309 review: a window keydown handler kept catching ArrowUp / ArrowDown after a keyboard user tabbed out of the
  // open list (the page's own Select or textarea lost the key, the focus jumped back). The browser run
  // (tests/e2e/visual/kit-tabs-keyboard.spec.ts) checks the behaviour; this pins the shape in the fast suite.
  const src = readFileSync(join(CORE, "Tabs.tsx"), "utf8");
  assert.doesNotMatch(src, /addEventListener\(\s*["']keydown["']/, "no window or document keydown listener");
  assert.match(src, /onKeyDown=\{open \? \(e\) => moreKeyDown\(/, "the keys sit on the More box while open");
  assert.match(src, /onBlur=\{open \?/, "focus leaving the button and the list closes it");
  assert.match(src, /e\.currentTarget\.contains\(e\.relatedTarget/, "the blur checks where the focus went");
  assert.match(src, /addEventListener\("scroll", onScroll, \{ capture: true/, "a scroll that moves the button closes it");
});

// ── 3. Callout ─────────────────────────────────────────────────────────────────────────────────────────────────────
test("Callout: a note by default, the tone hook and the default test id", () => {
  const html = render(h(C.Callout, null, "Imports run nightly."));
  assert.match(html, /^<div role="note" data-kit-callout="info" data-testid="kit-callout"/);
  assert.ok(html.includes("Imports run nightly."));
  assert.ok(!html.includes("<button"), "no Dismiss without onDismiss");
});

test("Callout: role, title, actions and a named Dismiss", () => {
  const html = htmlOf(h(C.Callout, {
    tone: "danger", role: "alert", title: "Coverage failed", onDismiss: noop, testId: "err",
    actions: h("a", { href: "#r" }, "Open the rule"),
  }, "Try again in a moment."));
  assert.match(html, /^<div role="alert" data-kit-callout="danger" data-testid="err"/);
  assert.ok(html.includes("Coverage failed") && html.includes("Try again in a moment."));
  assert.ok(html.includes('href="#r"'));
  assert.match(html, /<button[^>]*aria-label="Dismiss"/);
});

test("Callout: every tone renders", () => {
  for (const tone of ["info", "neutral", "accent", "success", "warning", "danger"]) {
    assert.match(render(h(C.Callout, { tone }, "x")), new RegExp(`data-kit-callout="${tone}"`));
  }
});

// ── 4. PageHeader v2 ───────────────────────────────────────────────────────────────────────────────────────────────
test("PageHeader without title shows the IA title and section", () => {
  const html = render(h(PH.PageIaProvider, { value: { title: "Place cards", section: "AA Catalogue" } },
    h(P.PageHeader, { description: "d" })));
  assert.match(html, /<h1 data-kit-page-title="Place cards" data-kit-page-section="AA Catalogue"[^>]*>Place cards<\/h1>/);
});

test("an explicit title wins over the IA, and its section is not borrowed", () => {
  const html = render(h(PH.PageIaProvider, { value: { title: "Supply copy", section: "AA Catalogue" } },
    h(P.PageHeader, { title: "Coral Bay Kayak" })));
  assert.match(html, />Coral Bay Kayak<\/h1>/);
  assert.ok(!html.includes(">Supply copy<"));
  assert.ok(!html.includes("data-kit-page-section"), html);
});

test("back renders a link to the list above the title", () => {
  const html = render(h(P.PageHeader, { title: "Coral Bay Kayak", back: { href: "/admin/supply-content", label: "Supply copy" } }));
  assert.match(html, /<a href="\/admin\/supply-content" data-testid="kit-page-back"[^>]*>.*Back to Supply copy<\/a>/);
  assert.ok(html.indexOf("kit-page-back") < html.indexOf("<h1"));
});

test("without IA and without title the header still renders (empty h1, no crash)", () => {
  assert.match(render(h(P.PageHeader, {})), /<h1[^>]*><\/h1>/);
});

// ── 5. PageNotFound ────────────────────────────────────────────────────────────────────────────────────────────────
test("PageNotFound: one h1, the start page link, the optional way back", () => {
  const html = render(h(NF.PageNotFound, { homeHref: "/start", back: { href: "/admin/places", label: "Places" } }));
  assert.equal(count(html, /<h1/g), 1);
  assert.match(html, /<h1 data-kit-page-title="Page not found"[^>]*>Page not found<\/h1>/);
  assert.match(html, /<a href="\/start" data-testid="kit-page-not-found-home"[^>]*>Go to the start page<\/a>/);
  assert.match(html, /<a href="\/admin\/places"[^>]*>Back to Places<\/a>/);
  assert.ok(!render(h(NF.PageNotFound, {})).includes("kit-page-not-found-back"));
});

test("PageNotFound: frame wraps it in the kit PageFrame; message replaces the sentence", () => {
  assert.match(render(h(NF.PageNotFound, { frame: true })), /^<main[^>]*data-kit-frame="page"/);
  const html = render(h(NF.PageNotFound, { message: "This tour does not exist." }));
  assert.ok(html.includes("This tour does not exist.") && !html.includes("has moved"));
});

test("the Vietnamese catalogue of the new patterns is complete", () => {
  const en = M.NAV_PATTERN_MESSAGES.en;
  const vi = M.NAV_PATTERN_MESSAGES.vi;
  for (const k of Object.keys(en)) {
    assert.equal(typeof vi[k], typeof en[k], k);
    assert.notEqual(vi[k], "", k);
  }
});

// ── 6. CIS pages ───────────────────────────────────────────────────────────────────────────────────────────────────
const APP = join(FRONTEND, "app");
const read = (rel) => readFileSync(join(APP, rel), "utf8");
/** Every `<PageHeader …>` opening tag of a source file (up to its closing `>` / `/>`, props on several lines), with
 *  the inside of each `{…}` value dropped: only its own prop names are left (a `title=` of a control inside `actions`
 *  is not the header's). */
function headerTags(src) {
  const out = [];
  let i = src.indexOf("<PageHeader");
  while (i >= 0) {
    let depth = 0;
    let top = "";
    let j = i;
    for (; j < src.length; j++) {
      const c = src[j];
      if (c === "{") depth++;
      else if (c === "}") depth--;
      else if (c === ">" && depth === 0) break;
      if (depth === 0 || (depth === 1 && c === "{")) top += c;
    }
    out.push(`${top}>`);
    i = src.indexOf("<PageHeader", j);
  }
  return out;
}

// CIS batch 4 (S300 audit X-5, K-7): AA Catalogue › assets, prices, SEO and settings. Their nav label is the h1.
const BATCH4 = [
  "admin/places/page.tsx", "admin/places/cards/page.tsx", "admin/photos/page.tsx", "admin/facts/FactsConsole.tsx",
  "admin/reference-prices/ReferencePricesConsole.tsx", "admin/supply-content/SupplyContentList.tsx",
  "admin/aa-content/AaContentConsole.tsx", "admin/seo-intelligence/page.tsx", "admin/settings/page.tsx",
];

test("CIS batch 4 pages take their h1 from the IA: no title= and no crumb trail on their PageHeader", () => {
  for (const rel of BATCH4) {
    const tags = headerTags(read(rel));
    assert.ok(tags.length > 0, `${rel} renders a PageHeader`);
    for (const tag of tags) {
      assert.ok(!/\btitle=/.test(tag), `${rel}: ${tag}`);
      assert.ok(!/\bbreadcrumbs=/.test(tag), `${rel}: ${tag}`);
    }
  }
});

test("the Supply copy detail goes back with `back`, not a crumb trail", () => {
  const tags = headerTags(read("admin/supply-content/SupplyContentDetail.tsx"));
  assert.ok(tags.length >= 3);
  for (const tag of tags) {
    assert.ok(!/\bbreadcrumbs=/.test(tag), tag);
    assert.match(tag, /\bback=\{/, tag);
  }
});

test("Places and Photos keep the open tab in the URL and show errors as a Callout", () => {
  for (const rel of ["admin/places/page.tsx", "admin/photos/page.tsx"]) {
    const src = read(rel);
    assert.match(src, /<Tabs [^\n]*urlParam="tab"/, rel);
    assert.match(src, /<Callout tone="danger" role="alert" onDismiss=/, rel);
    assert.ok(!src.includes("K.dangerTint"), `${rel}: no hand-built danger notice`);
  }
});

test("PageHeader: a title given per language is named in the reader's own language", () => {
  const value = (lang) => ({ title: lang === "vi" ? "Nội dung AA" : "AA content", section: null });
  const store = { subscribe: () => () => {}, getSnapshot: () => "vi", setLang: () => {} };
  const page = (initialLang) => render(h(I.I18nProvider, { store, initialLang },
    h(PH.PageIaProvider, { value }, h(P.PageHeader, {}))));
  assert.ok(page("en").includes("AA content"), "the server and the hydrating reader use the server's language");
  assert.ok(page("vi").includes("Nội dung AA"));
});

test("the admin shell gives every page its IA entry and the one product name", () => {
  const shell = read("_kit/AdminShell.tsx");
  assert.match(shell, /<PageIaProvider value=\{value\}>/);
  // A page part in <Suspense> hydrates after the shell switched language: the shell hands down how to name the page in
  // a language, never a translated title (React error 418).
  assert.match(shell, /const value = useCallback\(\(lang: Lang\) =>/);
  assert.ok(!shell.includes("useNavLabel"), "no title translated in the shell");
  assert.match(shell, /appName=\{PRODUCT_NAME\}/);
  for (const rel of ["layout.tsx", "login/messages.ts", "_kit/shell.messages.ts", "not-found.tsx", "security/page.tsx"]) {
    assert.ok(read(rel).includes("PRODUCT_NAME"), rel);
  }
  for (const rel of ["login/messages.ts", "_kit/shell.messages.ts", "security/messages.ts"]) {
    assert.ok(!/"CIS (Internal|Admin)"/.test(read(rel)), `${rel}: no second product name`);
  }
});

test("the app has a not-found page built on the kit PageNotFound (its client part holds the language store)", () => {
  const page = read("not-found.tsx");
  assert.ok(!page.includes('"use client"') && page.includes("export const metadata"), "a server file with metadata");
  assert.ok(!page.includes("langStore"), "the store (functions) never crosses from a server file to a client component");
  const view = read("NotFoundView.tsx");
  assert.match(view, /^"use client";/);
  assert.match(view, /<PageNotFound homeHref="\/" frame \/>/);
});
