// frontend/lib/kitAppShell.test.mjs — AA-1297: the kit SideNav (core/SideNav.tsx, core/sideNav.ts): its data rules, its
// markup and its CSS hooks. The rail, the drawer, the `[` key and axe in a browser: tests/e2e/visual/kit-side-nav.spec.ts.
// Run: npm run test:unit
import assert from "node:assert/strict";
import { readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { scratchDir } from "./testScratch.mjs";

// The core transpiled into a scratch folder, like kitShellFrame.test.mjs.
const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const CORE = join(FRONTEND, "app", "_kit", "core");
const require = createRequire(join(FRONTEND, "package.json"));
const ts = require("typescript");
let dir, D, S, L, F, I, React, render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-appshell-");
  for (const name of readdirSync(CORE).filter((n) => /\.(ts|tsx)$/.test(n))) {
    const out = ts.transpileModule(readFileSync(join(CORE, name), "utf8"), {
      compilerOptions: {
        module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
        verbatimModuleSyntax: false, isolatedModules: true,
      },
      fileName: name,
    }).outputText.replace(/(from\s+|import\s*\(\s*|import\s+)(["'])(\.\/[^"']+)\2/g, "$1$2$3.mjs$2");
    writeFileSync(join(dir, name.replace(/\.(ts|tsx)$/, ".mjs")), out);
  }
  const load = (name) => import(pathToFileURL(join(dir, `${name}.mjs`)).href);
  [D, S, L, F, I] = await Promise.all(["sideNav", "SideNav", "KitLink", "ShellFrame", "sideNav.messages"].map(load));
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});
after(() => { if (dir) rmSync(dir, { recursive: true, force: true }); });

const h = (...a) => React.createElement(...a);
const item = (id, over = {}) => ({ id, href: `/${id}`, label: id, icon: null, ...over });
const SECTIONS = [
  { id: "settings", label: null, atBottom: true, items: [item("settings")] },
  { id: "home", label: null, items: [item("home")] },
  { id: "tours", label: "Tours", items: [item("review", { label: "Review", count: 12, countLabel: "12 waiting" }), item("places")] },
  { id: "partners", label: "Partners", items: [item("requests", { count: 120 }), item("offers", { count: 3 })] },
  { id: "apps", label: null, items: [
    item("planner", { open: "app", label: "Planner" }),
    item("site", { open: "tab", label: "Website", testId: "app-site", title: "Opens the website" }),
    item("stock", { label: "Stock", trailing: "312", countLabel: "312 on sale" }),
  ] },
];
const BRAND = { href: "/start", name: "Demo app", detail: "Staff", label: "Demo app Staff, go to the start page", testId: "logo" };
const nav = (over = {}) => h(S.SideNav, { brand: BRAND, sections: SECTIONS, activeId: "review", navScope: "demo", ...over });
/** The opening tag and content of the link to `href`. */
const link = (html, href) => html.match(new RegExp(`<a[^>]*href="${href}"[^>]*>.*?</a>`))?.[0] ?? "";

test("one current item: aria-current on the item activeId names, its section open, the others folded", () => {
  const html = render(nav());
  assert.equal(html.match(/aria-current="page"/g).length, 1);
  assert.match(link(html, "/review"), /aria-current="page"/);
  assert.match(html, /data-testid="nav-group-tours"[^>]*data-open="true"/);
  assert.match(html, /data-testid="nav-group-partners"[^>]*data-open="false"/);
  assert.doesNotMatch(render(nav({ activeId: null })), /aria-current/);
  assert.doesNotMatch(render(nav({ activeId: "gone" })), /aria-current/);
});

test("sections at the bottom come last, and an untitled section has no header", () => {
  const html = render(nav());
  assert.ok(html.indexOf('data-nav-group="settings"') > html.indexOf('data-nav-group="apps"'));
  assert.match(html, /data-gap="bottom"><div data-testid="nav-group-settings"/);
  assert.ok(!html.includes("nav-group-home-toggle"));
  assert.ok(html.includes("nav-group-tours-toggle"));
});

test("the space above: two untitled sections close up, a titled neighbour keeps the full gap", () => {
  const plain = { id: "a", label: null, items: [] };
  const titled = { id: "b", label: "B", items: [] };
  const bottom = { id: "c", label: null, items: [], atBottom: true };
  assert.equal(D.sectionGap(plain, undefined), "first");
  assert.equal(D.sectionGap(plain, plain), "tight");
  assert.equal(D.sectionGap(plain, titled), "wide");
  assert.equal(D.sectionGap(titled, plain), "wide");
  assert.equal(D.sectionGap(bottom, titled), "bottom");
  assert.equal(D.sectionGap(bottom, bottom), "tight");
});

test("counts: the pill, 99+, the sum on a folded header, nothing for 0 or null", () => {
  const html = render(nav());
  assert.match(link(html, "/requests"), />99\+</);
  assert.match(html, /data-nav-group-badge="true"[^>]*>99\+</, "the folded Partners: 123");
  assert.equal(D.sectionCount(SECTIONS[3]), 123);
  assert.equal(D.sectionCount(SECTIONS[1]), null);
  for (const count of [0, null, undefined, -1]) assert.equal(D.itemCount(item("x", { count })), null, String(count));
  assert.equal(D.sectionCount({ id: "x", label: "X", items: [item("a", { count: -5 }), item("b", { count: 2 })] }), 2);
});

test("the accessible name holds every visible word in order (the rail hides the label)", () => {
  assert.equal(D.itemName(SECTIONS[2].items[0], "(new tab)"), "Review 12 waiting");
  assert.equal(D.itemName(SECTIONS[3].items[0], "(new tab)"), "requests 99+");
  assert.equal(D.itemName(SECTIONS[4].items[1], "(new tab)"), "Website (new tab)");
  assert.equal(D.itemName(SECTIONS[4].items[2], "(new tab)"), "Stock 312 on sale");
  const html = render(nav());
  assert.match(link(html, "/review"), /aria-label="Review 12 waiting"/);
  assert.match(link(html, "/stock"), /aria-hidden="true"[^>]*>312</);
});

test("open kinds: page through the app's link, app in this tab, tab in a new one", () => {
  const Router = ({ href, children, onClick, ...rest }) => {
    assert.ok(onClick === undefined || typeof onClick === "function");
    return h("a", { href, "data-router": "true", ...rest }, children);
  };
  const html = render(h(L.KitLinkProvider, { component: Router }, nav()));
  assert.match(link(html, "/review"), /data-router="true"/);
  assert.match(link(html, "/start"), /data-router="true".*data-testid="logo"/);
  assert.doesNotMatch(link(html, "/planner"), /data-router|target=/);
  assert.match(link(html, "/planner"), /lucide-arrow-up-right/);
  const tab = link(html, "/site");
  assert.match(tab, /target="_blank"/);
  assert.match(tab, /rel="noopener noreferrer"/);
  assert.match(tab, /aria-label="Website \(opens in a new tab\)"/);
  assert.match(tab, /title="Opens the website"/);
  assert.match(tab, /data-testid="app-site"/);
  assert.doesNotMatch(link(html, "/stock"), /lucide-arrow-up-right/);
});

test("KitLink passes onClick and data-* on to the link, with and without a look", () => {
  const seen = [];
  const Spy = (props) => { seen.push(props); return null; };
  const onClick = () => {};
  render(h(L.KitLink, { linkAs: Spy, href: "/x", onClick, "data-row": "1" }, "X"));
  render(h(L.KitLink, { linkAs: Spy, href: "/x", look: "back", onClick, "data-row": "1" }, "X"));
  for (const p of seen) assert.deepEqual([p.onClick, p["data-row"]], [onClick, "1"]);
  assert.equal(seen.length, 2);
  assert.match(render(h(L.KitLink, { href: "/x", "data-row": "1" }, "X")), /data-row="1"/);
});

test("an app keeps its test ids and hooks; the slots stand around the menu", () => {
  const html = render(nav({
    testIds: { side: "crm-sidebar", nav: "crm-nav", collapse: "crm-collapse" }, sideProps: { "data-crm": "sidebar" },
    top: h("p", null, "TOP"), foot: h("p", null, "FOOT"), drawerBelow: 900, forceRail: true,
  }));
  const aside = html.match(/<aside[^>]*>/)[0];
  for (const a of ['data-crm="sidebar"', 'data-testid="crm-sidebar"', 'data-kit-nav-bp="900"', 'data-kit-nav-force="true"', 'data-collapsed="false"', 'aria-label="Sidebar"']) {
    assert.ok(aside.includes(a), a);
  }
  const order = ["Demo app", "TOP", "<nav", "FOOT", "crm-collapse"].map((x) => html.indexOf(x));
  assert.deepEqual(order, [...order].sort((a, b) => a - b));
  assert.match(html, /<nav aria-label="Primary" data-testid="crm-nav"/);
  assert.match(render(nav({ label: "Demo menu" })), /<aside[^>]*aria-label="Demo menu".*<nav aria-label="Demo menu"/);
});

test("in a ShellFrame the drawer has a close button; without one there is nothing to close", () => {
  assert.doesNotMatch(render(nav()), /Close menu/);
  const html = render(h(F.ShellFrame, { sidebar: nav() }, "page"));
  assert.match(html, /data-kit-nav="close"><button[^>]*aria-label="Close menu"|data-kit-nav="close">.*?aria-label="Close menu"/);
  assert.equal(html.match(/<div data-kit-shell="sidebar"[^>]*>(<[a-z]+)/)[1], "<aside", "one child: the frame paints it");
});

test("the rail keys on <html data-sidebar>, above the drawer's breakpoint only, for both breakpoints", () => {
  for (const bp of [768, 900]) {
    const side = `[data-kit-nav="side"][data-kit-nav-bp="${bp}"]`;
    const at = D.SIDE_NAV_CSS.indexOf(`html[data-sidebar="collapsed"] ${side} { width: 68px; }`);
    assert.ok(at > 0, `rail ${bp}`);
    const media = D.SIDE_NAV_CSS.lastIndexOf("@media", at);
    assert.ok(D.SIDE_NAV_CSS.slice(media, at).startsWith(`@media (min-width: ${bp}px) {`));
    assert.ok(D.SIDE_NAV_CSS.includes(`@media (min-width: ${bp}px) and (max-width: 1199px) {\n  ${side}[data-kit-nav-force="true"] { width: 68px; }`));
  }
  assert.doesNotMatch(D.SIDE_NAV_CSS, /data-collapsed/, "the attribute is a test hook, not the key");
});

test("every text has a Vietnamese form", () => {
  const { en, vi } = I.SIDE_NAV_MESSAGES;
  assert.deepEqual(Object.keys(vi).sort(), Object.keys(en).sort());
  for (const k of Object.keys(en)) assert.notEqual(vi[k], en[k], k);
});
