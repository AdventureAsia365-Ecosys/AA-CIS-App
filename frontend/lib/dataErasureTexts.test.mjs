// frontend/lib/dataErasureTexts.test.mjs
// AA-839 — the texts of the Data erasure page's Apply panel (app/admin/tenants/data-erasure/messages.ts), EN and VI:
//   1. the approver is the tech lead, as the DSAR runbook (section 3 step 2) and data standard DM-7.2 say;
//   2. the confirm line reads right for no row, one row and several rows;
//   3. a DRY RUN over data that is not synthetic, outside production, locks the panel with the reason.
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
const { applyGate, totalsRows, totalsSentence } = await import("./dataErasure.ts");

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

// Outside production an apply touches synthetic data only: the DRY RUN says it would be refused and the panel locks.
const HASH = "a".repeat(64);
const SETTINGS = { apply_enabled: true, dry_run_max_age_hours: 24, tenant_retention_days: 30 };
const NOW = Date.parse("2026-12-27T12:00:00Z");
const dryRun = (synthetic_only) => ({
  id: "j1", kind: "data_erasure", status: "succeeded", error: null, progress: null, created_by: null, started_at: null,
  created_at: "2026-12-27T11:00:00Z", finished_at: "2026-12-27T11:00:00Z",
  payload: { subject: "traveller", mode: "dry_run", email_sha256: HASH },
  result: { subject: "traveller", mode: "dry_run", fingerprint: HASH, blocked: false,
    apply: { enabled: true, tenant_retention_days: null, needs: [], synthetic_only } },
});
const refused = (reason, rows = null) => ({ required: true, refused: true, code: "not_synthetic", reason, rows });

test("3. a DRY RUN over data that is not synthetic locks the Apply panel and says why", () => {
  const reasons = (v, lang) => applyGate(dryRun(v), SETTINGS, NOW, [], ERASURE_WORDS_MESSAGES[lang]).reasons;
  for (const lang of ["en", "vi"]) {
    const w = ERASURE_WORDS_MESSAGES[lang];
    assert.deepEqual(reasons(refused("tenant"), lang), [w.notSyntheticTenant]);
    assert.deepEqual(reasons(refused("rows", { synthetic: 5, not_synthetic: 2, no_tenant: 1 }), lang),
      [w.notSyntheticRows(2, 1)]);
    assert.deepEqual(reasons(refused("unreadable"), lang), [w.notSyntheticUnread]);
    assert.match(w.notSyntheticRows(2, 1), /: 2; .*: 1\.$/);
    assert.deepEqual(reasons({ required: true, refused: false, code: null, reason: null, rows: null }, lang), []);
    assert.deepEqual(reasons(undefined, lang), []);
  }
  assert.equal(applyGate(dryRun(refused("tenant")), SETTINGS, NOW).open, false);
});
