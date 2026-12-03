// frontend/lib/securityRoutes.ts
// AA-1366 (root ADR 0006d) — the handlers behind /api/auth/security/* (the route files are one-liners). Rules:
//   - every write is same-origin only (lib/sameOrigin.ts) and needs the step-up cookie (a fresh sign-in with the
//     self-service scope, lib/cognitoSelfService.ts); the CIS API must know the person and allow the change (the Dev
//     E2E test accounts and the Preview session may look, never change);
//   - the Cognito steps and their invariant live in lib/securityFlows.ts;
//   - one audit row per change, refused codes and refused passwords included (POST /auth/staff-security);
//   - business refusals (wrong code, wrong password, rules) answer 200 { ok: false, reason } so the page shows a clear
//     message without a console error; 401 = no step-up session, 403 = cross-site or not allowed here.
//   - passwords, codes and the setup key are never logged and never sent to the CIS API.
import "server-only";
import { createHash } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";
import { isCrossSiteWrite } from "./sameOrigin";
import { revokeRefreshToken } from "./cognito";
import {
  SECURITY_PATH, checkStaff, clearSecurityCookies, cognitoUserApi, readStepUp, recordSecurityEvent,
  type StepUp,
} from "./cognitoSelfService";
import {
  CognitoApiError, auditOf, changePassword, finishTotp, normaliseCode, readStatus, reasonOf, removeTotp, startTotp,
  unknownPassword, verifyTotp, type FlowResult, type SecurityEvent,
} from "./securityFlows";
import { groupedKey, otpauthUri, qrDrawing, totpIssuer } from "./securityQr";

const VERIFIED_COOKIE = "cis_sec_vf";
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

function verifiedMark(token: string): string {
  return createHash("sha256").update(token).digest("hex").slice(0, 32);
}

/** The JSON object of a request body read by the route file (anything else is an empty object). */
export function asObject(data: unknown): Record<string, unknown> {
  return data && typeof data === "object" && !Array.isArray(data) ? (data as Record<string, unknown>) : {};
}

function field(data: Record<string, unknown>, key: string): string {
  const v = data[key];
  return typeof v === "string" && v.length <= MAX_FIELD ? v : "";
}

type Guarded = { ok: true; stepUp: StepUp } | { ok: false; response: NextResponse };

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
  return { ok: true, stepUp };
}

/** Writes the audit row of a finished step and answers the page. */
async function answer(stepUp: StepUp, result: FlowResult, event: SecurityEvent, step: string): Promise<NextResponse> {
  const audit = auditOf(result, event);
  const detail: Record<string, string> = { step };
  if (!result.ok) {
    detail.reason = result.reason;
    if (result.cognitoError) detail.cognito_error = result.cognitoError;
  }
  const recorded = await recordSecurityEvent(stepUp.token, audit.event, audit.outcome, detail);
  const out = result.ok
    ? { ok: true, recorded }
    : { ok: false, reason: result.reason, message: result.message ?? null, rolledBack: result.rolledBack ?? null, recorded };
  return json(out);
}

// ── GET /api/auth/security/status ─────────────────────────────────────────────────────────────────────────────────
export async function handleStatus(request: NextRequest): Promise<NextResponse> {
  const stepUp = readStepUp(request);
  if (!stepUp) return json({ kind: "signin_needed" });
  const who = await checkStaff(stepUp.token);
  if (!who.ok) {
    if (who.status === 0 || who.status >= 500) return json({ kind: "unavailable" });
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
    });
  } catch (e) {
    if (reasonOf(e) === "session_expired") {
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
    const res = json({ ok: true, setupKey: groupedKey(secret), otpauthUri: uri, qr: qrDrawing(uri), replaces: status.totpEnabled });
    res.cookies.set(VERIFIED_COOKIE, "", { path: SECURITY_PATH, maxAge: 0 });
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
  const result = await verifyTotp(cognitoUserApi, g.stepUp.token, code);
  if (!result.ok) return answer(g.stepUp, result, "totp_code_refused", "verify");
  // Verified: nothing is switched on yet. The finish step needs this mark (same step-up session, ~minutes).
  const res = json({ ok: true });
  const maxAge = Math.max(0, Math.floor(g.stepUp.exp - Date.now() / 1000));
  res.cookies.set(VERIFIED_COOKIE, verifiedMark(g.stepUp.token), {
    httpOnly: true, secure: process.env.NODE_ENV === "production", sameSite: "strict", path: SECURITY_PATH, maxAge,
  });
  return res;
}

// ── POST /api/auth/security/totp/finish { newPassword?, currentPassword? } ────────────────────────────────────────
export async function handleTotpFinish(request: NextRequest, data: Record<string, unknown>): Promise<NextResponse> {
  const g = await guardWrite(request);
  if (!g.ok) return g.response;
  if (request.cookies.get(VERIFIED_COOKIE)?.value !== verifiedMark(g.stepUp.token)) {
    return json({ ok: false, reason: "verify_first" });
  }
  let hadTotp: boolean;
  try {
    hadTotp = (await readStatus(cognitoUserApi, g.stepUp.token)).totpEnabled;
  } catch (e) {
    return json({ ok: false, reason: reasonOf(e) });
  }
  const newPassword = field(data, "newPassword");
  if (!hadTotp && !newPassword) return json({ ok: false, reason: "password_needed" });
  const result = await finishTotp(cognitoUserApi, g.stepUp.token, {
    hadTotp, newPassword, currentPassword: field(data, "currentPassword") || undefined, unknownPassword: unknown,
  });
  const res = await answer(g.stepUp, result, hadTotp ? "totp_reset" : "totp_enrolled", "finish");
  if (result.ok) res.cookies.set(VERIFIED_COOKIE, "", { path: SECURITY_PATH, maxAge: 0 });
  return res;
}

// ── POST /api/auth/security/password { currentPassword, newPassword } ─────────────────────────────────────────────
export async function handlePassword(request: NextRequest, data: Record<string, unknown>): Promise<NextResponse> {
  const g = await guardWrite(request);
  if (!g.ok) return g.response;
  const current = field(data, "currentPassword");
  const next = field(data, "newPassword");
  if (!current || !next) return json({ ok: false, reason: "password_needed" });
  try {
    // A password without an authenticator would sign in on its own: set the password in the authenticator step.
    if (!(await readStatus(cognitoUserApi, g.stepUp.token)).totpEnabled) return json({ ok: false, reason: "needs_totp_first" });
  } catch (e) {
    return json({ ok: false, reason: reasonOf(e) });
  }
  const result = await changePassword(cognitoUserApi, g.stepUp.token, current, next);
  return answer(g.stepUp, result, "password_changed", "password");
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
/** Ends the step-up session: revokes its refresh token (and with it the access token) and clears the cookies. */
export async function handleEnd(request: NextRequest, rt: string | undefined): Promise<NextResponse> {
  if (isCrossSiteWrite(request)) return json({ ok: false, reason: "cross_site" }, 403);
  const stepUp = readStepUp(request);
  if (rt) await revokeRefreshToken("cis-admin", rt);
  const res = json({ ok: true, hadSession: !!stepUp });
  clearSecurityCookies(res);
  res.cookies.set(VERIFIED_COOKIE, "", { path: SECURITY_PATH, maxAge: 0 });
  return res;
}
