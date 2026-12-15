// frontend/lib/noUuidInputs.test.mjs
// AA-1425 guard (S313 lessons guards; lesson S254, AA-919): nobody types a UUID. A text input that asks for an id
// ("tenant id", "tour_id (uuid)") is unusable for staff; an entity field is a picker by name (TenantSelect,
// PlacePicker, a Select of names) and a list shows names. This parses every .tsx of the admin with the TypeScript
// compiler and refuses an <Input> / <input> whose placeholder or aria-label names an id: the text contains "uuid", or
// ends in " id" / "_id" / "<id>". The text is the literal, a template's literal parts, or the English message of a
// `t("key")` call (looked up in the file and in the local modules it imports).
// BASELINE holds the reviewed inputs, each with its reason; it only shrinks. Run: npm run test:unit.

import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative, sep } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const ts = createRequire(join(FRONTEND, "package.json"))("typescript");

const BASELINE = {
  'app/admin/_components/TenantSelect.tsx placeholder="Name, slug or id"':
    "the search box of the name picker itself: a name is enough, an id is accepted",
  'app/admin/platform/audit/AuditLog.tsx placeholder="admin:<id>"': "reviewed S313: an actor filter of the audit log",
  // To fix: build a tour's place cards from a tour picked by name (follow-up of AA-1425).
  'app/admin/places/cards/page.tsx placeholder="tour_id (uuid)"': "open: needs a tour picker by name",
  'app/admin/places/cards/page.tsx aria-label="Tour id"': "open: needs a tour picker by name",
};

const ASKS_FOR_ID = /uuid|(?:\s|_|<)ids?>?\s*\)?$/i;
const INPUT_TAGS = new Set(["Input", "input"]);
const TEXT_ATTRS = new Set(["placeholder", "aria-label"]);

function tsxFiles(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = join(dir, e.name);
    if (e.isDirectory()) return e.name === "node_modules" || e.name.startsWith(".") ? [] : tsxFiles(p);
    return e.name.endsWith(".tsx") && !e.name.endsWith(".test.tsx") ? [p] : [];
  });
}

const parse = (file, code) =>
  ts.createSourceFile(file, code, ts.ScriptTarget.Latest, true, file.endsWith(".ts") ? ts.ScriptKind.TS : ts.ScriptKind.TSX);

/** key -> every string value an object literal of the file gives it (the messages of all languages). */
function messages(sf, into = new Map()) {
  const visit = (n) => {
    if (ts.isPropertyAssignment(n) && ts.isStringLiteralLike(n.initializer)) {
      const key = ts.isComputedPropertyName(n.name) ? "" : n.name.text;
      into.set(key, [...(into.get(key) ?? []), n.initializer.text]);
    }
    ts.forEachChild(n, visit);
  };
  visit(sf);
  return into;
}

function localImports(sf, file) {
  const out = [];
  for (const s of sf.statements) {
    if (!ts.isImportDeclaration(s) || !ts.isStringLiteral(s.moduleSpecifier)) continue;
    const from = s.moduleSpecifier.text;
    const base = from.startsWith(".") ? join(dirname(file), from) : from.startsWith("@/") ? join(FRONTEND, from.slice(2)) : null;
    const hit = base && [`${base}.ts`, `${base}.tsx`, join(base, "index.ts")].find(existsSync);
    if (hit) out.push(hit);
  }
  return out;
}

/** The texts an attribute value can show. */
function texts(expr, dict) {
  if (!expr) return [];
  if (ts.isStringLiteralLike(expr)) return [expr.text];
  if (ts.isJsxExpression(expr) || ts.isParenthesizedExpression(expr)) return texts(expr.expression, dict);
  if (ts.isTemplateExpression(expr)) return [expr.head.text, ...expr.templateSpans.map((s) => s.literal.text)].filter(Boolean);
  if (ts.isConditionalExpression(expr)) return [...texts(expr.whenTrue, dict), ...texts(expr.whenFalse, dict)];
  if (ts.isBinaryExpression(expr)) return [...texts(expr.left, dict), ...texts(expr.right, dict)];
  if (ts.isCallExpression(expr) && ts.isIdentifier(expr.expression) && /^t[A-Z]?\w*$/.test(expr.expression.text)
    && expr.arguments[0] && ts.isStringLiteralLike(expr.arguments[0])) {
    return dict().get(expr.arguments[0].text) ?? [];
  }
  return [];
}

/** Inputs of one file that ask for an id: [{ line, attr, text }]. */
export function idInputs(file, code = readFileSync(file, "utf8")) {
  if (!/<[Ii]nput\b/.test(code)) return [];
  const sf = parse(file, code);
  let cache;
  const dict = () => {
    if (!cache) {
      cache = messages(sf);
      for (const f of localImports(sf, file)) messages(parse(f, readFileSync(f, "utf8")), cache);
    }
    return cache;
  };
  const found = [];
  const visit = (n) => {
    if ((ts.isJsxOpeningElement(n) || ts.isJsxSelfClosingElement(n)) && INPUT_TAGS.has(n.tagName.getText(sf))) {
      for (const a of n.attributes.properties) {
        if (!ts.isJsxAttribute(a) || !TEXT_ATTRS.has(a.name.getText(sf))) continue;
        const text = texts(a.initializer, dict).find((x) => ASKS_FOR_ID.test(x));
        if (text) found.push({ line: sf.getLineAndCharacterOfPosition(a.getStart(sf)).line + 1, attr: a.name.getText(sf), text });
      }
    }
    ts.forEachChild(n, visit);
  };
  visit(sf);
  return found;
}

const keyOf = (file, hit) => `${relative(FRONTEND, file).split(sep).join("/")} ${hit.attr}="${hit.text}"`;

test("the scanner refuses an input that asks for an id and leaves names and pickers alone", () => {
  const file = join(FRONTEND, "app", "x.tsx");
  const ids = (jsx) => idInputs(file, `const M = { en: { tourId: "Tour id", name: "Tour name" } };\nexport const X = () => ${jsx};`);
  for (const bad of [
    '<Input placeholder="tenant id" />',
    '<Input placeholder="tour_id (uuid)" />',
    '<input aria-label="Paste the UUID of the rule" />',
    '<Input aria-label={t("tourId")} />',
    "<Input placeholder={`${kind} id`} />",
    '<Input placeholder="admin:<id>" />',
  ]) assert.equal(ids(bad).length, 1, bad);
  for (const good of [
    '<TenantSelect aria-label="tenant id" />',
    '<Input placeholder="Tour name" />',
    '<Input aria-label={t("name")} />',
    '<Input placeholder="Valid until" />',
    '<Input placeholder="Paid" />',
    '<Select aria-label="Tour id" />',
  ]) assert.deepEqual(ids(good), [], good);
});

test("no admin input asks a person to type an id (use a picker by name)", () => {
  const files = tsxFiles(join(FRONTEND, "app"));
  assert.ok(files.length > 100, `scanned ${files.length} files`);
  const found = new Set(files.flatMap((f) => idInputs(f).map((h) => keyOf(f, h))));
  assert.deepEqual([...found].filter((k) => !(k in BASELINE)), [], "a new id input: use a name picker (TenantSelect, ...)");
  assert.deepEqual(Object.keys(BASELINE).filter((k) => !found.has(k)), [], "fixed: drop the BASELINE entry");
});
