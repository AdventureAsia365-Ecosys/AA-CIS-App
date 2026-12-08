// frontend/lib/kitBadge.test.mjs
// AA-1111 (S303): the kit Badge (app/_kit/core/primitives.tsx) keeps its label on one line. Long labels used to wrap
// inside the pill, and pages patched it one by one with `style={{ whiteSpace: "nowrap" }}`. Run: npm run test:unit.
//
// Like kitNavGroup.test.mjs, the core TSX is transpiled with the TypeScript compiler into a temporary folder inside
// frontend/ (so react and lucide-react resolve) and rendered with react-dom/server. Checks:
//   1. white-space: nowrap, max-width 100% and min-width 0 on the pill, for every child type;
//   2. a text label sits in an ellipsis span and keeps its full text as the tooltip (title);
//   3. a non-text child (an icon plus text, a number of nodes) is rendered as given, with no tooltip;
//   4. a caller's style still wins (whiteSpace: "normal" lets a long machine token break, as Tenant QA does).

import assert from "node:assert/strict";
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { createRequire } from "node:module";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const CORE = join(FRONTEND, "app", "_kit", "core");
const require = createRequire(join(FRONTEND, "package.json"));
const ts = require("typescript");

let dir;
let P; // primitives
let React;
let render;

before(async () => {
  dir = mkdtempSync(join(FRONTEND, ".kit-badge-"));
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
  P = await import(pathToFileURL(join(dir, "primitives.mjs")).href);
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const h = (...a) => React.createElement(...a);
/** The style attribute of the first element of `html`. */
const outerStyle = (html) => html.match(/^<span[^>]*style="([^"]*)"/)[1];

test("the pill never wraps and never grows past its container", () => {
  for (const child of ["Needs review", h("b", null, "x"), ["a", "b"]]) {
    const style = outerStyle(render(h(P.Badge, null, child)));
    assert.match(style, /white-space:nowrap/);
    assert.match(style, /max-width:100%/);
    assert.match(style, /min-width:0/);
  }
});

test("a text label is cut with an ellipsis and keeps its full text as the tooltip", () => {
  const html = render(h(P.Badge, { tone: "warning" }, "Waiting for the business owner's approval"));
  assert.match(html, /^<span title="Waiting for the business owner&#x27;s approval"/);
  assert.match(html, /<span style="overflow:hidden;text-overflow:ellipsis;min-width:0">Waiting for the business owner/);
});

test("a machine token is still shown through enumLabel, in the tooltip too", () => {
  const html = render(h(P.Badge, null, "held_volume"));
  assert.match(html, /title="Held volume"/);
  assert.match(html, />Held volume<\/span><\/span>$/);
});

test("a non-text child is rendered as given, with no tooltip and no ellipsis span", () => {
  const html = render(h(P.Badge, { dot: false }, h("i", null, "icon"), "Running"));
  assert.doesNotMatch(html, /title=/);
  assert.doesNotMatch(html, /text-overflow/);
  assert.match(html, /<i>icon<\/i>Running/);
});

test("a caller's style wins: whiteSpace normal lets a long token break", () => {
  const style = outerStyle(render(h(P.Badge, { style: { whiteSpace: "normal", overflowWrap: "anywhere" } },
    "structural:t2_day_count_vs_master")));
  assert.match(style, /white-space:normal/);
  assert.doesNotMatch(style, /white-space:nowrap/);
  assert.match(style, /overflow-wrap:anywhere/);
});

test("StatusBadge keeps its spinner and label on one line", () => {
  const html = render(h(P.StatusBadge, { status: "running" }));
  assert.match(outerStyle(html), /white-space:nowrap/);
});

// S308 visual refresh v2 (direction A+, the status chip of direction B): a light fill, a 1px border in the tone and an
// icon per status tone instead of the 5px dot; the label tones (neutral, accent) carry no icon.
test("v2 chip: every tone has a 1px border, the status tones an icon, the label tones none", () => {
  for (const tone of ["neutral", "accent", "success", "warning", "danger", "info", "purple"]) {
    const html = render(h(P.Badge, { tone }, "Label"));
    const style = outerStyle(html);
    assert.match(style, new RegExp(`border:1px solid ${P.TONE[tone].border.replace(/[()]/g, "\\$&")}`), tone);
    assert.match(style, /border-radius:var\(--aa-radius-sm\)|border-radius:6px/, tone);
    const icon = /<svg[^>]*data-kit-badge-icon=""/.test(html);
    assert.equal(icon, tone !== "neutral" && tone !== "accent", `${tone} icon`);
    if (icon) assert.match(html, /<svg[^>]*aria-hidden="true"/, `${tone} icon is decorative`);
    assert.doesNotMatch(html, /width:5px;height:5px/, "the v1 dot is gone");
  }
});

test("v2 chip: dot={false} hides the icon, `icon` replaces it, icon={null} removes it", () => {
  assert.doesNotMatch(render(h(P.Badge, { tone: "danger", dot: false }, "Admin")), /<svg/);
  assert.match(render(h(P.Badge, { tone: "info", icon: h("b", null, "*") }, "Custom")), /<b>\*<\/b>/);
  assert.doesNotMatch(render(h(P.Badge, { tone: "success", icon: null }, "Plain")), /<svg/);
});

test("v2 tones read the status role tokens (text, soft, border, solid)", () => {
  assert.equal(P.TONE.warning.fg, "var(--aa-kit-amber)");
  assert.equal(P.TONE.warning.border, "var(--aa-warning-border)");
  assert.equal(P.TONE.danger.fg, "var(--aa-danger-text)");
  assert.equal(P.TONE.danger.solid, "var(--aa-danger-solid)");
  assert.equal(P.TONE.accent.solid, "var(--aa-accent)", "the accent edge follows a tenant's accent");
});

// S308 review: the status roles are read through tokens.ts STATUS; a typo in a role name would render no colour, so
// every variable a tone or a STATUS role names must exist in both theme blocks of tokens.css.
test("every variable TONE and STATUS name is a token of both themes", async () => {
  const { readThemeTokens } = await import("./contrast.mjs");
  const themes = readThemeTokens(readFileSync(join(CORE, "tokens.css"), "utf8"));
  const T = await import(pathToFileURL(join(dir, "tokens.mjs")).href);
  const values = [...Object.values(P.TONE).flatMap((t) => [t.bg, t.fg, t.border, t.solid]),
    ...Object.values(T.STATUS).flatMap((r) => Object.values(r))];
  assert.equal(Object.keys(T.STATUS).length, 6);
  for (const value of values) {
    const name = value.match(/^var\(--aa-([\w-]+)\)$/)?.[1];
    assert.ok(name, `${value} is a kit variable`);
    for (const theme of ["light", "dark"]) assert.ok(name in themes[theme], `--aa-${name} in ${theme}`);
  }
});
