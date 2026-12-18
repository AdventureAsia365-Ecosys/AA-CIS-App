// frontend/lib/staffSession.ts
// AA-816 (C4) — staff session cookie names and token helpers shared by proxy.ts, the BFF
// (lib/auth-server.ts) and the auth routes. Edge-safe: no secrets, no Node APIs, no React.
//
// Two kinds of token can sit in the `cis_admin_token` cookie during the Phase 1 window:
//   - legacy: the CIS HS256 JWT from /auth/admin-login (no `iss` claim, 24 h);
//   - cognito: the WORKFORCE access token from the cis-admin / breakglass client (has `iss`, 15 min).
// The backend picks its verify path by the unverified `iss` the same way (/auth/verify-admin), so the
// BFF uses the same test. Nothing here VERIFIES a token: the payload is read only to route the
// request (which refresh path, whether to forward a Bearer); the backend still checks the signature.

export const STAFF_TOKEN_COOKIE = "cis_admin_token";
/** Cognito refresh token, scoped to /api/auth so it only ever reaches the auth routes. */
export const STAFF_REFRESH_COOKIE = "cis_staff_rt";
export const STAFF_REFRESH_COOKIE_PATH = "/api/auth";
/** Display hints for the UI (never an access decision): set by the server after a verified sign-in. */
export const ROLE_COOKIE = "cis_role";
export const USER_COOKIE = "cis_user";
/** AA-1155: the session's capability list (comma separated) and, for a custom role, its name: display hints the admin
 *  shell reads to show and hide controls (lib/rbac.ts registerSessionCapabilities). Every decision stays server side. */
export const CAPS_COOKIE = "cis_caps";
/** AA-1431: the display hint of the role's tabs (lib/roleTabs.ts tabsCookieValue: "*" = every tab). */
export const TABS_COOKIE = "cis_tabs";
export const ROLE_NAME_COOKIE = "cis_role_name";

/** Where the browser lands after sign-in; proxy.ts redirects it to the role's landing page. */
export const POST_LOGIN_PATH = "/admin/dashboard";
export const REFRESH_PATH = "/api/auth/refresh";

/** Refresh this many seconds before `exp`, so a token never expires between middleware and the API. */
export const REFRESH_SKEW_S = 60;

export interface StaffTokenClaims {
  iss?: unknown;
  exp?: unknown;
  client_id?: unknown;
  token_use?: unknown;
  nonce?: unknown;
  aud?: unknown;
  /** AA-1366: the Security page reads these from its step-up token (lib/cognitoSelfService.ts). */
  sub?: unknown;
  scope?: unknown;
  amr?: unknown;
  /** AA-1366: when the sign-in happened (unix seconds); the step-up callback requires it to be fresh (lib/cognito.ts). */
  auth_time?: unknown;
}

/** The JWT payload, decoded WITHOUT checking the signature, or null when it is not a JWT. */
export function decodeJwtPayload(token: string): StaffTokenClaims | null {
  try {
    const part = token.split(".")[1];
    if (!part) return null;
    const b64 = part.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(part.length / 4) * 4, "=");
    const payload = JSON.parse(atob(b64));
    return payload && typeof payload === "object" ? (payload as StaffTokenClaims) : null;
  } catch {
    return null;
  }
}

/** True when the token carries an `iss` claim: a Cognito token. Legacy CIS HS256 tokens have none. */
export function isCognitoToken(token: string | undefined | null): boolean {
  if (!token) return false;
  const iss = decodeJwtPayload(token)?.iss;
  return typeof iss === "string" && iss.length > 0;
}

/** The token's `exp` in epoch seconds, or null. */
export function tokenExp(token: string): number | null {
  const exp = decodeJwtPayload(token)?.exp;
  return typeof exp === "number" && Number.isFinite(exp) ? exp : null;
}

/** True when the token is expired or will be within `skewS` seconds (or has no readable `exp`). */
export function tokenExpiresSoon(token: string, skewS = REFRESH_SKEW_S, nowS = Date.now() / 1000): boolean {
  const exp = tokenExp(token);
  return exp === null || exp - skewS <= nowS;
}

/**
 * A same-site relative path to return to after a refresh, or the post-login default. Only a path
 * that starts with exactly one "/" is accepted: no scheme, no "//host", no backslash tricks, no
 * control characters. Never redirect to an absolute URL taken from the query string.
 */
export function safeNextPath(raw: string | null | undefined): string {
  if (!raw || raw.length > 2048) return POST_LOGIN_PATH;
  if (!raw.startsWith("/") || raw.startsWith("//") || raw.includes("\\")) return POST_LOGIN_PATH;
  if (/[\u0000-\u001f\u007f]/.test(raw)) return POST_LOGIN_PATH;
  if (raw.startsWith("/api/")) return POST_LOGIN_PATH; // never bounce into another API route
  return raw;
}

/**
 * AA-1254 (root ADR 0025 decision 9: deep links survive sign-in): where a sign-in lands. A same-site admin page the
 * person asked for before signing in (`/login?next=…`, kept through the sealed OAuth transaction), else
 * POST_LOGIN_PATH (the retired dashboard, which the proxy sends on to the role's landing page). Only /admin pages, no
 * dot segments and no encoded separators in the PATH, so the value can never leave the admin app or reach an API route.
 * S309 UAT F9: the query string and the heading hash are kept as they are; an encoded "/" there is a value (the docs
 * reader's ?path=docs%2Fguides%2F…), which the path rule used to refuse, so a docs link lost its page at sign-in.
 */
export function signInReturnPath(raw: string | null | undefined): string {
  const safe = safeNextPath(raw);
  if (safe === POST_LOGIN_PATH) return POST_LOGIN_PATH;
  if (!(safe === "/admin" || safe.startsWith("/admin/") || safe.startsWith("/admin?") || safe.startsWith("/admin#"))) {
    return POST_LOGIN_PATH;
  }
  const path = safe.split(/[?#]/, 1)[0];
  if (/(^|\/)\.{1,2}(\/|$)/.test(path) || /%2e|%2f|%5c/i.test(path)) return POST_LOGIN_PATH;
  return safe;
}

/** S309 UAT F9: a heading hash the sign-in may carry back (the docs reader's #doc-<slug>, percent-encoded by the
 *  browser). The proxy never sees the hash (a browser keeps it across the redirect to /login), so the sign-in page adds
 *  it to the page it returns to. Anything else is dropped. */
const RETURN_HASH = /^#[A-Za-z0-9%._~-]{1,200}$/;

/** The page a sign-in returns to, with the sign-in page's own hash when it is a heading and the page has none. */
export function returnWithHash(returnTo: string, hash: string | null | undefined): string {
  if (!hash || !RETURN_HASH.test(hash) || returnTo === POST_LOGIN_PATH || returnTo.includes("#")) return returnTo;
  return signInReturnPath(returnTo + hash);
}

/** The company sign-in link for a return page (none for the default landing). */
export function signInHrefFor(returnTo: string): string {
  return returnTo === POST_LOGIN_PATH
    ? "/api/auth/signin/cognito"
    : `/api/auth/signin/cognito?${new URLSearchParams({ next: returnTo }).toString()}`;
}

/** The `next` query value of the sign-in page for the page the proxy refused without a session (none for the
 *  default landing). */
export function loginNextFor(pathname: string, search: string): string | null {
  const target = signInReturnPath(pathname + search);
  return target === POST_LOGIN_PATH || target === "/admin" ? null : target;
}

/**
 * LEGACY_ADMIN_LOGIN_ENABLED (ADR 0006 D3): gates only the CIS UI password login. AA-816 S2: default OFF,
 * like the API (api/core/staff_identity.py legacy_login_enabled), which refuses every HS256 session on
 * /auth/verify-admin unless its own flag is on, so a password form here could no longer sign anyone in. Only an
 * explicit true / 1 / on / yes turns it back on (rollback together with the API flag). Read per call so a Vercel
 * env change plus redeploy is the BFF half of the rollback.
 */
export function legacyAdminLoginEnabled(): boolean {
  const raw = (process.env.LEGACY_ADMIN_LOGIN_ENABLED ?? "").trim().toLowerCase();
  return ["true", "1", "on", "yes"].includes(raw);
}
