// frontend/lib/passwordRules.test.mjs
// AA-1366 follow-up (S304) — the Security page's password rules (lib/passwordRules.ts) and the inline errors of the
// password forms. Run: npm run test:unit.
//
// Checks:
//   1. the CIS API's `password_policy` is read strictly (and its camelCase copy in the status answer);
//   2. the checklist ticks each rule live: length in characters, A-Z, a-z, 0-9, Cognito's symbols (a space only
//      inside the password); only the classes the pool requires are listed;
//   3. Cognito refusal messages name their rule; refusedRules = the policy's view + Cognito's, history alone;
//   4. validatePasswordForm: every missing / wrong field at once (current, new, rules, same as current, again, match);
//   5. formErrorsOf: wrong current password, rules (listed / generic / history), same, too many attempts, unknown
//      password inline; session and backend refusals stay page notices;
//   6. the files: no rule number in the page or the messages (the rules come from Cognito), the BFF passes the
//      rules through status and failedRules, EN and VI carry every new message.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  checkPassword, formErrorsOf, hasFormErrors, parsePasswordPolicy, policyRules, readPasswordPolicy, readRefusedRules,
  refusedRules, rulesFromCognitoMessage, ruleMet, unmetRules, validatePasswordForm,
} from "./passwordRules.ts";

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel) => readFileSync(join(FRONTEND, rel), "utf8");

// An invented policy (not the live pool's): the tests never depend on the real numbers.
const API_POLICY = { min_length: 12, require_uppercase: true, require_lowercase: true, require_numbers: true, require_symbols: true };
const POLICY = { minLength: 12, requireUppercase: true, requireLowercase: true, requireNumbers: true, requireSymbols: true };
const STRONG = "Lantern-river-42";

test("1. the API's rules are read strictly; the status copy too", () => {
  assert.deepEqual(parsePasswordPolicy(API_POLICY), POLICY);
  assert.deepEqual(parsePasswordPolicy({ min_length: 8 }),
    { minLength: 8, requireUppercase: false, requireLowercase: false, requireNumbers: false, requireSymbols: false });
  for (const bad of [null, undefined, "x", [], {}, { min_length: 0 }, { min_length: 2.5 }, { min_length: "12" }, { min_length: true }]) {
    assert.equal(parsePasswordPolicy(bad), null, JSON.stringify(bad));
  }
  assert.equal(parsePasswordPolicy({ ...API_POLICY, require_symbols: "yes" }).requireSymbols, false, "only true is true");
  assert.deepEqual(readPasswordPolicy(POLICY), POLICY);
  assert.equal(readPasswordPolicy(null), null);
  assert.equal(readPasswordPolicy({ minLength: -1 }), null);
});

test("2. each rule ticks live; only the required classes are listed", () => {
  assert.deepEqual(policyRules(POLICY), ["length", "uppercase", "lowercase", "number", "symbol"]);
  assert.deepEqual(policyRules({ ...POLICY, requireUppercase: false, requireSymbols: false }), ["length", "lowercase", "number"]);
  assert.deepEqual(checkPassword(POLICY, "").map((c) => c.met), [false, false, false, false, false]);
  assert.deepEqual(unmetRules(POLICY, "short"), ["length", "uppercase", "number", "symbol"]);
  assert.deepEqual(unmetRules(POLICY, STRONG), []);
  assert.deepEqual(unmetRules(null, "x"), [], "unknown rules: nothing is judged here (Cognito judges)");
  // length counts characters, not UTF-16 units: 11 emoji are 11 characters
  assert.equal(ruleMet("length", "\u{1F600}".repeat(11), POLICY), false);
  assert.equal(ruleMet("length", "\u{1F600}".repeat(12), POLICY), true);
  // classes are ASCII, like Cognito
  assert.equal(ruleMet("uppercase", "Été", POLICY), false);
  assert.equal(ruleMet("number", "٣", POLICY), false);
  for (const sym of ["^", "$", "*", ".", "[", "]", "{", "}", "(", ")", "?", "-", '"', "!", "@", "#", "%", "&", "/", "\\", ",", ">", "<", "'", ":", ";", "|", "_", "~", "`", "+", "="]) {
    assert.equal(ruleMet("symbol", `a${sym}b`, POLICY), true, sym);
  }
  assert.equal(ruleMet("symbol", "a b", POLICY), true, "an inner space counts");
  assert.equal(ruleMet("symbol", " ab", POLICY), false, "a leading space does not");
  assert.equal(ruleMet("symbol", "ab ", POLICY), false, "a trailing space does not");
  assert.equal(ruleMet("symbol", "ab§", POLICY), false, "a symbol Cognito does not count");
});

test("3. Cognito's refusal names its rule; refusedRules merges both views", () => {
  assert.deepEqual(rulesFromCognitoMessage("Password did not conform with policy: Password not long enough"), ["length"]);
  assert.deepEqual(rulesFromCognitoMessage("Password did not conform with policy: Password must have uppercase characters"), ["uppercase"]);
  assert.deepEqual(rulesFromCognitoMessage("Password did not conform with policy: Password must have lowercase characters"), ["lowercase"]);
  assert.deepEqual(rulesFromCognitoMessage("Password did not conform with policy: Password must have numeric characters"), ["number"]);
  assert.deepEqual(rulesFromCognitoMessage("Password did not conform with policy: Password must have symbol characters"), ["symbol"]);
  assert.deepEqual(rulesFromCognitoMessage("Something else"), []);
  assert.deepEqual(rulesFromCognitoMessage(undefined), []);
  assert.deepEqual(refusedRules(POLICY, "lanternriver", "Password must have uppercase characters"), ["uppercase", "number", "symbol"]);
  assert.deepEqual(refusedRules(null, "x", "Password not long enough"), ["length"], "rules unknown: Cognito's word");
  assert.deepEqual(refusedRules(POLICY, STRONG, "Password must have symbol characters"), ["symbol"], "Cognito stays the judge");
  assert.deepEqual(refusedRules(POLICY, STRONG, "Password has previously been used", "PasswordHistoryPolicyViolationException"), ["history"]);
  assert.deepEqual(readRefusedRules(["symbol", "toString", "length", 3]), ["length", "symbol"]);
  assert.deepEqual(readRefusedRules("length"), []);
});

const form = (o) => ({ current: "", next: "", again: "", currentRequired: true, ...o });

test("4. Save with something missing: every field says what", () => {
  assert.deepEqual(validatePasswordForm(form({}), POLICY), { current: { key: "currentNeeded" }, next: { key: "newNeeded" } });
  assert.deepEqual(validatePasswordForm(form({ currentRequired: false }), POLICY), { next: { key: "newNeeded" } });
  assert.deepEqual(validatePasswordForm(form({ current: "old", next: "short" }), POLICY), {
    next: { key: "rulesMissing", rules: ["length", "uppercase", "number", "symbol"] }, again: { key: "againNeeded" },
  });
  assert.deepEqual(validatePasswordForm(form({ current: "old", next: STRONG, again: "Lantern-river-43" }), POLICY),
    { again: { key: "mismatch" } });
  assert.deepEqual(validatePasswordForm(form({ current: STRONG, next: STRONG, again: STRONG }), POLICY), { next: { key: "sameAsCurrent" } });
  const ok = validatePasswordForm(form({ current: "old", next: STRONG, again: STRONG }), POLICY);
  assert.deepEqual(ok, {});
  assert.equal(hasFormErrors(ok), false);
  assert.equal(hasFormErrors({ form: { key: "rateLimited" } }), true);
  // rules unknown: the form still needs every field and a match; the length is Cognito's call
  assert.deepEqual(validatePasswordForm(form({ current: "old", next: "x", again: "x" }), null), {});
});

test("5. the BFF's refusals become inline errors; the rest stays a notice", () => {
  assert.deepEqual(formErrorsOf("current_password_wrong"), { current: { key: "currentWrong" } });
  assert.deepEqual(formErrorsOf("password_unknown"), { current: { key: "passwordUnknown" } });
  assert.deepEqual(formErrorsOf("password_same"), { next: { key: "sameAsCurrent" } });
  assert.deepEqual(formErrorsOf("rate_limited"), { form: { key: "rateLimited" } });
  assert.deepEqual(formErrorsOf("password_rules", ["symbol", "length"]), { next: { key: "rulesMissing", rules: ["length", "symbol"] } });
  assert.deepEqual(formErrorsOf("password_rules", []), { next: { key: "rulesRefused" } });
  assert.deepEqual(formErrorsOf("password_rules"), { next: { key: "rulesRefused" } });
  assert.deepEqual(formErrorsOf("password_rules", ["history"]), { next: { key: "reused" } });
  for (const notice of ["session_expired", "signin_needed", "backend", "failed", "toString", null, undefined]) {
    assert.equal(formErrorsOf(notice), null, String(notice));
  }
});

test("6. no rule number in the page; the BFF passes the rules through; EN and VI complete", () => {
  for (const f of ["app/security/PasswordRules.tsx", "app/security/SecurityPanel.tsx", "app/security/messages.ts", "lib/passwordRules.ts"]) {
    const src = read(f);
    assert.doesNotMatch(src, /min(imum)?Length\s*[:=]\s*\d/, `${f}: no hard-coded length`);
    assert.doesNotMatch(src, /\b(at least|ít nhất) \d+ (characters|ký tự)/i, `${f}: the length comes from the pool`);
  }
  const routes = read("lib/securityRoutes.ts");
  assert.match(routes, /passwordPolicy: who\.passwordPolicy/, "status carries the rules");
  assert.match(routes, /failedRulesOf\(result, g\.policy, next\)/, "change password names the broken rules");
  assert.match(routes, /failedRulesOf\(result, g\.policy, newPassword\)/, "the set-up's password step too");
  assert.match(routes, /current === next\) return json\(\{ ok: false, reason: "password_same" \}\)/);
  assert.match(read("lib/cognitoSelfService.ts"), /passwordPolicy: parsePasswordPolicy\(data\.password_policy\)/);
  const messages = read("app/security/messages.ts");
  for (const key of ["rulesTitle", "ruleLength", "ruleUppercase", "ruleLowercase", "ruleNumber", "ruleSymbol", "ruleLonger",
    "ruleMet", "ruleMissing", "rulesAllMet", "rulesStillNeeded", "rulesUnavailable", "errCurrentNeeded", "errNewNeeded",
    "errRulesMissing", "errRulesRefused", "errReused", "errSameAsCurrent", "errAgainNeeded", "errFixFields"]) {
    assert.equal(messages.match(new RegExp(`^\\s+${key}:`, "gm"))?.length, 2, `${key} in EN and VI`);
  }
  assert.match(messages, /errCurrentPassword: "Your current password is not correct\."/);
  assert.match(messages, /errPasswordMismatch: "The two new passwords do not match\."/);
  assert.match(messages, /errRateLimited: "Too many attempts: wait a few minutes and try again\."/);
  const panel = read("app/security/PasswordRules.tsx");
  assert.match(panel, /aria-live="polite"/, "the checklist is announced politely");
  assert.match(panel, /aria-describedby=\{rulesId\}/, "the new-password input is described by the rules");
  assert.match(panel, /t\("ruleMet"\) : t\("ruleMissing"\)/, "state in text, not colour only");
});
