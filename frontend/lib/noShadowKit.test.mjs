// frontend/lib/noShadowKit.test.mjs
// AA-1252 guard: an admin page does not draw its own copy of a kit pattern. This parses every .tsx of app/admin with
// the TypeScript compiler, finds the components declared at the top of a file whose name is a kit pattern's (PATTERNS),
// or that, under any name (Row, Line, Tile, ...), take a label and its value and no control's prop (labelledValue),
// counts their JSX uses (in the file and in the files that import them) and refuses one that is not in BASELINE.
// BASELINE holds the reviewed ones, each with its reason (the kit has no such piece, or the component only arranges
// kit parts and holds page logic); it only shrinks: an entry whose component is gone, or that counts more uses than are
// left, fails too. The count: node --test --experimental-strip-types lib/noShadowKit.test.mjs. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative, sep } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const ADMIN = join(FRONTEND, "app", "admin");
const ts = createRequire(join(FRONTEND, "package.json"))("typescript");

/** A local component with this name redraws the kit part on the right. */
const PATTERNS = {
  EmptyState: "EmptyState", ErrorState: "ErrorState", LoadError: "LoadError",
  InlineError: "Callout", ErrorLine: "Callout", Notice: "Callout", Callout: "Callout",
  Section: "Section", Card: "Section", PanelTitle: "Section title",
  Field: "Field (a control) or Fact (a value)", DField: "Fact", Facts: "FactList", Fact: "Fact", FactList: "FactList",
  Stat: "KpiTile", Kpi: "KpiTile", KpiTile: "KpiTile",
  Pagination: "DataTable paging", Pager: "DataTable paging", FilterBar: "FilterBar",
};

/** What a label-and-value component under any other name redraws. */
const LABELLED = "Fact in a FactList, or KpiTile for a number,";

/** "file component": [most uses, why it stays]. */
const BASELINE = {
  "app/admin/_components/Pagination.tsx Pagination": [3, "numbered pages under server-paged lists; the kit's pager is private to its DataTable"],
  "app/admin/_components/SettingsKitTab.tsx Section": [11, "the kit Section with an Eyebrow as its heading (the UI kit gallery tab)"],
  "app/admin/docs/DocHeader.tsx Facts": [1, "one line of words between dots (owner, reviewed, minutes to read), not label and value"],
  "app/admin/jobs/JobDrawer.tsx Json": [3, "a raw JSON block that scrolls under its Eyebrow, and nothing when empty; a Fact would show a dash"],
  "app/admin/master-content/page.tsx ScoreBar": [5, "a score out of 10 with a bar in its band's colour; the kit has no score bar"],
  "app/admin/notifications/page.tsx Pager": [1, "Newer / Older over a feed with no total; kit Buttons, the kit has no such pager"],
  "app/admin/overview/_components/opsUi.tsx Kpi": [4, "only in the B2C and app health cards no page renders, kept on purpose (overviewB2bOnly.test.mjs)"],
  "app/admin/overview/_status/Assist.tsx Card": [1, "one action card of the assistant: page logic, its values are kit Facts"],
  "app/admin/overview/_status/Apps.tsx Metric": [5, "four numbers inside one app tile, each with its level glyph; a KpiTile would nest cards"],
  "app/admin/overview/_status/ui.tsx Card": [17, "the kit Section plus the status page's 'as of' and stale marks"],
  "app/admin/photos/ReviewCards.tsx Card": [2, "the kit Section around a photo sample with its own heading row"],
  "app/admin/photos/ReviewPanel.tsx Pager": [1, "previous / next over an offset with its own range words; kit Buttons"],
  "app/admin/platform/apps/AppsBoard.tsx Field": [8, "its label carries a tooltip that says where the value comes from; the kit Fact has none"],
  "app/admin/platform/catalogue/ProductMap.tsx LoadError": [1, "chooses the kit EmptyState (404, not published) or ErrorState"],
  "app/admin/platform/delivery/DeliveryPage.tsx LoadError": [1, "chooses the kit EmptyState, ErrorState or nothing by the answer's status"],
  "app/admin/platform/settings/SettingsRegistry.tsx LoadError": [1, "chooses the words of the kit ErrorState by the registry's problem"],
  "app/admin/platform/staff/StaffDirectory.tsx CountChip": [2, "number and label on one line, in the same box as the by-role chip beside it (two rows on a phone)"],
  "app/admin/spend/CostByApp.tsx SumTerm": [4, "a kit KpiTile with the plus or minus sign of the sum before it"],
  "app/admin/supply-content/SupplyContentDetail.tsx Section": [5, "a heading over parts that draw their own cards; the kit Section would frame them twice"],
  "app/admin/supply-content/SupplyContentList.tsx FilterBar": [1, "kit Selects with counts over page state; the kit FilterBar keeps its state in the URL"],
  "app/admin/tenant-qa/quality/TourVersionDrawer.tsx Section": [8, "a plain heading (kit Eyebrow) in a drawer; the kit Section would add a card around each"],
};

function tsxFiles(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = join(dir, e.name);
    if (e.isDirectory()) return tsxFiles(p);
    return e.name.endsWith(".tsx") ? [p] : [];
  });
}

const parse = (file, code) => ts.createSourceFile(file, code, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);

/** The top-level function components (function X or const X = () => …) as [name, function node]. */
function components(sf) {
  return sf.statements.flatMap((s) => {
    if (ts.isFunctionDeclaration(s) && s.name) return [[s.name.text, s]];
    if (!ts.isVariableStatement(s)) return [];
    return s.declarationList.declarations
      .filter((d) => d.initializer && (ts.isArrowFunction(d.initializer) || ts.isFunctionExpression(d.initializer)))
      .map((d) => [d.name.getText(sf), d.initializer]);
  });
}

/** Props of a component a person acts on: a control or a menu, not a label over a value. */
const CONTROL_PROP = /^(on[A-Z].*|options|disabled|readOnly|required|placeholder|open)$/;

/** True for a component that takes `label` with `value` or `children` and no control's prop. */
function labelledValue([name, fn]) {
  const props = fn.parameters[0]?.name;
  if (!/^[A-Z]/.test(name) || !props || !ts.isObjectBindingPattern(props)) return false;
  const names = props.elements.map((e) => (e.propertyName ?? e.name).getText());
  return names.includes("label") && (names.includes("value") || names.includes("children"))
    && !names.some((n) => CONTROL_PROP.test(n));
}

/** Names of the components that carry a pattern's name or its label-and-value shape. */
const declared = (sf) => components(sf)
  .filter((c) => Object.hasOwn(PATTERNS, c[0]) || labelledValue(c)).map(([name]) => name);

/** local name -> [module path without extension, exported name] of the file's relative and "@/" imports. */
function imports(sf, file) {
  const out = new Map();
  for (const s of sf.statements) {
    if (!ts.isImportDeclaration(s) || !s.importClause?.namedBindings) continue;
    const from = s.moduleSpecifier.text;
    const target = from.startsWith("@/") ? join(FRONTEND, from.slice(2)) : from.startsWith(".") ? join(dirname(file), from) : null;
    if (!target || !ts.isNamedImports(s.importClause.namedBindings)) continue;
    for (const e of s.importClause.namedBindings.elements) out.set(e.name.text, [target, (e.propertyName ?? e.name).text]);
  }
  return out;
}

function jsxTags(sf) {
  const tags = [];
  const visit = (n) => {
    if (ts.isJsxOpeningElement(n) || ts.isJsxSelfClosingElement(n)) tags.push(n.tagName.getText(sf));
    ts.forEachChild(n, visit);
  };
  visit(sf);
  return tags;
}

/** "file component" -> its JSX uses, for a list of [path, code]. */
function shadows(sources) {
  const files = sources.map(([file, code]) => ({ file, sf: parse(file, code) }));
  const key = (file, name) => `${relative(FRONTEND, file).split(sep).join("/")} ${name}`;
  const uses = new Map(files.flatMap(({ file, sf }) => declared(sf).map((n) => [key(file, n), 0])));
  for (const { file, sf } of files) {
    const from = imports(sf, file);
    for (const tag of jsxTags(sf)) {
      const [target, name] = from.has(tag) ? from.get(tag) : [file.replace(/\.tsx$/, ""), tag];
      const k = key(`${target}.tsx`, name);
      if (uses.has(k)) uses.set(k, uses.get(k) + 1);
    }
  }
  return uses;
}

function problems(found, baseline) {
  const out = [];
  for (const [k, n] of found) {
    const name = k.split(" ").pop();
    if (!Object.hasOwn(baseline, k)) out.push(`${k}: use the kit's ${PATTERNS[name] ?? LABELLED} (app/_kit) instead of a local copy`);
    else if (n > baseline[k][0]) out.push(`${k}: ${n} uses, the baseline allows ${baseline[k][0]}`);
    else if (n < baseline[k][0]) out.push(`${k}: ${n} uses are left, lower its number in BASELINE`);
  }
  for (const k of Object.keys(baseline)) if (!found.has(k)) out.push(`${k}: gone, remove it from BASELINE`);
  return out;
}

test("no admin page draws its own copy of a kit pattern (the baseline only shrinks)", (t) => {
  const found = shadows(tsxFiles(ADMIN).map((f) => [f, readFileSync(f, "utf8")]));
  t.diagnostic(`local components that look like a kit pattern: ${found.size}, uses: ${[...found.values()].reduce((a, b) => a + b, 0)}`);
  assert.deepEqual(problems(found, BASELINE), []);
  for (const [k, [, why]] of Object.entries(BASELINE)) assert.ok(why.length > 20, `${k}: say why it stays`);
});

test("a label-and-value helper is found under any name; a control and a kit call are not", () => {
  const f = join(ADMIN, "x", "drawer.tsx");
  const found = shadows([[f, "function Row({ label, children }) { return <p>{label}{children}</p>; }\n"
    + "const Tile = ({ label: l, value, sub }) => <p>{l}{value}{sub}</p>;\n"
    + "function Pick({ label, value, onChange }) { return <p />; }\nfunction Line({ text, children }) { return <p />; }\n"
    + "export default function D() { return <><Row label=\"a\">1</Row><Row label=\"b\">2</Row><Tile /><Pick /><Line /></>; }"]]);
  assert.deepEqual([...found], [["app/admin/x/drawer.tsx Row", 2], ["app/admin/x/drawer.tsx Tile", 1]]);
  assert.match(problems(found, {})[0], /use the kit's Fact in a FactList/);
});

test("the guard finds a planted copy, counts imported uses and refuses a stale entry", () => {
  const a = join(ADMIN, "x", "parts.tsx");
  const b = join(ADMIN, "x", "page.tsx");
  const found = shadows([
    [a, "export function Stat() { return <div />; }\nexport function Chart() { return <Stat />; }"],
    [b, 'import { Stat as Tile } from "./parts";\nimport { Section } from "../../_kit";\nconst Field = () => <p />;\n'
      + "export default function Page() { return <Section><Tile /><Tile /><Field /></Section>; }"],
  ]);
  assert.deepEqual([...found], [["app/admin/x/parts.tsx Stat", 3], ["app/admin/x/page.tsx Field", 1]]);
  assert.equal(problems(found, {}).length, 2);
  const ok = { "app/admin/x/parts.tsx Stat": [3, "r"], "app/admin/x/page.tsx Field": [1, "r"] };
  assert.deepEqual(problems(found, ok), []);
  assert.match(problems(found, { ...ok, "app/admin/x/parts.tsx Stat": [2, "r"] })[0], /3 uses/);
  assert.match(problems(found, { ...ok, "app/admin/x/parts.tsx Stat": [4, "r"] })[0], /lower its number/);
  assert.match(problems(found, { ...ok, "app/admin/x/old.tsx Kpi": [1, "r"] })[0], /gone/);
});

test("AA content: a refused field is announced (the kit Field links its error, it does not speak it)", () => {
  const src = readFileSync(join(ADMIN, "aa-content", "AaContentEditor.tsx"), "utf8");
  assert.match(src, /const spoken = .*<span role="alert">\{error\}<\/span>/);
  const errors = src.match(/^.*\berror=\{.*$/gm);
  assert.equal(errors.length, 4);
  for (const line of errors) assert.match(line, /error=\{spoken\(/);
});
