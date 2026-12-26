// frontend/lib/kitLegalDocument.test.mjs — LegalDocument (AA-1346), the one layout of a legal page:
//   1. contents from the titled sections, twice (rail and folded list), none for a single section;
//   2. section ids are kept as they are (`#ai`), headings go h1, h2, h3 in order;
//   3. "In brief" links each sentence to its section; the AI facts are a definition list;
//   4. the widths: rail from the kit's two-column breakpoint, a 720 px text column, print without contents;
//   5. TripPlanner gets it: both files are in the tokens profile, and no client code.

import assert from "node:assert/strict";
import { readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { TOKENS_PROFILE } from "../app/_kit/core/check-kit-copy.mjs";
import { scratchDir } from "./testScratch.mjs";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const CORE = join(FRONTEND, "app", "_kit", "core");
const require = createRequire(join(FRONTEND, "package.json"));
const ts = require("typescript");

let dir;
let L; // LegalDocument
let messages; // legalDocument.messages + kitGalleryLegal.messages
let P; // tokens
let React;
let render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-legal-");
  for (const name of readdirSync(CORE).filter((n) => /\.(ts|tsx)$/.test(n))) {
    const out = ts.transpileModule(readFileSync(join(CORE, name), "utf8"), {
      compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, isolatedModules: true },
      fileName: name,
    }).outputText.replace(/(from\s+|import\s*\(\s*|import\s+)(["'])(\.\/[^"']+)\2/g, "$1$2$3.mjs$2");
    writeFileSync(join(dir, name.replace(/\.(ts|tsx)$/, ".mjs")), out);
  }
  const load = (n) => import(pathToFileURL(join(dir, n)).href);
  L = await load("LegalDocument.mjs");
  P = await load("tokens.mjs");
  messages = [(await load("legalDocument.messages.mjs")).LEGAL_DOCUMENT_MESSAGES, (await load("kitGalleryLegal.messages.mjs")).GALLERY_LEGAL_MESSAGES];
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const h = (...a) => React.createElement(...a);
const section = (id, title, body = "text") => h(L.LegalSection, { id, title, key: id }, body);
const page = (props, ...children) => render(h(L.LegalDocument, props, ...children));
const count = (html, re) => (html.match(re) ?? []).length;

const FACT = {
  key: "ideas", title: "Route ideas", purpose: "Suggests a stop.", providers: ["Example AI", "Other AI"],
  data: "The stops.", check: "You decide.",
};

test("the contents list every titled section, in the rail and in the folded list", () => {
  const html = page({ title: "Terms" }, section("service", "1. The service"), section("ai", "2. AI"), section("note", undefined));
  assert.equal(count(html, /<nav aria-label="On this page"/g), 2);
  assert.equal(count(html, /<a href="#ai">2\. AI<\/a>/g), 2);
  assert.ok(!html.includes('href="#note"'));
  assert.match(html, /<details class="aa-kit-legal__fold"><summary>On this page<\/summary>/);
});

test("one titled section has no contents", () => {
  const html = page({ title: "Terms" }, section("ai", "1. AI"));
  assert.ok(!html.includes("<nav") && !html.includes("<details"));
});

test("a section keeps its id as the link target; headings are in order", () => {
  const html = page(
    { title: "Terms", inBrief: [{ section: "ai", text: "AI can be wrong." }] },
    section("service", "1. The service"), section("ai", "2. AI", h(L.LegalAiFacts, { facts: [FACT] })),
  );
  assert.match(html, /<section id="ai" aria-labelledby="ai-title"[^>]*><h2 id="ai-title">2\. AI<\/h2>/);
  assert.deepEqual([...html.matchAll(/<h([1-6])/g)].map((m) => Number(m[1])), [1, 2, 2, 2, 3]);
});

test("without a title the page's own h1 stays the only one", () => {
  assert.ok(!page({}, section("a", "A"), section("b", "B")).includes("<h1"));
});

test("In brief links each sentence to its section; no items, no box", () => {
  const html = page({ inBrief: [{ section: "ai", text: "AI can be wrong." }, { section: "b", label: "Storage", text: "Here." }] }, section("ai", "AI"));
  assert.match(html, /<a href="#ai">AI can be wrong\.<\/a>/);
  assert.match(html, /<a href="#b">Storage<\/a>: Here\./);
  assert.ok(!page({ inBrief: [] }, section("ai", "AI")).includes("legal-in-brief"));
});

test("the AI facts say who, what is sent and who checks, in both languages", () => {
  const html = render(h(L.LegalAiFacts, { facts: [FACT] }));
  assert.match(html, /<h3>Route ideas<\/h3><p>Suggests a stop\.<\/p><dl>/);
  assert.match(html, /<dt>AI providers<\/dt><dd>Example AI; Other AI<\/dd>/);
  assert.match(html, /<dt>What they receive<\/dt><dd>The stops\.<\/dd>/);
  assert.match(html, /<dt>Who checks<\/dt><dd>You decide\.<\/dd>/);
  assert.match(render(h(L.LegalAiFacts, { facts: [FACT], lang: "vi" })), /<dt>Nhà cung cấp AI<\/dt>/);
  for (const m of messages) assert.deepEqual(Object.keys(m.vi).sort(), Object.keys(m.en).sort());
});

test("the widths: a sticky rail from the two-column breakpoint, a 720 px column, no contents on paper", () => {
  const css = /<style[^>]*>(.*?)<\/style>/s.exec(page({}, section("a", "A")))[1];
  const wide = css.slice(css.indexOf(`@media screen and (min-width:${P.COLUMN_BREAKPOINTS.two}px)`), css.indexOf("@media print"));
  assert.match(wide, /grid-template-columns:220px minmax\(0,720px\)/);
  assert.match(wide, /__rail\{display:block;position:sticky/);
  assert.match(wide, /__fold\{display:none\}/);
  assert.match(css, /__main\{min-width:0;max-width:720px/);
  assert.match(css.slice(css.indexOf("@media print")), /__rail,\.aa-kit-legal__fold\{display:none!important\}/);
  assert.match(page({ stickyTop: "80px" }, section("a", "A")), /--aa-kit-legal-top:80px/);
});

test("TripPlanner gets it: in the tokens profile, server markup only", () => {
  for (const f of ["LegalDocument.tsx", "legalDocument.messages.ts"]) {
    assert.ok(TOKENS_PROFILE.includes(f), f);
    assert.ok(!/^["']use client["']/m.test(readFileSync(join(CORE, f), "utf8")), f);
  }
});
