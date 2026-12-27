// frontend/lib/kitCountrySelect.test.mjs
// AA-1242 (S300 UI audit P2-09, Q12) — the kit country rules (app/_kit/core/country.ts) and the CountrySelect
// (core/CountrySelect.tsx, rendered like kitDateField.test.mjs: transpiled into a temporary folder inside frontend/).
// Run: npm run test:unit.

import assert from "node:assert/strict";
import { readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { createRequire } from "node:module";

import {
  COUNTRY_CODES, countryChoices, countryCode, countryName, isCountryCode,
} from "../app/_kit/core/country.ts";
import { scratchDir } from "./testScratch.mjs";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const CORE = join(FRONTEND, "app", "_kit", "core");
const require = createRequire(join(FRONTEND, "package.json"));
const ts = require("typescript");

let dir;
let C; // CountrySelect module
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
  C = await import(pathToFileURL(join(dir, "CountrySelect.mjs")).href);
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

test("the code table holds the 249 assigned alpha-2 codes, unique, each with a name", () => {
  assert.equal(COUNTRY_CODES.length, 249);
  assert.equal(new Set(COUNTRY_CODES).size, 249);
  for (const c of COUNTRY_CODES) {
    assert.match(c, /^[A-Z]{2}$/);
    assert.notEqual(countryName(c), c, `${c} has a name`);
  }
  assert.deepEqual([...COUNTRY_CODES], [...COUNTRY_CODES].sort());
});

test("codes are normalised and checked; names follow the UI language", () => {
  assert.equal(countryCode(" vn "), "VN");
  assert.equal(countryCode("VNM"), "");
  assert.equal(countryCode(7), "");
  assert.equal(isCountryCode("la"), true);
  assert.equal(isCountryCode("XK"), false); // user-assigned, not in the table
  assert.equal(countryName("VN"), "Vietnam");
  assert.equal(countryName("vn", "vi"), "Việt Nam");
  assert.equal(countryName(""), "");
});

test("choices: every country sorted by name, or the allowed ones; a stored value not offered is kept, disabled", () => {
  const all = countryChoices("en");
  assert.equal(all.length, 249);
  const names = all.map((c) => c.name);
  assert.deepEqual(names, [...names].sort(new Intl.Collator("en-GB").compare));
  assert.ok(all.every((c) => c.selectable));

  const some = countryChoices("en", { allowed: ["th", "KH", "LA", "ZZ", "", null] });
  assert.deepEqual(some.map((c) => c.code), ["KH", "LA", "TH"]);

  assert.deepEqual(countryChoices("en", { allowed: ["TH"], current: "jp" }).at(-1), {
    code: "JP", name: "Japan", selectable: false, reason: "not_offered",
  });
  assert.deepEqual(countryChoices("en", { allowed: ["TH"], current: "Vietnam" }).at(-1), {
    code: "Vietnam", name: "Vietnam", selectable: false, reason: "unknown",
  });
  assert.equal(countryChoices("en", { allowed: ["TH"], current: "TH" }).length, 1);
  assert.deepEqual(countryChoices("en", { allowed: [] }), []);
});

test("CountrySelect server HTML: the placeholder and the stored value by its code, no ICU name (no hydration mismatch)", () => {
  // react-dom/server renders the server snapshot (not hydrated): names come only in the first client render, because
  // Node's and the browser's ICU name some countries differently (HK, MO, PS, FK) and React 418 drops the server HTML.
  const html = render(React.createElement(C.CountrySelect, {
    value: "JP", onChange: () => {}, allowed: ["LA", "KH"], "aria-label": "Destination",
  }));
  assert.match(html, /<select[^>]*aria-label="Destination"/);
  assert.match(html, /<option value="">Choose a country<\/option><option value="JP" disabled=""( selected="")?>JP \(not offered here\)<\/option><\/select>/);
  assert.doesNotMatch(html, /Cambodia|Laos|Japan/);
  const hk = render(React.createElement(C.CountrySelect, { value: "hk", onChange: () => {} }));
  assert.match(hk, /<option value="HK"( selected="")?>HK<\/option>/);
  const filter = render(React.createElement(C.CountrySelect, { defaultValue: "", placeholder: "All countries", allowed: ["TH"] }));
  assert.match(filter, /<option value=""( selected="")?>All countries<\/option><\/select>/);
  const none = render(React.createElement(C.CountrySelect, { value: "", onChange: () => {}, allowed: [] }));
  assert.match(none, /<option value=""( selected="")?>No country can be chosen here<\/option>/);
  const old = render(React.createElement(C.CountrySelect, { value: "VNM", onChange: () => {} }));
  assert.match(old, /<option value="VNM" disabled=""( selected="")?>VNM \(not a country code\)<\/option>/);
});

test("CountrySelect: a stored value written another way selects its country, never the placeholder", () => {
  // "vn" / " VN " are valid codes in a non-canonical form: the select must get the option's value ("VN"), or the
  // browser falls back to the placeholder and an uncontrolled form submits "" (the stored country wiped).
  const controlled = render(React.createElement(C.CountrySelect, { value: "vn", onChange: () => {} }));
  assert.match(controlled, /<option value="VN" selected="">VN<\/option>/);
  assert.doesNotMatch(controlled, /<option value="" selected="">/);
  const uncontrolled = render(React.createElement(C.CountrySelect, { name: "country", defaultValue: " VN " }));
  assert.match(uncontrolled, /<option value="VN" selected="">VN<\/option>/);
  assert.doesNotMatch(uncontrolled, /<option value="" selected="">/);
  // offered in an allowed list too, and an old free-text value with spaces keeps its own (kept) option selected
  const allowed = render(React.createElement(C.CountrySelect, { defaultValue: "la", allowed: ["LA", "KH"] }));
  assert.match(allowed, /<option value="LA" selected="">LA<\/option>/);
  const old = render(React.createElement(C.CountrySelect, { defaultValue: " Vnm ", name: "country" }));
  assert.match(old, /<option value="Vnm" disabled="" selected="">Vnm \(not a country code\)<\/option>/);
});

test("CountrySelect source: names and the full list only after hydration", () => {
  const src = readFileSync(join(CORE, "CountrySelect.tsx"), "utf8");
  assert.match(src, /const hydrated = useHydrated\(\);/);
  assert.match(src, /const choices = hydrated \? all : all\.filter/);
});

test("the country picker and its rules are in the kit barrel", () => {
  const barrel = readFileSync(join(FRONTEND, "app", "_kit", "index.ts"), "utf8");
  for (const name of ["CountrySelect", "countryChoices", "countryName", "COUNTRY_CODES"]) {
    assert.match(barrel, new RegExp(`\\b${name}\\b`));
  }
});
