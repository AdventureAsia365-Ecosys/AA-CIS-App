// frontend/lib/healthReasons.test.mjs — AA-1300: every reason code of the backend is worded in English and Vietnamese,
// and an answer the codes cannot say in full falls back to the API's text. Invented values only.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { missingTranslations } from "../app/_kit/core/i18n.ts";
import { HEALTH_REASONS, READY_MESSAGES, readyWord } from "./healthReasons.messages.ts";
import { reasonParts, reasonText } from "./healthReasons.ts";

const py = readFileSync(new URL("../../api/services/health_reasons.py", import.meta.url), "utf8");
const codes = [...py.matchAll(/^ {4}"([a-z_]+)": lambda v:/gm)].map((m) => m[1]);

test("every backend code has an English and a Vietnamese message, and no message is left over", () => {
  assert.ok(codes.length >= 19, String(codes.length));
  assert.deepEqual(Object.keys(HEALTH_REASONS.en).sort(), [...codes].sort());
  assert.deepEqual(missingTranslations(HEALTH_REASONS), []);
  for (const code of codes) {
    const h = { reason: "zz", reasons: [{ code, n: 2, pct: 2.5, error: "ZzError", path: "/zz", http_status: 502, status: "schema_behind" }] };
    const [en, vi] = [reasonText(h, "en"), reasonText(h, "vi")];
    assert.ok(en && vi && en !== vi && en !== "zz" && !/undefined/.test(en + vi), code);
  }
});

test("a reason is said in the page language with its values; several parts are joined", () => {
  const h = { reason: "no live worker; schema/db not ready (schema_behind)",
    reasons: [{ code: "no_live_worker" }, { code: "schema_not_ready", status: "schema_behind" }] };
  assert.equal(reasonText(h, "en"), "no live worker; schema or database not ready (schema behind)");
  assert.equal(reasonText(h, "vi"), "không có worker nào đang chạy; schema hoặc database chưa sẵn sàng (schema chưa kịp)");
  assert.equal(reasonText({ reasons: [{ code: "alarms_firing", n: 1 }] }, "en"), "1 alarm firing");
});

test("no codes, or one this page does not know: the API's text, whole", () => {
  const reason = "zz one; zz two";
  for (const reasons of [undefined, null, [], [{ code: "all_ok" }, { code: "zz_new" }], [{ code: "constructor" }]]) {
    assert.equal(reasonParts({ reason, reasons }, "vi"), null);
    assert.equal(reasonText({ reason, reasons }, "vi"), reason);
  }
  assert.equal(reasonText(null, "vi"), "");
});

test("a readiness word: known ones in the language, another one as sent", () => {
  assert.equal(readyWord("schema_behind", READY_MESSAGES.vi), "schema chưa kịp");
  assert.equal(readyWord("not_configured", READY_MESSAGES.vi), "chưa cấu hình");
  assert.deepEqual(missingTranslations(READY_MESSAGES), []);
  assert.equal(readyWord("zz_word", READY_MESSAGES.vi), "zz word");
  assert.equal(readyWord(null, READY_MESSAGES.en), "—");
});
