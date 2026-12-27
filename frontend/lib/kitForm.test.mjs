// frontend/lib/kitForm.test.mjs
// AA-1238 (S300 UI audit P2-05 / M7) — the kit form hook and the settings frame. The pure rules (core/formState.ts,
// `leavesPage`) and the server render of the gallery's settings page are checked here; focus, the leave guard and the
// sticky footer need a browser: tests/e2e/visual/kit-settings.spec.ts, and AA-Partner's jsdom tests of its two pages.
// Run: npm run test:unit.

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
let S; // formState module
let G; // useLeaveGuard module
let P; // SettingsPage module
let F; // KitGalleryForms module
let I; // useI18n module
let H; // useKitForm module
let R; // ReadOnly module
let React;
let render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-render-");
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
  [S, G, P, F, I, H, R] = [
    await load("formState"), await load("useLeaveGuard"), await load("SettingsPage"), await load("KitGalleryForms"), await load("useI18n"),
    await load("useKitForm"), await load("ReadOnly"),
  ];
  React = require("react");
  render = require("react-dom/server").renderToStaticMarkup;
});
after(() => rmSync(dir, { recursive: true, force: true }));

test("unsaved: a field that differs, lists by content; back to the saved value is clean", () => {
  const saved = { name: "Riverside", tabs: ["a", "b"], on: true };
  assert.equal(S.isUnsaved({ ...saved, tabs: ["a", "b"] }, saved), false);
  assert.equal(S.isUnsaved({ ...saved, tabs: ["b"] }, saved), true);
  assert.equal(S.isUnsaved({ ...saved, on: false }, saved), true);
});

test("a save or a newer server value moves only the fields the person has not changed", () => {
  const from = { name: "Riverside", code: "R1" };
  assert.deepEqual(S.moveUntouched({ name: "Riverside", code: "typed" }, from, { name: "Lotus", code: "R2" }), { name: "Lotus", code: "typed" });
});

test("a field's own error shows once it was left; the server's refusal shows at once and wins", () => {
  const own = { name: "Enter a name", code: "Enter a code" };
  assert.deepEqual(S.shownErrors(own, new Set(), {}), {});
  assert.deepEqual(S.shownErrors(own, new Set(["code"]), {}), { code: "Enter a code" });
  assert.deepEqual(S.shownErrors(own, new Set(["code"]), { code: "Taken" }), { code: "Taken" });
  assert.deepEqual(S.invalidNames({ name: "", code: undefined }), []);
});

test("leaving: another path or query of this site, not a #hash and not another site", () => {
  const here = "https://crm.example/settings/team?tab=a";
  assert.equal(G.leavesPage(here, "https://crm.example/settings/mailbox"), true);
  assert.equal(G.leavesPage(here, "https://crm.example/settings/team?tab=b"), true);
  assert.equal(G.leavesPage(here, "https://crm.example/settings/team?tab=a#people"), false);
  assert.equal(G.leavesPage(here, "https://other.example/settings/mailbox"), false);
});

test("the settings page at rest: named sections and forms, no Save footer before a change", () => {
  const html = render(React.createElement(F.SettingsPageDemo));
  assert.match(html, /max-width:880px/);
  assert.equal(html.match(/<form /g).length, 2);
  assert.match(html, /<form [^>]*aria-label="Agency"/);
  assert.doesNotMatch(html, /data-kit-settings-footer|<input[^>]*aria-invalid/);
  const vi = render(React.createElement(I.I18nProvider, { store: { subscribe: () => () => {}, getSnapshot: () => "vi", setLang: () => {} }, initialLang: "vi" },
    React.createElement(F.SettingsPageDemo)));
  assert.match(vi, /aria-label="Đại lý"/);
});

test("a section with a form outside a SettingsPage is refused: it would have no Save", () => {
  const form = { formId: "f", dirty: false, submitting: false, message: null, leaveDialog: null };
  assert.throws(() => render(React.createElement(P.SettingsSection, { title: "Alone", form })), /needs a SettingsPage/);
});

/** The form handle of one server render (its submit runs; the state it sets has no screen to reach). */
function formOf(options, readOnly = false) {
  let form;
  const Probe = () => {
    form = H.useKitForm(options);
    return null;
  };
  render(React.createElement(R.ReadOnlyProvider, { readOnly }, React.createElement(Probe)));
  return form;
}

test("submit: an onSubmit that throws or rejects answers false, never a rejection", async (t) => {
  t.mock.method(console, "error", () => {});
  const broken = [() => { throw new Error("broke"); }, async () => { throw new Error("broke"); }];
  for (const onSubmit of broken) assert.equal(await formOf({ initial: { name: "a" }, onSubmit }).submit(), false);
  assert.equal(console.error.mock.callCount(), 2, "the error is still in the console");
});

test("submit: a read-only session sends nothing", async () => {
  const sent = [];
  const options = { initial: { name: "a" }, onSubmit: async (v) => (sent.push(v), { ok: true }) };
  assert.equal(await formOf(options, true).submit(), false);
  assert.deepEqual(sent, []);
  assert.equal(await formOf(options).submit(), true);
  assert.equal(sent.length, 1);
});
