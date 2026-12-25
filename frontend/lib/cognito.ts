// frontend/lib/cognito.ts
// AA-816 (C4) — staff sign-in through the Cognito WORKFORCE pool (ADR 0006 Phase 1):
// authorization code + PKCE (S256) against the confidential `cis-admin` client, plus the separate
// `breakglass` client. Server-only: it reads the client secrets. Route handlers import it; the edge
// middleware never does (it only redirects to /api/auth/refresh, see proxy.ts).
//
// Security rules this file enforces:
//   - The redirect URI is always taken from a FIXED allowlist, never built from the Host header. cis-admin:
//     the production host aa-cis.lumiguides.it.com (the ECS service behind the shared ALB, AA-911), `next dev`
//     also localhost. Break-glass: production only. The request host is only COMPARED with the allowlist; any
//     other host gets no Cognito sign-in at all, because it is not a registered callback URL
//     (AA-CIS-Infra identity_variables.tf).
//   - AA-911 Vercel retirement (S272): the Vercel Preview host aa-cis-preview. and its Preview-only client
//     cis-admin-preview are gone with the aa-cis-frontend project (root ADR 0006a A13). Per-PR checks run against
//     `next start` in CI (visual.yml), which needs no staff sign-in.
//   - state, nonce and the PKCE verifier live in one short-lived httpOnly cookie scoped to the
//     callback path; the callback checks state against it and nonce against the ID token. AA-1366: the cookie is
//     sealed (AES-256-GCM, lib/securitySeal.ts) with a key derived from the client's secret, so the browser can
//     neither read nor forge it (a forged one could otherwise claim another purpose or client).
//   - Token exchange, refresh and revoke authenticate with HTTP Basic (client id + secret).
//   - Refresh is single-flight per refresh token on a warm instance, and a result is reused for a
//     few seconds, so ~8 parallel calls never rotate the same refresh token 8 times (risk 8).
import "server-only";
import type { NextRequest, NextResponse } from "next/server";
import {
  ROLE_COOKIE,
  CAPS_COOKIE,
  TABS_COOKIE,
  ROLE_NAME_COOKIE,
  STAFF_REFRESH_COOKIE,
  STAFF_REFRESH_COOKIE_PATH,
  STAFF_TOKEN_COOKIE,
  USER_COOKIE,
  decodeJwtPayload,
  type StaffTokenClaims,
} from "./staffSession";
import { tabsCookieValue } from "./roleTabs";
import { KEY_LABELS, deriveKey, seal, signedInRecently, signedInSince, unseal } from "./securitySeal";

// ── Configuration (Dev pool; code constants with an optional env override, like the backend) ──
// The values are public identifiers, not secrets. Only the two client SECRETS are set, in the task's secret
// (AA-CIS-Infra aa-cis/dev/admin-web, filled by tools/identity/staff_web_secret.py).
// AA-816 (S242): managed login is served on our own custom domain, not the Cognito prefix domain
// (aa365-staff-auth-dev.auth.us-west-1.amazoncognito.com). Chrome Safe Browsing flagged the redirect
// from our site to an unbranded amazoncognito.com page as deceptive. The prefix domain still answers
// (a pool keeps both), so COGNITO_WORKFORCE_DOMAIN can point back to it if the custom domain breaks.
// Optional: unset or empty means the default below. Trailing slashes are dropped.
const DEFAULT_WORKFORCE_DOMAIN = "https://staff-auth.lumiguides.it.com";
const COGNITO_DOMAIN =
  (process.env.COGNITO_WORKFORCE_DOMAIN ?? "").trim().replace(/\/+$/, "") || DEFAULT_WORKFORCE_DOMAIN;

/** Host of the managed-login page (shown on /login so staff know where the sign-in opens). */
export function workforceSignInHost(): string {
  try {
    return new URL(COGNITO_DOMAIN).host;
  } catch {
    return new URL(DEFAULT_WORKFORCE_DOMAIN).host;
  }
}
export const WORKFORCE_ISSUER =
  process.env.COGNITO_WORKFORCE_ISSUER ?? "https://cognito-idp.us-west-1.amazonaws.com/us-west-1_bCcFvbSOS";

const PROD_ORIGIN = "https://aa-cis.lumiguides.it.com";
const DEV_ORIGIN = "http://localhost:3000";

/** cis-admin origins for THIS build: the production host, plus localhost under `next dev`. */
function cisAdminOrigins(): string[] {
  return process.env.NODE_ENV === "development" ? [PROD_ORIGIN, DEV_ORIGIN] : [PROD_ORIGIN];
}

const CIS_ADMIN_CLIENT_ID = process.env.COGNITO_CIS_ADMIN_CLIENT_ID ?? "3oqkumijh04cp81k3nlnub6qtv";
const cisAdminSecret = (): string => {
  if (CIS_ADMIN_CLIENT_ID === "") return "";
  return process.env.COGNITO_CIS_ADMIN_CLIENT_SECRET ?? "";
};

export type StaffClientKind = "cis-admin" | "breakglass";

interface StaffClient {
  kind: StaffClientKind;
  /** Short tag stored in the refresh cookie so refresh/logout know which client issued it. */
  tag: string;
  clientId: string;
  secret: () => string;
  callbackPath: string;
  /** Refresh-token lifetime set on the Cognito client (identity.tf): the session cap. */
  refreshTtlS: number;
  /** Origins whose callback/logout URLs are registered on the client. */
  origins: () => string[];
}

const CLIENTS: Record<StaffClientKind, StaffClient> = {
  "cis-admin": {
    kind: "cis-admin",
    tag: "ca",
    clientId: CIS_ADMIN_CLIENT_ID,
    secret: cisAdminSecret,
    callbackPath: "/api/auth/callback/cognito",
    refreshTtlS: 12 * 60 * 60,
    origins: cisAdminOrigins,
  },
  breakglass: {
    kind: "breakglass",
    tag: "bg",
    clientId: process.env.COGNITO_BREAKGLASS_CLIENT_ID ?? "2g3f3ncfuqdiuu1o5b70o4h0lq",
    secret: () => process.env.COGNITO_BREAKGLASS_CLIENT_SECRET ?? "",
    callbackPath: "/api/auth/callback/cognito-breakglass",
    refreshTtlS: 60 * 60,
    origins: () => [PROD_ORIGIN], // break-glass callback is registered on production only
  },
};

export function staffClient(kind: StaffClientKind): StaffClient {
  return CLIENTS[kind];
}

function clientByTag(tag: string): StaffClient | null {
  return Object.values(CLIENTS).find((c) => c.tag === tag) ?? null;
}

function clientById(clientId: unknown): StaffClient | null {
  if (typeof clientId !== "string" || clientId === "") return null; // an unset client id matches nothing
  return Object.values(CLIENTS).find((c) => c.clientId === clientId) ?? null;
}

/**
 * The allowlisted origin that matches this request's host, or null. The returned value is always a
 * constant from the allowlist; the host header only selects among them.
 */
export function allowedOriginForHost(host: string | null | undefined, kind: StaffClientKind): string | null {
  if (!host) return null;
  const h = host.trim().toLowerCase();
  return CLIENTS[kind].origins().find((o) => new URL(o).host === h) ?? null;
}

export function allowedOriginForRequest(request: NextRequest, kind: StaffClientKind): string | null {
  return allowedOriginForHost(request.headers.get("host") ?? request.nextUrl.host, kind);
}

/** Cognito sign-in is offered only when the host is allowlisted and the client secret is set. */
export function cognitoSignInAvailable(host: string | null | undefined, kind: StaffClientKind): boolean {
  return allowedOriginForHost(host, kind) !== null && CLIENTS[kind].secret() !== "";
}

// ── Small crypto helpers (Web Crypto: works in Node and edge runtimes) ─────────────────────────
function base64url(bytes: Uint8Array): string {
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function randomToken(byteLength = 32): string {
  const bytes = new Uint8Array(byteLength);
  crypto.getRandomValues(bytes);
  return base64url(bytes);
}

async function pkceChallenge(verifier: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
  return base64url(new Uint8Array(digest));
}

/** Length-safe string compare that does not short-circuit on the first differing character. */
function timingSafeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function basicAuth(client: StaffClient): string {
  // RFC 6749 §2.3.1: form-urlencode id and secret before base64 (a no-op for Cognito's alphabet).
  return `Basic ${btoa(`${encodeURIComponent(client.clientId)}:${encodeURIComponent(client.secret())}`)}`;
}

// ── Authorization request ──────────────────────────────────────────────────────────────────────
export const OAUTH_TX_COOKIE = "cis_oauth_tx";
const OAUTH_TX_PATH = "/api/auth/callback";
// Cognito's auth session is 3 min (auth_session_validity); allow a little more for the round trip.
const OAUTH_TX_TTL_S = 5 * 60;   // technical-constant: follows Cognito's 3 minute auth session
/**
 * AA-1366: a step-up must be a FRESH sign-in. prompt=login only asks Cognito for one; someone at an unlocked browser
 * could drop it from the authorize URL and get a code silently from the managed-login session cookie. So the callback
 * also requires the ID token's auth_time to be no older than the transaction itself can live, and no earlier than the
 * moment the step-up started (tx.t in the sealed transaction cookie, clock skew allowed): a sign-in that happened
 * before "Confirm it's me" was clicked is refused, however recent. Bound to the transaction TTL on purpose, not a
 * setting: widening it would let an old managed-login session pass as a fresh sign-in.
 */
export const STEP_UP_FRESH_S = OAUTH_TX_TTL_S;

/**
 * AA-1366 (root ADR 0006d): why the flow runs. "signin" (absent in older cookies) = the everyday staff session, scopes
 * openid email profile. "security" = the step-up sign-in of the Security page: a fresh sign-in (prompt=login) with the
 * extra scope aws.cognito.signin.user.admin, whose tokens are kept only in the Security cookies (lib/cognitoSelfService.ts),
 * never in the everyday session. cis-admin only.
 */
export type SignInPurpose = "signin" | "security";
export const SELF_SERVICE_SCOPE = "aws.cognito.signin.user.admin";

interface OAuthTx {
  k: StaffClientKind; // which client started the flow
  s: string;          // state
  n: string;          // nonce
  v: string;          // PKCE code verifier
  p?: "sec";          // AA-1366: present for the Security step-up
  t?: number;         // AA-1366: when the step-up started (unix seconds); required with p
  r?: string;         // AA-1254: the admin page asked for before sign-in (staffSession.signInReturnPath)
}

function secureCookies(): boolean {
  return process.env.NODE_ENV === "production";
}

/** AA-1366: the key that seals the transaction cookie of `client` (null while its secret is not configured). */
function txKey(client: StaffClient): Buffer | null {
  return deriveKey(client.secret(), `${KEY_LABELS.oauthTx}:${client.kind}`);
}

/**
 * Builds the Cognito /oauth2/authorize URL and a setter that stores state / nonce / PKCE verifier in
 * the transaction cookie of the redirect response.
 */
export async function startSignIn(
  kind: StaffClientKind,
  origin: string,
  purpose: SignInPurpose = "signin",
  returnTo?: string,
): Promise<{ authorizeUrl: string; setTxCookie: (response: NextResponse) => void }> {
  const client = CLIENTS[kind];
  if (purpose === "security" && kind !== "cis-admin") throw new CognitoAuthError("not_configured");
  const tx: OAuthTx = { k: kind, s: randomToken(24), n: randomToken(24), v: randomToken(48) };
  if (purpose === "signin" && returnTo) tx.r = returnTo.slice(0, 2048);
  if (purpose === "security") {
    tx.p = "sec";
    tx.t = Math.floor(Date.now() / 1000);
  }
  const params = new URLSearchParams({
    response_type: "code",
    client_id: client.clientId,
    redirect_uri: origin + client.callbackPath,
    scope: purpose === "security" ? `openid email profile ${SELF_SERVICE_SCOPE}` : "openid email profile",
    state: tx.s,
    nonce: tx.n,
    code_challenge: await pkceChallenge(tx.v),
    code_challenge_method: "S256",
  });
  // AA-1366: the step-up always asks the person to sign in again, even inside a managed-login session (OIDC prompt).
  if (purpose === "security") params.set("prompt", "login");
  const key = txKey(client);
  if (!key) throw new CognitoAuthError("not_configured");
  const value = seal(key, JSON.stringify(tx), OAUTH_TX_COOKIE);
  return {
    authorizeUrl: `${COGNITO_DOMAIN}/oauth2/authorize?${params.toString()}`,
    setTxCookie: (response) =>
      response.cookies.set(OAUTH_TX_COOKIE, value, {
        httpOnly: true,
        secure: secureCookies(),
        sameSite: "lax", // the return from Cognito is a top-level GET, which carries lax cookies
        path: OAUTH_TX_PATH,
        maxAge: OAUTH_TX_TTL_S,
      }),
  };
}

export function clearOAuthTx(response: NextResponse): void {
  response.cookies.set(OAUTH_TX_COOKIE, "", { path: OAUTH_TX_PATH, maxAge: 0 });
}

function hasTxStrings(tx: Record<string, unknown>): boolean {
  return typeof tx.s === "string" && typeof tx.n === "string" && typeof tx.v === "string";
}

/** The purpose fields: none for an everyday sign-in; a step-up carries "sec" and its start time. */
function hasTxPurpose(tx: Record<string, unknown>): boolean {
  if (tx.p === undefined) return tx.t === undefined;
  return tx.p === "sec" && typeof tx.t === "number" && Number.isFinite(tx.t);
}

/** AA-1254: the optional return page is a short string (re-checked by signInReturnPath before any redirect). */
function hasTxReturn(tx: Record<string, unknown>): boolean {
  return tx.r === undefined || (typeof tx.r === "string" && tx.r.length <= 2048);
}

function isOAuthTx(tx: unknown): tx is OAuthTx {
  if (!tx || typeof tx !== "object") return false;
  const o = tx as Record<string, unknown>;
  return (o.k === "cis-admin" || o.k === "breakglass") && hasTxStrings(o) && hasTxPurpose(o) && hasTxReturn(o);
}

/** The transaction of this callback, opened with the callback client's key (an unsealed or foreign cookie is null). */
function readOAuthTx(request: NextRequest, kind: StaffClientKind): OAuthTx | null {
  const json = unseal(txKey(CLIENTS[kind]), request.cookies.get(OAUTH_TX_COOKIE)?.value, OAUTH_TX_COOKIE);
  if (!json) return null;
  try {
    const tx: unknown = JSON.parse(json);
    return isOAuthTx(tx) ? tx : null;
  } catch {
    return null;
  }
}

// ── Token endpoint ─────────────────────────────────────────────────────────────────────────────
export interface StaffTokens {
  accessToken: string;
  /** Present on the code exchange; on refresh only when rotation returns a new one. */
  refreshToken?: string;
  idToken?: string;
}

export class CognitoAuthError extends Error {
  constructor(public readonly code: string, message?: string) {
    super(message ?? code);
  }
}

async function tokenRequest(client: StaffClient, body: URLSearchParams): Promise<StaffTokens> {
  if (!client.secret()) throw new CognitoAuthError("not_configured");
  let res: Response;
  try {
    res = await fetch(`${COGNITO_DOMAIN}/oauth2/token`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded", Authorization: basicAuth(client) },
      body: body.toString(),
      cache: "no-store",
      signal: AbortSignal.timeout(8000),
    });
  } catch {
    throw new CognitoAuthError("unreachable");
  }
  // A Cognito-side error says nothing about the grant: treat it like no answer (callers keep the session).
  if (res.status >= 500) throw new CognitoAuthError("unreachable");
  if (!res.ok) {
    // Cognito answers {"error":"invalid_grant"} for a used/expired code or a revoked refresh token.
    const err = (await res.json().catch(() => ({}))) as { error?: string };
    throw new CognitoAuthError(err.error === "invalid_grant" ? "invalid_grant" : "token_error");
  }
  const data = (await res.json()) as { access_token?: string; refresh_token?: string; id_token?: string };
  if (!data.access_token) throw new CognitoAuthError("token_error");
  return { accessToken: data.access_token, refreshToken: data.refresh_token, idToken: data.id_token };
}

/**
 * Callback half of the flow: checks the transaction cookie (state, client), exchanges the code with
 * the PKCE verifier, and checks the ID token's nonce / aud / iss. The ID token came straight from the
 * token endpoint over TLS with client authentication, so its claims are trusted without a signature
 * check (OIDC Core §3.1.3.7); the access token itself is verified by the backend (/auth/verify-admin).
 */
export async function completeSignIn(
  request: NextRequest,
  kind: StaffClientKind,
  origin: string,
): Promise<StaffTokens & { purpose: SignInPurpose; returnTo?: string }> {
  const { code, tx } = callbackTransaction(request, kind);
  const client = CLIENTS[kind];
  const tokens = await tokenRequest(
    client,
    new URLSearchParams({
      grant_type: "authorization_code",
      client_id: client.clientId,
      code,
      redirect_uri: origin + client.callbackPath,
      code_verifier: tx.v,
    }),
  );

  const id = checkIdToken(tokens, tx, client);
  const access = checkAccessToken(tokens, client);
  const purpose: SignInPurpose = tx.p === "sec" ? "security" : "signin";
  checkPurpose(purpose, id, access, tx);
  return { ...tokens, purpose, ...(tx.r ? { returnTo: tx.r } : {}) };
}

/** The code and the transaction of this callback; state must match the sealed transaction of the same client. */
function callbackTransaction(request: NextRequest, kind: StaffClientKind): { code: string; tx: OAuthTx } {
  const params = request.nextUrl.searchParams;
  if (params.get("error")) throw new CognitoAuthError("denied");
  const code = params.get("code");
  const state = params.get("state");
  const tx = readOAuthTx(request, kind);
  if (!code || !state || !tx) throw new CognitoAuthError("state");
  if (tx.k !== kind || !timingSafeEqual(tx.s, state)) throw new CognitoAuthError("state");
  return { code, tx };
}

/** The ID token's nonce / aud / iss (claims trusted without a signature check, see completeSignIn). */
function checkIdToken(tokens: StaffTokens, tx: OAuthTx, client: StaffClient): StaffTokenClaims {
  const id = tokens.idToken ? decodeJwtPayload(tokens.idToken) : null;
  if (!id || typeof id.nonce !== "string" || !timingSafeEqual(id.nonce, tx.n)) throw new CognitoAuthError("nonce");
  if (id.aud !== client.clientId || id.iss !== WORKFORCE_ISSUER) throw new CognitoAuthError("token_error");
  return id;
}

function checkAccessToken(tokens: StaffTokens, client: StaffClient): StaffTokenClaims {
  const access = decodeJwtPayload(tokens.accessToken);
  if (!access || access.token_use !== "access" || access.client_id !== client.clientId) {
    throw new CognitoAuthError("token_error");
  }
  if (!tokens.refreshToken) throw new CognitoAuthError("token_error");
  return access;
}

/**
 * AA-1366: a step-up must be a sign-in made just now, not a silent code from an older managed-login session: at most
 * STEP_UP_FRESH_S old AND not before the step-up started (tx.t). The everyday session never holds the self-service
 * scope; the step-up always does.
 */
function checkPurpose(purpose: SignInPurpose, id: StaffTokenClaims, access: StaffTokenClaims, tx: OAuthTx): void {
  if (purpose === "security" && !freshStepUp(id.auth_time, tx.t)) throw new CognitoAuthError("stale_sign_in");
  const scopes = typeof access.scope === "string" ? access.scope.split(" ") : [];
  if (scopes.includes(SELF_SERVICE_SCOPE) !== (purpose === "security")) throw new CognitoAuthError("token_error");
}

function freshStepUp(authTime: unknown, startedAt: number | undefined): boolean {
  return signedInRecently(authTime, Date.now() / 1000, STEP_UP_FRESH_S) && signedInSince(authTime, startedAt);
}

// ── Refresh (single-flight) ────────────────────────────────────────────────────────────────────
const inflight = new Map<string, Promise<StaffTokens>>();
const recent = new Map<string, { tokens: StaffTokens; until: number }>();
// Reuse one refresh result for this long: covers requests that arrive just after the first one
// resolved (they still carry the old refresh token). Well inside Cognito's 60 s rotation grace.
const RECENT_TTL_MS = 20_000;   // technical-constant: inside Cognito's 60 s rotation grace

export function refreshStaffTokens(kind: StaffClientKind, refreshToken: string): Promise<StaffTokens> {
  const now = Date.now();
  for (const [k, v] of recent) if (v.until <= now) recent.delete(k);
  const hit = recent.get(refreshToken);
  if (hit) return Promise.resolve(hit.tokens);
  const running = inflight.get(refreshToken);
  if (running) return running;

  const client = CLIENTS[kind];
  const p = tokenRequest(
    client,
    new URLSearchParams({ grant_type: "refresh_token", client_id: client.clientId, refresh_token: refreshToken }),
  )
    .then((tokens) => {
      const access = decodeJwtPayload(tokens.accessToken);
      if (!access || access.client_id !== client.clientId) throw new CognitoAuthError("token_error");
      recent.set(refreshToken, { tokens, until: Date.now() + RECENT_TTL_MS });
      return tokens;
    })
    .finally(() => inflight.delete(refreshToken));
  inflight.set(refreshToken, p);
  return p;
}

// ── Revoke + logout ────────────────────────────────────────────────────────────────────────────
/** Revokes a refresh token (and the access tokens issued from it). Best effort: never throws. */
export async function revokeRefreshToken(kind: StaffClientKind, refreshToken: string): Promise<boolean> {
  const client = CLIENTS[kind];
  if (!client.secret()) return false;
  try {
    const res = await fetch(`${COGNITO_DOMAIN}/oauth2/revoke`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded", Authorization: basicAuth(client) },
      body: new URLSearchParams({ token: refreshToken, client_id: client.clientId }).toString(),
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    return res.ok;
  } catch {
    return false;
  }
}

/** Cognito /logout URL that clears the managed-login session cookie and returns to /login. */
export function cognitoLogoutUrl(kind: StaffClientKind, origin: string): string {
  const params = new URLSearchParams({ client_id: CLIENTS[kind].clientId, logout_uri: `${origin}/login` });
  return `${COGNITO_DOMAIN}/logout?${params.toString()}`;
}

// ── Session cookies ────────────────────────────────────────────────────────────────────────────
// cis_staff_rt value: "<tag>~<sessionEndEpochS>~<refreshToken>". The session end is fixed at first
// sign-in (rotation does not extend the refresh window, ADR 0006 §7), so a rotated cookie keeps the
// original end instead of restarting the 12 h / 1 h clock.
export interface StaffRefreshCookie {
  kind: StaffClientKind;
  sessionEnd: number;
  refreshToken: string;
}

export function readRefreshCookie(request: NextRequest): StaffRefreshCookie | null {
  const raw = request.cookies.get(STAFF_REFRESH_COOKIE)?.value;
  if (!raw) return null;
  const first = raw.indexOf("~");
  const second = raw.indexOf("~", first + 1);
  if (first < 0 || second < 0) return null;
  const client = clientByTag(raw.slice(0, first));
  const sessionEnd = Number(raw.slice(first + 1, second));
  const refreshToken = raw.slice(second + 1);
  if (!client || !Number.isFinite(sessionEnd) || !refreshToken) return null;
  if (sessionEnd <= Date.now() / 1000) return null;
  return { kind: client.kind, sessionEnd, refreshToken };
}

/** Which client a session belongs to: from the refresh cookie, else from the access token's client_id. */
export function sessionClientKind(request: NextRequest): StaffClientKind | null {
  const rt = readRefreshCookie(request);
  if (rt) return rt.kind;
  const at = request.cookies.get(STAFF_TOKEN_COOKIE)?.value;
  return at ? (clientById(decodeJwtPayload(at)?.client_id)?.kind ?? null) : null;
}

export interface StaffDisplay {
  role: string;
  name: string;
  /** AA-1155: the verified capability list and the custom role's name (display hints; absent = left unchanged). */
  capabilities?: readonly string[];
  roleName?: string | null;
  /** AA-1431: the role's tabs (cis_tabs display cookie, lib/roleTabs.ts); null = no narrowing; absent = left unchanged. */
  tabs?: readonly string[] | null;
}

/**
 * Writes the Cognito session. cis_admin_token holds the 15-min access token, but the COOKIE lives as
 * long as the refresh window: proxy.ts must still see an expired access token to know it should
 * refresh (the refresh cookie is path-scoped to /api/auth and never reaches page requests). An expired
 * token in the cookie is useless to anyone: /auth/verify-admin rejects it.
 */
export function setStaffSessionCookies(
  response: NextResponse,
  kind: StaffClientKind,
  tokens: StaffTokens,
  display: StaffDisplay,
  sessionEnd?: number,
  previousRefreshToken?: string,
): void {
  const nowS = Math.floor(Date.now() / 1000);
  const end = sessionEnd ?? nowS + CLIENTS[kind].refreshTtlS;
  const maxAge = Math.max(0, end - nowS);
  const refreshToken = tokens.refreshToken ?? previousRefreshToken;
  const secure = secureCookies();
  response.cookies.set(STAFF_TOKEN_COOKIE, tokens.accessToken, {
    httpOnly: true, secure, sameSite: "lax", path: "/", maxAge,
  });
  if (refreshToken) {
    response.cookies.set(STAFF_REFRESH_COOKIE, `${CLIENTS[kind].tag}~${end}~${refreshToken}`, {
      httpOnly: true, secure, sameSite: "lax", path: STAFF_REFRESH_COOKIE_PATH, maxAge,
    });
  }
  setDisplayCookies(response, display, maxAge);
}

/**
 * cis_role / cis_user: display hints the admin UI reads with document.cookie (useAdminIdentity), so
 * NOT httpOnly. Set by the server from the verified /auth/verify-admin answer; this also overwrites the
 * httpOnly `cis_role=tenant` a tenant-portal login leaves on the same host and path.
 */
export function setDisplayCookies(response: NextResponse, display: StaffDisplay, maxAge: number): void {
  const opts = { httpOnly: false, secure: secureCookies(), sameSite: "lax" as const, path: "/", maxAge };
  response.cookies.set(ROLE_COOKIE, display.role, opts);
  // NextResponse.cookies.set() URI-encodes the value itself (see tenant-login/route.ts).
  response.cookies.set(USER_COOKIE, display.name, opts);
  if (display.capabilities) response.cookies.set(CAPS_COOKIE, display.capabilities.join(","), opts);   // AA-1155
  if (display.roleName !== undefined) response.cookies.set(ROLE_NAME_COOKIE, display.roleName ?? "", opts);
  if (display.tabs !== undefined) response.cookies.set(TABS_COOKIE, tabsCookieValue(display.tabs), opts);   // AA-1431
}

export function clearStaffSessionCookies(response: NextResponse): void {
  for (const name of [STAFF_TOKEN_COOKIE, ROLE_COOKIE, USER_COOKIE, CAPS_COOKIE, ROLE_NAME_COOKIE, TABS_COOKIE,
    "cis_api_token"]) {
    response.cookies.set(name, "", { path: "/", maxAge: 0 });
  }
  response.cookies.set(STAFF_REFRESH_COOKIE, "", { path: STAFF_REFRESH_COOKIE_PATH, maxAge: 0 });
}
