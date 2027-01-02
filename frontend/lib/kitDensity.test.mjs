// frontend/lib/kitDensity.test.mjs — AA-1295: the density store (core/density.ts), its restore script, the cell padding of
// a DataTable, the --aa-density-* values and the switch. In a browser: tests/e2e/visual/kit-density.spec.ts.
// Run: npm run test:unit
import assert from "node:assert/strict";
import { readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { after, afterEach, before, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { cssDeclarations } from "./kitTokens.mjs";
import { scratchDir } from "./testScratch.mjs";

// The core transpiled into a scratch folder, like kitAppShell.test.mjs.
const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const CORE = join(FRONTEND, "app", "_kit", "core");
const require = createRequire(join(FRONTEND, "package.json"));
const ts = require("typescript");
let dir, D, S, T, I, React, render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-density-");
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
  [D, S, T, I] = await Promise.all(["density", "DensitySwitch", "DataTable", "kit.messages"].map(load));
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});
after(() => { if (dir) rmSync(dir, { recursive: true, force: true }); });
afterEach(() => { delete globalThis.window; delete globalThis.document; });

/** A browser with the parts the store touches. `blocked`: localStorage throws. */
function browser({ stored = {}, blocked = false } = {}) {
  const attrs = {};
  const storageListeners = new Set();
  const guard = (fn) => (...a) => { if (blocked) throw new Error("blocked"); return fn(...a); };
  const localStorage = {
    getItem: guard((k) => stored[k] ?? null), setItem: guard((k, v) => { stored[k] = v; }),
  };
  const document = { documentElement: { getAttribute: (k) => attrs[k] ?? null, setAttribute: (k, v) => { attrs[k] = v; } } };
  const window = {
    localStorage,
    addEventListener: (_, cb) => storageListeners.add(cb), removeEventListener: (_, cb) => storageListeners.delete(cb),
  };
  Object.assign(globalThis, { window, document });
  return {
    attrs, stored, storageListeners,
    run: (script) => new Function("document", "localStorage", script)(document, localStorage),
    fire: (key) => { for (const l of storageListeners) l({ key }); },
  };
}
const make = () => D.createDensityStore({ storageKey: "xx_density" });

test("the restore script: the person's choice, else the app's default, else comfortable", () => {
  const cases = [
    [undefined, undefined, "comfortable", "comfortable"],
    ["compact", undefined, "compact", "compact"],
    ["compact", "comfortable", "comfortable", "compact"],
    ["comfortable", "compact", "compact", "comfortable"],
    ["compact", "tiny", "compact", "compact"],
    ["</script><script>", "tiny", "comfortable", "comfortable"],
    [null, undefined, "comfortable", "comfortable"],
  ];
  for (const [appDefault, choice, density, fallback] of cases) {
    const w = browser({ stored: choice ? { xx_density: choice } : {} });
    w.run(make().restoreScript(appDefault));
    assert.deepEqual(w.attrs, { "data-density-default": fallback, "data-density": density }, `${appDefault} / ${choice}`);
    assert.equal(make().getSnapshot(), density, "the store agrees with the script");
  }
  const blocked = browser({ blocked: true });
  blocked.run(make().restoreScript("compact"));
  assert.equal(blocked.attrs["data-density"], "compact");
  assert.ok(!make().restoreScript("</script>").includes("</script"));
});

test("a choice is stored and applied, even when it equals the default", () => {
  const w = browser();
  const store = make();
  w.run(store.restoreScript("compact"));
  let calls = 0;
  const off = store.subscribe(() => { calls += 1; });
  assert.equal(store.readChoice(), null);
  store.setChoice("compact");
  assert.equal(w.stored.xx_density, "compact");
  store.setChoice("comfortable");
  assert.equal(w.attrs["data-density"], "comfortable");
  assert.equal(store.getSnapshot(), "comfortable");
  assert.equal(calls, 2);
  off();
  store.setChoice("compact");
  assert.equal(calls, 2);
  assert.equal(w.storageListeners.size, 0);
});

test("another tab's change and a cleared storage apply here; another key does not", () => {
  const w = browser();
  const store = make();
  w.run(store.restoreScript("comfortable"));
  let calls = 0;
  store.subscribe(() => { calls += 1; });
  w.stored.xx_density = "compact";
  w.fire("other");
  assert.deepEqual([calls, w.attrs["data-density"]], [0, "comfortable"]);
  w.fire("xx_density");
  assert.deepEqual([calls, w.attrs["data-density"]], [1, "compact"]);
  delete w.stored.xx_density;
  w.fire(null);
  assert.deepEqual([calls, w.attrs["data-density"]], [2, "comfortable"]);
});

test("with storage blocked the choice holds for the page; on the server it is comfortable", () => {
  const w = browser({ blocked: true });
  const store = make();
  store.setChoice("compact");
  assert.equal(store.getSnapshot(), "compact");
  assert.equal(w.attrs["data-density"], "compact");
  delete globalThis.window;
  delete globalThis.document;
  assert.equal(make().getSnapshot(), "comfortable");
  assert.equal(make().getServerSnapshot(), "comfortable");
  make().setChoice("compact");
  assert.throws(() => D.createDensityStore({ storageKey: "a b'" }), /storage key/);
});

const tokens = () => {
  const out = {};
  for (const d of cssDeclarations(readFileSync(join(CORE, "tokens.css"), "utf8"))) {
    if (d.name.startsWith("density-")) (out[d.selector] ??= {})[d.name] = d.value;
  }
  return out;
};

test("comfortable is the padding the tables had; :root and the two blocks set the same names", () => {
  const was = { "density-cell-x": "16px", "density-cell-y": "13px", "density-head-y": "10px" };
  const t = tokens();
  assert.deepEqual(t[":root"], was);
  assert.deepEqual(t['[data-density="comfortable"]'], was);
  assert.deepEqual(Object.keys(t['[data-density="compact"]']), Object.keys(was));
  assert.deepEqual(Object.keys(t).length, 3);
  const names = Object.values(D.cellPadding(undefined)).map((v) => /^var\(--aa-([\w-]+)\)$/.exec(v)?.[1]);
  assert.deepEqual(names.sort(), Object.keys(was));
});

const tableHtml = (props) => render(React.createElement(T.DataTable, {
  data: [{ id: "a", name: "Lantern" }], columns: [{ id: "name", header: "Trip", accessorKey: "name" }],
  tableId: "t", getRowId: (r) => r.id, ...props,
}));
const paddings = (html) => [...html.matchAll(/<t[hd]\b[^>]*?style="padding:([^;"]+)/g)].map((m) => m[1]);

test("a DataTable follows the density; an explicit compact, true or false, wins", () => {
  assert.deepEqual(paddings(tableHtml({})),
    ["var(--aa-density-head-y) var(--aa-density-cell-x)", "var(--aa-density-cell-y) var(--aa-density-cell-x)"]);
  assert.deepEqual(paddings(tableHtml({ compact: true })), ["10px 10px", "12px 10px"]);
  assert.deepEqual(paddings(tableHtml({ compact: false })), ["10px 16px", "13px 16px"]);
});

test("the switch: a named group of two named buttons, one pressed, each at least 24 px", () => {
  const html = render(React.createElement(S.DensitySwitch, { density: "compact", onChange: () => {} }));
  assert.match(html, /role="group" aria-label="Table density"/);
  const buttons = html.match(/<button[^>]*>/g);
  assert.deepEqual(buttons.map((b) => [/aria-label="([^"]+)"/.exec(b)[1], /aria-pressed="([^"]+)"/.exec(b)[1]]),
    [["Comfortable", "false"], ["Compact", "true"]]);
  for (const b of buttons) for (const side of ["width", "height"]) {
    assert.ok(Number(new RegExp(`[;"]${side}:(\\d+)px`).exec(b)[1]) >= 24);
  }
  for (const k of ["density", "densityComfortable", "densityCompact"]) {
    assert.ok(I.KIT_MESSAGES.vi[k] && I.KIT_MESSAGES.vi[k] !== I.KIT_MESSAGES.en[k], k);
  }
});

test("the CIS admin sets the density before paint and has its own key", () => {
  const app = (p) => readFileSync(join(FRONTEND, "app", p), "utf8");
  assert.match(app("_kit/density.ts"), /storageKey: "cis_density"/);
  assert.match(app("layout.tsx"), /<head>[\s\S]*nonce=\{nonce\}[^>]*densityStore\.restoreScript\([\s\S]*<\/head>/);
  assert.match(app("_kit/AdminShell.tsx"), /density=\{densityStore\}/);
});
