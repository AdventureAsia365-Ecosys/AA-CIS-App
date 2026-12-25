// AA-1373 (root ADR 0006e): the Staff page's "Reset sign-in" rules (lib/staffResetSignIn.ts) against the CIS API's
// (api/services/staff_sign_in_reset.py; tests/unit/test_aa1373_staff_sign_in_reset.py). Invented accounts.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  REASON_MAX, cleanReason, postReset, reasonOk, resetBlockedWhy, resetPath, resetResult,
} from "./staffResetSignIn.ts";
import { reasonRule } from "./pageLimits.ts";

const RULE = reasonRule(20, REASON_MAX);

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), "..");
const REPO = join(FRONTEND, "..");
const read = (p) => readFileSync(join(REPO, p), "utf8");

const target = (over) => ({ id: "u-2", email: "zz.person@adventure.asia", is_active: true, breakglass: false, ...over });

test("the limits mirror the API", () => {
  assert.match(read("api/services/staff_sign_in_reset.py"), /high_impact_reason_min\(\)/);   // the setting, both sides
  assert.match(read("api/services/staff_sign_in_reset.py"), new RegExp(`^REASON_MAX = ${REASON_MAX}\\b`, "m"));
  assert.equal(resetPath("a b"), "/api/admin/platform/staff/a%20b/reset-sign-in");
});

test("the action is never offered for oneself, break-glass, no e-mail or a disabled account", () => {
  assert.equal(resetBlockedWhy(target(), "u-1"), null);
  assert.equal(resetBlockedWhy(target(), null), null);
  assert.equal(resetBlockedWhy(target(), "u-2"), "self");
  assert.equal(resetBlockedWhy(target({ breakglass: true }), "u-2"), "breakglass");
  assert.equal(resetBlockedWhy(target({ email: null }), "u-1"), "no_email");
  assert.equal(resetBlockedWhy(target({ is_active: false }), "u-1"), "inactive");
});

test("the reason is cleaned like the API and needs at least 20 characters", () => {
  assert.equal(cleanReason("  lost   phone\n\tconfirmed​ by call "), "lost phone confirmed by call");
  assert.equal(reasonOk("lost phone", RULE), false);
  assert.equal(reasonOk(" ​".repeat(30), RULE), false);
  assert.equal(reasonOk("Lost the phone, confirmed by a call", RULE), true);
  assert.equal(reasonOk("x".repeat(REASON_MAX + 1), RULE), false);
});

test("every API answer maps to a message", () => {
  assert.deepEqual(resetResult(200, { status: "ok", notice: "queued" }), { ok: true, key: "done" });
  assert.deepEqual(resetResult(200, { status: "ok", notice: "not_configured" }), { ok: true, key: "doneNoMail" });
  assert.equal(resetResult(503, { status: "reset_not_configured", detail: "x" }).key, "notConfigured");
  assert.equal(resetResult(502, { status: "reset_failed", detail: "x" }).key, "failed");
  const cases = [
    [403, "You cannot reset your own sign-in. Ask another administrator to do it.", "self"],
    [403, "The break-glass account is managed only by its runbook, not here", "breakglass"],
    [409, "This account is disabled; enable it before resetting its sign-in", "inactive"],
    [409, "This account has no work email, so it has no company sign-in to reset", "noEmail"],
    [422, "Give a reason of at least 20 characters", "reasonShort"],
    [403, "Only a platform owner can change staff accounts", "notOwner"],
    [404, "Staff account not found", "notFound"],
  ];
  for (const [status, detail, key] of cases) assert.equal(resetResult(status, { detail }).key, key, detail);
  assert.deepEqual(resetResult(403, { detail: "e2e_read_only" }), { ok: false, key: "error", detail: "e2e_read_only" });
  assert.deepEqual(resetResult(500, {}), { ok: false, key: "error", detail: undefined });
});

test("the API's refusal sentences still match the mapping", () => {
  const api = read("api/services/staff_sign_in_reset.py");
  assert.match(api, /your own sign-in/);
  assert.match(api, /disabled; enable it before resetting its sign-in/);
  assert.match(api, /no work email/);
  assert.match(api, /at least \{least\} characters/);
});

test("postReset sends the cleaned reason to the BFF and never throws", async () => {
  const seen = [];
  const ok = await postReset("u-2", "  Lost the phone,   confirmed by a call ", async (url, init) => {
    seen.push([url, init]);
    return new Response(JSON.stringify({ status: "ok", notice: "queued" }), { status: 200 });
  });
  assert.deepEqual(ok, { ok: true, key: "done" });
  assert.equal(seen[0][0], "/api/admin/platform/staff/u-2/reset-sign-in");
  assert.equal(seen[0][1].method, "POST");
  assert.deepEqual(JSON.parse(seen[0][1].body), { reason: "Lost the phone, confirmed by a call" });
  assert.deepEqual(await postReset("u-2", "r".repeat(25), async () => { throw new Error("down"); }),
    { ok: false, key: "network" });
  assert.equal((await postReset("u-2", "r".repeat(25), async () => new Response("<html>", { status: 502 }))).key, "error");
});

test("the messages have a Vietnamese block and no issue id", () => {
  const text = readFileSync(join(FRONTEND, "app/admin/platform/staff/reset.messages.ts"), "utf8");
  assert.match(text, /defineMessages\(/);
  assert.match(text, /button: "Đặt lại đăng nhập"/);
  assert.doesNotMatch(text.replace(/^\/\/.*$/gm, ""), /AA-\d+/);
  const component = readFileSync(join(FRONTEND, "app/admin/platform/staff/ResetSignIn.tsx"), "utf8");
  assert.match(component, /from "\.\.\/\.\.\/\.\.\/_kit"/);   // kit components only
  assert.match(readFileSync(join(FRONTEND, "app/admin/platform/staff/StaffManage.tsx"), "utf8"), /<ResetSignIn /);
});
