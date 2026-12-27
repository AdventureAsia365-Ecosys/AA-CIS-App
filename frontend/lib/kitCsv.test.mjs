// frontend/lib/kitCsv.test.mjs
// Kit core csv.ts: an exported text is never run as a formula by a spreadsheet, and numbers stay numbers.
// Run: node --test --experimental-strip-types --no-warnings lib/kitCsv.test.mjs (npm run test:unit). Values are invented.
import assert from "node:assert/strict";
import { test } from "node:test";

import { toCsv } from "../app/_kit/core/csv.ts";

const cell = (value) => toCsv([{ value }], [{ header: "h", value: (r) => r.value }]).slice("h\n".length);

test("a text that a spreadsheet would run gets a leading apostrophe", () => {
  assert.equal(cell("=1+1"), "'=1+1");
  assert.equal(cell("@SUM(A1)"), "'@SUM(A1)");
  assert.equal(cell("+cmd|' /C calc'!A0"), "'+cmd|' /C calc'!A0");
  assert.equal(cell("-2+3+cmd"), "'-2+3+cmd");
  assert.equal(cell("\t=1"), "'\t=1");
  assert.equal(cell('=HYPERLINK("https://x.example.test","a")'), `"'=HYPERLINK(""https://x.example.test"",""a"")"`);
});

test("numbers stay numbers, also as text", () => {
  assert.equal(cell(-5.2), "-5.2");
  for (const n of ["-5.20", "+12%", "-$1", "+84 90 123", "-"]) assert.equal(cell(n), n);
  assert.equal(cell("-1,234.50"), '"-1,234.50"');
});

test("other texts, and a cell a page already guarded, are unchanged", () => {
  assert.equal(cell("Zephyr - 3 days"), "Zephyr - 3 days");
  assert.equal(cell("'=1"), "'=1");
  assert.equal(cell(null), "");
  assert.equal(cell('a "b"\nc'), '"a ""b""\nc"');
});

test("a header is guarded too", () => {
  assert.equal(toCsv([], [{ header: "=x", value: () => 1 }]), "'=x\n");
});
