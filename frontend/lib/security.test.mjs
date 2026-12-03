// AA-1366 — the self-service Security page: the Cognito flows and their invariant (lib/securityFlows.ts), the
// otpauth URI + QR drawing (lib/securityQr.ts), and the wiring the BFF relies on (step-up scope only on the step-up,
// prompt=login, cookies scoped to /api/auth/security, links from the account menu and the mfa_required notice).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  CognitoApiError, auditOf, changePassword, errorName, finishTotp, normaliseCode, readStatus, reapplyTotp, reasonOf,
  removeTotp, startTotp, unknownPassword, verifyTotp,
} from "./securityFlows.ts";
import { modeOf, startMark, stepMark } from "./securityMarks.ts";
import { groupedKey, otpauthUri, qrDrawing, totpIssuer } from "./securityQr.ts";

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (p) => readFileSync(join(FRONTEND, p), "utf8");
const TOKEN = "step-up-access-token";

/** A scripted Cognito: answers[op] is a value, an Error to throw, or a list consumed in order. */
function fakeCognito(answers = {}) {
  const calls = [];
  const call = async (op, body) => {
    calls.push({ op, body });
    let a = answers[op];
    if (Array.isArray(a)) a = a.shift();
    if (a instanceof Error) throw a;
    return a ?? {};
  };
  return { call, calls, ops: () => calls.map((c) => c.op) };
}
const err = (type, message = "") => new CognitoApiError(type, message, 400);
const seq = (n) => () => `unknown-${n}`;

test("error names and reasons", () => {
  assert.equal(errorName("com.amazonaws.cognito#CodeMismatchException"), "CodeMismatchException");
  assert.equal(errorName("NotAuthorizedException"), "NotAuthorizedException");
  assert.equal(reasonOf(err("CodeMismatchException"), "code"), "code_refused");
  assert.equal(reasonOf(err("EnableSoftwareTokenMFAException"), "code"), "code_refused");
  assert.equal(reasonOf(err("InvalidPasswordException"), "password"), "password_rules");
  assert.equal(reasonOf(err("NotAuthorizedException", "Incorrect username or password."), "password"), "current_password_wrong");
  assert.equal(reasonOf(err("NotAuthorizedException", "Access Token has been revoked"), "password"), "session_expired");
  assert.equal(reasonOf(err("NotAuthorizedException"), "other"), "session_expired");
  assert.equal(reasonOf(err("LimitExceededException")), "rate_limited");
  assert.equal(reasonOf(new Error("boom")), "failed");
});

test("status reads the e-mail and the TOTP setting from GetUser", async () => {
  const c = fakeCognito({ GetUser: { UserAttributes: [{ Name: "email", Value: "a@adventure.asia" }],
    UserMFASettingList: ["SOFTWARE_TOKEN_MFA"], PreferredMfaSetting: "SOFTWARE_TOKEN_MFA" } });
  assert.deepEqual(await readStatus(c.call, TOKEN), { email: "a@adventure.asia", totpEnabled: true, totpPreferred: true });
  assert.deepEqual(c.calls[0].body, { AccessToken: TOKEN });
  const none = fakeCognito({ GetUser: { UserAttributes: [] } });
  assert.deepEqual(await readStatus(none.call, TOKEN), { email: null, totpEnabled: false, totpPreferred: false });
});

test("start returns the secret; a malformed secret is refused", async () => {
  assert.equal(await startTotp(fakeCognito({ AssociateSoftwareToken: { SecretCode: "JBSWY3DPEHPK3PXP" } }).call, TOKEN), "JBSWY3DPEHPK3PXP");
  await assert.rejects(startTotp(fakeCognito({ AssociateSoftwareToken: { SecretCode: "<script>" } }).call, TOKEN));
});

test("codes: six digits only; a wrong code is a clear refusal", async () => {
  assert.equal(normaliseCode("123 456"), "123456");
  assert.equal(normaliseCode("12345"), null);
  assert.equal(normaliseCode(123456), null);
  assert.deepEqual(await verifyTotp(fakeCognito({ VerifySoftwareToken: { Status: "SUCCESS" } }).call, TOKEN, "123456"), { ok: true });
  assert.deepEqual(await verifyTotp(fakeCognito({ VerifySoftwareToken: { Status: "ERROR" } }).call, TOKEN, "123456"),
    { ok: false, reason: "code_refused" });
  const r = await verifyTotp(fakeCognito({ VerifySoftwareToken: err("CodeMismatchException") }).call, TOKEN, "000000");
  assert.equal(r.ok, false);
  assert.equal(r.reason, "code_refused");
  assert.equal(r.cognitoError, "CodeMismatchException");
});

test("first enrolment: password first, then the authenticator on", async () => {
  const c = fakeCognito();
  const r = await finishTotp(c.call, TOKEN, { newPassword: "New-Pass-1234567!", unknownPassword: seq(1) });
  assert.deepEqual(r, { ok: true });
  assert.deepEqual(c.ops(), ["ChangePassword", "SetUserMFAPreference"]);
  assert.equal("PreviousPassword" in c.calls[0].body, false, "a passwordless user omits PreviousPassword");
  assert.deepEqual(c.calls[1].body.SoftwareTokenMfaSettings, { Enabled: true, PreferredMfa: true });
});

test("first enrolment: a refused password changes nothing", async () => {
  const c = fakeCognito({ ChangePassword: err("InvalidPasswordException", "Password not long enough") });
  const r = await finishTotp(c.call, TOKEN, { newPassword: "short", unknownPassword: seq(1) });
  assert.equal(r.ok, false);
  assert.equal(r.reason, "password_rules");
  assert.equal(r.message, "Password not long enough");
  assert.deepEqual(c.ops(), ["ChangePassword"]);
});

test("first enrolment: if the authenticator cannot be turned on, the chosen password is replaced (never a password alone)", async () => {
  const c = fakeCognito({ SetUserMFAPreference: err("InternalErrorException") });
  const r = await finishTotp(c.call, TOKEN, { newPassword: "New-Pass-1234567!", unknownPassword: seq(7) });
  assert.equal(r.ok, false);
  assert.equal(r.rolledBack, true);
  assert.deepEqual(c.ops(), ["ChangePassword", "SetUserMFAPreference", "ChangePassword"]);
  assert.deepEqual(c.calls[2].body, { AccessToken: TOKEN, PreviousPassword: "New-Pass-1234567!", ProposedPassword: "unknown-7" });
});

test("first enrolment needs a password; a reset only re-applies the setting, never the password", async () => {
  assert.equal((await finishTotp(fakeCognito().call, TOKEN, { unknownPassword: seq(1) })).ok, false);
  const c = fakeCognito();
  assert.deepEqual(await reapplyTotp(c.call, TOKEN), { ok: true });
  assert.deepEqual(c.ops(), ["SetUserMFAPreference"]);
  assert.deepEqual(c.calls[0].body.SoftwareTokenMfaSettings, { Enabled: true, PreferredMfa: true });
  const failed = await reapplyTotp(fakeCognito({ SetUserMFAPreference: err("InternalErrorException") }).call, TOKEN);
  assert.equal(failed.ok, false);
  assert.equal(failed.cognitoError, "InternalErrorException");
});

test("enrol after a remove: a password nobody knows ends as password_unknown, nothing changed", async () => {
  // ChangePassword without PreviousPassword is refused for a user who has a password (the remove step's unknown one)
  for (const refusal of [err("NotAuthorizedException", "Incorrect username or password."), err("InvalidParameterException", "PreviousPassword is required")]) {
    const c = fakeCognito({ ChangePassword: refusal });
    const r = await finishTotp(c.call, TOKEN, { newPassword: "New-Pass-1234567!", unknownPassword: seq(1) });
    assert.equal(r.ok, false);
    assert.equal(r.reason, "password_unknown");
    assert.deepEqual(c.ops(), ["ChangePassword"], "the authenticator is not turned on");
    assert.equal("PreviousPassword" in c.calls[0].body, false);
    assert.deepEqual(auditOf(r, "totp_enrolled"), { event: "password_refused", outcome: "refused" });
  }
  // a typed current password that is wrong stays a wrong-password refusal
  const typed = fakeCognito({ ChangePassword: err("NotAuthorizedException", "Incorrect username or password.") });
  const r = await finishTotp(typed.call, TOKEN, { newPassword: "New-Pass-1234567!", currentPassword: "guess", unknownPassword: seq(1) });
  assert.equal(r.reason, "current_password_wrong");
  // a refused token is still a session problem, not an unknown password
  const revoked = fakeCognito({ ChangePassword: err("NotAuthorizedException", "Access Token has been revoked") });
  assert.equal((await finishTotp(revoked.call, TOKEN, { newPassword: "New-Pass-1234567!", unknownPassword: seq(1) })).reason, "session_expired");
  // with the current password typed, the remove-then-set-up-again path works
  const known = fakeCognito();
  assert.deepEqual(await finishTotp(known.call, TOKEN, { newPassword: "New-Pass-1234567!", currentPassword: "Old-Pass-1234567!", unknownPassword: seq(1) }), { ok: true });
  assert.equal(known.calls[0].body.PreviousPassword, "Old-Pass-1234567!");
});

test("marks: set up vs replace is bound to the step-up token at start", () => {
  const enrol = startMark(TOKEN, "enrol");
  assert.equal(modeOf(TOKEN, enrol), "enrol");
  assert.equal(modeOf(TOKEN, startMark(TOKEN, "reset")), "reset");
  // the browser cannot flip the mode: the mark of the other mode needs the (httpOnly) token
  assert.equal(modeOf(TOKEN, enrol.replace(/^enrol\./, "reset.")), null);
  assert.equal(modeOf("another-step-up-token", enrol), null);
  for (const bad of [undefined, "", "enrol", "admin.x", "reset."]) assert.equal(modeOf(TOKEN, bad), null);
  assert.notEqual(stepMark(TOKEN, "start:enrol"), stepMark(TOKEN, "verified:enrol"));
});

test("wiring: a replace is audited at verify; finish is first set-up only and never re-reads the TOTP state", () => {
  const src = read("lib/securityRoutes.ts");
  const verify = src.slice(src.indexOf("export async function handleTotpVerify"), src.indexOf("export async function handleTotpFinish"));
  assert.match(verify, /modeOf\(g\.stepUp\.token, request\.cookies\.get\(START_COOKIE\)/);
  // the state check runs before VerifySoftwareToken, the reset row right after it
  assert.ok(verify.indexOf("readStatus(") < verify.indexOf("verifyTotp("));
  assert.match(verify, /recordSecurityEvent\(g\.stepUp\.token, "totp_reset", "ok", detail\)/);
  const finish = src.slice(src.indexOf("export async function handleTotpFinish"), src.indexOf("// ── POST /api/auth/security/password"));
  assert.doesNotMatch(finish, /readStatus\(/);
  assert.doesNotMatch(finish, /totp_reset/);
  assert.match(finish, /if \(!newPassword\) return json\(\{ ok: false, reason: "password_needed" \}\)/);
  const start = src.slice(src.indexOf("export async function handleTotpStart"), src.indexOf("export async function handleTotpVerify"));
  assert.match(start, /const mode: TotpMode = status\.totpEnabled \? "reset" : "enrol";/);
});

test("password change: wrong current password is refused clearly", async () => {
  const c = fakeCognito({ ChangePassword: err("NotAuthorizedException", "Incorrect username or password.") });
  const r = await changePassword(c.call, TOKEN, "old", "New-Pass-1234567!");
  assert.equal(r.reason, "current_password_wrong");
  assert.deepEqual(await changePassword(fakeCognito().call, TOKEN, "old", "new"), { ok: true });
});

test("remove: password replaced first (proves the current one), then the authenticator off", async () => {
  const c = fakeCognito();
  assert.deepEqual(await removeTotp(c.call, TOKEN, "Current-Pass-123!", seq(3)), { ok: true });
  assert.deepEqual(c.ops(), ["ChangePassword", "SetUserMFAPreference"]);
  assert.deepEqual(c.calls[0].body, { AccessToken: TOKEN, PreviousPassword: "Current-Pass-123!", ProposedPassword: "unknown-3" });
  assert.deepEqual(c.calls[1].body.SoftwareTokenMfaSettings, { Enabled: false, PreferredMfa: false });
});

test("remove: wrong password changes nothing; a failed switch-off puts the password back", async () => {
  const wrong = fakeCognito({ ChangePassword: err("NotAuthorizedException", "Incorrect username or password.") });
  assert.equal((await removeTotp(wrong.call, TOKEN, "bad", seq(1))).reason, "current_password_wrong");
  assert.deepEqual(wrong.ops(), ["ChangePassword"]);
  const c = fakeCognito({ SetUserMFAPreference: err("InternalErrorException") });
  const r = await removeTotp(c.call, TOKEN, "Current-Pass-123!", seq(4));
  assert.equal(r.rolledBack, true);
  assert.deepEqual(c.calls[2].body, { AccessToken: TOKEN, PreviousPassword: "unknown-4", ProposedPassword: "Current-Pass-123!" });
});

test("the unknown password has every character class and 64 characters", () => {
  const bytes = (n) => Uint8Array.from({ length: n }, (_, i) => (i * 37 + 11) % 256);
  const p = unknownPassword(bytes);
  assert.equal(p.length, 64);
  for (const re of [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/]) assert.match(p, re);
});

test("audit: refused codes and passwords have their own events; failures keep the step's event", () => {
  assert.deepEqual(auditOf({ ok: true }, "totp_enrolled"), { event: "totp_enrolled", outcome: "ok" });
  assert.deepEqual(auditOf({ ok: false, reason: "code_refused" }, "totp_enrolled"), { event: "totp_code_refused", outcome: "refused" });
  assert.deepEqual(auditOf({ ok: false, reason: "password_rules" }, "totp_enrolled"), { event: "password_refused", outcome: "refused" });
  assert.deepEqual(auditOf({ ok: false, reason: "current_password_wrong" }, "totp_removed"), { event: "password_refused", outcome: "refused" });
  assert.deepEqual(auditOf({ ok: false, reason: "failed", rolledBack: true }, "totp_enrolled"), { event: "totp_enrolled", outcome: "rolled_back" });
  assert.deepEqual(auditOf({ ok: false, reason: "failed" }, "totp_removed"), { event: "totp_removed", outcome: "failed" });
});

test("otpauth URI matches the staff-totp-enroll tool's format", () => {
  const uri = otpauthUri("staff@adventure.asia", "JBSWY3DPEHPK3PXP", totpIssuer("dev"));
  assert.equal(uri, "otpauth://totp/AA%20Staff%20(dev)%3Astaff%40adventure.asia?secret=JBSWY3DPEHPK3PXP"
    + "&issuer=AA+Staff+%28dev%29&algorithm=SHA1&digits=6&period=30");
  assert.equal(groupedKey("JBSWY3DPEHPK3PXP"), "JBSW Y3DP EHPK 3PXP");
});

test("QR drawing: a square matrix with a quiet zone, one square per dark module", () => {
  const uri = otpauthUri("staff@adventure.asia", "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", totpIssuer("dev"));
  const qr = qrDrawing(uri);
  assert.ok(qr.size >= 29 + 8, `size ${qr.size}`);
  assert.match(qr.path, /^(M\d+ \d+h1v1h-1z)+$/);
  // the top-left finder pattern starts right after the 4-module quiet zone
  assert.ok(qr.path.startsWith("M4 4h1v1h-1z"), qr.path.slice(0, 40));
  assert.equal(qrDrawing(uri).path, qr.path, "deterministic");
});

test("wiring: the step-up alone asks for the self-service scope, always with prompt=login", () => {
  const src = read("lib/cognito.ts");
  assert.match(src, /purpose === "security" \? `openid email profile \$\{SELF_SERVICE_SCOPE\}` : "openid email profile"/);
  assert.match(src, /if \(purpose === "security"\) params\.set\("prompt", "login"\)/);
  assert.match(src, /scopes\.includes\(SELF_SERVICE_SCOPE\) !== \(purpose === "security"\)/);
  const routes = read("lib/cognitoRoutes.ts");
  assert.match(routes, /if \(tokens\.purpose === "security"\) return completeSecurityStepUp\(tokens\)/);
  // the step-up never writes the everyday session cookies
  const stepUp = routes.slice(routes.indexOf("async function completeSecurityStepUp"), routes.indexOf("/** GET /api/auth/callback/<client>"));
  assert.doesNotMatch(stepUp, /setStaffSessionCookies/);
});

test("wiring: step-up cookies are httpOnly, SameSite=Strict and scoped to /api/auth/security", () => {
  const src = read("lib/cognitoSelfService.ts");
  assert.match(src, /export const SECURITY_PATH = "\/api\/auth\/security"/);
  assert.match(src, /httpOnly: true, secure: secure\(\), sameSite: "strict" as const, path: SECURITY_PATH/);
  assert.match(src, /scopes\.includes\("aws\.cognito\.signin\.user\.admin"\)/);
});

test("wiring: every write route checks same origin first and nothing secret is logged", () => {
  const src = read("lib/securityRoutes.ts");
  assert.match(src, /if \(isCrossSiteWrite\(request\)\) return \{ ok: false, response: json\(\{ ok: false, reason: "cross_site" \}, 403\) \}/);
  for (const handler of ["handleTotpStart", "handleTotpVerify", "handleTotpFinish", "handlePassword", "handleTotpRemove"]) {
    const body = src.slice(src.indexOf(`export async function ${handler}`));
    assert.match(body.slice(0, 200), /const g = await guardWrite\(request\);/, handler);
  }
  assert.doesNotMatch(src, /console\.\w+\([^)]*(password|code|secret|setupKey)/i);
  for (const r of ["start", "status", "totp/start", "totp/verify", "totp/finish", "totp/remove", "password", "end"]) {
    assert.ok(existsSync(join(FRONTEND, `app/api/auth/security/${r}/route.ts`)), r);
  }
});

test("links: the account menu and the mfa_required notice open the Security page", () => {
  assert.match(read("app/_kit/Topbar.tsx"), /window\.location\.assign\("\/security"\)/);
  assert.match(read("app/login/LoginForm.tsx"), /initialError === "errMfaRequired"[\s\S]{0,200}href="\/security"/);
});
