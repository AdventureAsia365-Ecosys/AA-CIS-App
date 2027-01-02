// frontend/lib/kitAppShell.test.mjs — AA-1297: the kit SideNav, ShellTopbar, BottomBar and AppShell: their data rules,
// markup and CSS hooks. In a browser, with axe: tests/e2e/visual/kit-side-nav.spec.ts and kit-app-shell.spec.ts.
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
let dir, D, S, L, F, I, A, C, M, N, G, React, render;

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
  [A, C, M, N, G] = await Promise.all(["AppShell", "appShell", "appShell.messages", "AccountMenu", "kitGalleryAppShell.messages"].map(load));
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
  const same = new Set(["menu"]);   // "Menu" is the word in both
  for (const { en, vi } of [I.SIDE_NAV_MESSAGES, M.APP_SHELL_MESSAGES, G.GALLERY_APP_SHELL_MESSAGES]) {
    assert.deepEqual(Object.keys(vi).sort(), Object.keys(en).sort());
    for (const k of Object.keys(en)) {
      const text = (m) => (typeof m[k] === "function" ? m[k]("a", "b") : m[k]);
      if (!same.has(k) && text(en) !== "Tours") assert.notEqual(text(vi), text(en), k);
    }
  }
});

// ── AppShell, ShellTopbar, BottomBar ──
const store = (value) => ({ subscribe: () => () => {}, getSnapshot: () => value, getServerSnapshot: () => value, setChoice: () => {} });
const ACCOUNT = { name: "Mai Demo", detail: "Reviewer", initials: "MD", actions: [] };
const shell = (over = {}) => render(h(A.AppShell, {
  appName: "Demo", brand: BRAND, sections: SECTIONS, activeId: "review", navScope: "demo", theme: store("system"), account: ACCOUNT,
  crumb: { section: "Tours", page: "Review" }, searchLabel: "Search tours", ...over,
}, "PAGE"));
const part = (html, tag, hook) => html.match(new RegExp(`<${tag}[^>]*${hook}[^>]*>.*?</${tag}>`))?.[0] ?? "";

test("AppShell: the sidebar, the top bar, the page and the bottom bar from one config", () => {
  const html = shell({
    bottomItems: [item("home"), item("review", { label: "Review", count: 12, countLabel: "12 waiting" })],
    sidebarTop: h("p", null, "CARD"), sidebarFoot: h("p", null, "STAFF"), tools: h("i", null, "BELL"), drawerBelow: 900, forceRail: true,
    palette: h("p", null, "PALETTE"), banner: h("p", null, "BANNER"), navLabel: "Demo menu",
    testIds: { side: "my-side", bar: "my-bar", bottom: "my-bottom", search: "my-search", account: "my-account", crumb: "my-crumb" },
  });
  for (const id of ["my-side", "my-bar", "my-bottom", "my-search", "my-account", "my-crumb", "my-crumb-title"]) {
    assert.equal(html.split(`data-testid="${id}"`).length, 2, id);
  }
  const order = ["CARD", "STAFF", "my-bar", "BELL", "my-account", "BANNER", "PAGE", "my-bottom", "PALETTE"].map((x) => html.indexOf(x));
  assert.deepEqual(order, [...order].sort((a, b) => a - b));
  assert.match(html, /data-kit-nav-bp="900" data-kit-nav-force="true"/);
  assert.match(html, /<aside[^>]*aria-label="Demo menu"/);
  assert.equal(html.match(/aria-current="page"/g).length, 2, "the sidebar's and the bottom bar's");
});

test("top bar: no crumb, no search and no density switch unless the app asks for them", () => {
  const plain = shell({ crumb: null, searchLabel: undefined });
  const bar = part(plain, "header", 'data-kit-top="bar"');
  assert.doesNotMatch(bar, /data-kit-top="(crumb-root|search|search-icon|density)"/);
  assert.match(bar, /data-testid="lang-switch"/);
  assert.doesNotMatch(shell({ langSwitch: false }), /lang-switch/);
  assert.match(shell({ density: store("compact") }), /data-kit-top="density".*data-density-option="compact"/);
  assert.match(shell({ crumb: { page: "Security" } }), /title="Security"/);
  assert.doesNotMatch(part(shell({ crumb: { page: "Security" } }), "header", 'data-kit-top="bar"'), /data-kit-top="crumb-root"/);
  assert.doesNotMatch(plain, /data-kit-bottom=/, "no bottomItems, no bar");
});

test("top bar: names and states of its buttons", () => {
  const html = shell();
  assert.match(html, /data-kit-top="menu"><button[^>]*aria-controls="kit-shell-sidebar"|data-kit-top="menu">.*?<button[^>]*aria-controls="kit-shell-sidebar"/);
  const search = part(html, "button", 'data-kit-top="search"');
  assert.match(search, /aria-keyshortcuts="Control\+K Meta\+K"/);
  assert.doesNotMatch(search, /aria-label|display:/, "its words are its name; its display is in the CSS");
  assert.match(search, /<kbd aria-hidden="true" data-kit-top="key"/);
  assert.match(search, /overflow:hidden/, "a narrow box cuts its words, it does not draw over its neighbour");
  assert.match(C.TOPBAR_CSS, /max-width: 1199px\) \{\n  [^\n]*\[data-kit-top="key"\] \{ display: none; \}/);
  assert.match(html, /aria-label="Theme: System\. Switch to Light"/);
  assert.match(shell({ theme: store("light") }), /aria-label="Theme: Light\. Switch to Dark"/);
  assert.match(shell({ theme: store("dark") }), /title="Theme: Dark\. Click for System"/);
});

test("account button: the name first, the initials not a text, a placeholder while the name loads", () => {
  const html = render(h(N.AccountMenu, { account: ACCOUNT, testId: "acc" }));
  assert.match(html, /aria-label="Mai Demo, account menu" aria-haspopup="menu" aria-expanded="false"|aria-haspopup="menu".*aria-label="Mai Demo, account menu"/);
  assert.match(html, /aria-hidden="true" data-kit-top="avatar" data-initials="MD"[^>]*><\/span>/);
  assert.match(C.TOPBAR_CSS, /\[data-kit-top="avatar"\]::before \{ content: attr\(data-initials\); \}/);
  const loading = render(h(N.AccountMenu, { account: { ...ACCOUNT, name: "" } }));
  assert.match(loading, /aria-label="Account menu"/);
  assert.doesNotMatch(loading, /data-kit-top="avatar"/);
});

test("phoneSwitches: off, the bar is as it was; account, a phone has both switches in the menu and not in the bar", () => {
  assert.equal(shell({ phoneSwitches: "bar" }), shell(), "bar is the default");
  assert.doesNotMatch(part(shell(), "header", 'data-kit-top="bar"'), /(wide|phone)-only/);
  const bar = part(shell({ phoneSwitches: "account", tools: h("i", null, "BELL") }), "header", 'data-kit-top="bar"');
  assert.match(bar, /data-kit-top="wide-only"><div role="group" aria-label="Language"/);
  assert.match(bar, /data-kit-top="wide-only">(?:(?!<\/span>).)*<button[^>]*aria-label="Theme: System\. Switch to Light"/);
  assert.equal(bar.match(/data-kit-top="wide-only"/g).length, 2, "the app's own tools stay");
  assert.equal(part(shell({ phoneSwitches: "account", langSwitch: false }), "header", 'data-kit-top="bar"').match(/wide-only/g).length, 1);
  assert.doesNotMatch(bar, /phone-only/, "the menu is closed");
  const phone = C.TOPBAR_CSS.indexOf("@media (max-width: 767px)");
  const at = (rule) => C.TOPBAR_CSS.indexOf(`[data-kit-top="bar"] [data-kit-top="${rule}`);
  assert.ok(at('wide-only"] { display: contents; }') > 0 && at('wide-only"] { display: contents; }') < phone);
  assert.ok(at('phone-only"] { display: none; }') > 0 && at('phone-only"] { display: none; }') < phone);
  assert.ok(at('wide-only"] { display: none; }') > phone);
  assert.ok(at('phone-only"] { display: grid; }') > phone);
});

test("bottom bar: links with the count in the name, and a Menu button", () => {
  const html = shell({ bottomItems: [item("review", { label: "Review", count: 120, countLabel: "99+ waiting", testId: "bar-review" })] });
  const bar = part(html, "nav", 'data-kit-bottom="page"');
  const review = link(bar, "/review");
  assert.match(review, /aria-current="page"/);
  assert.match(review, /aria-label="Review 99\+ waiting"/);
  assert.match(review, />Review<\/span> <span[^>]*>99\+</);
  assert.match(bar, /<button[^>]*aria-controls="kit-shell-sidebar"[^>]*>.*Menu<\/span><\/button>/);
});

test("CSS: the menu button follows the frame's breakpoint; the bottom bar and its inset are the phone's", () => {
  for (const bp of [768, 900]) {
    assert.ok(C.TOPBAR_CSS.includes(`@media (max-width: ${bp - 1}px) {\n  [data-kit-shell-bp="${bp}"] > [data-kit-shell="column"] > `), String(bp));
  }
  const phone = C.BOTTOM_BAR_CSS.indexOf("@media (max-width: 767px)");
  assert.ok(C.BOTTOM_BAR_CSS.startsWith("[data-kit-bottom] { display: none; }"));
  assert.ok(C.BOTTOM_BAR_CSS.indexOf('--kit-bottom-inset: 60px') > phone);
  const box = shell({ embedded: true, bottomItems: [item("home")] });
  assert.match(box, /data-kit-bottom="box"/, "a bar in a box takes no room on the page");
});
