// frontend/lib/securityRoutes.ts
// AA-1366 (root ADR 0006d) — the handlers behind /api/auth/security/* (the route files are one-liners). Rules:
//   - every write is same-origin only (lib/sameOrigin.ts) and needs the step-up cookie (a fresh sign-in with the
//     self-service scope, lib/cognitoSelfService.ts); the CIS API must know the person and allow the change (the Dev
//     E2E test accounts and the Preview session may look, never change);
//   - the Cognito steps and their invariant live in lib/securityFlows.ts;
//   - one audit row per change, refused codes and refused passwords included (POST /auth/staff-security);
//   - business refusals (wrong code, wrong password, rules) answer 200 { ok: false, reason } so the page shows a clear
//     message without a console error; 401 = no step-up session, 403 = cross-site or not allowed here.
//   - passwords, codes and the setup key are never logged and never sent to the CIS API;
//   - set up vs replace is decided ONCE, at totp/start, from the status before anything changed, and carried in an
//     httpOnly mark bound to the step-up token by an HMAC with a server-only key (cis_sec_st, then cis_sec_vf). Later steps never re-read it from Cognito:
//     VerifySoftwareToken itself changes the TOTP state. A replace is complete (and audited) at verify, because
//     Cognito drops the old authenticator the moment the new code is verified; only a first set-up has a finish step.
import "server-only";
import { NextRequest, NextResponse } from "next/server";
import { isCrossSiteWrite } from "./sameOrigin";
import {
  SECURITY_PATH, checkStaff, clearSecurityCookies, cognitoUserApi, readStepUp, recordSecurityEvent, revokeSealedRefresh,
  revokeStepUp, securityKey, type StepUp,
} from "./cognitoSelfService";
import { KEY_LABELS } from "./securitySeal";
import {
  CognitoApiError, auditDetail, auditOf, changePassword, finishTotp, normaliseCode, readStatus, reapplyTotp, reasonOf, removeTotp,
  startTotp, unknownPassword, verifyTotp, type FlowResult, type SecurityEvent,
} from "./securityFlows";
import { groupedKey, otpauthUri, qrDrawing, totpIssuer } from "./securityQr";
import { hasMark, modeOf, startMark, stepMark, type TotpMode } from "./securityMarks";
import { refusedRules, type PasswordPolicy } from "./passwordRules";

const START_COOKIE = "cis_sec_st"; // "<mode>.<mark>": the mode chosen at totp/start
const VERIFIED_COOKIE = "cis_sec_vf"; // <mark>: a first set-up whose code was verified (finish may run)
const MAX_FIELD = 256; // technical-constant: Cognito's own maximum password length
// The name the authenticator app shows ("AA Staff (dev)"); optional override, like the other public identifiers.
const TOTP_ENV = (process.env.STAFF_TOTP_ISSUER_ENV ?? "").trim() || "dev";

function json(body: unknown, status = 200): NextResponse {
  const res = NextResponse.json(body, { status });
  res.headers.set("Cache-Control", "no-store");
  return res;
}

const randomBytes = (n: number) => crypto.getRandomValues(new Uint8Array(n));
const unknown = () => unknownPassword(randomBytes);

const VERIFIED_LABEL = "verified:enrol";
const markKey = () => securityKey(KEY_LABELS.securityMark);

function markCookie(res: NextResponse, name: string, value: string, stepUp: StepUp): void {
  const maxAge = Math.max(0, Math.floor(stepUp.exp - Date.now() / 1000));
  res.cookies.set(name, value, {
    httpOnly: true, secure: process.env.NODE_ENV === "production", sameSite: "strict", path: SECURITY_PATH, maxAge,
  });
}

function clearMarks(res: NextResponse): void {
  for (const name of [START_COOKIE, VERIFIED_COOKIE]) res.cookies.set(name, "", { path: SECURITY_PATH, maxAge: 0 });
}

/** The JSON object of a request body read by the route file (anything else is an empty object). */
export function asObject(data: unknown): Record<string, unknown> {
  return data && typeof data === "object" && !Array.isArray(data) ? (data as Record<string, unknown>) : {};
}

function field(data: Record<string, unknown>, key: string): string {
  const v = data[key];
  return typeof v === "string" && v.length <= MAX_FIELD ? v : "";
}

type Guarded = { ok: true; stepUp: StepUp; policy: PasswordPolicy | null } | { ok: false; response: NextResponse };

/** Same-origin + live step-up + the CIS API allows this person to change their settings here. */
async function guardWrite(request: NextRequest): Promise<Guarded> {
  if (isCrossSiteWrite(request)) return { ok: false, response: json({ ok: false, reason: "cross_site" }, 403) };
  const stepUp = readStepUp(request);
  if (!stepUp) return { ok: false, response: json({ ok: false, reason: "signin_needed" }, 401) };
  const who = await checkStaff(stepUp.token);
  if (!who.ok) {
    const reason = who.status === 0 || who.status >= 500 ? "backend" : "signin_needed";
    return { ok: false, response: json({ ok: false, reason }, reason === "backend" ? 503 : 401) };
  }
  if (!who.allowed) return { ok: false, response: json({ ok: false, reason: who.reason ?? "not_allowed" }, 403) };
  return { ok: true, stepUp, policy: who.passwordPolicy };
}

/**
 * S304 follow-up: the rules a refused new password broke (`failedRules`), so the page lists each one next to the
 * field instead of one generic sentence. Empty for any other answer.
 */
function failedRulesOf(result: FlowResult, policy: PasswordPolicy | null, password: string): Record<string, unknown> {
  if (result.ok || result.reason !== "password_rules") return {};
  return { failedRules: refusedRules(policy, password, result.message, result.cognitoError) };
}

/** Writes the audit row of a finished step and answers the page (`extra` joins a refusal's answer). */
async function answer(
  stepUp: StepUp, result: FlowResult, event: SecurityEvent, step: string, extra: Record<string, unknown> = {},
): Promise<NextResponse> {
  const audit = auditOf(result, event);
  const detail = result.ok ? auditDetail(step) : auditDetail(step, result.reason, result.cognitoError);
  const recorded = await recordSecurityEvent(stepUp.token, audit.event, audit.outcome, detail);
  const out = result.ok
    ? { ok: true, recorded }
    : { ok: false, reason: result.reason, message: result.message ?? null, rolledBack: result.rolledBack ?? null, recorded, ...extra };
  return json(out);
}

// ── GET /api/auth/security/status ─────────────────────────────────────────────────────────────────────────────────
export async function handleStatus(request: NextRequest): Promise<NextResponse> {
  const stepUp = readStepUp(request);
  if (!stepUp) {
    // The access token expired (or the tab was closed and reopened): revoke the refresh token the session left behind,
    // instead of letting it stay valid in Cognito for the rest of its 12 h.
    const res = json({ kind: "signin_needed" });
    if (await revokeStepUp(request)) {
      clearSecurityCookies(res);
      clearMarks(res);
    }
    return res;
  }
  const who = await checkStaff(stepUp.token);
  if (!who.ok) {
    if (who.status === 0 || who.status >= 500) return json({ kind: "unavailable" });
    await revokeStepUp(request);
    const res = json({ kind: "signin_needed" });
    clearSecurityCookies(res);
    return res;
  }
  try {
    const status = await readStatus(cognitoUserApi, stepUp.token);
    return json({
      kind: "ready",
      email: status.email ?? who.email,
      name: who.name,
      totpEnabled: status.totpEnabled,
      totpPreferred: status.totpPreferred,
      signedInWith: stepUp.amr,
      expiresAt: stepUp.exp,
      allowed: who.allowed,
      reason: who.reason,
      passwordPolicy: who.passwordPolicy,
    });
  } catch (e) {
    if (reasonOf(e) === "session_expired") {
      await revokeStepUp(request);
      const res = json({ kind: "signin_needed" });
      clearSecurityCookies(res);
      return res;
    }
    console.warn(`[security] status: Cognito GetUser failed (${e instanceof CognitoApiError ? e.type : "error"})`);
    return json({ kind: "unavailable" });
  }
}

// ── POST /api/auth/security/totp/start ────────────────────────────────────────────────────────────────────────────
export async function handleTotpStart(request: NextRequest): Promise<NextResponse> {
  const g = await guardWrite(request);
  if (!g.ok) return g.response;
  try {
    const status = await readStatus(cognitoUserApi, g.stepUp.token);
    const secret = await startTotp(cognitoUserApi, g.stepUp.token);
    const uri = otpauthUri(status.email ?? g.stepUp.sub, secret, totpIssuer(TOTP_ENV));
    const mode: TotpMode = status.totpEnabled ? "reset" : "enrol";
    const key = markKey();
    if (!key) return json({ ok: false, reason: "failed" });
    const res = json({ ok: true, setupKey: groupedKey(secret), otpauthUri: uri, qr: qrDrawing(uri), replaces: mode === "reset" });
    clearMarks(res);
    markCookie(res, START_COOKIE, startMark(key, g.stepUp.token, mode), g.stepUp);
    return res;
  } catch (e) {
    console.warn(`[security] totp start failed (${e instanceof CognitoApiError ? e.type : "error"})`);
    return json({ ok: false, reason: reasonOf(e) });
  }
}

// ── POST /api/auth/security/totp/verify { code } ──────────────────────────────────────────────────────────────────
export async function handleTotpVerify(request: NextRequest, data: Record<string, unknown>): Promise<NextResponse> {
  const g = await guardWrite(request);
  if (!g.ok) return g.response;
  const code = normaliseCode(data.code);
  if (!code) return json({ ok: false, reason: "code_format" });
  const key = markKey();
  const mode = modeOf(key, g.stepUp.token, request.cookies.get(START_COOKIE)?.value);
  if (!mode) return json({ ok: false, reason: "start_again" });
  try {
    // Read BEFORE the code is verified (verifying changes the state): another window may have changed it since start.
    if ((await readStatus(cognitoUserApi, g.stepUp.token)).totpEnabled !== (mode === "reset")) {
      const res = json({ ok: false, reason: "state_changed" });
      clearMarks(res);
      return res;
    }
  } catch (e) {
    return json({ ok: false, reason: reasonOf(e) });
  }
  const result = await verifyTotp(cognitoUserApi, g.stepUp.token, code);
  if (!result.ok) return answer(g.stepUp, result, "totp_code_refused", "verify");
  if (mode === "reset") return finishReset(g.stepUp);
  // First set-up: nothing is switched on yet. The finish step needs this mark (same step-up session, ~minutes).
  const res = json({ ok: true, done: false });
  clearMarks(res);
  if (key) markCookie(res, VERIFIED_COOKIE, stepMark(key, g.stepUp.token, VERIFIED_LABEL), g.stepUp);
  return res;
}

/** A replace whose code was verified: the new authenticator already replaced the old one, so record it now. */
async function finishReset(stepUp: StepUp): Promise<NextResponse> {
  const reapplied = await reapplyTotp(cognitoUserApi, stepUp.token);
  const detail = reapplied.ok ? auditDetail("verify") : auditDetail("verify", "preference_reapply_failed", reapplied.cognitoError);
  if (!reapplied.ok) {
    console.warn(`[security] totp reset: the setting was not re-applied (${reapplied.cognitoError ?? reapplied.reason})`);
  }
  const recorded = await recordSecurityEvent(stepUp.token, "totp_reset", "ok", detail);
  const res = json({ ok: true, done: true, recorded });
  clearMarks(res);
  return res;
}

// ── POST /api/auth/security/totp/finish { newPassword, currentPassword? } — first set-up only ─────────────────────
export async function handleTotpFinish(request: NextRequest, data: Record<string, unknown>): Promise<NextResponse> {
  const g = await guardWrite(request);
  if (!g.ok) return g.response;
  // Only a verified FIRST set-up carries this mark (a replace finished at verify), so the password the person typed
  // is always set here, never silently skipped.
  if (!hasMark(markKey(), g.stepUp.token, VERIFIED_LABEL, request.cookies.get(VERIFIED_COOKIE)?.value)) {
    return json({ ok: false, reason: "verify_first" });
  }
  const newPassword = field(data, "newPassword");
  if (!newPassword) return json({ ok: false, reason: "password_needed" });
  const currentPassword = field(data, "currentPassword");
  if (currentPassword && currentPassword === newPassword) return json({ ok: false, reason: "password_same" });
  const result = await finishTotp(cognitoUserApi, g.stepUp.token, {
    newPassword, currentPassword: currentPassword || undefined, unknownPassword: unknown,
  });
  const res = await answer(g.stepUp, result, "totp_enrolled", "finish", failedRulesOf(result, g.policy, newPassword));
  if (result.ok) clearMarks(res);
  return res;
}

// ── POST /api/auth/security/password { currentPassword, newPassword } ─────────────────────────────────────────────
export async function handlePassword(request: NextRequest, data: Record<string, unknown>): Promise<NextResponse> {
  const g = await guardWrite(request);
  if (!g.ok) return g.response;
  const current = field(data, "currentPassword");
  const next = field(data, "newPassword");
  if (!current || !next) return json({ ok: false, reason: "password_needed" });
  // Nothing to change (and nothing to audit): the page says so next to the new password.
  if (current === next) return json({ ok: false, reason: "password_same" });
  try {
    // A password without an authenticator would sign in on its own: set the password in the authenticator step.
    if (!(await readStatus(cognitoUserApi, g.stepUp.token)).totpEnabled) return json({ ok: false, reason: "needs_totp_first" });
  } catch (e) {
    return json({ ok: false, reason: reasonOf(e) });
  }
  const result = await changePassword(cognitoUserApi, g.stepUp.token, current, next);
  return answer(g.stepUp, result, "password_changed", "password", failedRulesOf(result, g.policy, next));
}

// ── POST /api/auth/security/totp/remove { currentPassword, confirm: true } ────────────────────────────────────────
export async function handleTotpRemove(request: NextRequest, data: Record<string, unknown>): Promise<NextResponse> {
  const g = await guardWrite(request);
  if (!g.ok) return g.response;
  const current = field(data, "currentPassword");
  if (data.confirm !== true) return json({ ok: false, reason: "confirm_needed" });
  if (!current) return json({ ok: false, reason: "password_needed" });
  try {
    if (!(await readStatus(cognitoUserApi, g.stepUp.token)).totpEnabled) return json({ ok: false, reason: "nothing_to_remove" });
  } catch (e) {
    return json({ ok: false, reason: reasonOf(e) });
  }
  const result = await removeTotp(cognitoUserApi, g.stepUp.token, current, unknown);
  return answer(g.stepUp, result, "totp_removed", "remove");
}

// ── POST /api/auth/security/end ───────────────────────────────────────────────────────────────────────────────────
/**
 * Ends the step-up session: revokes its refresh token (and with it the access token) and clears the cookies. Works
 * after the access token expired too: the sealed refresh-token cookie lives as long as the refresh token.
 */
export async function handleEnd(request: NextRequest, sealedRt: string | undefined): Promise<NextResponse> {
  if (isCrossSiteWrite(request)) return json({ ok: false, reason: "cross_site" }, 403);
  const stepUp = readStepUp(request);
  await revokeSealedRefresh(sealedRt);
  const res = json({ ok: true, hadSession: !!stepUp });
  clearSecurityCookies(res);
  clearMarks(res);
  return res;
}
