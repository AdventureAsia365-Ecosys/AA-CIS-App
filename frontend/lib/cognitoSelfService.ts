// frontend/lib/cognitoSelfService.ts
// AA-1366 (root ADR 0006d) — server-only wiring of the self-service Security page:
//   - the Amazon Cognito user API (GetUser, AssociateSoftwareToken, VerifySoftwareToken, SetUserMFAPreference,
//     ChangePassword) over HTTPS with the person's own step-up access token. These operations are authorised by the
//     token alone (no SigV4, no AWS credential in the frontend task);
//   - the step-up session: two httpOnly cookies scoped to /api/auth/security (the access token, and the refresh token
//     kept only to revoke the session at the end). They never reach a page, the generic /api/admin proxy or the CIS
//     API's ordinary routes; the everyday session (cis_admin_token) keeps the openid/email/profile scopes only.
//   - the CIS API side (POST /auth/staff-security): who is this, may they change it here, and one audit row per change.
import "server-only";
import type { NextRequest, NextResponse } from "next/server";
import { CognitoApiError, type CognitoCall, type SecurityEvent, type SecurityOutcome } from "./securityFlows";
import { WORKFORCE_ISSUER, staffClient, type StaffTokens } from "./cognito";
import { decodeJwtPayload } from "./staffSession";

const API_URL = process.env.API_URL ?? "https://api-cis.lumiguides.it.com";

/** The issuer's origin is the regional Cognito user API endpoint (https://cognito-idp.<region>.amazonaws.com). */
function cognitoEndpoint(): string {
  return new URL(WORKFORCE_ISSUER).origin + "/";
}

/** The Cognito user API call used by lib/securityFlows.ts. Never logs a body (passwords, codes, secrets). */
export const cognitoUserApi: CognitoCall = async (operation, body) => {
  let res: Response;
  try {
    res = await fetch(cognitoEndpoint(), {
      method: "POST",
      headers: {
        "Content-Type": "application/x-amz-json-1.1",
        "X-Amz-Target": `AWSCognitoIdentityProviderService.${operation}`,
      },
      body: JSON.stringify(body),
      cache: "no-store",
      signal: AbortSignal.timeout(8000),
    });
  } catch {
    throw new CognitoApiError("Unreachable", "Cognito did not answer", 0);
  }
  const data = (await res.json().catch(() => ({}))) as Record<string, unknown>;
  if (!res.ok) {
    const type = typeof data.__type === "string" ? data.__type : `Http${res.status}`;
    const message = typeof data.message === "string" ? data.message : typeof data.Message === "string" ? data.Message : "";
    throw new CognitoApiError(type, message, res.status);
  }
  return data;
};

// ── Step-up session cookies ────────────────────────────────────────────────────────────────────────────────────────
export const SECURITY_PATH = "/api/auth/security";
export const SECURITY_AT_COOKIE = "cis_sec_at";
export const SECURITY_RT_COOKIE = "cis_sec_rt";
/** The page the step-up sign-in returns to. */
export const SECURITY_PAGE = "/security";

function secure(): boolean {
  return process.env.NODE_ENV === "production";
}

/** Stores the step-up tokens for as long as the access token lives (the client's access-token validity, Terraform). */
export function setSecurityCookies(response: NextResponse, tokens: StaffTokens): void {
  const exp = Number(decodeJwtPayload(tokens.accessToken)?.exp ?? 0);
  const maxAge = Math.max(0, Math.floor(exp - Date.now() / 1000));
  const opts = { httpOnly: true, secure: secure(), sameSite: "strict" as const, path: SECURITY_PATH, maxAge };
  response.cookies.set(SECURITY_AT_COOKIE, tokens.accessToken, opts);
  if (tokens.refreshToken) response.cookies.set(SECURITY_RT_COOKIE, tokens.refreshToken, opts);
}

export function clearSecurityCookies(response: NextResponse): void {
  for (const name of [SECURITY_AT_COOKIE, SECURITY_RT_COOKIE]) response.cookies.set(name, "", { path: SECURITY_PATH, maxAge: 0 });
}

export interface StepUp {
  token: string;
  refreshToken: string | null;
  sub: string;
  exp: number;
  amr: string[];
}

/** The step-up access token of this request when it is a live cis-admin access token with the self-service scope. */
export function readStepUp(request: NextRequest): StepUp | null {
  const token = request.cookies.get(SECURITY_AT_COOKIE)?.value;
  if (!token) return null;
  const claims = decodeJwtPayload(token);
  if (!claims || claims.token_use !== "access" || claims.iss !== WORKFORCE_ISSUER) return null;
  if (claims.client_id !== staffClient("cis-admin").clientId) return null;
  const scopes = typeof claims.scope === "string" ? claims.scope.split(" ") : [];
  if (!scopes.includes("aws.cognito.signin.user.admin")) return null;
  const exp = Number(claims.exp ?? 0);
  if (!Number.isFinite(exp) || exp <= Date.now() / 1000 + 5) return null;
  const amr = Array.isArray(claims.amr) ? claims.amr.filter((v: unknown): v is string => typeof v === "string")
    : typeof claims.amr === "string" ? [claims.amr] : [];
  return { token, refreshToken: request.cookies.get(SECURITY_RT_COOKIE)?.value ?? null, sub: String(claims.sub ?? ""), exp, amr };
}

// ── CIS API: POST /auth/staff-security ─────────────────────────────────────────────────────────────────────────────
export type { SecurityEvent, SecurityOutcome } from "./securityFlows";

export type SecurityCheck =
  | { ok: true; adminId: string; email: string | null; name: string | null; allowed: boolean; reason: string | null }
  | { ok: false; status: number; detail?: string };

async function postSecurity(body: Record<string, unknown>): Promise<Response> {
  return fetch(`${API_URL}/auth/staff-security`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
    signal: AbortSignal.timeout(4000),
  });
}

/** Who the step-up token belongs to in CIS, and whether they may change their sign-in settings here. */
export async function checkStaff(token: string): Promise<SecurityCheck> {
  try {
    const res = await postSecurity({ token, event: "check" });
    const data = (await res.json().catch(() => ({}))) as Record<string, unknown>;
    if (!res.ok) return { ok: false, status: res.status, detail: typeof data.detail === "string" ? data.detail : undefined };
    return {
      ok: true,
      adminId: String(data.admin_id ?? ""),
      email: typeof data.email === "string" ? data.email : null,
      name: typeof data.display_name === "string" ? data.display_name : null,
      allowed: data.allowed === true,
      reason: typeof data.reason === "string" ? data.reason : null,
    };
  } catch {
    return { ok: false, status: 0 };
  }
}

/**
 * One audit row (acp_shared.audit_log, action staff.security.<event>). Answers false when it could not be written;
 * the caller logs that loudly. `detail` carries only short labels (step, reason, Cognito exception name): never a
 * password, a code or a setup key.
 */
export async function recordSecurityEvent(
  token: string, event: SecurityEvent, outcome: SecurityOutcome, detail?: Record<string, string>,
): Promise<boolean> {
  try {
    const res = await postSecurity({ token, event, outcome, detail: detail ?? {} });
    if (!res.ok) console.error(`[security] audit row refused: event=${event} outcome=${outcome} status=${res.status}`);
    return res.ok;
  } catch {
    console.error(`[security] audit row not written: event=${event} outcome=${outcome} (CIS API unreachable)`);
    return false;
  }
}
