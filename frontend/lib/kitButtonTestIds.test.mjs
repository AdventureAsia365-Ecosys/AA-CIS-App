// frontend/lib/kitButtonTestIds.test.mjs
// AA-1069 guard: a kit button takes its test id through the `testId` prop, never a plain `data-testid` attribute.
// The kit's button family (Button, LinkButton, IconButton, ChipButton, Switch, ListButton, Pressable in
// app/_kit/core/Buttons.tsx) builds its DOM props with `domProps()`. Until AA-1069 it set `data-testid` from `testId`
// AFTER the native props, so a plain `data-testid="..."` on one of them was silently dropped (nine CRM call sites lost
// their ids; Playwright waited forever). `domProps()` now keeps the native attribute when `testId` is unset
// (lib/kitButtons.test.mjs), and this test keeps the call sites on the one documented prop, the same AST scan as the
// AA-Partner web guard: it parses every runtime .tsx file of the admin with the TypeScript compiler and refuses a
// `data-testid` JSX attribute on any kit component whose body calls `domProps(`. The canonical core is scanned too
// (a core component passing `data-testid` to a kit button would ship the same mistake to every consumer), except
// Buttons.tsx itself.
// AA-1425 (S313 lessons guard; lesson S252, AA-949): the same for every other core component. Badge and most of the
// core read named props only, TypeScript does not check a hyphenated attribute, so `<Badge data-testid="x">` compiles,
// nothing reaches the DOM and Playwright waits forever. A core component that does not spread its rest props onto an
// element takes no `data-testid`: use its `testId` prop when it has one, else put the id on a wrapper
// (`<span data-testid="x"><Badge/></span>`). Run: npm run test:unit.

import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join, sep } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const require = createRequire(join(FRONTEND, "package.json"));
const ts = require("typescript");

const SCAN = ["app", "components", "lib"];
const SKIP_DIRS = new Set(["node_modules", ".next"]);
const BUTTONS = join(FRONTEND, "app", "_kit", "core", "Buttons.tsx");
// A kit import: the barrel or any file under `_kit/`, and inside core the sibling `./Buttons` / `./primitives`.
const KIT_IMPORT = /(^|\/)(_kit|Buttons|primitives)(\/|$)/;

const CORE = join(FRONTEND, "app", "_kit", "core");

function sourceFiles(rel) {
  const abs = join(FRONTEND, rel);
  if (!existsSync(abs)) return [];
  if (statSync(abs).isFile()) return [rel];
  const out = [];
  for (const entry of readdirSync(abs, { withFileTypes: true })) {
    const child = join(rel, entry.name);
    if (entry.isDirectory()) {
      if (!SKIP_DIRS.has(entry.name) && !entry.name.startsWith(".")) out.push(...sourceFiles(child));
    } else if (entry.name.endsWith(".tsx") && !/\.test\.tsx$/.test(entry.name) && join(FRONTEND, child) !== BUTTONS) {
      out.push(child);
    }
  }
  return out;
}

function parse(file, code) {
  return ts.createSourceFile(file, code, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
}

/** The exported kit components whose DOM props come from `domProps()`. */
export function domPropsComponents(code = readFileSync(BUTTONS, "utf8")) {
  const sf = parse(BUTTONS, code);
  const names = new Set();
  for (const s of sf.statements) {
    if (!ts.isFunctionDeclaration(s) || !s.name || !s.body) continue;
    const exported = s.modifiers?.some((m) => m.kind === ts.SyntaxKind.ExportKeyword);
    if (exported && /\bdomProps\(/.test(s.body.getText(sf))) names.add(s.name.text);
  }
  return names;
}

/** A component function that hands its rest props (`...rest`, or the whole props object) to an element. */
function spreadsRest(fn, sf) {
  const names = new Set();
  const param = fn.parameters[0];
  if (param && ts.isIdentifier(param.name)) names.add(param.name.text);
  if (param && ts.isObjectBindingPattern(param.name)) {
    for (const el of param.name.elements) if (el.dotDotDotToken) names.add(el.name.getText(sf));
  }
  let found = false;
  const visit = (node) => {
    if (ts.isVariableDeclaration(node) && ts.isObjectBindingPattern(node.name)) {
      for (const el of node.name.elements) if (el.dotDotDotToken) names.add(el.name.getText(sf));
    }
    const handed = ts.isJsxSpreadAttribute(node)
      ? node.expression // <x {...rest} />
      : ts.isCallExpression(node) && /(^|\.)createElement$/.test(node.expression.getText(sf))
        ? node.arguments[1] // createElement(x, rest)
        : undefined;
    if (handed && [...names].some((n) => new RegExp(`\\b${n}\\b`).test(handed.getText(sf)))) found = true;
    ts.forEachChild(node, visit);
  };
  if (fn.body) visit(fn.body);
  return found;
}

/** The exported components of one core file -> true when a `data-testid` reaches the DOM through the rest props. */
export function coreComponents(file, code = readFileSync(join(CORE, file), "utf8")) {
  const sf = parse(file, code);
  const out = new Map();
  const isExported = (n) => n.modifiers?.some((m) => m.kind === ts.SyntaxKind.ExportKeyword);
  for (const s of sf.statements) {
    if (!isExported(s)) continue;
    if (ts.isFunctionDeclaration(s) && s.name && /^[A-Z]/.test(s.name.text)) out.set(s.name.text, spreadsRest(s, sf));
    if (!ts.isVariableStatement(s)) continue;
    for (const d of s.declarationList.declarations) {
      let init = d.initializer; // const X = forwardRef(fn) / memo(fn) / an arrow function
      while (init && ts.isCallExpression(init)) init = init.arguments[0];
      if (init && (ts.isArrowFunction(init) || ts.isFunctionExpression(init)) && /^[A-Z]/.test(d.name.getText(sf))) {
        out.set(d.name.getText(sf), spreadsRest(init, sf));
      }
    }
  }
  return out;
}

/** The core components that drop a `data-testid` (the button family keeps its own rule above). */
export function droppingComponents(files = readdirSync(CORE).filter((f) => f.endsWith(".tsx") && !/\.test\.tsx$/.test(f))) {
  const buttons = domPropsComponents();
  const names = new Set();
  for (const file of files) {
    for (const [name, forwards] of coreComponents(file)) if (!forwards && !buttons.has(name)) names.add(name);
  }
  return names;
}

/** `data-testid` attributes on kit elements in one file, as "file:line <Tag>". */
export function plainTestIds(rel, kit, code) {
  const sf = parse(rel, code ?? readFileSync(join(FRONTEND, rel), "utf8"));
  const inCore = join(FRONTEND, rel).startsWith(CORE + sep);
  const local = new Map(); // local name -> kit name
  for (const s of sf.statements) {
    if (!ts.isImportDeclaration(s) || !ts.isStringLiteral(s.moduleSpecifier)) continue;
    const from = s.moduleSpecifier.text;
    if (!KIT_IMPORT.test(from) && !(inCore && from.startsWith("./"))) continue;
    const bindings = s.importClause?.namedBindings;
    if (!bindings || !ts.isNamedImports(bindings)) continue;
    for (const el of bindings.elements) {
      const original = (el.propertyName ?? el.name).text;
      if (kit.has(original)) local.set(el.name.text, original);
    }
  }
  if (!local.size) return [];
  const found = [];
  const visit = (node) => {
    if ((ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) && local.has(node.tagName.getText(sf))) {
      for (const attr of node.attributes.properties) {
        if (ts.isJsxAttribute(attr) && attr.name.getText(sf) === "data-testid") {
          const line = sf.getLineAndCharacterOfPosition(attr.getStart(sf)).line + 1;
          found.push(`${rel.split(sep).join("/")}:${line} <${node.tagName.getText(sf)}>`);
        }
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return found;
}

test("the kit's domProps family is found (every kit button that builds its DOM props with domProps)", () => {
  const kit = domPropsComponents();
  for (const name of ["Button", "LinkButton", "IconButton", "ChipButton", "Switch", "ListButton", "Pressable"]) {
    assert.ok(kit.has(name), `${name} is in the domProps family`);
  }
  assert.ok(!kit.has("SegmentedControl"), "SegmentedControl takes testId itself (not domProps)");
});

test("the scanner catches a data-testid on a kit button, aliased or not, and leaves testId and native tags alone", () => {
  const kit = domPropsComponents();
  const code = [
    'import { ChipButton, Button as KitButton } from "../../_kit";',
    'import { Pressable } from "./primitives";',
    "export function X() {",
    "  return (<div>",
    '    <ChipButton selected data-testid="chip-a">A</ChipButton>',
    '    <KitButton data-testid="btn-b">B</KitButton>',
    '    <ChipButton selected testId="chip-c">C</ChipButton>',
    '    <button data-testid="native-d">D</button>',
    '    <Pressable data-testid="tile-e" />',
    "  </div>);",
    "}",
  ].join("\n");
  assert.deepEqual(plainTestIds(join("components", "x.tsx"), kit, code), [
    "components/x.tsx:5 <ChipButton>",
    "components/x.tsx:6 <KitButton>",
    "components/x.tsx:9 <Pressable>",
  ]);
  const other = 'import { Button } from "some-ui-lib";\nexport const Y = () => <Button data-testid="z" />;';
  assert.deepEqual(plainTestIds(join("components", "y.tsx"), kit, other), [], "a non-kit Button is not ours");
});

test("no kit button in the admin (or the canonical core) takes a data-testid attribute (use the testId prop)", () => {
  const kit = domPropsComponents();
  const files = SCAN.flatMap(sourceFiles);
  assert.ok(files.length > 50, `scanned ${files.length} files`);
  const offenders = files.flatMap((rel) => plainTestIds(rel, kit));
  assert.deepEqual(offenders, []);
});

test("AA-1425: the core components that drop a data-testid are found (Badge), the forwarding ones are not", () => {
  const dropping = droppingComponents();
  assert.ok(dropping.has("Badge"), "Badge reads named props only");
  for (const name of ["KitLink", "Button"]) assert.ok(!dropping.has(name), `${name} hands it on`);
  const code = [
    "export function Named({ tone, children }: P) { return <span data-tone={tone}>{children}</span>; }",
    "export function Rest({ tone, ...rest }: P) { return <span {...rest} />; }",
    "export const Fwd = forwardRef(function Fwd(props: P, ref) { const { a, ...more } = props; return <i ref={ref} {...more} />; });",
    "export const Arrow = ({ label }: P) => <b>{label}</b>;",
  ].join("\n");
  assert.deepEqual([...coreComponents("x.tsx", code)], [["Named", false], ["Rest", true], ["Fwd", true], ["Arrow", false]]);
});

test("AA-1425: the scanner catches a data-testid on a core component that drops it", () => {
  const code = [
    'import { Badge, KitLink } from "../_kit";',
    "export const X = () => (<>",
    '  <Badge tone="info" data-testid="state">Ready</Badge>',
    '  <span data-testid="state"><Badge tone="info">Ready</Badge></span>',
    '  <KitLink href="/" data-testid="home">Home</KitLink>',
    "</>);",
  ].join("\n");
  assert.deepEqual(plainTestIds(join("components", "x.tsx"), droppingComponents(), code), ["components/x.tsx:3 <Badge>"]);
});

test("AA-1425: no core component that drops it takes a data-testid (use testId, or a wrapper element)", () => {
  const kit = droppingComponents();
  const offenders = SCAN.flatMap(sourceFiles).flatMap((rel) => plainTestIds(rel, kit));
  assert.deepEqual(offenders, []);
});
