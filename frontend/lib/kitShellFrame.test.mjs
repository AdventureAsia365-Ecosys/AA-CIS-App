// frontend/lib/kitShellFrame.test.mjs
// AA-1008 (S6e, root ADR 0016 decision 1) — the kit core ShellFrame (app/_kit/core/ShellFrame.tsx), the frame every
// app shell configures (CIS AdminShell, Booking AdminShell, the AA-Partner CRM and Content studio shells). Run: npm run
// test:unit.
//
// Like kitNavGroup.test.mjs, the core TSX is transpiled with the TypeScript compiler into a temporary folder inside
// frontend/ (so react resolves) and rendered with react-dom/server. Checks:
//   1. the drawer CSS: one block per breakpoint (767 / 899 px), slid out and hidden by default, in while the frame
//      says data-drawer="open", the backdrop only below the breakpoint, the sticky sidebar of the document scroll;
//   2. the palette shortcut (⌘K / Ctrl K, any case, never a bare K);
//   3. the server markup: frame hooks (breakpoint, scroll, drawer closed), the sidebar wrapper id, slot order
//      (topbar, banner, main, footer in the column; bottom bar and palette after it), the slots get the controls;
//   4. main="shell" renders one <main id>, main="page" none (the page's PageFrame is the <main>);
//   5. the scroll models (one screen high column vs min-height + document scroll), embedded = the parent's height;
//   6. the CIS AdminShell is a configuration of it (no keydown listener or drawer state of its own).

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
let S; // ShellFrame module
let React;
let render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-shellframe-");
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
  S = await import(pathToFileURL(join(dir, "ShellFrame.mjs")).href);
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const h = (...a) => React.createElement(...a);

function shell(props, children = h("p", null, "page")) {
  return render(h(S.ShellFrame, props, children));
}

test("the drawer CSS has one block per breakpoint: out of view and hidden, in while the frame says open", () => {
  const css = S.SHELL_CSS;
  for (const bp of [768, 900]) {
    const media = `@media (max-width: ${bp - 1}px)`;
    const at = css.indexOf(media);
    assert.ok(at >= 0, `a block below ${bp}px`);
    const block = css.slice(at, css.indexOf("\n}", at));
    const f = `[data-kit-shell="frame"][data-kit-shell-bp="${bp}"]`;
    assert.match(block, new RegExp(`${escape(f)} > \\[data-kit-shell="sidebar"\\] \\{[^}]*position: fixed`));
    assert.match(block, /transform: translateX\(-100%\); visibility: hidden;/);
    assert.ok(block.includes(`${f}[data-drawer="open"] > [data-kit-shell="sidebar"] { transform: translateX(0); visibility: visible; }`));
    assert.ok(block.includes(`${f} > [data-kit-shell="backdrop"] { display: block; }`));
    // The slot fills the drawer (100dvh), never a 100vh of its own inline style (the large viewport on a phone,
    // whose last rows would sit under the browser toolbar); !important beats the inline height.
    assert.ok(block.includes(`${f} > [data-kit-shell="sidebar"] > * { height: 100% !important; max-height: 100%; }`));
  }
  // The backdrop is hidden outside the phone blocks (a drawer opened on a phone, then the window widened).
  assert.match(css.slice(0, css.indexOf("@media")), /\[data-kit-shell="backdrop"\] \{ display: none;/);
  // Document scroll: the sidebar stays in view.
  assert.match(css, /\[data-kit-shell-scroll="document"\] > \[data-kit-shell="sidebar"\] \{\s*position: sticky; top: 0; height: 100vh;/);
  assert.match(css, /prefers-reduced-motion: reduce\)[^}]*transition: none/);
  // Child selectors only, so a shell nested in a page (the gallery demo) never styles the outer one.
  assert.ok(!/\[data-kit-shell="frame"\][^>{]*\s\[data-kit-shell=/.test(css.replace(/\[data-drawer="open"\]/g, "")));
});

function escape(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

test("the palette shortcut is the modifier + K, in either case, never a bare K", () => {
  assert.equal(S.isPaletteShortcut({ key: "k", metaKey: true, ctrlKey: false }), true);
  assert.equal(S.isPaletteShortcut({ key: "K", metaKey: false, ctrlKey: true }), true);
  assert.equal(S.isPaletteShortcut({ key: "k", metaKey: false, ctrlKey: false }), false);
  assert.equal(S.isPaletteShortcut({ key: "j", metaKey: true, ctrlKey: false }), false);
});

test("the server markup: frame hooks, sidebar wrapper, slot order, the slots get the controls", () => {
  const seen = [];
  const html = shell({
    drawerBelow: 900,
    sidebarId: "crm-sidebar",
    testId: "shell",
    frameProps: { "data-crm": "frame" },
    sidebar: (c) => {
      seen.push(c);
      return h("nav", { "data-x": "sidebar" }, "nav");
    },
    topbar: (c) => h("header", { "aria-controls": c.sidebarId, "aria-expanded": c.drawerOpen }, "top"),
    banner: h("div", { "data-x": "banner" }),
    footer: h("footer", null, "terms"),
    bottomNav: h("nav", { "data-x": "bottom" }),
    palette: (c) => (c.paletteOpen ? h("div", { "data-x": "palette-open" }) : h("div", { "data-x": "palette-closed" })),
  });
  assert.match(html, /data-kit-shell="frame"/);
  assert.match(html, /data-kit-shell-bp="900"/);
  assert.match(html, /data-kit-shell-scroll="main"/);
  assert.match(html, /data-drawer="closed"/);
  assert.match(html, /data-crm="frame"/);
  assert.match(html, /data-testid="shell"/);
  assert.match(html, /<div data-kit-shell="sidebar" id="crm-sidebar"><nav data-x="sidebar">/);
  assert.match(html, /aria-controls="crm-sidebar" aria-expanded="false"/);
  assert.ok(!html.includes('<div data-kit-shell="backdrop"'), "no backdrop while the drawer is closed");
  assert.match(html, /data-x="palette-closed"/);
  const order = ['data-kit-shell="sidebar"', 'data-kit-shell="column"', "<header", 'data-x="banner"', "<main",
    "<footer", 'data-x="bottom"', 'data-x="palette-closed"'].map((m) => html.indexOf(m));
  assert.deepEqual([...order].sort((a, b) => a - b), order, `slot order ${order}`);
  assert.equal(seen.length, 1);
  for (const k of ["openDrawer", "closeDrawer", "openPalette", "closePalette", "togglePalette"]) {
    assert.equal(typeof seen[0][k], "function", k);
  }
  assert.equal(seen[0].drawerOpen, false);
  assert.equal(seen[0].paletteOpen, false);
});

test("main=shell renders one <main> with its id; main=page leaves the <main> to the page", () => {
  const own = shell({ sidebar: h("nav"), mainId: "main", mainStyle: { padding: 20 }, mainProps: { "data-pshell": "main" } });
  assert.equal((own.match(/<main /g) ?? []).length, 1);
  assert.match(own, /<main data-pshell="main" data-kit-shell="main" id="main" style="[^"]*overflow-y:auto[^"]*padding:20px/);
  const page = shell({ sidebar: h("nav"), main: "page" }, h("main", { "data-kit-frame": "page" }, "x"));
  assert.equal((page.match(/<main /g) ?? []).length, 1);
  assert.ok(!page.includes('data-kit-shell="main"'));
});

test("scroll models: one screen high column, or min-height with the document scrolling; embedded = parent height", () => {
  const mainScroll = shell({ sidebar: h("nav") });
  assert.match(mainScroll, /data-kit-shell="column" style="[^"]*height:100vh/);
  assert.match(mainScroll, /data-kit-shell="frame"[^>]*style="[^"]*min-height:100vh/);
  const doc = shell({ sidebar: h("nav"), scroll: "document" });
  assert.match(doc, /data-kit-shell-scroll="document"/);
  assert.match(doc, /data-kit-shell="column" style="[^"]*min-height:100vh/);
  assert.ok(!/<main[^>]*overflow-y:auto/.test(doc), "the document scrolls, not the main");
  const box = shell({ sidebar: h("nav"), embedded: true });
  assert.match(box, /data-kit-shell="frame"[^>]*style="display:flex;height:100%/);
  assert.match(box, /data-kit-shell="column" style="[^"]*height:100%/);
});

test("the CIS AdminShell is a configuration of the ShellFrame (no drawer state or key listener of its own)", () => {
  const src = readFileSync(join(FRONTEND, "app", "_kit", "AdminShell.tsx"), "utf8");
  assert.match(src, /from "\.\/core\/ShellFrame"/);
  assert.match(src, /<ShellFrame/);
  assert.ok(!/useState|addEventListener|aa-admin-backdrop/.test(src));
  const css = readFileSync(join(FRONTEND, "app", "globals.css"), "utf8");
  assert.ok(!css.includes("aa-admin-sidebar--open"), "the drawer slide is the ShellFrame's, not globals.css");
});

test("the gallery shows the shell (entry `shell`)", () => {
  const src = readFileSync(join(CORE, "KitGallery.tsx"), "utf8");
  assert.match(src, /<Entry id="shell"/);
  assert.match(src, /<ShellFrame\s+embedded/);
});

// AA-1199 (S300 audit Q6, Q7, Q8): skip link, tab title, sticky error toasts, route states.
test("the frame starts with a Skip to content link to the main, hidden until focused", () => {
  const html = shell({ sidebar: h("nav"), mainId: "main" });
  assert.match(html, /^<style[^>]*>[\s\S]*?<\/style><div[^>]*data-kit-shell="frame"[^>]*><a href="#main" data-kit-shell="skip"[^>]*>Skip to content<\/a><div data-kit-shell="sidebar"/);
  assert.match(S.SHELL_CSS, /\[data-kit-shell="skip"\] \{[^}]*transform: translateY\(-200%\)/);
  assert.match(S.SHELL_CSS, /\[data-kit-shell="skip"\]:focus, \[data-kit-shell="skip"\]:focus-visible \{ transform: none; \}/);
});

test("tabTitle: page · section · app, empty parts and a section equal to the page left out", () => {
  assert.equal(S.tabTitle("Bills", "Money", "CIS admin"), "Bills · Money · CIS admin");
  assert.equal(S.tabTitle("Jobs", "", "CIS admin"), "Jobs · CIS admin");
  assert.equal(S.tabTitle("Jobs", "Jobs", "CIS admin"), "Jobs · CIS admin");
  assert.equal(S.tabTitle("  Two\n words ", null, "CRM"), "Two words · CRM");
  assert.equal(S.tabTitle("", "", "CRM"), "CRM");
});

test("readPageTitle: the kit PageHeader's h1 first, then the main's h1, then the current nav item", () => {
  const el = (attrs = {}, text = "") => ({ dataset: attrs, textContent: text, getAttribute: (n) => attrs[n] ?? null });
  const root = (found) => ({ querySelector: (sel) => found[sel] ?? null });
  assert.deepEqual(S.readPageTitle(root({ "[data-kit-page-title]": el({ kitPageTitle: "Bills", kitPageSection: "Money" }) })),
    { page: "Bills", section: "Money" });
  assert.deepEqual(S.readPageTitle(root({ "main h1": el({}, " Ecosystem status ") })), { page: "Ecosystem status", section: "" });
  assert.deepEqual(S.readPageTitle(root({ '[data-kit-shell="sidebar"] [aria-current="page"]': el({ "aria-label": "Inbox" }, "Inbox 3") })),
    { page: "Inbox", section: "" });
  assert.deepEqual(S.readPageTitle(root({})), { page: "", section: "" });
});

test("the kit PageHeader's h1 carries the tab title hooks; actions share one button size", async () => {
  const P = await import(pathToFileURL(join(dir, "primitives.mjs")).href);
  const B = await import(pathToFileURL(join(dir, "Buttons.mjs")).href);
  const html = render(h(P.PageHeader, { title: "Bills", breadcrumbs: [{ label: "Money", href: "/m" }, { label: "Bills" }],
    actions: h(B.Button, { size: "sm", variant: "primary" }, "Export") }));
  assert.match(html, /<h1 data-kit-page-title="Bills" data-kit-page-section="Money"/);
  assert.match(html, /padding:8px 16px;[^"]*font-size:var\(--aa-type-small\)/, "an sm button in the header is drawn at md");
  assert.ok(!/text-transform:uppercase/.test(html), "sentence case by default");
  const node = render(h(P.PageHeader, { title: h("span", null, "x"), documentTitle: "Tenant 360", section: "Tenants" }));
  assert.match(node, /<h1 data-kit-page-title="Tenant 360" data-kit-page-section="Tenants"/);
  assert.match(render(h(B.Button, { variant: "primary", caps: true }, "Enquire")), /text-transform:uppercase/);
  assert.ok(!/text-transform/.test(render(h(P.Badge, { tone: "success" }, "Ready"))));
  assert.match(render(h(P.Badge, { tone: "success", caps: true }, "Ready")), /text-transform:uppercase/);
});

test("toasts: an error stays until closed, the others keep their duration", async () => {
  const T = await import(pathToFileURL(join(dir, "Toast.mjs")).href);
  assert.equal(T.toastDuration("error"), 0);
  assert.equal(T.toastDuration("error", 3000), 0, "an old error(msg, 3000) call stays too");
  assert.equal(T.toastDuration("error", { duration: 2000, action: { label: "Retry", onClick() {} } }), 0);
  assert.equal(T.toastDuration("success"), 4000);
  assert.equal(T.toastDuration("info", 1500), 1500);
  assert.equal(T.toastDuration("success", { duration: 0 }), 0);
  const src = readFileSync(join(CORE, "Toast.tsx"), "utf8");
  assert.match(src, /role=\{t\.tone === "error" \? "alert" : "status"\}/);
});

test("route states: a busy skeleton, and an error with Retry that never shows the error text", async () => {
  const R = await import(pathToFileURL(join(dir, "RouteStates.mjs")).href);
  const loading = render(h(R.RouteLoading));
  assert.match(loading, /role="status" aria-busy="true" aria-label="Loading this page" data-kit-route="loading"/);
  assert.ok(!loading.includes("<main"), "no frame by default");
  assert.match(render(h(R.RouteLoading, { frame: true })), /<main[^>]*data-kit-frame="page"/);
  const err = render(h(R.RouteError, { error: new Error("secret internals"), reset: () => {} }));
  assert.match(err, /role="alert" data-kit-route="error"/);
  assert.match(err, /This page could not be shown/);
  assert.match(err, /Retry/);
  assert.ok(!err.includes("secret internals"));
});

test("Badge shows a raw machine token as a sentence-case label (AA-1199 review)", async () => {
  const P = await import(pathToFileURL(join(dir, "primitives.mjs")).href);
  const F = await import(pathToFileURL(join(dir, "format.mjs")).href);
  assert.equal(F.enumLabel("held_volume"), "Held volume");
  assert.equal(F.enumLabel("ingested"), "Ingested");
  assert.equal(F.enumLabel("llm_error"), "LLM error");
  assert.equal(F.enumLabel("s1_generate"), "S1 generate");
  assert.equal(F.enumLabel("Needs review"), "Needs review", "written text is unchanged");
  assert.equal(F.enumLabel("v2.1"), "v2.1");
  assert.equal(F.enumLabel("sonnet-5-5"), "sonnet-5-5", "ids with dashes stay as they are");
  assert.match(render(h(P.Badge, { tone: "warning" }, "held_volume")), />Held volume<\/span><\/span>$/);  // AA-1111: label in an ellipsis span
  assert.match(render(h(P.Badge, null, "Ready")), />Ready<\/span><\/span>$/);
});

// S308 visual refresh v2 (direction A+): the shell owns the sidebar surface (navy gradient and an edge to the page,
// over the app slot's own solid colour) and the page canvas; a landing page opts into the header band.
test("v2: the sidebar gradient and edge win over the slot's own background; the frame paints surface-page", () => {
  assert.match(S.SHELL_CSS, /\[data-kit-shell="sidebar"\] > \* \{\s*background: linear-gradient\(180deg, var\(--aa-side-bg\), var\(--aa-side-bg-2\)\) !important;\s*box-shadow: inset -1px 0 0 var\(--aa-side-edge\) !important;/);
  const html = render(h(S.ShellFrame, { sidebar: h("nav", null, "n") }, h("p", null, "page")));
  assert.match(html, /data-kit-shell="frame"[^>]*style="[^"]*background:var\(--aa-surface-page\)/);
});

test("v2: PageFrame band is opt-in and scrolls with the page", async () => {
  const PF = await import(pathToFileURL(join(dir, "PageFrame.mjs")).href);
  const plain = render(h(PF.PageFrame, null, "x"));
  assert.doesNotMatch(plain, /data-kit-frame-band|--aa-band-top/);
  const band = render(h(PF.PageFrame, { band: true, title: "Today" }, "x"));
  assert.match(band, /data-kit-frame-band=""/);
  assert.match(band, /background-image:linear-gradient\(180deg, var\(--aa-band-top\), transparent 220px\)/);
  assert.match(band, /background-attachment:local/);
});
