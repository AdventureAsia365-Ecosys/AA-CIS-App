// frontend/lib/kitRecord.test.mjs — the kit record page patterns (S300 UI audit P2-11 / P2-13):
//   1. RecordLayout: reading order (header, band, facts, tabs, tab, side), the folded facts strip, the tab panel's name,
//      link tabs without tab roles, the wide-tab hook, and its column rules on the kit breakpoints;
//   2. FactList / Fact: a real <dl>, the empty value, 0 is a value, copy only with something to copy;
//   3. KitLink looks: no look = the markup as before, back, inline, external (new tab, said to a screen reader);
//   4. CenteredCard: one h1; the Vietnamese catalogues are complete;
//   5. the "use client" boundary of every core file: this test's plain ESM build ignores the directive, Next does not.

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
let R; // RecordLayout
let F; // FactList
let L; // KitLink
let CC; // CenteredCard
let M; // record.messages
let G; // kitGalleryRecord.messages
let P; // PageHeaderParts
let P2; // tokens
let React;
let render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-record-");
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
  const load = (n) => import(pathToFileURL(join(dir, n)).href);
  [R, F, L, CC, M, G, P, P2] = await Promise.all([
    load("RecordLayout.mjs"), load("FactList.mjs"), load("KitLink.mjs"), load("CenteredCard.mjs"), load("record.messages.mjs"),
    load("kitGalleryRecord.messages.mjs"), load("PageHeaderParts.mjs"), load("tokens.mjs"),
  ]);
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const h = (...a) => React.createElement(...a);
/** The markup without the kit <style> elements (React puts them first; the tests read the elements). */
const htmlOf = (el) => {
  // Repeat until stable so a nested or split <style> tag cannot survive one pass (CodeQL js/incomplete-multi-character-sanitization).
  let html = render(el);
  for (let prev = ""; prev !== html; ) {
    prev = html;
    html = html.replace(/<style[^>]*>.*?<\/style>/gs, "");
  }
  return html;
};
const layout = (p = {}, body = "BODY") =>
  h(R.RecordLayout, { facts: "FACTS", tabs: { tabs: [{ key: "a", label: "Alpha" }, { key: "b", label: "Beta" }], active: "b", ariaLabel: "Sections" }, ...p }, body);

test("RecordLayout: reading order is header, band, facts, tabs, open tab, side", () => {
  const html = htmlOf(layout({ header: "HEADER", band: "BAND", side: "SIDE" }));
  const at = ["HEADER", "BAND", "FACTS", 'role="tablist"', "BODY", "SIDE"].map((x) => html.indexOf(x));
  assert.ok(at.every((x) => x >= 0), html);
  assert.deepEqual(at, [...at].sort((a, b) => a - b));
});

test("RecordLayout: the strip keeps the summary facts and starts folded", () => {
  const html = htmlOf(layout({ factsSummary: [{ label: "Country", value: "Lantern Isles" }] }));
  assert.match(html, /aa-kit-record__strip[\s\S]*<dt>Country<\/dt><dd>Lantern Isles<\/dd>/);
  const id = /aria-expanded="false" aria-controls="([^"]+)"/.exec(html)?.[1];
  assert.ok(id && html.includes(`id="${id}" class="aa-kit-record__facts"`), html);
  assert.ok(!html.includes("data-open"));
});

test("RecordLayout: the open tab is a named tabpanel; link tabs have no tab roles", () => {
  assert.match(htmlOf(layout()), /role="tabpanel" aria-label="Beta">BODY/);
  const links = htmlOf(layout({ tabs: { variant: "links", tabs: [{ key: "a", label: "Alpha", href: "/a" }], active: "a", ariaLabel: "Pages" } }));
  assert.ok(!/role="tab/.test(links), links);
  assert.match(links, /<nav aria-label="Pages"/);
});

test("RecordLayout: side and wideTab set the hooks the column rules read", () => {
  assert.ok(!/data-side|data-one-column/.test(htmlOf(layout())));
  assert.match(htmlOf(layout({ side: "SIDE", wideTab: true })), /class="aa-kit-record" data-side="" data-one-column=""/);
  const css = render(layout());
  const { two, three } = P2.COLUMN_BREAKPOINTS;
  for (const px of [two, three]) {
    assert.ok(css.includes(`@media (min-width: ${px}px){.aa-kit-record:not([data-one-column])`), `columns at ${px}, never for a wide tab`);
  }
  assert.ok(!/@container|container-type/.test(css), "a container would trap the fixed menus and drawers of a tab");
});

test("Fact: a dl row; empty is a dash read as Not set; 0 is a value", () => {
  const fact = (p, v) => htmlOf(h(F.FactList, null, h(F.Fact, { label: "Pax", ...p }, v)));
  assert.match(fact({}, "12"), /<dl[^>]*><div><dt>Pax<\/dt><dd>12<\/dd><\/div><\/dl>/);
  for (const v of [null, undefined, "", "  ", false]) assert.match(fact({}, v), />—<\/span><span[^>]*>Not set</);
  assert.match(fact({}, 0), /<dd>0<\/dd>/);
  assert.match(fact({ wide: true }, "x"), /<div data-wide="">/);
});

test("Fact: copy needs a value and a text, and names what it copies", () => {
  const fact = (p, v) => htmlOf(h(F.Fact, { label: "Code", ...p }, v));
  assert.match(fact({ copy: "REC-1" }, "REC-1"), /aria-label="Copy Code"/);
  assert.ok(!fact({ copy: "" }, "REC-1").includes("<button"));
  assert.ok(!fact({ copy: "REC-1" }, null).includes("<button"));
});

test("KitLink: no look keeps the plain markup; the looks", () => {
  assert.equal(htmlOf(h(L.KitLink, { href: "/x" }, "X")), '<a href="/x">X</a>');
  assert.match(htmlOf(h(L.KitLink, { href: "/x", look: "inline" }, "X")), /underline/);
  assert.match(htmlOf(h(L.KitLink, { href: "/x", look: "back" }, "Back")), /<svg[^>]*aria-hidden="true"[\s\S]*Back<\/a>/);
  const out = htmlOf(h(L.KitLink, { href: "https://example.com/", look: "external" }, "Site"));
  assert.match(out, /target="_blank" rel="noopener noreferrer"/);
  assert.match(out, /aria-label="\(opens in a new tab\)"/);
});

test("KitLink: an external link never goes through the app's router link", () => {
  const Router = ({ children }) => h("b", null, children);
  const inApp = (look) => htmlOf(h(L.KitLinkProvider, { component: Router }, h(L.KitLink, { href: "/x", look }, "X")));
  assert.match(inApp("inline"), /^<b>/);
  assert.match(inApp("external"), /^<a href/);
});

test("HeaderBack uses the back look", () => {
  assert.match(htmlOf(h(P.HeaderBack, { back: { href: "/s", label: "Suppliers" } })), /data-testid="kit-page-back"[\s\S]*<svg[\s\S]*Back to Suppliers<\/a>/);
});

test("CenteredCard: one h1, the slots in order", () => {
  const html = htmlOf(h(CC.CenteredCard, { title: "Sign in", logo: "LOGO", description: "TEXT", actions: "ACTIONS", footer: "FOOTER" }, "FORM"));
  assert.equal((html.match(/<h1/g) ?? []).length, 1);
  const at = ["LOGO", ">Sign in<", "TEXT", "FORM", "ACTIONS", "FOOTER"].map((x) => html.indexOf(x));
  assert.ok(at.every((x) => x >= 0));
  assert.deepEqual(at, [...at].sort((a, b) => a - b));
});

test("the Vietnamese catalogues are complete", () => {
  for (const cat of [M.RECORD_MESSAGES, G.GALLERY_RECORD_MESSAGES]) assert.deepEqual(Object.keys(cat.vi).sort(), Object.keys(cat.en).sort());
});

/** The non-component values a server-safe source imports from "use client" files: Next throws when it uses one. */
function clientValueImports(src, isClient) {
  const names = [];
  for (const st of ts.createSourceFile("x.tsx", src, ts.ScriptTarget.ES2022, false, ts.ScriptKind.TSX).statements) {
    if (!ts.isImportDeclaration(st) || !st.importClause || st.importClause.isTypeOnly || !isClient(st.moduleSpecifier.text)) continue;
    const bound = st.importClause.namedBindings;
    if (bound && ts.isNamespaceImport(bound)) names.push(`* as ${bound.name.text}`);
    for (const el of bound && ts.isNamedImports(bound) ? bound.elements : []) {
      const name = (el.propertyName ?? el.name).text;
      if (!el.isTypeOnly && !/^[A-Z][A-Za-z0-9]*[a-z]/.test(name)) names.push(name);
    }
  }
  return names;
}

test("a core file without \"use client\" takes only components and types from a \"use client\" file", () => {
  const sources = new Map(readdirSync(CORE).filter((n) => /\.(ts|tsx)$/.test(n)).map((n) => [n, readFileSync(join(CORE, n), "utf8")]));
  const directive = (src) => /^(?:\s*\/\/.*\n)*\s*["']use client["']/.test(src);
  const clients = new Set([...sources].filter(([, src]) => directive(src)).map(([n]) => `./${n.replace(/\.tsx?$/, "")}`));
  const isClient = (spec) => clients.has(spec);
  assert.ok(isClient("./PageHeaderParts") && isClient("./CenteredCard") && !isClient("./Badge"));
  assert.deepEqual(clientValueImports('import { titleHooks, HeaderBack, type Crumb } from "./PageHeaderParts";', isClient), ["titleHooks"]);
  const bad = [...sources].filter(([, src]) => !directive(src))
    .flatMap(([n, src]) => clientValueImports(src, isClient).map((name) => `${n}: ${name}`));
  assert.deepEqual(bad, []);
});
