// frontend/lib/cognitoSelfService.ts
// AA-1366 (root ADR 0006d) — server-only wiring of the self-service Security page:
//   - the Amazon Cognito user API (GetUser, AssociateSoftwareToken, VerifySoftwareToken, SetUserMFAPreference,
//     ChangePassword) over HTTPS with the person's own step-up access token. These operations are authorised by the
//     token alone (no SigV4, no AWS credential in the frontend task);
//   - the step-up session: two httpOnly cookies scoped to /api/auth/security (the access token, and the refresh token
//     kept only to revoke the session at the end). Both are SEALED (AES-256-GCM, lib/securitySeal.ts) with a key
//     derived from the cis-admin client secret: the person (or malware in their browser profile) holds an opaque value,
//     never a bearer token it could replay against Cognito directly. They never reach a page, the generic /api/admin
//     proxy or the CIS API's ordinary routes; the everyday session (cis_admin_token) keeps openid/email/profile only;
//   - the CIS API side (POST /auth/staff-security): who is this, may they change it here, and one audit row per change.
//     Each call carries X-Staff-Security-Proof (HMAC with a key derived from ADMIN_SECRET over a timestamp and the
//     body), so only this server, not a person holding a step-up token, can write staff.security.* rows.
import "server-only";
import type { NextRequest, NextResponse } from "next/server";
import { CognitoApiError, type CognitoCall, type SecurityEvent, type SecurityOutcome } from "./securityFlows";
import { WORKFORCE_ISSUER, revokeRefreshToken, staffClient, type StaffTokens } from "./cognito";
import { decodeJwtPayload, type StaffTokenClaims } from "./staffSession";
import { KEY_LABELS, bffProof, deriveKey, seal, unseal } from "./securitySeal";
import { parsePasswordPolicy, type PasswordPolicy } from "./passwordRules";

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

/** The key of a Security-page use (cookie seal, step marks), derived from the cis-admin client secret; null if unset. */
export function securityKey(label: string): Buffer | null {
  return deriveKey(staffClient("cis-admin").secret(), label);
}

const cookieKey = () => securityKey(KEY_LABELS.securityCookie);

/**
 * Stores the sealed step-up tokens. The access token's cookie lives as long as the token (the client's access-token
 * validity, Terraform, 15 min). The refresh token's cookie lives as long as the refresh token can (the client's refresh
 * validity, 12 h): it is never used to refresh, only kept so that "Done", or the next status read after the access
 * token expired, can revoke it in Cognito instead of leaving it valid for hours.
 */
export function setSecurityCookies(response: NextResponse, tokens: StaffTokens): void {
  const key = cookieKey();
  if (!key) throw new Error("security cookie key not configured");
  const exp = Number(decodeJwtPayload(tokens.accessToken)?.exp ?? 0);
  const base = { httpOnly: true, secure: secure(), sameSite: "strict" as const, path: SECURITY_PATH };
  response.cookies.set(SECURITY_AT_COOKIE, seal(key, tokens.accessToken, SECURITY_AT_COOKIE),
    { ...base, maxAge: Math.max(0, Math.floor(exp - Date.now() / 1000)) });
  if (tokens.refreshToken) {
    response.cookies.set(SECURITY_RT_COOKIE, seal(key, tokens.refreshToken, SECURITY_RT_COOKIE),
      { ...base, maxAge: staffClient("cis-admin").refreshTtlS });
  }
}

export function clearSecurityCookies(response: NextResponse): void {
  for (const name of [SECURITY_AT_COOKIE, SECURITY_RT_COOKIE]) response.cookies.set(name, "", { path: SECURITY_PATH, maxAge: 0 });
}

/** The step-up refresh token of this request (unsealed), or null. */
export function readStepUpRefresh(request: NextRequest): string | null {
  return unseal(cookieKey(), request.cookies.get(SECURITY_RT_COOKIE)?.value, SECURITY_RT_COOKIE);
}

/** Revokes the step-up refresh token of this request, if there is one (best effort). Answers whether one was there. */
export async function revokeStepUp(request: NextRequest): Promise<boolean> {
  return revokeSealedRefresh(request.cookies.get(SECURITY_RT_COOKIE)?.value);
}

/** Revokes the refresh token sealed in a cis_sec_rt cookie value (best effort). Answers whether one was there. */
export async function revokeSealedRefresh(sealed: string | undefined): Promise<boolean> {
  const rt = unseal(cookieKey(), sealed, SECURITY_RT_COOKIE);
  if (!rt) return false;
  if (!(await revokeRefreshToken("cis-admin", rt))) console.warn("[security] step-up refresh token: revoke not confirmed");
  return true;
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
  const token = unseal(cookieKey(), request.cookies.get(SECURITY_AT_COOKIE)?.value, SECURITY_AT_COOKIE);
  if (!token) return null;
  const claims = decodeJwtPayload(token);
  if (!claims || !isStepUpAccessToken(claims)) return null;
  const exp = Number(claims.exp ?? 0);
  if (!Number.isFinite(exp) || exp <= Date.now() / 1000 + 5) return null;
  return { token, refreshToken: readStepUpRefresh(request), sub: String(claims.sub ?? ""), exp, amr: amrOf(claims.amr) };
}

/** A cis-admin access token of our issuer that carries the self-service scope. */
function isStepUpAccessToken(claims: StaffTokenClaims): boolean {
  if (claims.token_use !== "access" || claims.iss !== WORKFORCE_ISSUER) return false;
  if (claims.client_id !== staffClient("cis-admin").clientId) return false;
  const scopes = typeof claims.scope === "string" ? claims.scope.split(" ") : [];
  return scopes.includes("aws.cognito.signin.user.admin");
}

/** The sign-in factors of a token's amr claim (a list, or one string). */
function amrOf(amr: unknown): string[] {
  if (Array.isArray(amr)) return amr.filter((v: unknown): v is string => typeof v === "string");
  return typeof amr === "string" ? [amr] : [];
}

// ── CIS API: POST /auth/staff-security ─────────────────────────────────────────────────────────────────────────────
export type { SecurityEvent, SecurityOutcome } from "./securityFlows";

export type SecurityCheck =
  | {
      ok: true; adminId: string; email: string | null; name: string | null; allowed: boolean; reason: string | null;
      /** The WORKFORCE pool's password rules (CIS API, read from Cognito), or null when they could not be read. */
      passwordPolicy: PasswordPolicy | null;
    }
  | { ok: false; status: number; detail?: string };

/** Thrown when ADMIN_SECRET is not set: the BFF cannot prove itself to the CIS API (treated as "CIS did not answer"). */
class ProofNotConfigured extends Error {}

/**
 * POST /auth/staff-security with the BFF proof. The CIS API refuses a call without it, so a person who holds a step-up
 * token (or any token) cannot post their own staff.security.* rows; the proof key never leaves this server.
 */
async function postSecurity(body: Record<string, unknown>): Promise<Response> {
  const key = deriveKey(process.env.ADMIN_SECRET, KEY_LABELS.bffProof);
  if (!key) throw new ProofNotConfigured("ADMIN_SECRET not set");
  const text = JSON.stringify(body);
  return fetch(`${API_URL}/auth/staff-security`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Staff-Security-Proof": bffProof(key, text, Date.now() / 1000) },
    body: text,
    cache: "no-store",
    signal: AbortSignal.timeout(4000),
  });
}

/**
 * Who the step-up token belongs to in CIS, whether they may change their sign-in settings here, and the pool's
 * password rules (S304 follow-up: the page shows them before the person types).
 */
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
      passwordPolicy: parsePasswordPolicy(data.password_policy),
    };
  } catch (e) {
    if (e instanceof ProofNotConfigured) console.error("[security] ADMIN_SECRET is not set: the CIS API cannot be asked");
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
  } catch (e) {
    const why = e instanceof ProofNotConfigured ? "ADMIN_SECRET not set" : "CIS API unreachable";
    console.error(`[security] audit row not written: event=${event} outcome=${outcome} (${why})`);
    return false;
  }
}
