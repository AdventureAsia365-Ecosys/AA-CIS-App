// frontend/lib/kitRoleGate.test.mjs
// AA-1240 (S300 UI audit P2-07, CRM batch 7 X-2) — the kit RoleGate (app/_kit/core/RoleGate.tsx): the one "only <role>
// can …" state. Like kitDateField.test.mjs, the core TSX is transpiled into a temporary folder inside frontend/ and
// rendered with react-dom/server. Checks:
//   1. allowed: the content as it is, no note, the fieldset not disabled, WriteOnly shown (still hidden in a read-only
//      session);
//   2. need="change", not allowed: one lock note (who may change it, who holds the role, one action), the content in a
//      disabled fieldset (values visible) and the WriteOnly controls gone;
//   3. fields="live": the fieldset not disabled, WriteOnly still hidden;
//   4. need="see", not allowed: the locked panel in place of the content (the content is not rendered at all);
//   5. the role not known yet: change = read-only content with no note, see = nothing;
//   6. Vietnamese text, the barrel exports, and the security sentence in the component header;
//   7. one element tree in every need="change" state: the element types on the path from the gate to its children are
//      the same for pending, locked and allowed and for both `fields` values, so React keeps the children mounted when
//      the role answer arrives (there is no DOM here to mount into, so the test checks the rule React reconciles by).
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
let G; // RoleGate module
let R; // ReadOnly module
let I; // useI18n module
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
  G = await import(pathToFileURL(join(dir, "RoleGate.mjs")).href);
  R = await import(pathToFileURL(join(dir, "ReadOnly.mjs")).href);
  I = await import(pathToFileURL(join(dir, "useI18n.mjs")).href);
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const h = (...a) => React.createElement(...a);
/** A small settings form: a field with a stored value and a Save button that only writers see. */
const form = () =>
  h("form", null,
    h("input", { "aria-label": "Trip prefix", defaultValue: "NORTHWIND" }),
    h(R.WriteOnly, null, h("button", { type: "submit" }, "Save settings")));
const gate = (props, child = form()) => render(h(G.RoleGate, { role: "the agency owner", ...props }, child));

test("allowed: the content as it is, no note, the fieldset not disabled", () => {
  const html = gate({ allowed: true, holder: "Mira Solberg" });
  assert.match(html, /Save settings/);
  assert.match(html, /value="NORTHWIND"/);
  assert.match(html, /data-role-gate="open"/);
  assert.doesNotMatch(html, /<fieldset[^>]*disabled/);
  assert.doesNotMatch(html, /role="note"/);
});

test("allowed in a read-only session: the gate does not undo the app's read-only hint", () => {
  const html = render(h(R.ReadOnlyProvider, { readOnly: true }, h(G.RoleGate, { allowed: true, role: "the agency owner" }, form())));
  assert.doesNotMatch(html, /Save settings/);
  assert.doesNotMatch(html, /<fieldset[^>]*disabled/);
});

test("need change, not allowed: one note, the values visible in a disabled fieldset, write controls hidden", () => {
  const html = gate({ allowed: false, holder: "Mira Solberg", action: { href: "mailto:owner@example.test" } });
  assert.match(html, /data-role-gate="locked"/);
  assert.match(html, /Only the agency owner can change this\./);
  assert.match(html, /You can read it\. Mira Solberg has this role\./);
  assert.match(html, /<a href="mailto:owner@example\.test"[^>]*data-testid="role-gate-action"[^>]*>Ask Mira Solberg<\/a>/);
  assert.match(html, /<fieldset disabled=""[^>]*><form><input aria-label="Trip prefix" value="NORTHWIND"\/>/);
  assert.doesNotMatch(html, /Save settings/);
  assert.equal((html.match(/role="note"/g) ?? []).length, 1);
  // the action sits outside the fieldset, so it stays usable
  assert.ok(html.indexOf("role-gate-action") < html.indexOf("<fieldset"));
});

test("need change with an onClick action and no holder: a button labelled Ask the owner", () => {
  const html = gate({ allowed: false, action: { onClick: () => {} } });
  assert.match(html, /<button[^>]*data-testid="role-gate-action"[^>]*>Ask the owner<\/button>/);
  assert.doesNotMatch(html, /has this role/);
});

test("fields live: the fieldset not disabled (filters keep working), write controls still hidden", () => {
  const html = gate({ allowed: false, fields: "live" });
  assert.doesNotMatch(html, /<fieldset[^>]*disabled/);
  assert.match(html, /value="NORTHWIND"/);
  assert.doesNotMatch(html, /Save settings/);
});

test("need see, not allowed: the locked panel replaces the content", () => {
  const html = gate({ allowed: false, need: "see", holder: "Mira Solberg", action: { label: "Open the summary", href: "/settings" } });
  assert.match(html, /data-role-gate="hidden"/);
  assert.match(html, /Only the agency owner can see this\./);
  assert.match(html, /Mira Solberg has this role\./);
  assert.match(html, />Open the summary<\/a>/);
  assert.doesNotMatch(html, /NORTHWIND/);
  assert.doesNotMatch(html, /Save settings/);
});

test("role not known yet: change renders read-only content without a note, see renders nothing", () => {
  const pending = gate({ allowed: null });
  assert.match(pending, /data-role-gate="pending"/);
  assert.doesNotMatch(pending, /role="note"/);
  assert.doesNotMatch(pending, /Save settings/);
  assert.match(pending, /value="NORTHWIND"/);
  assert.equal(gate({ allowed: undefined, need: "see" }), "");
});

test("Vietnamese text in a Vietnamese provider", () => {
  const store = { subscribe: () => () => {}, getSnapshot: () => "vi", setLang: () => {} };
  const html = render(h(I.I18nProvider, { store, initialLang: "vi" },
    h(G.RoleGate, { allowed: false, role: "chủ đại lý", action: { onClick: () => {} } }, form())));
  assert.match(html, /Chỉ chủ đại lý mới thay đổi được mục này\./);
  assert.match(html, /Hỏi chủ tài khoản/);
});

test("the barrel exports RoleGate and the header states the API stays the authority", () => {
  const barrel = readFileSync(join(FRONTEND, "app", "_kit", "index.ts"), "utf8");
  for (const name of ["RoleGate", "RoleLockNote"]) assert.match(barrel, new RegExp(`\\b${name}\\b`));
  const src = readFileSync(join(CORE, "RoleGate.tsx"), "utf8");
  assert.match(src, /SECURITY: RoleGate is a display rule only, never an access decision/);
  assert.match(src, /the API stays the authority/);
});

/** The element types on the path from `el` to `target` ("index:type" per level); null when target is not below. */
function pathTo(el, target) {
  if (el === target) return [];
  if (!el || typeof el !== "object" || !el.props) return null;
  const kids = Array.isArray(el.props.children) ? el.props.children : [el.props.children];
  for (let i = 0; i < kids.length; i++) {
    const rest = pathTo(kids[i], target);
    if (rest) {
      const type = typeof el.type === "string" ? el.type : el.type?.name ?? String(el.type);
      return [`${i}:${type}`, ...rest];
    }
  }
  return null;
}

test("need change: one element tree for pending, locked and allowed, and for both fields values", () => {
  const child = h("span", null, "content with its own state");
  const paths = [];
  for (const allowed of [null, undefined, false, true]) {
    for (const fields of ["disabled", "live"]) {
      // RoleGate calls no hook itself, so calling it returns the element tree React reconciles.
      const path = pathTo(G.RoleGate({ allowed, fields, role: "the agency owner", children: child }), child);
      assert.ok(path, `children rendered for allowed=${allowed} fields=${fields}`);
      paths.push(path.join(" > "));
    }
  }
  assert.equal(new Set(paths).size, 1, paths.join("\n"));
  assert.match(paths[0], /^1:div > 0:GateReadOnly > 0:fieldset$/);
});
