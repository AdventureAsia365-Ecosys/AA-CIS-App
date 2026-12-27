// frontend/lib/kitLoadError.test.mjs
// AA-1221 (S300 UI audit P0-11 / P2-06) — the kit core LoadError (app/_kit/core/LoadError.tsx), the card-level
// "could not load" with Retry that a section renders when its read failed. Run: npm run test:unit.
//
// Like kitShellFrame.test.mjs, the core TSX is transpiled into a temporary folder inside frontend/ (so react
// resolves) and rendered with react-dom/server. Checks:
//   1. role="alert", the data hook and the default test id, so a test can find every failed card;
//   2. `what` fills the kit sentence, `message` replaces it, no input gives the generic sentence (never empty);
//   3. Retry only with onRetry, disabled while retrying; `bare` drops the card frame;
//   4. the Vietnamese catalogue has both new messages (no empty copy key);
//   5. the kit DataTable renders its `error` as this LoadError, not as its empty state (audit B3-4), and a raw
//      consumer string ("Failed to fetch") is only the muted detail under the kit sentence, never the whole message.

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
let L;
let React;
let render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-loaderror-");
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
  L = await import(pathToFileURL(join(dir, "LoadError.mjs")).href);
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const h = (...a) => React.createElement(...a);

test("an alert with the data hook and the default test id", () => {
  const html = render(h(L.LoadError, { what: "today's numbers" }));
  assert.match(html, /^<div role="alert" data-kit-load-error="" data-testid="kit-load-error"/);
  assert.match(render(h(L.LoadError, { what: "x", testId: "home-tiles-error" })), /data-testid="home-tiles-error"/);
});

test("what fills the kit sentence, message replaces it, nothing gives the generic sentence", () => {
  const what = render(h(L.LoadError, { what: "today's numbers" }));
  assert.ok(what.includes("Could not load today"), what);
  assert.ok(what.includes("Check your connection and try again."));
  const msg = render(h(L.LoadError, { what: "ignored", message: "The roster could not load." }));
  assert.ok(msg.includes("The roster could not load."));
  assert.ok(!msg.includes("ignored"));
  const bare = render(h(L.LoadError, {}));
  assert.ok(bare.includes("This could not load. Check your connection and try again."));
});

test("detail is a muted line under the sentence, never in place of it", () => {
  const html = render(h(L.LoadError, { detail: "Failed to fetch" }));
  assert.ok(html.includes("This could not load. Check your connection and try again."), html);
  assert.match(html, /data-kit-load-error-detail="[^"]*"[^>]*>Failed to fetch</);
  assert.ok(!render(h(L.LoadError, { what: "x" })).includes("data-kit-load-error-detail"));
});

test("Retry only with onRetry, disabled while retrying; bare drops the card frame", () => {
  assert.ok(!render(h(L.LoadError, { what: "x" })).includes("<button"));
  const withRetry = render(h(L.LoadError, { what: "x", onRetry: () => {} }));
  assert.match(withRetry, /<button[^>]*>Retry<\/button>/);
  assert.ok(!/<button[^>]*disabled/.test(withRetry));
  assert.match(render(h(L.LoadError, { what: "x", onRetry: () => {}, retrying: true })), /<button[^>]*disabled/);
  assert.match(withRetry, /border:1px solid/);
  assert.ok(!render(h(L.LoadError, { what: "x", bare: true })).includes("border:1px solid"));
});

test("both new messages have a Vietnamese text (no empty copy key)", async () => {
  const M = await import(pathToFileURL(join(dir, "kit.messages.mjs")).href);
  const I = await import(pathToFileURL(join(dir, "i18n.mjs")).href);
  assert.deepEqual(I.missingTranslations(M.KIT_MESSAGES), []);
  const vi = I.translator(M.KIT_MESSAGES, "vi");
  assert.match(vi("loadErrorWhat", "số liệu"), /^Không tải được số liệu\./);
  assert.ok(vi("loadErrorGeneric").length > 0);
});

test("the kit DataTable shows a failed read as the LoadError, not as its empty state", async () => {
  const D = await import(pathToFileURL(join(dir, "DataTable.mjs")).href);
  const html = render(h(D.DataTable, {
    data: [], columns: [], tableId: "t", error: "The list could not load.", onRetry: () => {},
    emptyTitle: "Nothing here yet",
  }));
  assert.match(html, /role="alert" data-kit-load-error="" data-testid="kit-datatable-error"/);
  assert.ok(html.includes("This could not load. Check your connection and try again."), "the kit sentence stays");
  assert.ok(html.includes("The list could not load."), "the consumer's text is the detail");
  assert.match(html, /<button[^>]*>Retry<\/button>/);
  assert.ok(!html.includes("kit-empty-state"), "an error is not the empty state");
});

test("a raw consumer error in the kit DataTable still reads as a failed read", async () => {
  const D = await import(pathToFileURL(join(dir, "DataTable.mjs")).href);
  const html = render(h(D.DataTable, { data: [], columns: [], tableId: "t", error: "Failed to fetch" }));
  assert.ok(html.includes("This could not load. Check your connection and try again."), html);
  assert.ok(html.includes("Failed to fetch"));
});
