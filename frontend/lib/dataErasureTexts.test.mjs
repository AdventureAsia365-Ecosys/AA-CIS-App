// frontend/lib/dataErasureTexts.test.mjs
// AA-839 — the texts of the Data erasure page's Apply panel (app/admin/tenants/data-erasure/messages.ts), EN and VI:
//   1. the approver is the tech lead, as the DSAR runbook (section 3 step 2) and data standard DM-7.2 say;
//   2. the confirm line reads right for no row, one row and several rows.
// The message files import without an extension (the bundler's way); the hook below adds ".ts" for node.
// Run: npm run test:unit.

import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

registerHooks({
  resolve(specifier, context, next) {
    const bare = /^\.\.?\//.test(specifier) && !/\.(ts|tsx|mjs|js|json)$/.test(specifier);
    return next(bare ? `${specifier}.ts` : specifier, context);
  },
});
const { ER } = await import("../app/admin/tenants/data-erasure/messages.ts");
const { ERASURE_WORDS_MESSAGES } = await import("./dataErasure.messages.ts");
const { totalsRows, totalsSentence } = await import("./dataErasure.ts");

test("1. the approver is the tech lead", () => {
  for (const lang of ["en", "vi"]) {
    assert.match(ER[lang].beforeStart, /tech lead/, lang);
    assert.match(ER[lang].approverPlaceholder, /tech lead/, lang);
    const words = Object.values(ER[lang]).filter((v) => typeof v === "string").join("\n");
    assert.doesNotMatch(words, /business owner|chủ doanh nghiệp/i, lang);
  }
});

test("2. the confirm line for no row, one row and several", () => {
  const line = (lang, totals) =>
    `${totalsSentence(totals, ERASURE_WORDS_MESSAGES[lang])}${ER[lang].confirmTail(totalsRows(totals))}`;
  const en = "exactly as approved for this subject.";
  assert.equal(line("en", { delete: 0, redact: 0 }), `no rows, ${en}`);
  assert.equal(line("en", undefined), `no rows, ${en}`);
  assert.equal(line("en", { delete: 1, redact: 0 }), `delete 1 row, ${en}`);
  assert.equal(line("en", { delete: 1, redact: 1 }), `delete 1 · redact 1 rows, ${en}`);
  assert.equal(line("en", { delete: 1200, redact: 3 }), `delete 1,200 · redact 3 rows, ${en}`);
  const vi = "đúng như đã duyệt cho đối tượng này.";
  assert.equal(line("vi", {}), `không có dòng nào, ${vi}`);
  assert.equal(line("vi", { delete: 1 }), `delete 1 dòng, ${vi}`);
  assert.equal(line("vi", { delete: 12, cascade: 40 }), `delete 12 · cascade 40 dòng, ${vi}`);
});
