// frontend/lib/aa1219Currency.test.mjs
// AA-1219 — the kit currency rules (app/_kit/core/currency.ts), the currency-literal lint
// (app/_kit/core/check-currency-literals.mjs) and this app's own result: 0 literal currency lists. Run: npm run test:unit.

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import {
  BASE_CURRENCY, currencyChoices, currencyCode, currencyNotEnabled, defaultCurrency, isCurrencyEnabled,
  normaliseCurrencies, offeredCurrencies,
} from "../app/_kit/core/currency.ts";
import { currencyLists, stripComments } from "../app/_kit/core/check-currency-literals.mjs";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));

test("USD first and always enabled; bad codes and duplicates dropped; USD only for a missing answer", () => {
  assert.equal(BASE_CURRENCY, "USD");
  assert.deepEqual(normaliseCurrencies(["vnd", "USD", "VND", "eu", 7, null]), ["USD", "VND"]);
  assert.deepEqual(normaliseCurrencies(undefined), ["USD"]);
  assert.deepEqual(normaliseCurrencies([]), ["USD"]);
  assert.equal(currencyCode(" eur "), "EUR");
  assert.equal(currencyCode("EURO"), "");
  assert.equal(isCurrencyEnabled("usd", null), true);
  assert.equal(isCurrencyEnabled("VND", ["USD"]), false);
  assert.equal(isCurrencyEnabled("VND", ["VND"]), true);
});

test("a stored value in a closed currency is marked, an enabled one or an empty one is not", () => {
  assert.equal(currencyNotEnabled("VND", ["USD"]), true);
  assert.equal(currencyNotEnabled("vnd", ["USD", "VND"]), false);
  assert.equal(currencyNotEnabled("USD", []), false);
  assert.equal(currencyNotEnabled("", ["USD"]), false);
  assert.equal(currencyNotEnabled(null, ["USD"]), false);
});

test("a picker offers the enabled currencies, narrowed by the field's own list, and keeps a stored value visible", () => {
  // USD only (the setting today): only USD, whatever the field accepts
  assert.deepEqual(offeredCurrencies(["USD"], ["USD", "EUR", "GBP"]), ["USD"]);
  // VND enabled, but the selling engine has no VND: still USD only
  assert.deepEqual(offeredCurrencies(["USD", "VND"], ["USD", "EUR"]), ["USD"]);
  assert.deepEqual(offeredCurrencies(["USD", "VND"]), ["USD", "VND"]);
  // a stored EUR row: shown last, not selectable
  assert.deepEqual(currencyChoices(["USD"], { current: "eur" }), [
    { code: "USD", selectable: true },
    { code: "EUR", selectable: false, reason: "not_enabled" },
  ]);
  assert.deepEqual(currencyChoices(["USD"], { current: "USD" }), [{ code: "USD", selectable: true }]);
  // a field that accepts nothing enabled: only the stored value, not selectable
  assert.deepEqual(currencyChoices(["USD"], { allowed: ["EUR"], current: "EUR" }), [
    { code: "EUR", selectable: false, reason: "not_enabled" },
  ]);
  // enabled, but outside the field's own list (no FX rate today): "not offered", not "not enabled"
  assert.deepEqual(currencyChoices(["USD", "EUR"], { allowed: ["USD"], current: "EUR" }), [
    { code: "USD", selectable: true },
    { code: "EUR", selectable: false, reason: "not_offered" },
  ]);
  assert.deepEqual(currencyChoices(["USD"], { allowed: ["EUR"] }), []);
});

test("a new record starts in the preferred currency when offered, else the first offered one", () => {
  assert.equal(defaultCurrency(["USD"], { preferred: "VND" }), "USD");
  assert.equal(defaultCurrency(["USD", "VND"], { preferred: "vnd" }), "VND");
  assert.equal(defaultCurrency(["USD", "VND"], { allowed: ["VND"] }), "VND");
  assert.equal(defaultCurrency(["USD"], { allowed: ["EUR"] }), "");
});

test("the lint finds arrays of two or more different ISO codes, not comments, types, single codes or non-currencies", () => {
  const src = [
    'export const A = ["USD", "EUR", "VND"] as const;', // 1: hit
    '// const B = ["USD", "EUR"];', // 2: comment
    '/* const C = ["USD", "GBP"]; */', // 3: comment
    'type T = "USD" | "VND";', // 4: a type
    'const D = ["USD"];', // 5: one code
    'const E = ["GET", "PUT", "API"];', // 6: not currencies
    'const F = [x.currency, "USD"];', // 7: one literal code
    "const G = new Set(['VND', 'JPY']);", // 8: hit
    'const H = "https://example.com/[USD]"; const I = [`THB`, `LAK`];', // 9: a string with // inside, then a hit
    'const J = ["USD", "USD"];', // 10: the same code twice
  ].join("\n");
  assert.deepEqual(currencyLists(src).map((h) => h.line), [1, 8, 9]);
  assert.deepEqual(currencyLists(src)[0].codes, ["USD", "EUR", "VND"]);
  assert.equal(stripComments("a // b\nc").split("\n").length, 2);
});

test("this app holds no literal currency list (the kit core and tests excepted)", () => {
  // components/ is scanned when it exists (AA-1228 deleted its one dead file).
  const roots = ["app", "lib", "components"].filter((d) => existsSync(join(FRONTEND, d)));
  const out = execFileSync(process.execPath, ["app/_kit/core/check-currency-literals.mjs", ...roots], {
    cwd: FRONTEND, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"],
  });
  assert.match(out, /0 literal currency lists/);
});

test("the currency picker and the hook are in the kit barrel", () => {
  const barrel = readFileSync(new URL("../app/_kit/index.ts", import.meta.url), "utf8");
  for (const name of ["CurrencySelect", "CurrencyNotEnabled", "EnabledCurrenciesProvider", "useEnabledCurrencies"]) {
    assert.match(barrel, new RegExp(`\\b${name}\\b`));
  }
});
