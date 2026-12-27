// frontend/lib/unsavedClose.test.mjs
// AA-1238 — the kit hook useUnsavedClose (core/useUnsavedClose.tsx) and the admin's draftChanged (lib/draftChanged.ts).
// Checked here: what counts as a change, and the server render of the hook. The question, the focus and each editor need a
// browser: tests/e2e/admin-routes/unsaved-close.spec.ts. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { draftChanged } from "./draftChanged.ts";
import { scratchDir } from "./testScratch.mjs";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const CORE = join(FRONTEND, "app", "_kit", "core");
const require = createRequire(join(FRONTEND, "package.json"));
const ts = require("typescript");
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");

let dir;
let hook;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-unsaved-");
  for (const name of readdirSync(CORE).filter((n) => /\.(ts|tsx)$/.test(n))) {
    const out = ts.transpileModule(readFileSync(join(CORE, name), "utf8"), {
      compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, isolatedModules: true },
      fileName: name,
    }).outputText.replace(/(from\s+|import\s*\(\s*|import\s+)(["'])(\.\/[^"']+)\2/g, "$1$2$3.mjs$2");
    writeFileSync(join(dir, name.replace(/\.(ts|tsx)$/, ".mjs")), out);
  }
  hook = (await import(pathToFileURL(join(dir, "useUnsavedClose.mjs")).href)).useUnsavedClose;
});
after(() => rmSync(dir, { recursive: true, force: true }));

/** Renders the hook once and calls `ifClean` from that render. */
function closes(changed, options) {
  let went = 0;
  let api;
  function Probe() {
    api = hook(changed, options);
    return React.createElement("div", null, api.unsavedDialog);
  }
  const html = renderToStaticMarkup(React.createElement(Probe));
  return { html, run: () => { api.ifClean(() => { went += 1; }); return went; } };
}

test("nothing unsaved, a save that runs or a closed editor: closes at once and shows nothing", () => {
  for (const [changed, options] of [[false], [true, { saving: true }], [true, { open: false }]]) {
    const c = closes(changed, options);
    assert.equal(c.html, "<div></div>");
    assert.equal(c.run(), 1, JSON.stringify([changed, options]));
  }
});

test("the kit index exports the hook", () => {
  assert.match(readFileSync(join(CORE, "..", "index.ts"), "utf8"), /useUnsavedClose/);
});

test("a draft differs from what was opened, not from being touched", () => {
  const start = { name: "Example", roles: ["a", "b"], price: "10", note: null };
  assert.equal(draftChanged({ ...start }, start), false);
  assert.equal(draftChanged({ ...start, name: " Example " }, start), false, "spaces around a text");
  assert.equal(draftChanged({ ...start, roles: ["b", "a"] }, start), false, "a pick taken off and put back");
  assert.equal(draftChanged({ note: null, price: "10", roles: ["a", "b"], name: "Example", more: undefined }, start), false);
  assert.equal(draftChanged({ ...start, name: "Example 2" }, start), true);
  assert.equal(draftChanged({ ...start, roles: ["a"] }, start), true);
  assert.equal(draftChanged({ ...start, roles: ["a", "b", "b"] }, start), true);
  assert.equal(draftChanged({ ...start, note: "" }, start), true, "an empty text is not null");
});
