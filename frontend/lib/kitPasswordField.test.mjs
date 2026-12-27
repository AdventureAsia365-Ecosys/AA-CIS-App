// frontend/lib/kitPasswordField.test.mjs
// AA-1366 follow-up (S303, tech lead feedback) — the password field with a show / hide toggle
// (app/_kit/PasswordField.tsx + passwordField.messages.ts) and its use on the Security page. Run: npm run test:unit.
//
// Checks:
//   1. passwordToggle: hidden = type password, "Show password", not pressed; shown = type text, "Hide password",
//      pressed;
//   2. the markup (react-dom/server): one native input inside the Field label, named by the field label alone, type
//      password, value and autoComplete kept, spell check / auto-capitalise / auto-correct off; the toggle a
//      type="button" icon button after it with aria-label "Show password" and aria-pressed="false", icon hidden;
//      English outside a provider, Vietnamese inside one set to vi; disabled with the input; required / hint / error
//      reach the Field;
//   3. the files: CIS-local (not kit core), the toggle keeps the same input element (one <Input>, type from the state);
//      every password input of the Security page is a PasswordField with its autoComplete, none a raw type="password".
// Like kitAiNotice.test.mjs, the TSX is transpiled into a temporary folder inside frontend/ (so `react` and
// `lucide-react` resolve) and rendered with react-dom/server.

import assert from "node:assert/strict";
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { createRequire } from "node:module";
import { scratchDir } from "./testScratch.mjs";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const KIT = join(FRONTEND, "app", "_kit");
const CORE = join(KIT, "core");
const require = createRequire(join(FRONTEND, "package.json"));
const ts = require("typescript");

let dir;
let P; // PasswordField module
let M; // passwordField.messages module
let I; // core useI18n
let L; // core i18n
let React;
let render;

function transpile(from, to) {
  const src = readFileSync(from, "utf8");
  const out = ts.transpileModule(src, {
    compilerOptions: {
      module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
      verbatimModuleSyntax: false, isolatedModules: true,
    },
    fileName: from,
  }).outputText.replace(/(from\s+|import\s*\(\s*|import\s+)(["'])(\.\/[^"']+)\2/g, "$1$2$3.mjs$2");
  writeFileSync(to, out);
}

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-render-");
  mkdirSync(join(dir, "core"));
  for (const name of readdirSync(CORE).filter((n) => /\.(ts|tsx)$/.test(n))) {
    transpile(join(CORE, name), join(dir, "core", name.replace(/\.(ts|tsx)$/, ".mjs")));
  }
  transpile(join(KIT, "PasswordField.tsx"), join(dir, "PasswordField.mjs"));
  transpile(join(KIT, "passwordField.messages.ts"), join(dir, "passwordField.messages.mjs"));
  P = await import(pathToFileURL(join(dir, "PasswordField.mjs")).href);
  M = (await import(pathToFileURL(join(dir, "passwordField.messages.mjs")).href)).PASSWORD_FIELD_MESSAGES;
  I = await import(pathToFileURL(join(dir, "core", "useI18n.mjs")).href);
  L = await import(pathToFileURL(join(dir, "core", "i18n.mjs")).href);
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const h = (...a) => React.createElement(...a);
const field = (props = {}) => h(P.PasswordField, {
  label: "New password", autoComplete: "new-password", value: "s3cret", onChange: () => {}, testId: "pw", ...props,
});
const inputTag = (html) => html.match(/<input[^>]*>/g);
const buttonTag = (html) => html.match(/<button[^>]*>/g);

test("1. passwordToggle: hidden is a password input and 'Show'; shown is text and 'Hide', pressed", () => {
  assert.deepEqual(P.passwordToggle(false), { type: "password", label: "show", pressed: false });
  assert.deepEqual(P.passwordToggle(true), { type: "text", label: "hide", pressed: true });
  assert.deepEqual(M.en, { show: "Show password", hide: "Hide password" });
  assert.deepEqual(Object.keys(M.vi).sort(), ["hide", "show"]);
  for (const k of ["show", "hide"]) assert.ok(M.vi[k].trim() && M.vi[k] !== M.en[k], k);
});

test("2. markup: one named input, the toggle button after it, English by default and Vietnamese in a vi provider", () => {
  const html = render(field());
  assert.match(html, /<label data-kit-field=""[^>]*>[\s\S]*<input[\s\S]*<\/label>/, "inside the kit Field (a label)");
  const inputs = inputTag(html);
  assert.equal(inputs.length, 1);
  const input = inputs[0];
  assert.match(input, /type="password"/);
  assert.match(input, /value="s3cret"/);
  assert.match(input, /autoComplete="new-password"/);
  assert.match(input, /aria-label="New password"/, "named by the field label, not the label text + the button name");
  assert.match(input, /spellCheck="false"/);
  assert.match(input, /autoCapitalize="none"/);
  assert.match(input, /autoCorrect="off"/);
  assert.match(input, /data-testid="pw"/);
  assert.match(input, /padding-right:var\(--aa-space-8\)/, "room for the toggle (40 px)");
  const buttons = buttonTag(html);
  assert.equal(buttons.length, 1);
  const button = buttons[0];
  assert.match(button, /type="button"/, "never submits a form");
  assert.match(button, /aria-label="Show password"/);
  assert.match(button, /aria-pressed="false"/);
  assert.match(button, /data-testid="pw-toggle"/);
  assert.doesNotMatch(button, /disabled/);
  assert.ok(html.indexOf("<input") < html.indexOf("<button"), "the toggle follows the input (tab order)");
  assert.match(html, /<svg[^>]*aria-hidden="true"/, "the eye icon is decoration");

  const store = L.createLangStore({ cookieName: "kit_password_field_test" });
  const vi = render(h(I.I18nProvider, { store, initialLang: "vi" }, field({ label: "Mật khẩu mới" })));
  assert.match(buttonTag(vi)[0], new RegExp(`aria-label="${M.vi.show}"`));
  assert.match(inputTag(vi)[0], /aria-label="Mật khẩu mới"/);
});

test("2b. disabled with the input; required, hint and error reach the Field", () => {
  const off = render(field({ disabled: true }));
  assert.match(inputTag(off)[0], /disabled=""/);
  assert.match(buttonTag(off)[0], /disabled=""/);
  const req = render(field({ required: true, error: "The two passwords are not the same." }));
  assert.match(inputTag(req)[0], /aria-required="true"/);
  assert.match(inputTag(req)[0], /aria-invalid="true"/);
  assert.match(inputTag(req)[0], /aria-describedby="[^"]+"/);
  assert.ok(req.includes("The two passwords are not the same."));
  assert.ok(render(field({ hint: "Leave empty if you never had a password." })).includes("Leave empty"));
});

const read = (rel) => readFileSync(join(FRONTEND, rel), "utf8");

test("3. CIS-local, one input element whatever the state; the Security page uses it for every password", () => {
  assert.ok(existsSync(join(KIT, "PasswordField.tsx")) && !existsSync(join(CORE, "PasswordField.tsx")));
  const src = read("app/_kit/PasswordField.tsx");
  assert.equal(src.match(/<Input\b/g)?.length, 1, "toggling changes the type of the same input (the value stays)");
  assert.match(src, /type=\{view\.type\}/);
  assert.match(src, /setShown\(\(s\) => !s\)/);

  // S304: the current / new / again trio of both password forms (change password; the authenticator set-up's password
  // step) is PasswordFields in app/security/PasswordRules.tsx; the remove dialog keeps its own current-password field.
  const panel = read("app/security/SecurityPanel.tsx");
  const fields = read("app/security/PasswordRules.tsx");
  for (const src of [panel, fields]) assert.doesNotMatch(src, /type="password"/, "no raw password input left");
  const trio = fields.match(/<PasswordField\b[\s\S]*?\/>/g) ?? [];
  assert.deepEqual(trio.map((u) => u.match(/autoComplete="([^"]+)"/)?.[1]), ["current-password", "new-password", "new-password"]);
  assert.equal((panel.match(/<PasswordFields\b/g) ?? []).length, 2, "both password forms use the trio");
  const own = panel.match(/<PasswordField\b[\s\S]*?\/>/g) ?? [];
  assert.deepEqual(own.map((u) => u.match(/autoComplete="([^"]+)"/)?.[1]), ["current-password"], "remove: current");
  for (const u of [...trio.slice(1), ...own]) assert.match(u, /label=\{t\("[a-zA-Z]+"\)\}/, "labelled from the page's messages");
  // Security page text stays free of issue ids
  for (const f of ["app/_kit/passwordField.messages.ts", "app/security/messages.ts"]) {
    const strings = read(f).match(/"[^"\n]*"|`[^`\n]*`/g) ?? [];
    assert.ok(!strings.some((s) => /AA-\d+/.test(s)), f);
  }
});
