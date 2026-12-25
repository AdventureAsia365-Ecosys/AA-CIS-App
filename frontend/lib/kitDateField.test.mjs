// frontend/lib/kitDateField.test.mjs
// AA-1135 follow-up (S284 live check) — the kit core DateField (app/_kit/core/DateField.tsx) keeps its text box inside
// its wrapper. A flex item keeps its intrinsic width by default (min-width auto), so a field in a 150 px wrapper drew
// a 350 px box over the button next to it (Platform › Delivery custom range: elementFromPoint at Apply was the "To"
// box). Run: npm run test:unit.
//
// Like kitScrollHints.test.mjs, the core TSX is transpiled with the TypeScript compiler into a temporary folder inside
// frontend/ and rendered with react-dom/server. Checks:
//   1. the wrapper is a flex box with min-width 0 and the text box may shrink to it (min-width 0);
//   2. a page's own style still wins (width, min-width), and the calendar button keeps its room (padding-right);
//   3. the Delivery range picker gives both boxes the kit control look at the wrapper's width.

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
let F; // DateField module
let React;
let render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-render-");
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
  F = await import(pathToFileURL(join(dir, "DateField.mjs")).href);
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const field = (props) => render(React.createElement(F.DateField, { value: "2026-11-05", onChange: () => {}, ...props }));

/** The style attribute of the visible text box (the first input; the second is the hidden native picker). */
function textBoxStyle(html) {
  const m = html.match(/<input[^>]*type="text"[^>]*style="([^"]*)"/);
  assert.ok(m, `no text box in ${html}`);
  return m[1];
}

test("the text box may shrink to a narrower wrapper", () => {
  const html = field({ "aria-label": "To", wrapperStyle: { width: 150 } });
  assert.match(html, /data-kit-field="date"[^>]*style="[^"]*display:flex;min-width:0;width:150px/);
  assert.match(textBoxStyle(html), /(^|;)min-width:0(;|$)/);
  assert.match(textBoxStyle(html), /padding-right:34px/);
});

test("a page's own style still wins", () => {
  const style = textBoxStyle(field({ style: { width: 132, minWidth: 120, height: 36 } }));
  assert.match(style, /min-width:120px/);
  assert.doesNotMatch(style, /min-width:0/);
  assert.match(style, /width:132px/);
  assert.match(style, /padding-right:34px/);
});

test("the Delivery range picker sizes both boxes to their wrapper with the kit control look", () => {
  const src = readFileSync(join(FRONTEND, "app", "admin", "platform", "delivery", "RangeCharts.tsx"), "utf8");
  assert.match(src, /const DATE_BOX = \{ \.\.\.controlStyle\("sm"\), width: "100%" \}/);
  const fields = src.match(/<DateField [^>]*\/>/gs) ?? [];
  assert.equal(fields.length, 2);
  for (const f of fields) {
    assert.match(f, /style=\{DATE_BOX\}/);
    assert.match(f, /wrapperStyle=\{\{ width: 150 \}\}/);
  }
});

// AA-1242 (S300 UI audit P2-09): the calendar button stays beside the box, the kit control look by default, the
// read-back line, and no native date input left in this app.

test("the text box grows to its wrapper so the calendar button sits at the box's edge", () => {
  assert.match(textBoxStyle(field({})), /flex:1 1 auto/);
  // a page's own flex still wins
  assert.match(textBoxStyle(field({ style: { flex: "0 0 140px" } })), /flex:0 0 140px/);
});

test("without a className the box takes the kit control look and states; a Tailwind className keeps its own", () => {
  const kit = field({});
  assert.match(kit, /<input[^>]*type="text"[^>]*class="aa-kit-control"/);
  assert.match(textBoxStyle(kit), /height:40px/);
  assert.match(kit, /data-href="[^"]*aa-kit-form-controls[^"]*"/);
  assert.match(textBoxStyle(field({ size: "sm" })), /height:36px/);
  const tw = field({ className: "h-10 rounded border" });
  assert.match(tw, /<input[^>]*type="text"[^>]*class="h-10 rounded border"/);
  assert.doesNotMatch(textBoxStyle(tw), /height:40px/);
});

test("the read-back says the typed day in words in the UI language, or why it is not a day", () => {
  assert.equal(F.dateReadBack(null), null);
  assert.equal(F.dateReadBack("  "), null);
  assert.deepEqual(F.dateReadBack("03/11/2026"), { day: "2026-11-03", words: "Tue, 3 Nov 2026" });
  assert.equal(F.dateReadBack("3 Nov 2026", "vi").day, "2026-11-03");
  assert.match(F.dateReadBack("3 Nov 2026", "vi").words, /2026/);
  assert.deepEqual(F.dateReadBack("31/11/2026"), { error: "invalidDate" });
  assert.deepEqual(F.dateReadBack("01/12/2026", "en", "2026-11-01", "2026-11-30"), { error: "invalidDateRange" });
});

test("no native date input in this app's pages (kit lint rule 16 is on with nothing frozen)", () => {
  const supp = JSON.parse(readFileSync(join(FRONTEND, "eslint-suppressions.json"), "utf8"));
  for (const [file, rules] of Object.entries(supp)) {
    assert.ok(!("aa-kit/no-native-date-input" in rules), `${file} freezes a native date input`);
  }
  const cfg = readFileSync(join(FRONTEND, "eslint.config.mjs"), "utf8");
  assert.match(cfg, /\.\.\.DATE_FIELD_RULES/);
});
